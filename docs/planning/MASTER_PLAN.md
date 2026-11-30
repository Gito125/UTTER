# UTTER: Master Plan (v1, for review)

*Speak. Transcribe. Create.*

> [!IMPORTANT]
> **Nothing gets written or run in the project until you say "Vamanos".** This plan is the contract for what happens after that. Background and reasoning are in [DISCOVERY_BRIEF.md](DISCOVERY_BRIEF.md).

---

## 1. Goal

> **Press Super+Alt+Space from anywhere → speak naturally for 5 seconds or 10 minutes → watch the text appear as you talk → fix anything → press Ctrl+Enter → paste into agy with Ctrl+Shift+V.**
> All of this is private, on APHELION, and about as accurate as Google voice typing.

**Your motive:** stop typing long instructions to coding agents, and stop the dictate-copy-switch-paste routine. UTTER is a **lightweight, local-first desktop voice-to-text application** that converts spoken instructions into editable text, making it easier to communicate with coding agents and other desktop tools.

---

## 2. Decisions (each becomes a short ADR)

| ADR | Decision | Why |
|---|---|---|
| 0001 | **Python + GTK4 / libadwaita (PyGObject)** for the UI | Native GNOME look, already installed, light on RAM, and Python is a language you can review |
| 0002 | **Two processes:** `utter` (UI) + `utter-engine` (speech worker) | Avoids the Python 3.15 package problem, keeps the UI from freezing, makes freeing memory and recovering from crashes simple, and makes engines swappable |
| 0003 | **GStreamer + PipeWire** for recording, in the UI process | Built in. Gives the 16 kHz mono audio and the waveform levels. Audio stays in the UI's RAM, so a crashed engine can **retry without losing your words** |
| 0004 | **Live chunking with VAD** (Silero), passing the previous text as context to each next chunk | ~1–3 s wait after stopping, even for 10-minute dictations; flat memory use |
| 0005 | **Engine picked by benchmark on your voice**, behind an adapter interface | Measurements decide, as your Vision requires. The choice gets recorded in this ADR after Phase 1 |
| 0006 | **Pop-up, single-instance app**: hotkey shows the window and starts recording, the hotkey again stops, Ctrl+Enter copies and hides | Shortest path from speech to paste. GApplication handles the single instance and remote activation over D-Bus |
| 0007 | **Global hotkey:** a GNOME custom shortcut runs `utter --toggle` (toggle mode); the **GlobalShortcuts portal** adds hold-to-record if it proves reliable | The only reliable and safe routes on Wayland (no `/dev/input` hacks) |
| 0008 | **Clipboard is the handoff for now**; destinations are pluggable adapters (agy, other agents, tmux later) | Wayland blocks auto-typing into other apps. Adapters keep you free to switch agents |
| 0009 | **Text pipeline** of switchable steps: filler removal → your vocabulary/replacements → spoken commands ("new line", "new paragraph", optional spoken punctuation) | Local, predictable, and each step can be turned on or off in settings |
| 0010 | **Privacy:** local only, no audio ever saved, opt-in text-only history (last N), no transcript text in logs | Your docs' principles stay intact. A **cloud engine and AI polish** are reserved as a future, opt-in plug-in |

---

## 3. Architecture

### 3.1 Components

```mermaid
flowchart TB
    subgraph UI["utter (UI process): system Python 3.15 + PyGObject"]
        APP["UtterApplication\n(Adw.Application, single instance,\nactions: toggle / show / quit)"]
        WIN["Pop-up window\nwaveform · live text · editor · toasts"]
        SM["State machine (pure Python, unit-tested)"]
        CTRL["Controller"]
        CAP["AudioCapture\nGStreamer pipewiresrc → 16 kHz mono S16 → level → appsink"]
        BUF["Session audio buffer (RAM)"]
        TXT["Text pipeline\nfillers · vocabulary · spoken commands"]
        DST["Destinations\nclipboard (now) · agy / tmux (later)"]
        CFG["Config (TOML, XDG) · opt-in history"]
        EC["EngineClient\nspawns, supervises, restarts worker"]
        APP --> WIN --> CTRL
        CTRL <--> SM
        CAP --> BUF --> EC
        CAP -- "levels" --> WIN
        EC -- "partial / final text" --> TXT --> WIN
        CTRL --> DST
        CTRL --> CFG
    end
    subgraph ENG["utter-engine (worker): uv venv (Python 3.12) or native binary"]
        PROTO["Protocol loop (stdio)"]
        VAD["Silero VAD + chunker"]
        AD["EngineAdapter interface"]
        A1["faster-whisper"]
        A2["whisper.cpp"]
        A3["sherpa-onnx\n(Parakeet / Moonshine)"]
        A4["(future) cloud engine, opt-in"]
        PROTO --> VAD --> AD
        AD --> A1
        AD --> A2
        AD --> A3
        AD -.-> A4
    end
    EC <-- "length-prefixed frames:\nJSON control + raw PCM" --> PROTO
```

