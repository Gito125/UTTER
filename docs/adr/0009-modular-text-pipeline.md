# ADR 0009: Modular Toggleable Local Text Cleanup Pipeline

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
Raw speech transcripts contain filler words ("um", "uh") and mangled developer vocabulary (`pipe wire src`, `aggie`, `pie g object`). Users want automatic cleanup that stays predictable, local, and individually toggleable in settings.

## Decision
Run transcripts through an ordered pipeline of pure-Python, toggleable local transforms (`src/utter/text/`):
1. Filler word removal (configurable)
2. Custom vocabulary & case-preserving replacements (configurable)
3. Spoken layout commands (`"new line"`, `"new paragraph"`, configurable)
4. Optional spoken punctuation (`"comma"`, `"period"`, `"question mark"`, **off by default**)

## Consequences
- Deterministic, zero-latency, 100% offline, and straightforward to unit-test.
- Leaves a clean hook for a future opt-in AI prompt-polish stage in Phase 6+.
