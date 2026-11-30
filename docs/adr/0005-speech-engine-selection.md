# ADR 0005: Local Speech Recognition Engine Selection

- **Status:** Proposed (pending Phase 1 APHELION benchmarks)
- **Date:** 2026-11-30

## Context
UTTER targets English-only developer dictation on APHELION (i3-1115G4 with AVX2/AVX-512, ~2.6 GB free RAM). Per VISION.md §9, model selection must be driven by measured accuracy and resource usage on the user's own voice, not assumptions.

## Candidates Under Evaluation (Phase 1)
- **faster-whisper (CTranslate2 int8):** `small.en`, `distil-small.en`, `large-v3-turbo`
- **sherpa-onnx (ONNX Runtime int8):** `parakeet-tdt-0.6b-v2` (or v3), `moonshine`
- **whisper.cpp:** evaluated if needed (requires `gcc`/`cmake`)

## Decision
*To be filled in after Phase 1 benchmarks in `docs/BENCHMARKS.md`.* All engines sit behind an `EngineAdapter` interface so switching models or adding an opt-in cloud adapter later requires no UI changes.

## Consequences
- Selection criteria: WER on user's 10 voice samples, technical-term accuracy, real-time factor, peak RSS (< 1 GB), load time, chunked stability, and word-confidence support.