### 3.2 App states

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> RECORDING: hotkey / Record button
    RECORDING --> FINALIZING: hotkey again / Stop
    RECORDING --> IDLE: Esc (cancel) / silence-only
    FINALIZING --> REVIEW: last chunk transcribed
    FINALIZING --> ERROR: engine failure
    REVIEW --> IDLE: Enter (copy + hide) / Discard
    REVIEW --> RECORDING: Record again / append
    ERROR --> FINALIZING: Retry (audio still in RAM)
    ERROR --> IDLE: Dismiss
```

The engine also has a sub-state: `UNLOADED → LOADING → READY`. It loads in the background when the app starts, and after N idle minutes (configurable) it unloads by stopping the worker. The UI never waits silently: if the model is still loading, recording starts anyway and transcription catches up afterwards.

### 3.3 Protocol between the processes (draft)

| Direction | Messages |
|---|---|
| UI → engine | `hello{config}` · `load{engine, model}` · `session_start{id, vocab_prompt}` · `audio{pcm}` · `session_end` · `cancel` · `unload` · `shutdown` |
| engine → UI | `ready` · `loaded{timings, ram}` · `partial{seq, text}` · `final{text, timings}` · `error{code, message}` · `stats` |

### 3.4 Repository layout

```
UTTER/
├── README.md                # what it is, screenshot, 60-second quick start
├── AGENTS.md                # context for coding agents (rules, layout, commands)
├── pyproject.toml           # UI package (system Python, --system-site-packages venv)
├── src/utter/
│   ├── app.py               # Adw.Application, CLI flags (--toggle, --show)
│   ├── core/                # state machine, controller, session model
│   ├── audio/               # GStreamer capture, level metering
│   ├── engine_client/       # spawn/supervise worker, protocol codec
│   ├── text/                # cleanup pipeline steps
│   ├── destinations/        # clipboard, (later) agy/tmux
│   ├── config/              # TOML settings, history store
│   └── ui/                  # window, views, waveform widget, style.css
├── engine/                  # separate uv project: utter_engine
│   └── src/utter_engine/    # server, vad/chunker, adapters/
├── bench/                   # recording guide, harness, WER scoring, report generator
├── tests/                   # state machine, protocol, text pipeline, adapters (mocked)
├── data/                    # .desktop file, icon, GNOME shortcut helper
└── docs/                    # see §6
```

---

## 4. Quality targets ("perfect" as numbers)

Each phase only counts as done when these are met on APHELION:

| Metric | Target |
|---|---|
| Hotkey → recording starts (app running in the background) | **≤ 300 ms** |
| Stop → final text (any length) | **≤ 3 s** |
| Live text lag behind speech | **≤ 1 pause + ~2 s** |
| Word error rate on your test set | Baseline set in Phase 1, target **≤ Google voice typing on the same clips** |
| Idle CPU (model loaded) | **< 1 %** |
| RAM: UI / engine | **< 120 MB / < 1 GB** |
| Reliability | **50 back-to-back sessions** with no stuck state, mic lock, or leak |
| UI responsiveness | No frame drops in the waveform during transcription |

---

## 5. Phases (this becomes `docs/PROGRESS.md`)

Each phase has a goal, deliverables, and **exit criteria**. A phase is "attacked and perfected" before the next one starts, as you asked.

```mermaid
flowchart LR
    P0["Phase 0\nFoundation"] --> P1["Phase 1\nVoice lab: benchmarks"]
    P1 --> P2["Phase 2\nCore loop (v0.1)"]
    D["Design chosen: Concept A ✅"] --> P2
    P2 --> P3["Phase 3\nPolish"]
    P3 --> P4["Phase 4\nWorkflow (v0.2)"]
    P4 --> P5["Phase 5\nAgent handoff (v0.3)"]
    P5 --> P6["Phase 6+\nFuture: cloud / AI polish"]
