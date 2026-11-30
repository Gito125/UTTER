# UTTER — Development Progress & Phase Gates

*Speak. Transcribe. Create.*

Each phase must meet **all exit criteria** (functionality, tests, lint/type-checks, and review) before advancing to the next phase.

---

## Phase Overview

| Phase | Name | Status |
|---|---|---|
| Phase 0 | Foundation | ✅ Complete |
| Phase 1 | Voice Lab (APHELION Benchmark Spike) | 🔄 In Progress |
| Phase 2 | Core Loop (v0.1) | ⏳ Pending |
| Phase 3 | Polish & Accessibility | ⏳ Pending |
| Phase 4 | Workflow & Power Features (v0.2) | ⏳ Pending |
| Phase 5 | Agent Handoff (v0.3) | ⏳ Pending |
| Phase 6+ | Future / Opt-in Cloud & AI Polish | 📋 Backlog |

---

## Phase 0 — Foundation

**Goal:** Clean repo structure, dual-venv packaging, lean documentation, ADRs, and passing baseline checks.

### Deliverables
- [x] Project directory layout (`src/utter`, `engine/`, `bench/`, `tests/`, `data/`, `docs/`)
- [x] Unpacked "Quiet UTTER" Stitch design system & 8 screens in `docs/design/`
- [x] `.gitignore`, `pyproject.toml`, `engine/pyproject.toml`, package skeletons
- [x] Core docs: `README.md`, `AGENTS.md`, `docs/ARCHITECTURE.md`, `docs/PROGRESS.md`
- [x] ADRs `0001`–`0010` in `docs/adr/`
- [x] UI `.venv` installed (`utter --version` works, `gi` GTK4/Adw/Gst verified)
- [x] `pytest`, `ruff`, and `mypy` green
- [x] Clean Phase 0 git commit

### Exit Criteria
- `.venv/bin/utter --version` prints `UTTER 0.1.0-dev`.
- `.venv/bin/pytest`, `ruff check`, and `mypy` pass with 0 errors.

---

## Phase 1 — Voice Lab (APHELION Benchmark Spike)

**Goal:** Measure real local speech-to-text models on your voice on APHELION and verify Wayland/GNOME capabilities before committing to implementation details.

### Deliverables
- [x] Wayland/GNOME capability checks: `GlobalShortcuts` portal v2 verified, `PipeWire`/`GStreamer` mic enumeration verified (Built-in + BT), `wl-copy` / `wl-paste` verified
- [x] Isolated `engine/.venv` (Python 3.12) with `faster-whisper`, `sherpa-onnx`, `onnxruntime`, `jiwer`
- [x] Interactive voice sample recorder (`bench/record_samples.py`) + 10-prompt recording guide (`bench/RECORDING_GUIDE.md`)
- [x] Automated benchmark harness (`bench/run_benchmark.py`) + engine adapters (`faster-whisper`, `sherpa-onnx`) + Silero VAD chunker (`engine/src/utter_engine/vad.py`) with unit tests passing
- [ ] User records ~10 real voice samples (3 short, 4 medium, 3 long) with verified ground-truth transcripts
- [ ] Benchmark run completed and documented in `docs/BENCHMARKS.md`
- [ ] ADR 0005 finalized with winning engine/model
- [x] ADR 0007 finalized with verified GNOME 51 hotkey strategy
- [ ] Losing models cleaned up to save disk space

### Exit Criteria
- `docs/BENCHMARKS.md` contains reproducible measurements from APHELION on your real voice.
- Winning engine meets RAM (< 1 GB), latency (≤ 3 s after stop with chunking), and accuracy targets.

---

## Phase 2 — Core Loop (v0.1)

**Goal:** Working end-to-end local dictation app built directly to the "Quiet UTTER" GTK4 design.

### Deliverables
- [ ] Pure-Python state machine + controller (`src/utter/core/`) with full unit test coverage
- [ ] Framed stdio IPC protocol + supervising `EngineClient` (auto-restart, idle unload, retry from RAM buffer)
- [ ] `utter-engine` worker with Silero VAD chunker and winning `EngineAdapter`
- [ ] GStreamer + PipeWire audio capture + 48-bar live waveform widget
- [ ] Main GTK4/libadwaita window: Idle, Recording + live partial text, Finalizing, Review (editable), Copied toast, Error banner
- [ ] `Ctrl+Enter` Copy & Close, `Esc` Cancel/Hide, Discard, Record again
- [ ] Full SRS error handling (no mic, mic busy, silence, missing model, OOM/crash, clipboard failure)
- [ ] Unit, integration (mock engine), and headless UI tests passing

### Exit Criteria
- All PRD 0.1 acceptance criteria pass on APHELION.
- Stop → final text ≤ 3 s, UI RAM < 120 MB, Engine RAM < 1 GB, idle CPU < 1%.
- 50 back-to-back record/transcribe cycles with zero stuck states, mic locks, or memory leaks.

---

## Phase 3 — Polish & Accessibility

**Goal:** Visual fidelity against `docs/design/`, crisp motion, keyboard-only perfection, and daily-use refinement.

### Deliverables
- [ ] CSS & motion polish (120 ms state transitions, 200 ms surface entry, live shimmer)
- [ ] Light/dark mode verification & high-contrast checks
- [ ] Full keyboard navigation & accessible labels across all views
- [ ] Screenshot comparison against all 8 screens in `docs/design/`

### Exit Criteria
- Screenshots match the "Quiet UTTER" design spec.
- Approved after real daily dictation usage.

---

## Phase 4 — Workflow & Power Features (v0.2)

**Goal:** Frictionless everyday productivity from anywhere on the desktop.

### Deliverables
- [ ] Global hotkey `Super+Alt+Space` (toggle via GNOME shortcut + hold via GlobalShortcuts portal if supported)
- [ ] Settings view: mic selector, Toggle/Hold mode, engine/model picker, idle-unload timeout, text-cleanup toggles, vocabulary chip editor, history settings
- [ ] Modular local text pipeline: filler removal, custom vocabulary/replacements, spoken `"new line"` / `"new paragraph"`, optional spoken punctuation (off by default)
- [ ] Doubtful-word dotted underline in Review (using engine word confidences)
- [ ] Opt-in text-only History view with search & one-click copy
- [ ] Optional autostart at login + `.desktop` file & app icon

### Exit Criteria
- Hotkey → recording start ≤ 300 ms when running in background.
- Full day of coding-agent work using UTTER without opening a terminal to launch it.

---

## Phase 5 — Agent Handoff (v0.3)

**Goal:** Pluggable destination adapters for direct confirmed handoff to `agy` and other tools.

### Deliverables
- [ ] `DestinationAdapter` interface + clipboard default
- [ ] Investigated & supported `agy` / terminal (e.g., tmux) destination adapters
- [ ] Explicit user confirmation preserved before any text leaves UTTER

### Exit Criteria
- One-keypress confirmed handoff to `agy`; nothing is ever auto-submitted.

---

## Phase 6+ — Future Backlog (Uncommitted)

- Opt-in cloud engine adapter (e.g., Gemini API) + optional AI prompt polish
- Custom voice commands ("scratch that", formatting helpers)
- Fedora RPM / Flatpak packaging
- Optional GNOME Shell extension for top-bar indicator / always-on-top overlay
