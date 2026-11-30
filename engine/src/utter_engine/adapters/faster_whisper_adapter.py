"""faster-whisper (CTranslate2 int8 CPU) engine adapter for UTTER."""

from __future__ import annotations

import gc
import time
from pathlib import Path
from typing import Any

from utter_engine.adapters.base import AudioArray, TranscriptionResult, WordTiming


class FasterWhisperAdapter:
    """Local Whisper inference powered by CTranslate2 (faster-whisper)."""

    def __init__(
        self,
        model_id: str = "small.en",
        *,
        compute_type: str = "int8",
        cpu_threads: int = 4,
        download_root: Path | None = None,
        beam_size: int = 1,
    ) -> None:
        self._model_id = model_id
        self._compute_type = compute_type
        self._cpu_threads = cpu_threads
        self._download_root = download_root
        self._beam_size = beam_size
        self._model: Any | None = None

    @property
    def engine_name(self) -> str:
        return "faster-whisper"

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def supports_word_confidence(self) -> bool:
        return True

    def load(self) -> float:
        from faster_whisper import WhisperModel

        t0 = time.perf_counter()
        self._model = WhisperModel(
            self._model_id,
            device="cpu",
            compute_type=self._compute_type,
            cpu_threads=self._cpu_threads,
            download_root=str(self._download_root) if self._download_root else None,
        )
        return time.perf_counter() - t0

    def unload(self) -> None:
        self._model = None
        gc.collect()

    def transcribe(
        self,
        audio: AudioArray,
        sample_rate: int = 16000,
        initial_prompt: str | None = None,
    ) -> TranscriptionResult:
        if self._model is None:
            raise RuntimeError("FasterWhisperAdapter.load() must be called before transcribe()")

        duration = len(audio) / float(sample_rate) if sample_rate > 0 else 0.0
        t0 = time.perf_counter()
        segments, _info = self._model.transcribe(
            audio,
            language="en",
            beam_size=self._beam_size,
            word_timestamps=True,
            vad_filter=False,
            condition_on_previous_text=True,
            initial_prompt=initial_prompt,
        )

        texts: list[str] = []
        words: list[WordTiming] = []
        for seg in segments:
            text_piece = seg.text.strip()
            if text_piece:
                texts.append(text_piece)
            if seg.words:
                for w in seg.words:
                    words.append(
                        WordTiming(
                            word=w.word.strip(),
                            start=float(w.start),
                            end=float(w.end),
                            probability=float(w.probability),
                        )
                    )

        elapsed = time.perf_counter() - t0
        return TranscriptionResult(
            text=" ".join(texts).strip(),
            words=words,
            audio_duration_s=duration,
            transcribe_s=elapsed,
            supports_word_confidence=True,
        )
