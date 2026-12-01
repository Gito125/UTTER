"""In-memory dictation session model (RAM-only audio, never persisted to disk)."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field


@dataclass(slots=True)
class WordConfidence:
    """Optional word-level confidence metadata emitted by supporting engines."""

    word: str
    probability: float | None = None


@dataclass(slots=True)
class DictationSession:
    """Transient state for a single recording -> transcription -> review cycle."""

    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    pcm_buffer: bytearray = field(default_factory=bytearray)
    committed_chunks: list[str] = field(default_factory=list)
    live_chunk: str = ""
    edited_text: str | None = None
    words: list[WordConfidence] = field(default_factory=list)
    started_at: float = field(default_factory=time.monotonic)
    stopped_at: float | None = None
    sample_rate: int = 16000
    _audio_lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def append_pcm(self, chunk: bytes) -> None:
        with self._audio_lock:
            self.pcm_buffer.extend(chunk)

    def snapshot_pcm(self) -> bytes:
        """Return a thread-safe copy of the buffered PCM audio."""
        with self._audio_lock:
            return bytes(self.pcm_buffer)

    def clear_audio(self) -> None:
        """Release transient microphone PCM bytes from RAM immediately."""
        with self._audio_lock:
            self.pcm_buffer.clear()

    def apply_partial(self, text: str) -> None:
        """Promote previous live chunk to committed and store the newest chunk as live."""
        cleaned = text.strip()
        if not cleaned:
            return
        if self.live_chunk:
            self.committed_chunks.append(self.live_chunk)
        self.live_chunk = cleaned

    def set_final(self, text: str, words: list[WordConfidence] | None = None) -> None:
        cleaned = text.strip()
        self.committed_chunks = [cleaned] if cleaned else []
        self.live_chunk = ""
        self.edited_text = cleaned
        if words is not None:
            self.words = words

    @property
    def committed_text(self) -> str:
        return " ".join(self.committed_chunks).strip()

    @property
    def display_text(self) -> str:
        if self.edited_text is not None:
            return self.edited_text
        parts = [p for p in (self.committed_text, self.live_chunk) if p]
        return " ".join(parts).strip()

    @property
    def word_count(self) -> int:
        text = self.display_text.strip()
        return len(text.split()) if text else 0

    @property
    def audio_duration_s(self) -> float:
        # 16-bit mono PCM = 2 bytes per sample
        with self._audio_lock:
            samples = len(self.pcm_buffer) // 2
        return samples / float(self.sample_rate) if self.sample_rate > 0 else 0.0

    @property
    def elapsed_s(self) -> float:
        end = self.stopped_at if self.stopped_at is not None else time.monotonic()
        return max(0.0, end - self.started_at)

    def has_retryable_audio(self) -> bool:
        return self.audio_duration_s >= 0.25
