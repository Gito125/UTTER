"""Unit tests for UTTER engine base contracts, adapters, and Silero VAD chunking."""

from __future__ import annotations

import numpy as np
import pytest

from utter_engine.adapters.base import EngineAdapter, TranscriptionResult, WordTiming
from utter_engine.adapters.faster_whisper_adapter import FasterWhisperAdapter
from utter_engine.adapters.sherpa_onnx_adapter import SHERPA_MODELS, SherpaOnnxAdapter
from utter_engine.vad import split_speech_chunks


def test_transcription_result_rtf() -> None:
    res = TranscriptionResult(text="hello", audio_duration_s=10.0, transcribe_s=2.5)
    assert res.rtf == pytest.approx(0.25)
    assert TranscriptionResult(text="empty", audio_duration_s=0.0, transcribe_s=1.0).rtf == 0.0


def test_adapters_conform_to_protocol() -> None:
    fw = FasterWhisperAdapter(model_id="small.en")
    sh = SherpaOnnxAdapter(model_id="parakeet-tdt-0.6b-v2-int8")
    assert isinstance(fw, EngineAdapter)
    assert isinstance(sh, EngineAdapter)
    assert fw.supports_word_confidence is True
    assert sh.supports_word_confidence is False
    assert "parakeet-tdt-0.6b-v2-int8" in SHERPA_MODELS
    assert "moonshine-base-en-int8" in SHERPA_MODELS


def test_unloaded_adapters_reject_transcribe() -> None:
    audio = np.zeros(16000, dtype=np.float32)
    with pytest.raises(RuntimeError, match="load"):
        FasterWhisperAdapter().transcribe(audio)
    with pytest.raises(RuntimeError, match="load"):
        SherpaOnnxAdapter().transcribe(audio)


def test_unknown_sherpa_model_raises() -> None:
    with pytest.raises(ValueError, match="Unknown sherpa-onnx model"):
        SherpaOnnxAdapter(model_id="nonexistent-model")


def test_vad_handles_empty_and_silence() -> None:
    empty = np.zeros(0, dtype=np.float32)
    assert split_speech_chunks(empty) == []

    silence = np.zeros(16000 * 2, dtype=np.float32)
    assert split_speech_chunks(silence) == []


def test_word_timing_defaults() -> None:
    w = WordTiming(word="UTTER")
    assert w.word == "UTTER"
    assert w.probability is None
