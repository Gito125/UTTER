"""Supervising client for the isolated `utter-engine` worker process."""

from __future__ import annotations

import contextlib
import queue
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from utter.engine_client.protocol import (
    FRAME_JSON,
    PROTOCOL_VERSION,
    ProtocolError,
    encode_json_frame,
    encode_pcm_frame,
    read_frame,
)

EventCallback = Callable[[dict[str, Any]], None]
ExitCallback = Callable[[int | None, str], None]
IdleUnloadCallback = Callable[[], None]


def _check_executable_shebang(script_path: Path) -> str | None:
    """Return missing interpreter path if a script's `#!` shebang is broken, else None."""
    try:
        with script_path.open("rb") as f:
            first_line = f.readline(512)
    except OSError:
        return None
    if not first_line.startswith(b"#!"):
        return None
    raw = first_line[2:].decode("utf-8", errors="replace").strip()
    if not raw:
        return None
    interp = raw.split()[0]
    if interp and not Path(interp).exists():
        return interp
    return None


def discover_engine_command() -> list[str]:
    """Locate the `utter-engine` executable (repo engine/.venv first, then PATH)."""
    repo_root = Path(__file__).resolve().parents[3]
    candidates = [
        repo_root / "engine" / ".venv" / "bin" / "utter-engine",
        Path.cwd() / "engine" / ".venv" / "bin" / "utter-engine",
    ]
    for path in candidates:
        if path.exists():
            missing_interp = _check_executable_shebang(path)
            if missing_interp is not None:
                raise FileNotFoundError(
                    f"`utter-engine` virtual environment looks moved or broken "
                    f"(missing interpreter: {missing_interp}). "
                    "Run `./scripts/install-desktop.sh --repair` to rebuild it."
                )
            return [str(path), "--serve"]
    on_path = shutil.which("utter-engine")
    if on_path:
        return [on_path, "--serve"]
    raise FileNotFoundError(
        "Could not locate `utter-engine`. Run `./scripts/install-desktop.sh --repair` "
        "or follow setup in README.md."
    )


def _reap_process(proc: subprocess.Popen[bytes]) -> None:
    """Wait for a stopped worker process to exit cleanly, terminating if needed."""
    try:
        if proc.poll() is None:
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    with contextlib.suppress(Exception):
                        proc.wait(timeout=1.0)
    except Exception:
        with contextlib.suppress(Exception):
            proc.kill()
    finally:
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()


