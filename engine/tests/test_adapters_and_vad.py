"""Unit tests for UTTER engine base contracts, adapters, and Silero VAD chunking."""

from __future__ import annotations

import tarfile
from pathlib import Path

import numpy as np
import pytest

from utter_engine.adapters.base import EngineAdapter, TranscriptionResult, WordTiming
from utter_engine.adapters.faster_whisper_adapter import FasterWhisperAdapter
from utter_engine.adapters.sherpa_onnx_adapter import (
    SHERPA_MODELS,
    SherpaOnnxAdapter,
    ensure_sherpa_model,
    is_sherpa_model_complete,
)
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


def test_sherpa_completeness_and_corrupt_archive_cleanup(tmp_path: Path) -> None:
    spec = SHERPA_MODELS["parakeet-tdt-0.6b-v2-int8"]
    assert is_sherpa_model_complete(spec, tmp_path) is False

    # Partial archive left on disk should fail cleanly AND be unlinked so retries work
    corrupt_archive = tmp_path / f"{spec.extracted_dir}.tar.bz2"
    corrupt_archive.write_bytes(b"not a valid bz2 tar archive")
    with pytest.raises((tarfile.TarError, EOFError, OSError)):
        ensure_sherpa_model(spec, tmp_path)
    assert not corrupt_archive.exists()

    # Complete extracted model passes validation
    target = tmp_path / spec.extracted_dir
    target.mkdir(parents=True)
    (target / "tokens.txt").write_text("a\n", encoding="utf-8")
    (target / "encoder.int8.onnx").write_bytes(b"e")
    (target / "decoder.int8.onnx").write_bytes(b"d")
    (target / "joiner.int8.onnx").write_bytes(b"j")
    assert is_sherpa_model_complete(spec, tmp_path) is True