```

### Phase 0: Foundation
- `git init`, `.gitignore` (models, audio, venvs), repo skeleton, `pyproject.toml` for both projects.
- Lean docs: README, AGENTS.md, ARCHITECTURE.md, PROGRESS.md, ADR 0001–0010 (first drafts). Vision/PRD/SRS updated to match these decisions (e.g. live chunking, pop-up, agy).
- **Exit:** the skeleton runs (`utter --version`), tests run (empty but green), docs reviewed by you.

### Phase 1: Voice lab (benchmark spike)
- **You record ~10 samples** using a guide I write: 3 short, 4 medium, 3 long, made of real coding instructions with tech words (uv, PyGObject, agy, APHELION…). You also provide reference text (corrected by hand once).
- The benchmark harness runs each candidate: faster-whisper (`small.en`, `distil-small.en`, `large-v3-turbo` int8), sherpa-onnx (Parakeet-TDT 0.6B int8, Moonshine), and whisper.cpp only if it looks promising (needs gcc/cmake). Before starting, I refresh this list with the best current models.
- Measures **WER, tech-term accuracy, real-time factor, peak RAM, CPU, load time, disk size**, **chunked vs whole-file accuracy**, and whether the engine gives **word confidence scores** (for doubtful-word highlighting).
- Side tests: **GlobalShortcuts portal** (press and release events on GNOME 51), **window raise and focus** when activated by hotkey, clipboard after the window hides.
- **Exit:** `docs/BENCHMARKS.md` with the numbers, ADR 0005 picks the engine and model, ADR 0007 records the hotkey route. Losing models are deleted.

### Phase 2: Core loop (v0.1)
- Engine worker + protocol + supervisor (auto-restart, retry from RAM buffer).
- UI built **to the Concept A design** (§6b): live waveform, VAD chunking, live partial text, editable review, **Ctrl+Enter = Copy & Close**, Esc = cancel/hide, discard, record again.
- All SRS error cases handled (no mic, mic busy, silence, model missing, out of memory, engine crash, clipboard failure).
- Unit tests: state machine, protocol, chunk-merging logic.
- **Exit:** all PRD 0.1 acceptance criteria + §4 targets for latency, RAM, and the 50-session reliability run.

### Phase 3: Polish (design already chosen: Concept A, see §6b)
- The UI is already built to the chosen design from Phase 2. This phase tunes motion (120 ms state changes, 200 ms surface entry), spacing, light-mode variant, keyboard-only operation, and accessibility labels.
- **Exit:** screenshots match the Stitch screens; you approve after a week of daily use.

### Phase 4: Workflow (v0.2)
- Global hotkey **Super+Alt+Space** (toggle) + hold-to-record via the portal (if Phase 1 passed).
- Settings window: microphone, engine/model, mode, idle-unload timeout, text-pipeline toggles, vocabulary editor, history on/off + N.
- Text pipeline: fillers, vocabulary/replacements, "new line" / "new paragraph", optional spoken punctuation.
- Opt-in text history (last N, recoverable); autostart at login (opt-in).
- **Exit:** a full day of real agy use without opening a terminal to run UTTER; all §4 targets met.

### Phase 5: Agent handoff (v0.3)
- Destination interface; profiles: clipboard (default), **agy**, tmux `send-keys` (if you ever use tmux), VS Code (via clipboard or an extension later).
- Research how agy accepts input (stdin, flags, IDE hooks) and use only supported methods. **Always confirm before anything is sent.**
- **Exit:** sending to agy takes one keypress after review, and nothing is ever sent without your confirmation.

### Phase 6+: Future (not committed)
Opt-in cloud engine (e.g. Gemini API), AI "polish into a clean prompt", voice commands, packaging (RPM/Flatpak), a GNOME Shell extension for a top-bar indicator and an always-on-top overlay.

---

## 6. Documentation (lean, only what we need)

| File | Purpose | Updated when |
|---|---|---|
| `README.md` | What, screenshot, install, quick start, hotkeys | Each release |
| `AGENTS.md` | Rules for coding agents: layout, commands, conventions, "never do" list, where the docs are | When structure changes |
| `docs/VISION.md`, `PRD.md`, `SRS.md` | Existing docs, updated to match these decisions | When requirements change |
| `docs/ARCHITECTURE.md` | Diagrams, states, protocol, design spec | When the design changes |
| `docs/PROGRESS.md` | Phases, checklists, exit criteria, status, a short changelog | Continuously |
| `docs/BENCHMARKS.md` | Measured results on APHELION | After each benchmark run |
| `docs/adr/NNNN-*.md` | One page per major decision, explaining why | When a decision is made or changed |

That's 7 files plus short ADRs. Setup and troubleshooting go into the README instead of separate guides.

---

## 6b. Chosen design: Concept A, "Quiet UTTER" ✅

Source: `docs/design/` (unpacked from Stitch). It contains 8 screens (idle, recording, finalizing, review, copied, error, settings, history) and `utter_design_system.md` with the colour, type, spacing, shape and motion tokens.

**How it maps to GTK4/libadwaita.** Everything in the design can be built natively:

| Design element | GTK4 / libadwaita implementation |
|---|---|
| Flat header bar, settings and history buttons | `Adw.HeaderBar` + circular `Gtk.Button`s |
| Settings / history slide in with a back arrow | `Adw.NavigationView` (pages inside the same window) |
| Amber pulsing dot, 48-bar waveform | Custom `Gtk.Widget` drawn per frame, fed by GStreamer `level` |
| Live text: committed text white, newest chunk dimmed, caret | `Gtk.TextView` + text tags (`committed` / `live`) |
| Shimmer on the last sentence while finalizing | CSS animation on a tag/overlay |
| Editable review with amber focus ring | `Gtk.TextView` + CSS focus style |
| Dotted underline on doubtful words ("pipe wire src") | Text tag with a dotted underline, driven by the engine's **word confidence** + vocabulary matches |
| Spinner | `Adw.Spinner` |
| "Copied: paste with Ctrl+Shift+V" toast | `Adw.ToastOverlay` |
| Red "Microphone is busy" error banner | `Adw.Banner` or a styled status box + recovery buttons |
| Preferences groups, switches, dropdowns, "Last 20" stepper | `Adw.PreferencesGroup`, `Adw.SwitchRow`, `Adw.ComboRow`, `Adw.SpinRow` |
| Toggle / Hold segmented control | `Adw.ToggleGroup` (libadwaita 1.10 ✓) |
| Vocabulary chips | `Adw.WrapBox` with pill labels |
| History list + search | `Gtk.SearchEntry` + `Gtk.ListBox` (`.boxed-list`) |
| Colour tokens (`#1E1E22`, `#2A2A30`, amber `#F5A524`…) | App CSS + overriding libadwaita's accent colour variables |

