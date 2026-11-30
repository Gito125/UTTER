# UTTER: Discovery & Architecture Brief (Round 1)

*Speak. Transcribe. Create.*

> [!NOTE]
> Status: **Discussion only.** I haven't written or changed anything in the project. I'll start building when you say **"Vamanos"**.

## 1. What I understand so far

You want a **small, private tool that runs on your own machine and turns your speech into text**, so you can talk to coding agents instead of typing. You speak, check the text, fix it, and hand it to the agent. Your three docs are disciplined and consistent:

- **VISION.md**: why the tool exists and what it promises
- **PRD.md**: what to build, release stages 0.1 → 0.3
- **SRS.md**: how it must behave: the states, errors, and tests

The guiding rule in the docs is good and I'd keep it: *build the smallest useful speech-to-text loop first, measure it on APHELION, and let the numbers decide.*

> [!TIP]
> You dictated your request to me ("Yeah, um…") with some outside tool. That is exactly the friction UTTER removes. It also means **your own dictation is the best test data we have**.

## 2. What I found on APHELION (checked live, read-only)

| Area | Finding | Why it matters |
|---|---|---|
| OS / Desktop | Fedora **45**, GNOME **51.1**, **Wayland** | Wayland limits global hotkeys, auto-paste, and window placement (see §4) |
| CPU | i3-1115G4: 2 cores / 4 threads, **AVX2 + AVX-512** | whisper.cpp and CTranslate2 both run faster with AVX-512 |
| RAM | 7.5 GiB total, only **~2.6 GiB free** right now | The speech engine must stay roughly **under 1 GB** |
| GPU | Intel UHD (Tiger Lake) | Plan for the CPU doing all the work; iGPU acceleration (OpenVINO) would be a bonus |
| Python | System **3.15.2**, `uv` 0.13.7 | 3.15 is very new, so ML packages may not offer ready-made installs for it yet ⚠️ |
| GUI stack | **PyGObject + GTK 4.24 + libadwaita 1.10** already installed | A native GNOME app needs no extra installs |
| Audio | **PipeWire 1.6**, **GStreamer 1.28** with `pipewiresrc`, `level`, `appsink` | We can record audio and get the waveform with built-in parts |
| Portals | `xdg-desktop-portal-gnome 51` | The supported route to global shortcuts on Wayland |
| Clipboard | `wl-copy` installed | Clipboard handoff works on Wayland |
| Build tools | **No gcc / g++ / cmake / Rust** | Building whisper.cpp from source needs `dnf install` first |
| Agents | **Gemini CLI isn't on your PATH**, but **`agy` (Antigravity CLI)** is | Is Gemini CLI still the main target? (question below) |
| Repo | No git yet; only `docs/` exists | We start clean |

## 3. Main architecture recommendation (preliminary)

### Two processes: a native UI, plus a separate speech engine

```mermaid
flowchart LR
    subgraph UI["utter (UI process): system Python 3.15"]
        A["GTK4 / libadwaita window"] --> C["Controller / state machine"]
        M["GStreamer: pipewiresrc → 16 kHz mono → level → appsink"] --> C
        C --> K["Clipboard (Gdk / wl-copy)"]
        C --> D["Destination adapters (later: agy / Gemini CLI / tmux)"]
    end
    subgraph ENG["utter-engine (worker process): own venv / binary"]
        E["Engine adapter API"] --> W1["whisper.cpp"]
        E --> W2["faster-whisper"]
        E --> W3["sherpa-onnx (Parakeet / Moonshine)"]
    end
    C <-- "JSON lines over stdio\n(+ audio file in RAM tmpfs)" --> E
```

**Why two processes?** It fits APHELION well:

1. **The Python version problem goes away.** GTK bindings (PyGObject) don't come as ready-made pip installs, so the UI should use the system Python 3.15. ML runtimes may not support 3.15 yet, so the engine can run on a `uv`-managed Python 3.12 or as a native binary.
2. **The UI can't freeze**, which SRS-TRN-04 requires. The heavy speech processing runs in a separate process, not in the UI's Python.
3. **Freeing memory is simple.** To unload the model, stop the worker; all of its memory is returned at once. This handles the "keep the model loaded or unload it" question cleanly.
4. **A crash stays contained.** If the model runs out of memory, only the worker dies. The UI shows an error and recovers.
5. **Engines are swappable** (SRS-TRN-06). Each engine is a small adapter behind one interface, and the benchmark harness drives that same interface.

Alternatives I considered:

