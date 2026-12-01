"""sherpa-onnx (Parakeet TDT / Moonshine int8 CPU) engine adapter for UTTER."""

from __future__ import annotations

import gc
import tarfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utter_engine.adapters.base import AudioArray, TranscriptionResult, WordTiming


@dataclass(frozen=True, slots=True)
class SherpaModelSpec:
    """Download and recognizer specification for a sherpa-onnx offline model."""

    key: str
    kind: str  # "transducer" (Parakeet TDT) or "moonshine"
    url: str
    extracted_dir: str
    model_type: str = ""  # e.g. "nemo_transducer"


SHERPA_MODELS: dict[str, SherpaModelSpec] = {
    "parakeet-tdt-0.6b-v2-int8": SherpaModelSpec(
        key="parakeet-tdt-0.6b-v2-int8",
        kind="transducer",
        url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
            "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.tar.bz2"
        ),
        extracted_dir="sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8",
        model_type="nemo_transducer",
    ),
    "moonshine-base-en-int8": SherpaModelSpec(
        key="moonshine-base-en-int8",
        kind="moonshine",
        url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
            "sherpa-onnx-moonshine-base-en-int8.tar.bz2"
        ),
        extracted_dir="sherpa-onnx-moonshine-base-en-int8",
    ),
}


def is_sherpa_model_complete(spec: SherpaModelSpec, models_dir: Path) -> bool:
    """Return True only when all required ONNX files and tokens.txt exist and are non-empty."""
    target_dir = models_dir / spec.extracted_dir
    if not target_dir.is_dir():
        return False
    tokens = target_dir / "tokens.txt"
    if not tokens.is_file() or tokens.stat().st_size == 0:
        return False
    required_stems = (
        ("encoder", "decoder", "joiner")
        if spec.kind == "transducer"
        else ("preprocess", "encode", "uncached_decode", "cached_decode")
    )
    for stem in required_stems:
        matches = [
            p
            for p in target_dir.glob(f"*{stem}*.onnx")
            if p.is_file() and p.stat().st_size > 0
        ]
        if not matches:
            return False
    return True


def ensure_sherpa_model(spec: SherpaModelSpec, models_dir: Path) -> Path:
    """Download and extract a sherpa-onnx model archive atomically if not already present."""
    target_dir = models_dir / spec.extracted_dir
    if is_sherpa_model_complete(spec, models_dir):
        return target_dir

    models_dir.mkdir(parents=True, exist_ok=True)
    archive_path = models_dir / f"{spec.extracted_dir}.tar.bz2"
    part_path = models_dir / f"{spec.extracted_dir}.tar.bz2.part"

    if not archive_path.exists():
        part_path.unlink(missing_ok=True)
        try:
            urllib.request.urlretrieve(spec.url, part_path)
            part_path.replace(archive_path)
        except Exception:
            part_path.unlink(missing_ok=True)
            raise

    try:
        with tarfile.open(archive_path, "r:bz2") as tar:
            tar.extractall(models_dir, filter="data")
    except (tarfile.TarError, EOFError, OSError):
        # Remove corrupt/partial archive so the next attempt downloads cleanly
        archive_path.unlink(missing_ok=True)
        raise

    archive_path.unlink(missing_ok=True)
    return target_dir


class SherpaOnnxAdapter:
    """Local ONNX Runtime speech recognition via sherpa-onnx (Parakeet / Moonshine)."""

    def __init__(
        self,
        model_id: str = "parakeet-tdt-0.6b-v2-int8",
        *,
        models_dir: Path | None = None,
        num_threads: int = 4,
    ) -> None:
        if model_id not in SHERPA_MODELS:
            known = ", ".join(sorted(SHERPA_MODELS))
            raise ValueError(f"Unknown sherpa-onnx model '{model_id}'. Known: {known}")
        self._spec = SHERPA_MODELS[model_id]
        self._models_dir = models_dir or (Path.home() / ".local" / "share" / "utter" / "models")
        self._num_threads = num_threads
        self._recognizer: Any | None = None
        self._model_dir: Path | None = None

    @property
    def engine_name(self) -> str:
        return "sherpa-onnx"

    @property
    def model_id(self) -> str:
        return self._spec.key

    @property
    def model_dir(self) -> Path | None:
        return self._model_dir

    @property
    def supports_word_confidence(self) -> bool:
        return False

    def load(self) -> float:
        import sherpa_onnx

        self._model_dir = ensure_sherpa_model(self._spec, self._models_dir)
        t0 = time.perf_counter()

        if self._spec.kind == "transducer":
            encoder = self._find_onnx("encoder")
            decoder = self._find_onnx("decoder")
            joiner = self._find_onnx("joiner")
            tokens = self._model_dir / "tokens.txt"
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
                encoder=str(encoder),
                decoder=str(decoder),
                joiner=str(joiner),
                tokens=str(tokens),
                num_threads=self._num_threads,
                sample_rate=16000,
                feature_dim=80,
                decoding_method="greedy_search",
                model_type=self._spec.model_type,
                provider="cpu",
            )
        elif self._spec.kind == "moonshine":
            preprocessor = self._find_onnx("preprocess")
            encoder = self._find_onnx("encode")
            uncached = self._find_onnx("uncached_decode")
            cached = self._find_onnx("cached_decode")
            tokens = self._model_dir / "tokens.txt"
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_moonshine(
                preprocessor=str(preprocessor),
                encoder=str(encoder),
                uncached_decoder=str(uncached),
                cached_decoder=str(cached),
                tokens=str(tokens),
                num_threads=self._num_threads,
                provider="cpu",
            )
        else:
            raise ValueError(f"Unsupported sherpa model kind: {self._spec.kind}")

        return time.perf_counter() - t0

    def _find_onnx(self, stem_substring: str) -> Path:
        assert self._model_dir is not None
        matches = sorted(self._model_dir.glob(f"*{stem_substring}*.onnx"))
        if not matches:
            raise FileNotFoundError(
                f"Expected ONNX file matching '*{stem_substring}*.onnx' in {self._model_dir}"
            )
        return matches[0]

    def unload(self) -> None:
        self._recognizer = None
        gc.collect()

    def transcribe(
        self,
        audio: AudioArray,
        sample_rate: int = 16000,
        initial_prompt: str | None = None,
    ) -> TranscriptionResult:
        del initial_prompt  # sherpa-onnx greedy transducer / moonshine ignores text prompt
        if self._recognizer is None:
            raise RuntimeError("SherpaOnnxAdapter.load() must be called before transcribe()")

        duration = len(audio) / float(sample_rate) if sample_rate > 0 else 0.0
        t0 = time.perf_counter()
        stream = self._recognizer.create_stream()
        stream.accept_waveform(sample_rate, audio)
        self._recognizer.decode_stream(stream)
        res = stream.result
        elapsed = time.perf_counter() - t0

        text = str(res.text).strip()
        words: list[WordTiming] = []
        if getattr(res, "tokens", None) and getattr(res, "timestamps", None):
            # Preserve token-level timings where available; confidence is not emitted
            for tok, ts in zip(res.tokens, res.timestamps, strict=False):
                clean = str(tok).strip()
                if clean:
                    words.append(WordTiming(word=clean, start=float(ts), end=float(ts)))

        return TranscriptionResult(
            text=text,
            words=words,
            audio_duration_s=duration,
            transcribe_s=elapsed,
            supports_word_confidence=False,
        )
