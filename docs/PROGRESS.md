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
| Phase 3 | UI Overhaul, Polish & Accessibility | `phase-3-polish` | ✅ Complete (merged to `main`) |
| Phase 4 | Workflow & Power Features (v0.2) | `phase-4-workflow` | ✅ Complete (merged to `main`) |
| Phase 5 | Agent Handoff (v0.3) | `phase-5-agent-handoff` | ✅ Complete (merged to `main`) |
| Fine-Tuning | Reliability, Smart Mic, Clean RAM & Launcher Polish | `fine-tuning` | ✅ Merged to `main` |
| Hold-to-Talk | Rock-Solid Hold Mode, Portal Recovery & Auto-Paste Guard | `fine-tuning-hold-to-talk` | ✅ Complete (merged to `main`) |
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
- [x] **Visual Polish & Tonal Depth:** Overrode libadwaita root semantic variables (`--accent-bg-color: #F5A524`, `--window-bg-color: #1E1E22`, `--card-bg-color: #2A2A30`), refined `1 px` `#36363E` hairlines, elevation shadows, styled keycap badges (`Super+Alt+Space`, `Ctrl+Enter`), and secondary `Record again` pill
- [x] **Layout & Proportions:** `Gtk.CenterBox` recording footer keeping `Stop`/`Record` amber pill dead-center; exact Quiet UTTER vertical rhythm, idle hero card with custom soundwave-"U" logo + tagline + keycap, untruncated Engine combo row
- [x] **Live Recording Motion & 60 fps Waveform:** 60 fps spring/lerp interpolation (`16 ms` tick) on 48-bar waveform with subtle ambient motion & 30% frozen finalizing silhouette, CSS-keyframe pulsing amber listening dot, live blinking amber caret (`▍`), and subtle finalizing pulse
- [x] **Complete Settings & History Views:** All 5 Settings groups (`Recording` with `Adw.ToggleGroup` `Toggle | Hold` + Mic + keycap shortcut; `Speech engine` with 3 modes & dynamic subtitle + idle unload; `Text cleanup` 4 amber switches; `My vocabulary` `Adw.WrapBox` mono chips; `Privacy` history switches + `"Audio is never saved"` + Clear button) and styled History search + empty-state card
- [x] **Keyboard & Accessibility:** Full accessible labels + shortcuts (`Space`, `Ctrl+Enter`, `Esc`, `Ctrl+,`, `Ctrl+H`, `Ctrl+Q`)
- [x] **Visual Verification:** Captured & visually inspected real APHELION GTK4 PNG snapshots of Idle, Finalizing/Waveform, Review, Error, Settings, and History (catching & fixing ComboRow truncation and footer centering)
- [x] User live desktop approval & merge `phase-3-polish` → `main`

### Exit Criteria
- Real screenshots on APHELION match and elevate the "Quiet UTTER" Stitch screens across all states.
- All `pytest` (unit, integration, live UI), `ruff`, and strict `mypy` gates pass.
- Approved by user before merging `phase-3-polish` → `main`.

---

## Phase 4 — Workflow & Power Features (v0.2)

**Goal:** Frictionless everyday productivity from anywhere on the desktop.

### Deliverables
- [x] Global hotkey `Super+Alt+Space` (Toggle via GNOME custom keybinding `utter --toggle`, installed & verified on APHELION; Hold mode via `org.freedesktop.portal.GlobalShortcuts` v2 `Activated`/`Deactivated`)
- [x] Interactive Settings view: mic selector, Toggle/Hold `Adw.ToggleGroup`, 3-mode Engine picker, idle-unload timeout, one-click Global shortcut Enable button, login autostart toggle, 4 text-cleanup switches, interactive Vocabulary chip add/remove (`term` or `wrong => right`), Privacy history limit & Clear button
- [x] Modular local text pipeline (`src/utter/text/pipeline.py`): filler removal, custom vocabulary + APHELION phonetic aliases + user `wrong => right` rules, spoken `"new line"` / `"new paragraph"`, optional spoken punctuation (off by default)
- [x] Doubtful-word amber dotted underline in Review (using engine word confidences `< 0.65`)
- [x] Opt-in text-only History store (`src/utter/config/history.json`, never audio) & live History view with instant search + one-click Copy
- [x] Optional login autostart (`~/.config/autostart/dev.utter.Utter.desktop` launching `utter --background`) + `.desktop` launcher & custom logo
- [x] Full unit, integration, and live GTK4 UI tests passing (`30 UI + 6 engine = 36/36`), `ruff` & strict `mypy` clean
- [x] User live desktop approval & merge `phase-4-workflow` → `main`