**Small changes for a fully native result** (please confirm):
1. **Icons:** Stitch used Google Material Symbols. I'll use GNOME's own **Adwaita symbolic icons** (microphone, stop, history, settings…) so UTTER matches the rest of the desktop.
2. **Fonts:** Inter → **Adwaita Sans** (GNOME's system font, which is based on Inter, so it looks nearly identical). JetBrains Mono → **Adwaita Mono**, or JetBrains Mono if you have it or want it installed.
3. **No close (X) button**, following the design: **Esc** hides the window and the app keeps running in the background. Quit from the menu or with Ctrl+Q.

**What the design changes in the plan:**
- **The copy-key question is settled: Ctrl+Enter = Copy & Close** (as in the review screen). Plain Enter adds a new line.
- **The UI gets built to this design from Phase 2 onward**, instead of a temporary UI being restyled later. Phase 3 shrinks to "polish, motion, accessibility, and daily-use tweaks".
- **New small feature:** highlighting doubtful words in the review screen. This needs word confidence scores from the engine, so it becomes a **benchmark criterion** in Phase 1 (does the engine provide them?) and a feature in Phase 4.
- The Stitch reference screens and design system are unpacked in `docs/design/` so coding agents can use them directly as the visual spec. The design tokens go into ARCHITECTURE.md.

## 7. Top risks

| Risk | Mitigation |
|---|---|
| Local accuracy falls short of Google on your accent or tech words | Benchmark on your voice; vocabulary prompt + replacements; pick the strongest model that fits; cloud slot held for later |
| GNOME refuses to raise or focus the pop-up from a hotkey (focus-stealing prevention) | Tested in Phase 1; GApplication passes the activation token through. Fallback: a notification or a pinned window |
| Portal hold-to-record not supported | Toggle mode is the default anyway |
| RAM pressure (only ~2.6 GB free with your normal apps running) | Engine capped under 1 GB, idle unload, one model at a time, out-of-memory handled as a recoverable error |
| Python 3.15 packages missing | The engine runs in its own uv Python 3.12 environment |
| Scope creep ("perfect everything") | Phase exit criteria; ideas go into the Phase 6+ backlog |

---

## 8. What happens right after "Vamanos"

1. Phase 0: git init, skeleton, lean docs (including `docs/PROGRESS.md` with these phases), AGENTS.md.
2. I hand you the **voice recording guide** for Phase 1.
3. ~~Meanwhile, you try the two concepts in Stitch~~: done. **Concept A chosen** (§6b).

## 9. Please confirm or correct

1. **Spoken commands:** you chose "new line / new paragraph" + "spoken punctuation", and also "None for now, keep it simple". I read that as: build them in Phase 4, switchable, with spoken punctuation **off by default**. Correct?
2. **Hotkey behaviour:** one press shows the window **and** starts recording right away; a second press stops. OK?
3. ~~Enter vs Ctrl+Enter~~: **settled by the design: Ctrl+Enter = Copy & Close.**
4. **Design adjustments (§6b):** Adwaita icons instead of Material Symbols, Adwaita Sans/Mono fonts, and no close button (Esc hides the window). OK?