class EngineClient:
    """Manages lifecycle, non-blocking IPC framing, idle unload, and crash reporting."""

    def __init__(
        self,
        *,
        command: list[str] | None = None,
        on_event: EventCallback | None = None,
        on_unexpected_exit: ExitCallback | None = None,
        on_idle_unload: IdleUnloadCallback | None = None,
        dispatch: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self._command = command
        self._on_event = on_event
        self._on_unexpected_exit = on_unexpected_exit
        self._on_idle_unload = on_idle_unload
        self._dispatch = dispatch or (lambda fn: fn())

        self._lock = threading.RLock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._generation: int = 0
        self._proc_stopping: threading.Event = threading.Event()
        self._write_queue: queue.Queue[bytes | None] | None = None
        self._reader_thread: threading.Thread | None = None
        self._writer_thread: threading.Thread | None = None
        self._stderr_lines: list[str] = []
        self._idle_timer: threading.Timer | None = None
        self._idle_timer_token: int = 0
        self._idle_timeout_s: float = 0.0

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    def start(self) -> None:
        with self._lock:
            if self.is_running:
                return
            cmd = self._command if self._command is not None else discover_engine_command()
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self._generation += 1
            gen = self._generation
            stop_event = threading.Event()
            write_q: queue.Queue[bytes | None] = queue.Queue()
            stderr_lines: list[str] = []

            self._proc = proc
            self._proc_stopping = stop_event
            self._write_queue = write_q
            self._stderr_lines = stderr_lines

            self._writer_thread = threading.Thread(
                target=self._writer_loop,
                args=(proc, write_q),
                name=f"utter-engine-writer-{gen}",
                daemon=True,
            )
            self._writer_thread.start()

            self._reader_thread = threading.Thread(
                target=self._reader_loop,
                args=(proc, gen, stop_event, stderr_lines),
                name=f"utter-engine-reader-{gen}",
                daemon=True,
            )
            self._reader_thread.start()

            threading.Thread(
                target=self._stderr_loop,
                args=(proc, stderr_lines),
                name=f"utter-engine-stderr-{gen}",
                daemon=True,
            ).start()

            self._enqueue_locked(
                encode_json_frame({"type": "hello", "protocol_version": PROTOCOL_VERSION})
            )

    def load_model(
        self,
        engine: str,
        model: str,
        threads: int = 4,
        *,
        restart: bool = False,
    ) -> None:
        with self._lock:
            self.cancel_idle_unload()
            if restart and self._proc is not None:
                self.stop(wait=False)
            if not self.is_running:
                self.start()
            self._enqueue_locked(
                encode_json_frame(
                    {
                        "type": "load",
                        "engine": engine,
                        "model": model,
                        "threads": threads,
                    }
                )
            )

    def start_session(
        self,
        session_id: str,
        *,
        vocab_prompt: str = "",
        chunking: bool = True,
        vad_threshold: float = 0.35,
        vad_min_silence_ms: int = 850,
        vad_max_speech_s: float = 18.0,
    ) -> None:
        with self._lock:
            if not self.is_running:
                raise RuntimeError("utter-engine process is not running")
            self.cancel_idle_unload()
            self._enqueue_locked(
                encode_json_frame(
                    {
                        "type": "session_start",
                        "session_id": session_id,
                        "vocab_prompt": vocab_prompt,
                        "chunking": chunking,
                        "vad_threshold": vad_threshold,
                        "vad_min_silence_ms": vad_min_silence_ms,
                        "vad_max_speech_s": vad_max_speech_s,
                    }
                )
            )

    def send_pcm(self, pcm: bytes) -> None:
        if not pcm:
            return
        with self._lock:
            if not self.is_running or self._write_queue is None:
                return
            self._write_queue.put(encode_pcm_frame(pcm))

    def end_session(self, session_id: str) -> None:
        self.send_json({"type": "session_end", "session_id": session_id})

    def cancel_session(self, session_id: str) -> None:
        with self._lock:
            if not self.is_running or self._write_queue is None:
                return
            self._write_queue.put(encode_json_frame({"type": "cancel", "session_id": session_id}))

    def send_json(self, message: dict[str, Any]) -> None:
        with self._lock:
            if not self.is_running or self._write_queue is None:
                raise RuntimeError("utter-engine process is not running")
            self._enqueue_locked(encode_json_frame(message))

    def _enqueue_locked(self, frame_bytes: bytes) -> None:
        if self._write_queue is None:
            raise RuntimeError("utter-engine writer queue is not initialized")
        self._write_queue.put(frame_bytes)

    def schedule_idle_unload(
        self,
        timeout_minutes: int,
        *,
        timeout_seconds: float | None = None,
    ) -> None:
        """Stop the worker after idle timeout to return 100% of model RAM to OS."""
        with self._lock:
            self.cancel_idle_unload()
            delay_s = (
                timeout_seconds
                if timeout_seconds is not None
                else (timeout_minutes * 60.0 if timeout_minutes > 0 else 0.0)
            )
            if delay_s <= 0.0:
                return
            self._idle_timeout_s = delay_s
            self._idle_timer_token += 1
            token = self._idle_timer_token
            timer = threading.Timer(delay_s, self._on_idle_timer_fired, args=(token,))
            timer.daemon = True
            self._idle_timer = timer
            timer.start()

    def cancel_idle_unload(self) -> None:
        with self._lock:
            self._idle_timer_token += 1
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None

    def _on_idle_timer_fired(self, token: int) -> None:
        notify = False
        with self._lock:
            if token != self._idle_timer_token:
                return
            self._idle_timer = None
            if self._proc is None:
                return
            self.stop(wait=False)
            notify = self._on_idle_unload is not None
        if notify and self._on_idle_unload is not None:
            cb = self._on_idle_unload
            self._dispatch(cb)

    def stop(self, *, wait: bool = True) -> None:
        """Cleanly shut down the worker process (reclaiming 100% of model RAM)."""
        with self._lock:
            self.cancel_idle_unload()
            proc = self._proc
            stop_event = self._proc_stopping
            write_q = self._write_queue
            self._proc = None
            self._write_queue = None
            self._generation += 1
            stop_event.set()

        if proc is None:
            return

        if write_q is not None:
            if proc.poll() is None:
                with contextlib.suppress(Exception):
                    write_q.put(encode_json_frame({"type": "shutdown"}))
            write_q.put(None)

        if wait:
            _reap_process(proc)
        else:
            threading.Thread(
                target=_reap_process,
                args=(proc,),
                name="utter-engine-reaper",
                daemon=True,
            ).start()

    @staticmethod
    def _writer_loop(
        proc: subprocess.Popen[bytes],
        write_q: queue.Queue[bytes | None],
    ) -> None:
        stdin = proc.stdin
        if stdin is None:
            return
        while True:
            item = write_q.get()
            if item is None:
                break
            try:
                stdin.write(item)
                stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                break

    @staticmethod
    def _stderr_loop(proc: subprocess.Popen[bytes], stderr_lines: list[str]) -> None:
        stderr = proc.stderr
        if stderr is None:
            return
        with contextlib.suppress(OSError, ValueError):
            for raw in stderr:
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    stderr_lines.append(line)
                    if len(stderr_lines) > 20:
                        stderr_lines.pop(0)

    def _reader_loop(
        self,
        proc: subprocess.Popen[bytes],
        gen: int,
        stop_event: threading.Event,
        stderr_lines: list[str],
    ) -> None:
        stdout = proc.stdout
        if stdout is None:
            return
        while True:
            try:
                frame = read_frame(stdout)
            except (ProtocolError, OSError, ValueError):
                break
            if frame is None:
                break
            frame_type, payload = frame
            if frame_type == FRAME_JSON and isinstance(payload, dict) and self._on_event:
                with self._lock:
                    if gen != self._generation:
                        break
                cb = self._on_event
                msg = payload

                def _emit_event(
                    cb: EventCallback = cb,
                    msg: dict[str, Any] = msg,
                    g: int = gen,
                ) -> None:
                    self._deliver_event(cb, msg, g)

                self._dispatch(_emit_event)

        rc = proc.poll()
        with self._lock:
            is_current = gen == self._generation
        if is_current and not stop_event.is_set() and self._on_unexpected_exit is not None:
            tail = " | ".join(stderr_lines[-3:])
            exit_cb = self._on_unexpected_exit

            def _emit_exit(
                cb: ExitCallback = exit_cb,
                code: int | None = rc,
                t: str = tail,
                g: int = gen,
            ) -> None:
                self._deliver_exit(cb, code, t, g)

            self._dispatch(_emit_exit)

    def _deliver_event(self, cb: EventCallback, msg: dict[str, Any], gen: int) -> None:
        with self._lock:
            if gen != self._generation:
                return
        cb(msg)

    def _deliver_exit(
        self,
        cb: ExitCallback,
        returncode: int | None,
        tail: str,
        gen: int,
    ) -> None:
        with self._lock:
            if gen != self._generation:
                return
        cb(returncode, tail)