### Exit Criteria
- Hotkey → recording start ≤ 300 ms when running in background.
- Full day of coding-agent work using UTTER without opening a terminal to launch it.

---

## Phase 5 — Agent Handoff (v0.3)

**Goal:** Pluggable destination adapters for direct confirmed handoff to `agy`, terminals, and any desktop app.

### Deliverables
- [x] `DestinationAdapter` & `DestinationManager` registry (`src/utter/destinations/registry.py`) with 3 selectable destinations
- [x] `AutoPasteDestination` (`src/utter/destinations/autopaste.py`): GNOME `RemoteDesktop` portal keyboard injection with `persist_mode=2` restore token, 3 paste shortcuts (`Universal Shift+Insert` with dual `CLIPBOARD` + `PRIMARY`, `Terminal Ctrl+Shift+V`, `Standard App Ctrl+V`), automatic graceful clipboard fallback, **never presses Enter** (SRS-TXT-06)
- [x] `TmuxDestination` (`src/utter/destinations/tmux.py`): live pane discovery preferring active coding-agent panes (`agy`, `gemini`, `claude`), safe bracketed paste (`tmux load-buffer` + `tmux paste-buffer -p`), **never presses Enter**
- [x] Review destination switcher chip + adaptive primary button (`Copy & Close` / `Paste & Close` / `Send to tmux`) + full Settings **Handoff & destination** group (`Destination`, `Auto-Paste shortcut`, live `tmux target pane`, one-click `"Grant / Test"` permission)
- [x] Full Settings audit & TOML persistence (`[handoff]` section) + unit & live GTK4 UI tests passing
- [x] User live desktop approval (Auto-Paste verified live into `agy`) & merge `phase-5-agent-handoff` → `main`

### Exit Criteria
- One-keypress confirmed handoff to `agy`; nothing is ever auto-submitted.

---

## Fine-Tuning Pass — Reliability, Smart Mic, Clean RAM & Launcher Polish

**Branch:** `fine-tuning`  
**Goal:** Eliminate every daily-use reliability bug, race condition, mic dropout, RAM retention leak, and repo-move launcher break discovered during real APHELION usage and deep code audit.

### Deliverables
- [x] **Idle-Unload & `model_not_loaded` Recovery:** Explicit `on_idle_unload` controller notification, blocked blank worker boot in `start_session()`, automatic single-shot reload+replay on `model_not_loaded`, and generation-tracked non-blocking `EngineClient` writer queue + background process reaper
- [x] **Cold-Start Live Streaming:** Seamless mid-recording VAD stream attach when a model finishes loading after recording started, plus live `"Listening · loading model…"` / `"Loading speech model…"` status cues
- [x] **Smart Microphone Ranking & Zero-Error Fallback:** `Auto (Best Available)` default ranking USB/Wired > Built-in Wideband > Bluetooth HFP while filtering `.monitor`/virtual sources, pre-flight & runtime `target not found` fallback with non-blocking toast, honest `(Disconnected)` Settings display, and `GStreamerAudioCapture` deadlock + thread-race fixes
- [x] **Clean RAM Model Switching & Live Settings Feedback:** Full worker restart on every model switch, `src/utter/config/models.py` on-disk cache detector (`Cached locally` vs `Downloads on first use`), live Settings `Worker status` row (`Ready (1.4 s, 680 MB)` / `Loading…` / `Standby`), and immediate idle-timer reschedule/cancel on Settings change
- [x] **Self-Healing Installer & Stable Launcher:** Upgraded `scripts/install-desktop.sh` with `.venv` / `engine/.venv` move detection, `--repair` auto-rebuild, stable `~/.local/bin/utter` wrapper, and unified `.desktop` + GNOME shortcut + autostart sync; `gnome_shortcut_status()` detects stale shortcut targets
- [x] **UI/UX, Auto-Paste, Text Cleanup & Resilience Polish:** Safe copy-hide timer, modifier/subpage shortcut guards, auto-pop to Main on `RECORDING`, stop-mic on window close or engine error, Auto-Paste post-suspend session retry, single-pass vocabulary regex + lowercase-preserving `spoken_commands`, word-boundary doubtful underlines, rotating logs, corrupt `config.toml` fallback, `HistoryStore.trim()`, and 30-minute safety cap
- [x] **Regression Tests Added:** Unit, integration, engine, and live GTK4 UI regression tests covering idle unload, cold-start attach, RAM-clean worker restart, mic ranking/fallback, cache detection, corrupt settings, and text/UI edge cases
- [ ] **Verification Gate & Desktop Sync:** Run `pytest`, `ruff`, `mypy`, and `./scripts/install-desktop.sh` on APHELION and confirm live desktop sign-off before merging `fine-tuning` → `main`

