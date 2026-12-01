"""Pure-Python local model cache inspection for UTTER speech profiles."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from pathlib import Path

from utter.config.settings import ModelProfile, default_models_dir

_SHERPA_LAYOUT: dict[str, tuple[str, tuple[str, ...], int]] = {
    "parakeet-tdt-0.6b-v2-int8": (
        "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8",
        ("encoder", "decoder", "joiner"),
        631,
    ),
    "moonshine-base-en-int8": (
        "sherpa-onnx-moonshine-base-en-int8",
        ("preprocess", "encode", "uncached_decode", "cached_decode"),
        274,
    ),
}

_WHISPER_APPROX_MB: dict[str, int] = {
    "small.en": 484,
    "base.en": 145,
    "tiny.en": 75,
    "distil-small.en": 330,
    "large-v3-turbo": 1600,
}


@dataclass(frozen=True, slots=True)
class ModelCacheStatus:
    """On-disk local cache state for a selectable speech model profile."""

    cached: bool
    size_bytes: int
    approx_download_mb: int

    @property
    def size_mb(self) -> int:
        if self.size_bytes <= 0:
            return 0
        return max(1, round(self.size_bytes / (1024 * 1024)))

    @property
    def badge_text(self) -> str:
        if self.cached:
            if self.size_mb > 0:
                return f"Cached locally ({self.size_mb} MB)"
            return "Cached locally"
        if self.approx_download_mb > 0:
            return f"Downloads on first use (~{self.approx_download_mb} MB)"
        return "Downloads on first use"


def _file_size(path: Path) -> int:
    try:
        if path.is_file():
            return int(path.stat().st_size)
    except OSError:
        return 0
    return 0


def _inspect_sherpa_cache(model_id: str, models_root: Path) -> ModelCacheStatus:
    layout = _SHERPA_LAYOUT.get(model_id)
    if layout is None:
        return ModelCacheStatus(cached=False, size_bytes=0, approx_download_mb=0)

    extracted_dir, required_stems, approx_mb = layout
    target_dir = models_root / "sherpa-onnx" / extracted_dir
    if not target_dir.is_dir():
        return ModelCacheStatus(cached=False, size_bytes=0, approx_download_mb=approx_mb)

    tokens_size = _file_size(target_dir / "tokens.txt")
    if tokens_size <= 0:
        return ModelCacheStatus(cached=False, size_bytes=0, approx_download_mb=approx_mb)

    total_bytes = tokens_size
    seen_files: set[Path] = {target_dir / "tokens.txt"}
    for stem in required_stems:
        matches = [p for p in target_dir.glob(f"*{stem}*.onnx") if _file_size(p) > 0]
        if not matches:
            return ModelCacheStatus(cached=False, size_bytes=0, approx_download_mb=approx_mb)
        for match in matches:
            if match not in seen_files:
                seen_files.add(match)
                total_bytes += _file_size(match)

    return ModelCacheStatus(cached=True, size_bytes=total_bytes, approx_download_mb=approx_mb)


def _check_ct2_snapshot(snapshot_dir: Path) -> int:
    """Return total byte size if `snapshot_dir` has a complete CTranslate2 model, else 0."""
    if not snapshot_dir.is_dir():
        return 0
    model_bin = snapshot_dir / "model.bin"
    config_json = snapshot_dir / "config.json"
    tokenizer_json = snapshot_dir / "tokenizer.json"
    vocab_txt = snapshot_dir / "vocabulary.txt"
    vocab_json = snapshot_dir / "vocabulary.json"

    bin_sz = _file_size(model_bin)
    cfg_sz = _file_size(config_json)
    tok_sz = _file_size(tokenizer_json)
    vocab_sz = _file_size(vocab_txt) or _file_size(vocab_json)

    if bin_sz <= 0 or cfg_sz <= 0 or tok_sz <= 0 or vocab_sz <= 0:
        return 0

    total = bin_sz + cfg_sz + tok_sz + vocab_sz
    total += _file_size(snapshot_dir / "preprocessor_config.json")
    return total


def _inspect_faster_whisper_cache(model_id: str, models_root: Path) -> ModelCacheStatus:
    approx_mb = _WHISPER_APPROX_MB.get(model_id, 0)
    download_root = models_root / "faster-whisper" / model_id.replace("/", "__")
    if not download_root.is_dir():
        return ModelCacheStatus(cached=False, size_bytes=0, approx_download_mb=approx_mb)

    # 1. Flat layout (if user manually placed model.bin directly inside download_root)
    flat_size = _check_ct2_snapshot(download_root)
    if flat_size > 0:
        return ModelCacheStatus(cached=True, size_bytes=flat_size, approx_download_mb=approx_mb)

    # 2. Standard Hugging Face cache layout: models--<org>--<repo>/snapshots/<rev>/
    for repo_dir in sorted(download_root.glob("models--*")):
        if not repo_dir.is_dir():
            continue
        snapshots_dir = repo_dir / "snapshots"
        if not snapshots_dir.is_dir():
            continue
        candidates: list[Path] = []
        ref_main = repo_dir / "refs" / "main"
        if ref_main.is_file():
            with contextlib.suppress(OSError):
                rev = ref_main.read_text(encoding="utf-8").strip()
                if rev:
                    candidates.append(snapshots_dir / rev)
        for child in sorted(snapshots_dir.iterdir()):
            if child.is_dir() and child not in candidates:
                candidates.append(child)
        for snap in candidates:
            size = _check_ct2_snapshot(snap)
            if size > 0:
                return ModelCacheStatus(cached=True, size_bytes=size, approx_download_mb=approx_mb)

    return ModelCacheStatus(cached=False, size_bytes=0, approx_download_mb=approx_mb)


def inspect_model_cache(
    profile: ModelProfile,
    models_root: Path | None = None,
) -> ModelCacheStatus:
    """Check whether `profile`'s model weights are completely cached on local disk."""
    if profile.engine == "mock":
        return ModelCacheStatus(cached=True, size_bytes=0, approx_download_mb=0)
    root = models_root if models_root is not None else default_models_dir()
    if profile.engine == "sherpa-onnx":
        return _inspect_sherpa_cache(profile.model_id, root)
    if profile.engine == "faster-whisper":
        return _inspect_faster_whisper_cache(profile.model_id, root)
    return ModelCacheStatus(cached=False, size_bytes=0, approx_download_mb=0)
