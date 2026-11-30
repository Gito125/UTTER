"""Deterministic mock EngineAdapter for fast integration & stress testing."""

from __future__ import annotations

from utter_engine.adapters.base import AudioArray, TranscriptionResult, WordTiming


class MockAdapter:
    """Fast in-process test backend requiring zero model files."""

    def __init__(self, model_id: str = "echo-test") -> None:
        self._model_id = model_id
        self._loaded = False

    @property
    def engine_name(self) -> str:
        return "mock"

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def supports_word_confidence(self) -> bool:
        return True

    def load(self) -> float:
        self._loaded = True
        return 0.001

    def unload(self) -> None:
        self._loaded = False

    def transcribe(
        self,
        audio: AudioArray,
        sample_rate: int = 16000,
        initial_prompt: str | None = None,
    ) -> TranscriptionResult:
        del initial_prompt
        if not self._loaded:
            raise RuntimeError("MockAdapter not loaded")
        duration = len(audio) / float(sample_rate) if sample_rate > 0 else 0.0
        if self._model_id == "fail-on-transcribe":
            raise RuntimeError("Simulated inference failure")
        rms = float((audio**2).mean() ** 0.5) if len(audio) > 0 else 0.0
        if rms < 1e-4:
            return TranscriptionResult(
                text="",
                words=[],
                audio_duration_s=duration,
                transcribe_s=0.001,
                supports_word_confidence=True,
            )
        text = f"Mock transcript ({duration:.1f}s)."
        words = [
            WordTiming(word="Mock", start=0.0, end=0.2, probability=0.98),
            WordTiming(word="transcript", start=0.2, end=0.5, probability=0.95),
        ]
        return TranscriptionResult(
            text=text,
            words=words,
            audio_duration_s=duration,
            transcribe_s=0.001,
            supports_word_confidence=True,
        )
