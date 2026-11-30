# AGENTS.md — Coding Agent Guide for UTTER

**UTTER** (*Speak. Transcribe. Create.*) is a lightweight, local-first desktop voice-to-text application for Linux (Fedora / GNOME Wayland).

## Read First

Before making architectural or UI changes, read:
- `docs/PROGRESS.md` — current phase, active checklist, and exit criteria.
- `docs/ARCHITECTURE.md` — process boundaries, state machine, IPC protocol, and GTK4 design tokens.
- `docs/adr/` — why core decisions were made. Do not silently reverse an ADR.
- `docs/design/utter_design_system.md` and `docs/design/utter_*/code.html` — canonical visual reference for every screen.

## Two-Environment Setup

UTTER intentionally runs **two separate Python environments** (see ADR 0002):

1. **UI process (`src/utter`, `.venv/`):**
   - Uses Fedora's system Python (`/usr/bin/python3`, 3.15) with `--system-site-packages` so `gi` (PyGObject, GTK 4, libadwaita, GStreamer) works natively.
   - Run commands via `.venv/bin/pytest`, `.venv/bin/ruff`, `.venv/bin/mypy`, `.venv/bin/utter`.
2. **Speech engine worker (`engine/`, `engine/.venv/`):**
   - Uses `uv`-managed Python 3.12 so ML wheels (`faster-whisper`, `sherpa-onnx`, `onnxruntime`, `jiwer`) install cleanly without compilation.
   - Run engine commands via `engine/.venv/bin/python` or `engine/.venv/bin/utter-engine`.

## Key Commands

```bash
# UI tests, lint, type-check
.venv/bin/pytest
.venv/bin/ruff check src tests bench
.venv/bin/ruff format --check src tests bench
.venv/bin/mypy src/utter

# Engine tests & lint
engine/.venv/bin/pytest engine/tests 2>/dev/null || true
.venv/bin/ruff check engine/src
```

## Architecture Boundaries

- `src/utter/core/` — **pure Python** (no `gi` imports). State machine, controller interfaces, session logic. Must remain fast and unit-testable without a display or microphone.
- `src/utter/audio/` — GStreamer `pipewiresrc` capture and `level` metering. Never block the GTK main loop.
- `src/utter/engine_client/` — spawns, supervises, and communicates with `utter-engine` over length-prefixed stdio frames.
- `src/utter/text/` — modular, toggleable local text cleanup steps (fillers, vocabulary, spoken commands).
- `src/utter/destinations/` — pluggable handoff layer (clipboard first; coding agents later). Never hard-code to a single agent.
- `src/utter/ui/` — GTK4 + libadwaita views and custom widgets implementing `docs/design/utter_design_system.md`.
- `engine/src/utter_engine/` — VAD chunker + `EngineAdapter` implementations. Never import GTK.

## Non-Negotiable Rules ("Never Do")

1. **Never save microphone audio permanently** or commit audio/model files to git.
2. **Never log raw audio or full user transcripts** (privacy requirement, SRS §9).
3. **Never auto-submit or execute dictated text** without explicit user confirmation (SRS-TXT-06).
4. **Never add a web server, database daemon, or `/dev/input` keylogger.**
5. **Never block the GTK main thread** during model load or inference (SRS-TRN-04).
6. **Never skip tests, `ruff`, or `mypy`** before declaring a phase or task complete.
7. **Update `docs/PROGRESS.md`** whenever phase items or exit criteria are completed.
8. **Use one git branch per phase** (`phase-<N>-<slug>`). Keep `main` restricted to verified, completed phases.
