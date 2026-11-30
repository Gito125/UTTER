"""Base interfaces and data types for UTTER speech-to-text engine adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

import numpy as np
import numpy.typing as npt

AudioArray = npt.NDArray[np.float32]


@dataclass(slots=True)
class WordTiming:
    """Single recognized word with optional timestamps and confidence score."""

    word: str
    start: float = 0.0
    end: float = 0.0
    probability: float | None = None


@dataclass(slots=True)
class TranscriptionResult:
    """Normalized output returned by any UTTER engine adapter."""

    text: str
    words: list[WordTiming] = field(default_factory=list)
    audio_duration_s: float = 0.0
    transcribe_s: float = 0.0
    supports_word_confidence: bool = False

    @property
    def rtf(self) -> float:
        """Real-time factor (transcribe time / audio duration). Lower is faster."""
        if self.audio_duration_s <= 0:
            return 0.0
        return self.transcribe_s / self.audio_duration_s


@runtime_checkable
class EngineAdapter(Protocol):
    """Common interface implemented by all local (and future cloud) STT backends."""

    @property
    def engine_name(self) -> str: ...

    @property
    def model_id(self) -> str: ...

    @property
    def supports_word_confidence(self) -> bool: ...

    def load(self) -> float:
        """Load the model into memory. Returns load time in seconds."""
        ...

    def unload(self) -> None:
        """Release model resources."""
        ...

    def transcribe(
        self,
        audio: AudioArray,
        sample_rate: int = 16000,
        initial_prompt: str | None = None,
    ) -> TranscriptionResult:
        """Transcribe float32 mono PCM audio in [-1.0, 1.0]."""
        ...
