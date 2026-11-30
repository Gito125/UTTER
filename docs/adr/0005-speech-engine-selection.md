# ADR 0005: Local Speech Recognition Engine Selection

- **Status:** Accepted (decided by Phase 1 APHELION benchmarks)
- **Date:** 2026-12-01

## Context
UTTER targets English-only developer dictation on APHELION (Intel i3-1115G4 with AVX2/AVX-512, 7.5 GiB RAM). Per `docs/VISION.md` §9, model selection is driven by measured accuracy and resource usage on the user's own voice across both Built-in and Bluetooth microphones (11 clips, ~6.2 minutes total — see `docs/BENCHMARKS.md`).

## Benchmark Summary (Scripted 9-Clip BT + Spontaneous Built-in)
- **`sherpa-onnx:parakeet-tdt-0.6b-v2-int8`:** Best WER (**26.8% whole / 36.2% chunked** on BT; ~95%+ on Built-in), fastest usable RTF (**0.11x**, **1.10–1.87 s** max stop wait), **1,281–1,350 MB** chunked peak RAM, **2.27 s** offline load.
- **`faster-whisper:small.en` (int8):** 47.7% chunked WER, 40.0% tech recall (with `initial_prompt`), 1,371 MB chunked peak RAM, 7.60 s max stop wait, supports per-word confidence scores.
- **`faster-whisper:base.en` (int8):** 78.5% chunked WER, **426–549 MB** peak RAM, ultra-light fallback.
- **Disqualified:** `faster-whisper:large-v3-turbo` (exceeded 8 GB RAM, +1.1 GiB swap, >4 min stall), `faster-whisper:distil-small.en` (severe hallucinations & repetition loops, >240 s timeout), `sherpa-onnx:moonshine-base-en-int8` (85.6% chunked WER, dropped paragraphs).

## Decision
1. **Default engine (Mode 1 — Best Accuracy & Speed):** `sherpa-onnx` with **`parakeet-tdt-0.6b-v2-int8`**, running behind the `EngineAdapter` interface with Silero VAD chunking (`threshold=0.35`, `min_silence_ms=850`, `max_speech_s=18.0`) and configurable idle worker unload (returns 100% of RAM when idle).
2. **Built-in Settings alternatives (3 total modes):**
   - **Mode 2 — Word Confidence & Vocab Prompt:** `faster-whisper:small.en` (supports Whisper `initial_prompt` + per-word confidence scores).
   - **Mode 3 — Ultra-Light / Low RAM:** `faster-whisper:base.en` (~426–549 MB peak RAM fallback under heavy multitasking).
3. **Cached models retained on disk** per user preference (no benchmark models deleted automatically).

## Consequences
- Meets UTTER's ≤ 3 s stop-to-final latency target on APHELION with the highest measured accuracy on the user's real voice.
- Because Parakeet TDT currently does not emit per-word confidence probabilities, doubtful-word highlighting in Review (Phase 4) will activate automatically for Whisper backends and use vocabulary/heuristic flags for Parakeet.
- All engines remain swappable behind `EngineAdapter` (including future opt-in cloud adapters in Phase 6+).