---

## Hold-to-Talk Reliability Pass

**Branch:** `fine-tuning-hold-to-talk`  
**Goal:** Make `Super+Alt+Space` Hold mode rock-solid on both APHELION (Fedora 45 / GNOME 51) and Fedora 43 (GNOME 49): hold opens and starts recording immediately, release transcribes, pastes into the active app, and closes silently — without ever wedging on modifier-first releases or conflicting with Toggle mode.

### Deliverables
- [x] **Live GNOME 51.1 Probe & Reusable Script:** Added `scripts/probe-hold-shortcut.sh` (privacy-safe timing-only probe, reusable on Fedora 43) and identified the two root causes: modifier-first releases emit zero `Deactivated` signals, and non-`.desktop` launches require `org.freedesktop.host.portal.Registry.Register(APP_ID, {})`.
- [x] **Pure-Python `HoldGestureTracker` (`src/utter/core/hold_gesture.py`):** Auto-adapts across repeat-stream (GNOME 51), pulse-pair, and clean press/release compositors using compositor timestamps, live GNOME keyboard repeat settings, liveness watchdog, and GTK modifier-release backup.
- [x] **Hardened `PortalHoldShortcut` (`src/utter/system/shortcuts.py`):** Registers host `app_id`, surfaces D-Bus call errors, tracks session state machine, recovers automatically on `Session::Closed` / portal restart with exponential backoff, forwards `activation_token`, replaces 60 Hz INFO spam with one summary line per gesture, and restores Toggle fallback if Hold fails.
- [x] **Hold Cycle Orchestration & Guards:** Recording origin tracking (`hold` vs `toggle` vs `button`), capture-before-present latency fix, queued re-hold during `FINALIZING`/`COPIED`, Hold-only automatic delivery & silent close (Toggle unchanged), 10-minute Hold safety cap (Toggle keeps 30 min), Auto-Paste modifier-release wait guard, bare-`Space` disabled in Hold mode, and Settings `Quick tap` option (`Cancel quietly` / `Tap to toggle (experimental)`) plus Hold-aware shortcut status/conflict hygiene (`--install-shortcut`, Settings button).
- [x] **Automated Verification:** 62/62 `pytest` (including live GTK4 UI tests and full 11-gesture APHELION trace replay), `ruff check`, `ruff format --check`, and `mypy src/utter` all passing with zero errors.
- [x] **Live Desktop Sign-Off:** Verified Hold-to-Talk live on APHELION (full dictation + accidental tap + silent auto-paste) and merged `fine-tuning-hold-to-talk` → `main`.

---

## Phase 6+ — Future Backlog (Uncommitted)

- Opt-in cloud engine adapter (e.g., Gemini API) + optional AI prompt polish
- Custom voice commands ("scratch that", formatting helpers)
- Fedora RPM / Flatpak packaging
- Optional GNOME Shell extension for top-bar indicator / always-on-top overlay
