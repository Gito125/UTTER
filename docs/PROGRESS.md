# UTTER — Development Progress & Phase Gates

*Speak. Transcribe. Create.*

Each phase must meet **all exit criteria** (functionality, tests, lint/type-checks, and review) before merging into `main` and advancing to the next phase.

> **Branching workflow:** Every phase is developed on its own dedicated branch (`phase-<N>-<slug>`). Completed phases stay cleanly tagged/branched and merge into `main` only after passing all exit criteria.

---

## Phase Overview

| Phase | Name | Branch | Status |
|---|---|---|---|
| Phase 0 | Foundation | `phase-0-foundation` | ✅ Complete (merged to `main`) |
| Phase 1 | Voice Lab (APHELION Benchmark Spike) | `phase-1-voice-lab` | ✅ Complete (merged to `main`) |
| Phase 2 | Core Loop (v0.1) | `phase-2-core-loop` | ✅ Complete (merged to `main`) |
| Phase 3 | UI Overhaul, Polish & Accessibility | `phase-3-polish` | 🔄 In Progress |
| Phase 4 | Workflow & Power Features (v0.2) | `phase-4-workflow` | ⏳ Pending |
| Phase 5 | Agent Handoff (v0.3) | `phase-5-agent-handoff` | ⏳ Pending |
| Phase 6+ | Future / Opt-in Cloud & AI Polish | `phase-6-future` | 📋 Backlog |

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
- [x] User records real voice samples on APHELION (Built-in mic: `S01` + `S02` free speech; Bluetooth mic: 9 scripted clips `S01`, `S03`, `M01`–`M04`, `L01`–`L03`)
- [x] Benchmark run completed and documented in `docs/BENCHMARKS.md`
- [x] ADR 0005 finalized with winning engine/model (`parakeet-tdt-0.6b-v2-int8` default + `small.en` & `base.en` modes)
- [x] ADR 0007 finalized with verified GNOME 51 hotkey strategy
- [x] Cached models retained on disk per user decision (3 active modes configured)

### Exit Criteria
- `docs/BENCHMARKS.md` contains reproducible measurements from APHELION on your real voice.
- Winning engine meets RAM (< 1 GB), latency (≤ 3 s after stop with chunking), and accuracy targets.

---

## Phase 2 — Core Loop (v0.1)

**Goal:** Working end-to-end local dictation app built directly to the "Quiet UTTER" GTK4 design.

### Deliverables
- [x] Pure-Python state machine + session model + controller (`src/utter/core/`) with full unit test coverage
- [x] XDG TOML settings (`src/utter/config/settings.py`) with 3 benchmark-selected model modes (Parakeet default + Whisper Small + Whisper Base)
- [x] Framed stdio IPC protocol + supervising `EngineClient` (auto-restart, idle unload, retry from RAM buffer)
- [x] `utter-engine` worker with Silero VAD chunker, `sherpa-onnx` + `faster-whisper` + `mock` adapters
- [x] GStreamer + PipeWire audio capture + 48-bar live waveform widget (`src/utter/audio/`, `src/utter/ui/widgets/waveform.py`)
- [x] Main "Quiet UTTER" GTK4/libadwaita window (`src/utter/ui/window.py`, `style.css`): Idle, Recording + live partial text, Finalizing, Review (editable), Copied toast, Error banner, plus Settings & History pages
- [x] `Ctrl+Enter` Copy & Close (Wayland `wl-copy` + `Gdk.Clipboard` fallback), `Esc` Cancel/Hide, `Space` Record, `Ctrl+Q` Quit, single-instance `--toggle` / `--show` / `--background`
- [x] Full SRS error handling (no mic, mic busy, silence, missing model, OOM/crash with RAM retry, clipboard failure)
- [x] Unit, integration (real worker IPC + crash retry + 50-cycle stress test), live GTK4 Wayland UI test, and live Parakeet IPC smoke test (`1.12 s` stop-to-review) passing
- [x] Custom UTTER soundwave-"U" logo SVG (`data/icons/dev.utter.Utter.svg`), GNOME `.desktop` launcher & local install script (`scripts/install-desktop.sh`) so UTTER shows its logo in the GNOME Dock, Taskbar, App Grid, and Idle screen
- [x] User sign-off & merge `phase-2-core-loop` → `main`

### Exit Criteria
- All PRD 0.1 acceptance criteria pass on APHELION.
- Stop → final text ≤ 3 s, UI RAM < 120 MB, Engine RAM < 1 GB (or ~1.3 GB Parakeet with idle-unload to 0 MB), idle CPU < 1%.
- Custom UTTER logo appears cleanly in GNOME Dock/Taskbar, App Grid, and Idle view.
- 50 back-to-back record/transcribe cycles with zero stuck states, mic locks, or memory leaks.

---

## Phase 3 — UI Overhaul, Polish & Accessibility

**Goal:** Elevate UTTER's GTK4/libadwaita UI to match **and exceed** the 8 "Quiet UTTER" Stitch screens in `docs/design/` — crisp depth, balanced proportions, fluid 60 fps animations, complete Settings/History chrome, and verified screenshots.

### Deliverables
- [ ] **Visual Polish & Tonal Depth:** Refined `#1E1E22` → `#2A2A30` → `#34343C` surface stepping with `1 px` `#36363E` hairlines, subtle elevation shadows, styled keycap badges (`Super+Alt+Space`, `Ctrl+Enter`), crisp hover/active transitions (120 ms)
- [ ] **Layout & Proportions:** `Gtk.CenterBox` footer so `Stop`/`Record` amber pill stays dead-center; exact `480 × 560` vertical rhythm, refined header spacing, comfortable transcript card padding, balanced Review footer
- [ ] **Live Recording Motion & 60 fps Waveform:** Smooth spring/lerp animation loop on the 48-bar waveform (subtle ambient motion + crisp voice response + 30% frozen fade in Finalizing), genuinely pulsing amber status dot, blinking caret at end of live chunk, subtle finalizing shimmer/pulse
- [ ] **Complete Settings & History Views:** Styled dark grouped cards matching `utter_settings/code.html` (`Adw.ToggleGroup` `Toggle | Hold`, 3-mode Engine selector with descriptions, Mic picker, Idle unload, Text cleanup switches, `Adw.WrapBox` vocabulary pill chips, Privacy shield row) and `utter_history/code.html` (search entry + styled empty/list card chrome)
- [ ] **Keyboard & Accessibility:** Full keyboard navigation, focus rings, screen-reader accessible labels across all views and buttons
- [ ] **Visual Verification:** Capture real APHELION screenshots of Idle, Recording, Finalizing, Review, Error, Settings, and History and review side-by-side against `docs/design/`

### Exit Criteria
- Real screenshots on APHELION match and elevate the "Quiet UTTER" Stitch screens across all states.
- All `pytest` (unit, integration, live UI), `ruff`, and strict `mypy` gates pass.
- Approved by user before merging `phase-3-polish` → `main`.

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
