#!/usr/bin/env python3
"""APHELION local speech-to-text benchmark harness for UTTER Phase 1.

Runs each candidate model in a fresh isolated subprocess so peak RSS, model load
time, CPU utilization, RTF, stop-to-final latency, WER, and tech-term recall are
measured cleanly without cross-model memory contamination.

Run with the engine environment:
    engine/.venv/bin/python bench/run_benchmark.py
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import resource
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import jiwer
import numpy as np
import psutil
import soundfile as sf

ROOT_DIR = Path(__file__).resolve().parent.parent
SAMPLES_DIR = ROOT_DIR / "bench" / "samples"
RESULTS_DIR = ROOT_DIR / "bench" / "results"
DEFAULT_MANIFEST = SAMPLES_DIR / "manifest.json"
DEFAULT_REPORT = ROOT_DIR / "docs" / "BENCHMARKS.md"
MODELS_DIR = Path.home() / ".local" / "share" / "utter" / "models"

DEFAULT_CANDIDATES = [
    "faster-whisper:base.en",
    "faster-whisper:small.en",
    "faster-whisper:distil-small.en",
    "faster-whisper:large-v3-turbo",
    "sherpa-onnx:parakeet-tdt-0.6b-v2-int8",
    "sherpa-onnx:moonshine-base-en-int8",
]

VOCAB_PROMPT = (
    "UTTER, APHELION, agy, PyGObject, GTK4, libadwaita, GStreamer, pipewiresrc, "
    "Wayland, D-Bus, GlobalShortcuts, Fedora, GNOME, uv, pytest, ruff, mypy, "
    "faster-whisper, sherpa-onnx, onnxruntime, ctranslate2, wl-copy, config.toml, PCM, JSON."
)


@dataclass(slots=True)
class SampleMetrics:
    sample_id: str
    category: str
    audio_duration_s: float
    whole_text: str
    whole_time_s: float
    whole_rtf: float
    whole_wer: float | None
    whole_tech_hits: int
    whole_tech_total: int
    chunked_text: str
    chunked_chunks: int
    chunked_total_s: float
    chunked_last_s: float
    chunked_rtf: float
    chunked_wer: float | None
    chunked_tech_hits: int
    chunked_tech_total: int


def normalize_text(text: str) -> str:
    """Normalize text for fair WER comparison (lowercase, strip punctuation)."""
    lowered = text.lower()
    cleaned = re.sub(r"[^a-z0-9'\s]+", " ", lowered)
    return re.sub(r"\s+", " ", cleaned).strip()


def score_wer(reference: str, hypothesis: str) -> float | None:
    ref = normalize_text(reference)
    if not ref:
        return None
    hyp = normalize_text(hypothesis)
    return float(jiwer.wer(ref, hyp))


def score_tech_terms(terms: list[str], hypothesis: str) -> tuple[int, int]:
    if not terms:
        return 0, 0
    hyp_norm = normalize_text(hypothesis)
    hits = 0
    for term in terms:
        if normalize_text(term) in hyp_norm:
            hits += 1
    return hits, len(terms)


def directory_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return total / (1024 * 1024)


def load_audio_f32(wav_path: Path) -> tuple[np.ndarray, int]:
    data, sr = sf.read(wav_path, dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1).astype(np.float32)
    return np.ascontiguousarray(data, dtype=np.float32), int(sr)


def build_adapter(spec: str, threads: int) -> tuple[Any, Path]:
    engine, model_id = spec.split(":", 1)
    if engine == "faster-whisper":
        from utter_engine.adapters.faster_whisper_adapter import FasterWhisperAdapter

        model_root = MODELS_DIR / "faster-whisper" / model_id.replace("/", "__")
        adapter = FasterWhisperAdapter(
            model_id=model_id,
            compute_type="int8",
            cpu_threads=threads,
            download_root=model_root,
        )
        return adapter, model_root
    if engine == "sherpa-onnx":
        from utter_engine.adapters.sherpa_onnx_adapter import SHERPA_MODELS, SherpaOnnxAdapter

        sherpa_root = MODELS_DIR / "sherpa-onnx"
        adapter = SherpaOnnxAdapter(
            model_id=model_id,
            models_dir=sherpa_root,
            num_threads=threads,
        )
        return adapter, sherpa_root / SHERPA_MODELS[model_id].extracted_dir
    raise ValueError(f"Unsupported candidate spec '{spec}'")


def run_worker(
    spec: str,
    manifest_path: Path,
    threads: int,
    use_vocab_prompt: bool,
) -> dict[str, Any]:
    """Evaluate one candidate model inside this dedicated process."""
    from utter_engine.vad import split_speech_chunks

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    samples_dir = manifest_path.parent
    proc = psutil.Process()

    rss_before_mb = proc.memory_info().rss / (1024 * 1024)
    adapter, disk_path = build_adapter(spec, threads=threads)
    load_s = adapter.load()
    rss_after_load_mb = proc.memory_info().rss / (1024 * 1024)
    disk_mb = directory_size_mb(disk_path)

    prompt = VOCAB_PROMPT if use_vocab_prompt else None
    per_sample: list[SampleMetrics] = []
    skipped_ids: list[str] = []
    loaded_clips: list[tuple[dict[str, Any], np.ndarray, int, float]] = []

    for entry in manifest.get("samples", []):
        wav_path = samples_dir / entry["wav"]
        if not wav_path.exists():
            continue
        audio, sr = load_audio_f32(wav_path)
        duration = len(audio) / float(sr) if sr > 0 else 0.0
        if duration < 0.5:
            skipped_ids.append(f"{entry['id']} ({duration:.2f}s)")
            continue
        loaded_clips.append((entry, audio, sr, duration))

    cpu_times_start = proc.cpu_times()
    wall_start = time.perf_counter()

    # Pass 1: Silero VAD chunked (production UTTER path) — measure clean chunked peak RSS first!
    chunked_results: list[dict[str, Any]] = []
    for entry, audio, sr, _duration in loaded_clips:
        reference = entry.get("reference", "")
        tech_terms = entry.get("tech_terms", [])
        chunks = split_speech_chunks(
            audio,
            sample_rate=sr,
            min_silence_ms=800,
            speech_pad_ms=350,
            max_speech_s=18.0,
        )
        chunk_texts: list[str] = []
        chunk_total_s = 0.0
        chunk_last_s = 0.0
        rolling_prompt = prompt or ""
        for ch in chunks:
            ctx = rolling_prompt[-220:] if rolling_prompt else None
            ch_res = adapter.transcribe(ch.audio, sample_rate=sr, initial_prompt=ctx)
            chunk_total_s += ch_res.transcribe_s
            chunk_last_s = ch_res.transcribe_s
            if ch_res.text:
                chunk_texts.append(ch_res.text)
                rolling_prompt = f"{rolling_prompt} {ch_res.text}".strip()

        chunked_text = " ".join(chunk_texts).strip()
        chunked_wer = score_wer(reference, chunked_text)
        c_hits, c_total = score_tech_terms(tech_terms, chunked_text)
        chunked_results.append(
            {
                "text": chunked_text,
                "chunks": len(chunks),
                "total_s": chunk_total_s,
                "last_s": chunk_last_s,
                "wer": chunked_wer,
                "hits": c_hits,
                "total_terms": c_total,
            }
        )

    chunked_peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0

    # Pass 2: Whole-file pass (clips <= 35s to avoid OOM on 82s Conformer attention)
    for (entry, audio, sr, duration), ch_info in zip(loaded_clips, chunked_results, strict=True):
        reference = entry.get("reference", "")
        tech_terms = entry.get("tech_terms", [])
        if duration <= 35.0:
            whole_res = adapter.transcribe(audio, sample_rate=sr, initial_prompt=prompt)
            whole_text = whole_res.text
            whole_time_s = whole_res.transcribe_s
            whole_rtf = whole_res.rtf
            whole_wer = score_wer(reference, whole_text)
            w_hits, w_total = score_tech_terms(tech_terms, whole_text)
        else:
            whole_text = ""
            whole_time_s = 0.0
            whole_rtf = 0.0
            whole_wer = None
            w_hits, w_total = 0, 0

        per_sample.append(
            SampleMetrics(
                sample_id=entry["id"],
                category=entry.get("category", "unknown"),
                audio_duration_s=round(duration, 2),
                whole_text=whole_text,
                whole_time_s=round(whole_time_s, 3),
                whole_rtf=round(whole_rtf, 3),
                whole_wer=round(whole_wer, 4) if whole_wer is not None else None,
                whole_tech_hits=w_hits,
                whole_tech_total=w_total,
                chunked_text=ch_info["text"],
                chunked_chunks=ch_info["chunks"],
                chunked_total_s=round(ch_info["total_s"], 3),
                chunked_last_s=round(ch_info["last_s"], 3),
                chunked_rtf=round(ch_info["total_s"] / duration, 3) if duration > 0 else 0.0,
                chunked_wer=round(ch_info["wer"], 4) if ch_info["wer"] is not None else None,
                chunked_tech_hits=ch_info["hits"],
                chunked_tech_total=ch_info["total_terms"],
            )
        )

    wall_elapsed = max(1e-6, time.perf_counter() - wall_start)
    cpu_times_end = proc.cpu_times()
    cpu_used = (cpu_times_end.user - cpu_times_start.user) + (
        cpu_times_end.system - cpu_times_start.system
    )
    avg_cpu_pct = 100.0 * cpu_used / wall_elapsed
    peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    adapter.unload()

    def avg_opt(vals: list[float | None]) -> float | None:
        present = [v for v in vals if v is not None]
        return round(sum(present) / len(present), 4) if present else None

    total_audio_s = sum(s.audio_duration_s for s in per_sample)
    whole_audio_s = sum(s.audio_duration_s for s in per_sample if s.whole_time_s > 0)
    total_whole_s = sum(s.whole_time_s for s in per_sample)
    total_chunk_s = sum(s.chunked_total_s for s in per_sample)
    max_last_chunk_s = max((s.chunked_last_s for s in per_sample), default=0.0)
    total_w_hits = sum(s.whole_tech_hits for s in per_sample)
    total_w_terms = sum(s.whole_tech_total for s in per_sample)
    total_c_hits = sum(s.chunked_tech_hits for s in per_sample)
    total_c_terms = sum(s.chunked_tech_total for s in per_sample)

    return {
        "spec": spec,
        "engine": adapter.engine_name,
        "model_id": adapter.model_id,
        "supports_word_confidence": adapter.supports_word_confidence,
        "disk_mb": round(disk_mb, 1),
        "load_s": round(load_s, 2),
        "rss_before_mb": round(rss_before_mb, 1),
        "rss_after_load_mb": round(rss_after_load_mb, 1),
        "chunked_peak_rss_mb": round(chunked_peak_rss_mb, 1),
        "peak_rss_mb": round(peak_rss_mb, 1),
        "avg_cpu_pct": round(avg_cpu_pct, 1),
        "total_audio_s": round(total_audio_s, 2),
        "skipped": skipped_ids,
        "whole_avg_wer": avg_opt([s.whole_wer for s in per_sample]),
        "whole_rtf": round(total_whole_s / whole_audio_s, 3) if whole_audio_s > 0 else 0.0,
        "whole_tech_pct": (
            round(100.0 * total_w_hits / total_w_terms, 1) if total_w_terms > 0 else None
        ),
        "chunked_avg_wer": avg_opt([s.chunked_wer for s in per_sample]),
        "chunked_rtf": round(total_chunk_s / total_audio_s, 3) if total_audio_s > 0 else 0.0,
        "chunked_max_stop_s": round(max_last_chunk_s, 2),
        "chunked_tech_pct": (
            round(100.0 * total_c_hits / total_c_terms, 1) if total_c_terms > 0 else None
        ),
        "samples": [asdict(s) for s in per_sample],
    }


def fmt_pct(val: float | None, is_ratio: bool = False) -> str:
    if val is None:
        return "n/a"
    return f"{val * 100:.1f}%" if is_ratio else f"{val:.1f}%"


def render_markdown(results: list[dict[str, Any]], manifest: dict[str, Any]) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    mem_gb = psutil.virtual_memory().total / (1024**3)
    header_meta = (
        f"*Generated: {now} · Host: {platform.node()} · "
        f"CPU threads: {psutil.cpu_count()} · RAM: {mem_gb:.1f} GiB*"
    )
    mic_meta = (
        f"*Microphone: {manifest.get('microphone', 'unknown')} · "
        f"Samples: {len(manifest.get('samples', []))}*"
    )
    table_header = (
        "| Model | Disk | Load | Chunked Peak RAM | Whole WER (≤35s) | Chunked WER "
        "| Tech Recall (Chunked) | Chunked RTF | Max Stop Wait | Word Conf |"
    )
    lines: list[str] = [
        "# UTTER — APHELION Speech Engine Benchmarks",
        "",
        header_meta,
        mic_meta,
        "",
        "## Summary Comparison",
        "",
        table_header,
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|:---:|",
    ]

    for r in results:
        if "error" in r:
            lines.append(f"| `{r['spec']}` | ERROR: {r['error']} | | | | | | | | |")
            continue
        c_rss = r.get("chunked_peak_rss_mb", r["peak_rss_mb"])
        lines.append(
            f"| `{r['spec']}` "
            f"| {r['disk_mb']:.0f} MB "
            f"| {r['load_s']:.2f} s "
            f"| {c_rss:.0f} MB "
            f"| {fmt_pct(r['whole_avg_wer'], is_ratio=True)} "
            f"| {fmt_pct(r['chunked_avg_wer'], is_ratio=True)} "
            f"| {fmt_pct(r['chunked_tech_pct'])} "
            f"| {r['chunked_rtf']:.2f}x "
            f"| {r['chunked_max_stop_s']:.2f} s "
            f"| {'Yes' if r['supports_word_confidence'] else 'No'} |"
        )

    lines.extend(["", "## Sample Transcripts (Chunked Mode)", ""])
    for r in results:
        if "error" in r:
            continue
        lines.append(f"### `{r['spec']}`")
        lines.append("")
        for s in r.get("samples", []):
            wer_str = fmt_pct(s["chunked_wer"], is_ratio=True)
            lines.append(
                f"- **{s['sample_id']}** ({s['audio_duration_s']}s, {s['chunked_chunks']} chunks, "
                f"WER {wer_str}, stop wait {s['chunked_last_s']}s): {s['chunked_text']}"
            )
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="UTTER Phase 1 local STT benchmark harness.")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--models", nargs="+", default=DEFAULT_CANDIDATES)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--no-vocab-prompt", action="store_true")
    parser.add_argument("--worker", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker:
        result = run_worker(
            args.worker,
            manifest_path=args.manifest,
            threads=args.threads,
            use_vocab_prompt=not args.no_vocab_prompt,
        )
        print(json.dumps(result))
        return 0

    if not args.manifest.exists():
        print(f"Manifest not found: {args.manifest}", file=sys.stderr)
        print("Record samples first: .venv/bin/python bench/record_samples.py", file=sys.stderr)
        return 1

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []

    for spec in args.models:
        print(f"\n==> Benchmarking {spec} in isolated subprocess...", flush=True)
        cmd = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--worker",
            spec,
            "--manifest",
            str(args.manifest),
            "--threads",
            str(args.threads),
        ]
        if args.no_vocab_prompt:
            cmd.append("--no-vocab-prompt")
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=240)
        except subprocess.TimeoutExpired:
            print("  TIMED OUT after 240s", file=sys.stderr)
            results.append({"spec": spec, "error": "timed out (>240s)"})
            continue
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["unknown error"]
            print(f"  FAILED: {err[0]}", file=sys.stderr)
            results.append({"spec": spec, "error": err[0]})
            continue
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        print(
            f"  Done: load={data['load_s']}s chunked_peak_rss={data['chunked_peak_rss_mb']}MB "
            f"chunked_wer={fmt_pct(data['chunked_avg_wer'], is_ratio=True)} "
            f"tech={fmt_pct(data['chunked_tech_pct'])} "
            f"max_stop={data['chunked_max_stop_s']}s"
        )
        results.append(data)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    raw_out = RESULTS_DIR / f"bench_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    raw_out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    report = render_markdown(results, manifest)
    args.out.write_text(report + "\n", encoding="utf-8")
    print(f"\nBenchmark report written to: {args.out}")
    print(f"Raw JSON saved to:           {raw_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
