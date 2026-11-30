# ADR 0010: Local-First Privacy & Ephemeral Audio Policy

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
Dictated developer prompts frequently include private code, paths, and internal thoughts. VISION.md and SRS §8.3 require strict local-first privacy.

## Decision
- Local CPU inference is the default; no network calls happen during recording or transcription.
- Microphone audio exists **only in RAM** during a session and is discarded on completion, cancel, or exit. No audio files are ever persisted by the app.
- Transcript history is **opt-in**, stores text only (last `N` entries, default 20), and can be cleared in one click.
- Logs record operational errors and timings only — never audio or transcript text.
- Any future cloud engine or AI polish adapter (Phase 6+) must be explicitly opt-in.

## Consequences
- Users can trust UTTER with sensitive coding tasks.
- Benchmarks keep user voice samples locally in gitignored `bench/samples/`.
