# ADR 0004: Live Pause Chunking via Silero VAD

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
Dictations range from 5 seconds to 10 minutes. Transcribing a 5–10 minute clip in one batch after stopping on an i3-1115G4 CPU would impose a 1–2+ minute wait and risk Whisper repetition hallucinations.

## Decision
Use **Silero VAD** (~2 MB ONNX) inside `utter-engine` to split speech on natural pauses (~0.6 s silence) and transcribe completed chunks while the user continues speaking, passing recent text as prompt context when supported.

## Consequences
- Final wait after stopping drops to ~1–3 seconds regardless of total dictation length.
- Live text appears progressively like Google voice typing.
- Memory remains flat across long sessions.
- Phase 1 benchmarks will measure chunked vs. whole-file WER to confirm accuracy impact.
