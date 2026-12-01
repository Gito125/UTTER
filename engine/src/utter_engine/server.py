"""Isolated local speech-to-text worker server (length-prefixed stdio IPC)."""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

import numpy as np
import psutil

from utter_engine.adapters.base import AudioArray, EngineAdapter, WordTiming
from utter_engine.adapters.faster_whisper_adapter import FasterWhisperAdapter
from utter_engine.adapters.mock_adapter import MockAdapter
from utter_engine.adapters.sherpa_onnx_adapter import SherpaOnnxAdapter
from utter_engine.protocol import (
    FRAME_JSON,
    FRAME_PCM,
    PROTOCOL_VERSION,
    ProtocolError,
    read_frame,
    write_json_frame,
)
from utter_engine.vad import split_speech_chunks

SAMPLE_RATE = 16000


def _pcm16_to_float32(pcm: bytes) -> AudioArray:
    """Convert raw S16LE mono PCM bytes to float32 in [-1.0, 1.0]."""
    even_len = (len(pcm) // 2) * 2
    if even_len == 0:
        return np.zeros(0, dtype=np.float32)
    arr = np.frombuffer(pcm[:even_len], dtype=np.int16)
    return (arr.astype(np.float32) / 32768.0).copy()


def _rss_mb() -> float:
    return float(round(psutil.Process().memory_info().rss / (1024 * 1024), 1))


def _models_root() -> Path:
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return data_home / "utter" / "models"


def create_adapter(engine: str, model_id: str, threads: int = 4) -> EngineAdapter:
    """Instantiate the requested speech engine adapter."""
    if engine == "sherpa-onnx":
        return SherpaOnnxAdapter(
            model_id=model_id,
            models_dir=_models_root() / "sherpa-onnx",
            num_threads=threads,
        )
    if engine == "faster-whisper":
        return FasterWhisperAdapter(
            model_id=model_id,
            compute_type="int8",
            cpu_threads=threads,
            download_root=_models_root() / "faster-whisper" / model_id.replace("/", "__"),
        )
    if engine == "mock":
        return MockAdapter(model_id=model_id)
    raise ValueError(f"Unsupported engine '{engine}'")


@dataclass(slots=True)
class ActiveSession:
    session_id: str
    vocab_prompt: str = ""
    chunking: bool = True
    vad_threshold: float = 0.35
    vad_min_silence_ms: int = 850
    vad_max_speech_s: float = 18.0
    pending_pcm: bytearray = field(default_factory=bytearray)
    committed_parts: list[str] = field(default_factory=list)
    words: list[WordTiming] = field(default_factory=list)
    seq: int = 0
    bytes_since_vad_check: int = 0
    total_transcribe_s: float = 0.0
    total_audio_s: float = 0.0


class EngineServer:
    """Single-threaded stdio worker executing VAD chunking and local inference."""

    def __init__(self, stdin: BinaryIO, stdout: BinaryIO) -> None:
        self._stdin = stdin
        self._stdout = stdout
        self._adapter: EngineAdapter | None = None
        self._session: ActiveSession | None = None
        self._running = True

    def _send(self, payload: dict[str, Any]) -> None:
        write_json_frame(self._stdout, payload)

    def _send_error(
        self,
        code: str,
        message: str,
        *,
        recoverable: bool = True,
        session_id: str | None = None,
    ) -> None:
        msg: dict[str, Any] = {
            "type": "error",
            "code": code,
            "message": message,
            "recoverable": recoverable,
        }
        if session_id is not None:
            msg["session_id"] = session_id
        self._send(msg)

    def run(self) -> int:
        self._send(
            {
                "type": "ready",
                "protocol_version": PROTOCOL_VERSION,
                "engines": ["sherpa-onnx", "faster-whisper", "mock"],
            }
        )

        while self._running:
            try:
                frame = read_frame(self._stdin)
            except ProtocolError as exc:
                self._send_error("protocol_error", str(exc), recoverable=False)
                return 1
            if frame is None:
                break

            frame_type, payload = frame
            if frame_type == FRAME_PCM:
                assert isinstance(payload, bytes)
                self._handle_pcm(payload)
            elif frame_type == FRAME_JSON:
                assert isinstance(payload, dict)
                self._handle_control(payload)

        self._unload_adapter()
        return 0

    def _unload_adapter(self) -> None:
        if self._adapter is not None:
            try:
                self._adapter.unload()
            finally:
                self._adapter = None

    def _handle_control(self, msg: dict[str, Any]) -> None:
        mtype = str(msg.get("type", ""))
        if mtype == "hello":
            self._send(
                {
                    "type": "ready",
                    "protocol_version": PROTOCOL_VERSION,
                    "engines": ["sherpa-onnx", "faster-whisper", "mock"],
                }
            )
        elif mtype == "load":
            self._handle_load(msg)
        elif mtype == "session_start":
            self._handle_session_start(msg)
        elif mtype == "session_end":
            self._handle_session_end(msg)
        elif mtype == "cancel":
            self._session = None
            self._send({"type": "cancelled", "session_id": msg.get("session_id", "")})
        elif mtype == "unload":
            self._session = None
            self._unload_adapter()
            self._send({"type": "unloaded", "rss_mb": _rss_mb()})
        elif mtype == "stats":
            self._send(
                {
                    "type": "stats",
                    "rss_mb": _rss_mb(),
                    "loaded": self._adapter is not None,
                    "engine": self._adapter.engine_name if self._adapter else None,
                    "model": self._adapter.model_id if self._adapter else None,
                }
            )
        elif mtype == "shutdown":
            self._running = False
            self._send({"type": "bye"})
        else:
            self._send_error("unknown_message", f"Unsupported message type '{mtype}'")

    def _handle_load(self, msg: dict[str, Any]) -> None:
        engine = str(msg.get("engine", "sherpa-onnx"))
        model_id = str(msg.get("model", "parakeet-tdt-0.6b-v2-int8"))
        threads = max(1, int(msg.get("threads", 4)))

        if (
            self._adapter is not None
            and self._adapter.engine_name == engine
            and self._adapter.model_id == model_id
        ):
            self._send(
                {
                    "type": "loaded",
                    "engine": engine,
                    "model": model_id,
                    "load_ms": 0,
                    "rss_mb": _rss_mb(),
                    "supports_word_confidence": self._adapter.supports_word_confidence,
                }
            )
            return

        self._unload_adapter()
        try:
            adapter = create_adapter(engine, model_id, threads=threads)
            load_s = adapter.load()
            self._adapter = adapter
            self._send(
                {
                    "type": "loaded",
                    "engine": adapter.engine_name,
                    "model": adapter.model_id,
                    "load_ms": round(load_s * 1000),
                    "rss_mb": _rss_mb(),
                    "supports_word_confidence": adapter.supports_word_confidence,
                }
            )
        except FileNotFoundError as exc:
            self._send_error("model_missing", f"Speech model files missing: {exc}")
        except MemoryError:
            self._send_error("out_of_memory", "Insufficient memory to load the speech model.")
        except Exception as exc:
            self._send_error("model_load_failed", f"Failed to load {engine}/{model_id}: {exc}")

    def _handle_session_start(self, msg: dict[str, Any]) -> None:
        session_id = str(msg.get("session_id", ""))
        self._session = ActiveSession(
            session_id=session_id,
            vocab_prompt=str(msg.get("vocab_prompt", "")),
            chunking=bool(msg.get("chunking", True)),
            vad_threshold=float(msg.get("vad_threshold", 0.35)),
            vad_min_silence_ms=int(msg.get("vad_min_silence_ms", 850)),
            vad_max_speech_s=float(msg.get("vad_max_speech_s", 18.0)),
        )

    def _handle_pcm(self, pcm: bytes) -> None:
        sess = self._session
        if sess is None or not pcm:
            return
        sess.pending_pcm.extend(pcm)
        sess.bytes_since_vad_check += len(pcm)

        # Live chunk check every ~0.8 s of incoming audio (25,600 bytes at 16 kHz S16LE)
        min_buffer_bytes = int(SAMPLE_RATE * 2 * 2.0)  # wait for at least 2.0s buffered
        check_interval_bytes = int(SAMPLE_RATE * 2 * 0.8)
        if (
            not sess.chunking
            or self._adapter is None
            or len(sess.pending_pcm) < min_buffer_bytes
            or sess.bytes_since_vad_check < check_interval_bytes
        ):
            return

        sess.bytes_since_vad_check = 0
        self._maybe_emit_live_chunk(sess)

    def _maybe_emit_live_chunk(self, sess: ActiveSession) -> None:
        assert self._adapter is not None
        audio = _pcm16_to_float32(bytes(sess.pending_pcm))
        total_samples = len(audio)
        max_samples = int(sess.vad_max_speech_s * SAMPLE_RATE)

        # Mock backend bypasses Silero VAD for ultra-fast deterministic tests
        if self._adapter.engine_name == "mock":
            if total_samples >= max_samples:
                self._transcribe_and_emit_partial(sess, audio)
                sess.pending_pcm.clear()
            return

        trailing_silence_samples = int((sess.vad_min_silence_ms / 1000.0) * SAMPLE_RATE)
        chunks = split_speech_chunks(
            audio,
            sample_rate=SAMPLE_RATE,
            threshold=sess.vad_threshold,
            min_silence_ms=sess.vad_min_silence_ms,
            max_speech_s=sess.vad_max_speech_s,
            speech_pad_ms=300,
        )

        # Trim excess leading silence so VAD doesn't re-scan 18s of empty audio or clip word onset
        if not chunks:
            keep_samples = SAMPLE_RATE  # keep trailing 1.0 s for word onset safety
            if total_samples > 3 * SAMPLE_RATE:
                trim_bytes = (total_samples - keep_samples) * 2
                del sess.pending_pcm[:trim_bytes]
            return

        # Commit every chunk that ended cleanly before the trailing silence window
        consumed_sample = 0
        for ch in chunks:
            ended_with_pause = (total_samples - ch.end_sample) >= trailing_silence_samples
            reached_max = ch.duration_s >= (sess.vad_max_speech_s - 0.5)
            if ended_with_pause or reached_max:
                self._transcribe_and_emit_partial(sess, ch.audio)
                consumed_sample = ch.end_sample

        if consumed_sample > 0:
            del sess.pending_pcm[: consumed_sample * 2]

    def _build_prompt(self, sess: ActiveSession) -> str | None:
        parts = [sess.vocab_prompt, *sess.committed_parts]
        joined = " ".join(p for p in parts if p).strip()
        return joined[-220:] if joined else None

    def _transcribe_and_emit_partial(self, sess: ActiveSession, audio: AudioArray) -> None:
        assert self._adapter is not None
        if len(audio) < int(0.15 * SAMPLE_RATE):
            return
        try:
            res = self._adapter.transcribe(
                audio,
                sample_rate=SAMPLE_RATE,
                initial_prompt=self._build_prompt(sess),
            )
        except Exception as exc:
            self._send_error(
                "transcription_failed",
                f"Chunk transcription failed: {exc}",
                recoverable=True,
                session_id=sess.session_id,
            )
            return

        sess.total_transcribe_s += res.transcribe_s
        sess.total_audio_s += res.audio_duration_s
        if res.text:
            sess.seq += 1
            sess.committed_parts.append(res.text)
            sess.words.extend(res.words)
            self._send(
                {
                    "type": "partial",
                    "session_id": sess.session_id,
                    "seq": sess.seq,
                    "text": res.text,
                    "words": [{"word": w.word, "probability": w.probability} for w in res.words],
                }
            )

    def _handle_session_end(self, msg: dict[str, Any]) -> None:
        sess = self._session
        req_id = str(msg.get("session_id", ""))
        if sess is None or (req_id and sess.session_id != req_id):
            self._send_error("no_active_session", "No matching recording session to finalize.")
            return

        self._session = None
        if self._adapter is None:
            self._send_error(
                "model_not_loaded",
                "Speech model is not loaded.",
                recoverable=True,
                session_id=sess.session_id,
            )
            return

        t0 = time.perf_counter()
        remaining_audio = _pcm16_to_float32(bytes(sess.pending_pcm))
        sess.pending_pcm.clear()

        try:
            if len(remaining_audio) >= int(0.15 * SAMPLE_RATE):
                if sess.chunking and self._adapter.engine_name != "mock":
                    chunks = split_speech_chunks(
                        remaining_audio,
                        sample_rate=SAMPLE_RATE,
                        threshold=sess.vad_threshold,
                        min_silence_ms=sess.vad_min_silence_ms,
                        max_speech_s=sess.vad_max_speech_s,
                        speech_pad_ms=350,
                    )
                    # Fallback: if speech exists by RMS but VAD missed a short trailing clip
                    rms = float(np.sqrt(np.mean(remaining_audio**2)))
                    if (
                        not chunks
                        and rms > 0.005
                        and len(remaining_audio) <= int(sess.vad_max_speech_s * SAMPLE_RATE)
                    ):
                        target_arrays = [remaining_audio]
                    else:
                        target_arrays = [c.audio for c in chunks]
                else:
                    target_arrays = [remaining_audio]

                for arr in target_arrays:
                    res = self._adapter.transcribe(
                        arr,
                        sample_rate=SAMPLE_RATE,
                        initial_prompt=self._build_prompt(sess),
                    )
                    sess.total_transcribe_s += res.transcribe_s
                    sess.total_audio_s += res.audio_duration_s
                    if res.text:
                        sess.committed_parts.append(res.text)
                        sess.words.extend(res.words)
        except MemoryError:
            self._send_error(
                "out_of_memory",
                "Out of memory during transcription.",
                recoverable=True,
                session_id=sess.session_id,
            )
            return
        except Exception as exc:
            self._send_error(
                "transcription_failed",
                f"Transcription failed: {exc}",
                recoverable=True,
                session_id=sess.session_id,
            )
            return

        final_s = time.perf_counter() - t0
        full_text = " ".join(sess.committed_parts).strip()
        self._send(
            {
                "type": "final",
                "session_id": sess.session_id,
                "text": full_text,
                "words": [{"word": w.word, "probability": w.probability} for w in sess.words],
                "timings": {
                    "finalize_ms": round(final_s * 1000),
                    "total_transcribe_ms": round(sess.total_transcribe_s * 1000),
                    "audio_ms": round(sess.total_audio_s * 1000),
                    "rss_mb": _rss_mb(),
                },
            }
        )


def run_stdio_server() -> int:
    """Redirect accidental stdout prints to stderr and serve binary protocol on fd 1."""
    raw_in = sys.stdin.buffer
    raw_out = sys.stdout.buffer
    # Prevent third-party ML libraries from corrupting binary frames on stdout
    sys.stdout = sys.stderr
    server = EngineServer(raw_in, raw_out)
    return server.run()
