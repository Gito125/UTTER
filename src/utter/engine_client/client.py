"""Supervising client for the isolated `utter-engine` worker process."""

from __future__ import annotations

import contextlib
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
    read_frame,
    write_json_frame,
    write_pcm_frame,
)

EventCallback = Callable[[dict[str, Any]], None]
ExitCallback = Callable[[int | None, str], None]


def discover_engine_command() -> list[str]:
    """Locate the `utter-engine` executable (repo engine/.venv first, then PATH)."""
    repo_root = Path(__file__).resolve().parents[3]
    candidates = [
        repo_root / "engine" / ".venv" / "bin" / "utter-engine",
        Path.cwd() / "engine" / ".venv" / "bin" / "utter-engine",
    ]
    for path in candidates:
        if path.exists():
            return [str(path), "--serve"]
    on_path = shutil.which("utter-engine")
    if on_path:
        return [on_path, "--serve"]
    raise FileNotFoundError(
        "Could not locate `utter-engine`. Run setup in engine/ (see README.md)."
    )


class EngineClient:
    """Manages lifecycle, IPC framing, idle unload, and crash reporting for utter-engine."""

    def __init__(
        self,
        *,
        command: list[str] | None = None,
        on_event: EventCallback | None = None,
        on_unexpected_exit: ExitCallback | None = None,
        dispatch: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self._command = command
        self._on_event = on_event
        self._on_unexpected_exit = on_unexpected_exit
        self._dispatch = dispatch or (lambda fn: fn())

        self._proc: subprocess.Popen[bytes] | None = None
        self._write_lock = threading.Lock()
        self._reader_thread: threading.Thread | None = None
        self._stderr_lines: list[str] = []
        self._stopping = False
        self._idle_timer: threading.Timer | None = None
        self._idle_timeout_s: float = 0.0

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        if self.is_running:
            return
        cmd = self._command if self._command is not None else discover_engine_command()
        self._stopping = False
        self._stderr_lines.clear()
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._reader_thread = threading.Thread(
            target=self._reader_loop,
            name="utter-engine-reader",
            daemon=True,
        )
        self._reader_thread.start()
        threading.Thread(
            target=self._stderr_loop,
            name="utter-engine-stderr",
            daemon=True,
        ).start()
        self.send_json({"type": "hello", "protocol_version": PROTOCOL_VERSION})

    def load_model(self, engine: str, model: str, threads: int = 4) -> None:
        if not self.is_running:
            self.start()
        self.cancel_idle_unload()
        self.send_json(
            {
                "type": "load",
                "engine": engine,
                "model": model,
                "threads": threads,
            }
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
        if not self.is_running:
            self.start()
        self.cancel_idle_unload()
        self.send_json(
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

    def send_pcm(self, pcm: bytes) -> None:
        if not pcm or not self.is_running:
            return
        with self._write_lock:
            proc = self._proc
            if proc is None or proc.stdin is None:
                return
            with contextlib.suppress(BrokenPipeError):
                write_pcm_frame(proc.stdin, pcm)

    def end_session(self, session_id: str) -> None:
        self.send_json({"type": "session_end", "session_id": session_id})

    def cancel_session(self, session_id: str) -> None:
        if self.is_running:
            self.send_json({"type": "cancel", "session_id": session_id})

    def send_json(self, message: dict[str, Any]) -> None:
        with self._write_lock:
            proc = self._proc
            if proc is None or proc.stdin is None:
                raise RuntimeError("utter-engine process is not running")
            write_json_frame(proc.stdin, message)

    def schedule_idle_unload(self, timeout_minutes: int) -> None:
        """Stop the worker after `timeout_minutes` idle to return 100% of RAM to OS."""
        self.cancel_idle_unload()
        if timeout_minutes <= 0:
            return
        self._idle_timeout_s = timeout_minutes * 60.0
        timer = threading.Timer(self._idle_timeout_s, self.stop)
        timer.daemon = True
        self._idle_timer = timer
        timer.start()

    def cancel_idle_unload(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    def stop(self) -> None:
        """Cleanly shut down the worker process (reclaiming all model RAM)."""
        self.cancel_idle_unload()
        self._stopping = True
        proc = self._proc
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                with self._write_lock:
                    write_json_frame(proc.stdin, {"type": "shutdown"})
                proc.wait(timeout=2.0)
        except Exception:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    with contextlib.suppress(OSError):
                        stream.close()
            self._proc = None

    def _stderr_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            for raw in proc.stderr:
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    self._stderr_lines.append(line)
                    if len(self._stderr_lines) > 20:
                        self._stderr_lines.pop(0)
        except ValueError:
            pass

    def _reader_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        while True:
            try:
                frame = read_frame(proc.stdout)
            except (ProtocolError, OSError, ValueError):
                break
            if frame is None:
                break
            frame_type, payload = frame
            if frame_type == FRAME_JSON and isinstance(payload, dict) and self._on_event:
                cb = self._on_event
                msg = payload
                self._dispatch(lambda cb=cb, msg=msg: cb(msg))  # type: ignore[misc]

        rc = proc.poll()
        if not self._stopping and self._on_unexpected_exit is not None:
            tail = " | ".join(self._stderr_lines[-3:])
            exit_cb = self._on_unexpected_exit
            self._dispatch(lambda exit_cb=exit_cb, rc=rc, tail=tail: exit_cb(rc, tail))  # type: ignore[misc]
