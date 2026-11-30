# ADR 0002: Two-Process Architecture (`utter` UI + `utter-engine` Worker)

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
Fedora 45 ships system Python 3.15 (required for system PyGObject), while speech-recognition ML packages (`onnxruntime`, `ctranslate2`, `faster-whisper`, `sherpa-onnx`) target Python 3.12–3.13. Additionally, CPU inference must never freeze the UI (SRS-TRN-04) and memory must be cleanly reclaimable on an 8 GB machine.

## Decision
Run **two local processes** communicating over length-prefixed stdio pipes:
1. `utter` (UI process, system Python 3.15 + GTK4/GStreamer)
2. `utter-engine` (worker process, `uv`-managed Python 3.12 venv)

## Consequences
- Clean isolation of Python versions and ML dependencies.
- UI responsiveness is guaranteed regardless of CPU load or GIL contention.
- Unloading a model terminates the worker, immediately returning 100% of its RAM to the OS.
- Worker crashes/OOMs do not crash the UI; buffered session audio can be retried.
- Slight protocol boilerplate, kept minimal via length-prefixed JSON + binary PCM frames.