| Option | Verdict |
|---|---|
| **GTK4 + libadwaita (Python)** | ✅ Recommended. Native GNOME look, ~60–90 MB RAM, already installed |
| PySide6 / Qt | Works, but adds 150+ MB, looks less native on GNOME, and may not support Python 3.15 yet |
| Electron | ❌ Uses too much RAM for an 8 GB machine |
| Tauri (Rust + web UI) | Light and pretty, but needs a Rust toolchain plus a web stack; more complex than v0.1 needs |
| Browser UI + local server | ❌ The SRS explicitly discourages adding a web server without a concrete need |

## 4. Wayland/GNOME facts that shape the design

> [!WARNING]
> These are platform limits. They aren't bugs we can fix.

- **Apps can't position themselves or stay always-on-top on GNOME.** A floating overlay "pill" pinned to a screen corner isn't possible for a normal app. Workarounds: a compact window that you pin yourself with *Super + right-click → Always on Top*, or a small GNOME Shell extension later.
- **Global hotkeys:**
  - *GNOME custom keyboard shortcut → runs `utter --toggle`*: works in **toggle mode** today and is very reliable.
  - *XDG GlobalShortcuts portal*: GNOME's portal reports both key press and key release, so **hold-to-record** becomes possible. This needs a quick test on GNOME 51 to confirm.
  - Reading `/dev/input` directly: ❌ a security risk, so I advise against it.
- **Auto-paste or typing into another app is blocked by design.** The clipboard is the reliable handoff. Direct-to-agent delivery needs either a terminal-side route (tmux `send-keys`, or a feature in the agent itself) or the RemoteDesktop portal, which asks for permission.

## 5. Other key decisions

| # | Decision | My preliminary advice |
|---|---|---|
| D1 | Transcribe after recording vs. live **streaming** | Do **"pseudo-streaming"**: voice-activity detection (VAD) splits your speech at pauses, and each finished piece is transcribed while you keep talking. The text is almost ready the moment you stop, at about the complexity of plain batch transcription. |
| D2 | Speech engine shortlist | Benchmark: whisper.cpp (`base.en`, `small.en`, `large-v3-turbo` quantized), faster-whisper int8 (`small.en`, `distil-small.en`), and sherpa-onnx (Parakeet-TDT 0.6B int8, Moonshine) |
| D3 | Coding vocabulary | A custom vocabulary or prompt (e.g. "uv, PyGObject, APHELION, agy"), plus a find-and-replace dictionary run after transcription |
| D4 | Model lifetime | Keep the model loaded, unload it after N idle minutes (configurable), and reload it quickly in the background |
| D5 | App lifecycle | Runs in the background as a single instance (GApplication), opens instantly on a hotkey, and starts with your login if you opt in |
| D6 | Settings storage | `~/.config/utter/config.toml` (XDG locations); models go in `~/.local/share/utter/models` |
| D7 | Testing | Unit tests for the state machine and adapters, plus a **benchmark harness** that replays the same recordings through every engine and writes a Markdown report |

## 6. Documentation proposal (to confirm)

A set of docs that **explains the system and also speeds you up** day to day:

- **README.md**: what it is, a screenshot, a 60-second quick start
- **docs/** (existing Vision, PRD, SRS, polished and kept up to date)
- **docs/architecture/**: an overview with Mermaid diagrams, the state machine, data flow, and the protocol between the two processes
- **docs/adr/**: *Architecture Decision Records*, one short page per major decision (the UI framework, two processes, the engine choice…), so you always know **why**
- **docs/benchmarks/**: measured APHELION results per model
- **docs/guides/**: setup, troubleshooting, adding a new engine, adding a new destination
- **AGENTS.md / GEMINI.md**: a context file for coding agents, so any agent you use (including me) starts out understanding the project. This one gives a big productivity gain.
- Optional: an **MkDocs Material** site (searchable, dark theme, Mermaid support) served locally with one command

## 7. Draft roadmap (refined after your answers)

```mermaid
flowchart LR
    S0["Spike 0: engine benchmarks on APHELION + portal hotkey test"] --> P1["0.1: record → transcribe → edit → copy"]
    P1 --> P2["0.2: hotkeys, hold/toggle, settings, mic select, vocabulary"]
    P2 --> P3["0.3: agent handoff (agy / Gemini CLI / tmux)"]
    P3 --> P4["Later: history, voice commands, optional cloud/LLM cleanup, packaging"]
```

## 8. Decisions captured so far

| Topic | Your decision |
|---|---|
| Agent target | **agy (Antigravity CLI) first.** Destinations must be pluggable so you can switch agents later |
| Language | **English only.** Lets us use the faster, more accurate English-only models |
| Dictation length | **Mixed: 5 s to 10 min.** Long dictations are important, so chunking is required |
| Quality bar | **Google voice typing → Wispr Flow** |
| Trigger | Global hotkey, **toggle first**, hold-to-record added if the portal supports it |
| Cleanup | Rule-based cleanup + your vocabulary, fully local, **each step switchable in settings** |
| Cloud | Local by default; **pluggable engine slot**, so an opt-in cloud engine can come in a later phase |
| Live text | **Yes**, text appears chunk by chunk |
| Terminals | Ptyxis, GNOME Terminal, the VS Code terminal |
| Window | **Pop-up**: hotkey opens it, Enter copies and hides it, then you paste |
| Design | **Two completely different design concepts as Google Stitch prompts** |
| History | Opt-in, last N transcripts, **text only, never audio** |
| Docs | ADRs + Mermaid + **AGENTS.md**, kept **lean**: only the documents we actually need |
| Audience / coding | Personal tool. The AI writes the code; you review in Python |

## 9. Your follow-up: how good is live chunking vs. transcribing everything at the end?

**How chunking works:** a small voice-activity detector (Silero VAD, ~2 MB, very light on the CPU) watches the microphone. When you pause for about 0.6 s, the speech since the last pause becomes a chunk, and that chunk is transcribed **while you keep talking**.

| | Transcribe all at the end | Chunk at pauses (recommended) |
|---|---|---|
| **Wait after you stop**, 5-min dictation on an i3 | Could be **1–2+ minutes** with a good model ❌ | **~1–3 s**: only the last chunk is left ✅ |
| Accuracy | Best context | **Nearly the same** when cuts land on real pauses. We also pass the previous text as context to the next chunk |
| Risk | Long audio can cause the model to repeat or "hallucinate" text | A word cut mid-way if a pause is mistaken. Fixed by cutting only on clear silences |
| Memory | Grows with recording length | Stays flat |
| Feel | A dead wait | Text appears as you speak, like Google voice typing |

**Honest conclusion:** if you only made short dictations, transcribing at the end would be fine. For your 2–10 minute dictations, chunking is the only way to reach a Google- or Wispr-like feel on this CPU. We'll **measure** the accuracy difference on your real recordings in Spike 0. There's also an optional **"final polish pass"** (re-transcribing everything after you stop, at the cost of extra CPU), kept as a setting in case the numbers show it's worth it.

> [!IMPORTANT]
> **On the Wispr Flow quality bar:** Wispr Flow uses cloud models plus an AI rewriting step on powerful servers. Locally on an i3 we can get **close to Google voice typing** (the Parakeet- and Whisper-turbo-class models are excellent for English). An "AI polish" step that turns rambling speech into a clean prompt is what makes Wispr feel magical. Your RAM can't comfortably run that locally, so it belongs in the future **opt-in cloud** phase. The architecture will leave a slot for it from day one.

## 10. Setup options, explained

| Item | What it is | Do we need it? |
|---|---|---|
| **Build tools** (`gcc`, `g++`, `cmake`, ~150 MB) | Compilers used to build **whisper.cpp** from source, which tunes it to your CPU's AVX-512 | Only if whisper.cpp turns out to be the best engine. faster-whisper and sherpa-onnx install without compilers. Not needed until the benchmark spike |
| **Model downloads** | The speech-recognition models: `base.en` ≈ 140 MB, `small.en` ≈ 470 MB, `large-v3-turbo` q5 ≈ 550 MB, Parakeet-0.6B int8 ≈ 650 MB, Silero VAD ≈ 2 MB | Needed for benchmarking (≈ 1.5–2 GB total). We delete the losers afterwards and keep about 0.5 GB |
| **git (local)** | Version history for the code: undo any change, see what changed and why | ✅ Strongly recommended, even for a personal tool, because AI-written code needs easy rollback |
| **Private GitHub** | An off-machine backup of the repo, viewable from anywhere | Optional. Needs `gh` login. Useful as a backup |

## 11. Design via Google Stitch

I'll write **two complete, very different Stitch prompts** (Concept A and Concept B). Each covers every screen: idle, recording + live text, processing, review/edit, copied, error, settings, history. You generate both in Stitch, try them, and pick one or mix them.

> [!WARNING]
> Stitch produces web and Figma designs, while UTTER's UI is **GTK4**. GTK can do custom colours, rounded corners, gradients, animations and a custom-drawn waveform. It **can't** blur the window background ("glassmorphism"), and on GNOME it can't float itself freely over other windows. I'll write both prompts within what GTK4 can actually build, so the design you pick can be reproduced faithfully.
