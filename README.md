<div align="center">

<img src="data/icons/dev.utter.Utter.svg" alt="UTTER Logo" width="112" height="112" />

# UTTER

### *Speak. Transcribe. Create.*

A lightweight, **local-first** desktop voice-to-text application for **Linux (Fedora / GNOME Wayland)** that turns spoken developer instructions into clean, editable text — ready to paste straight into coding agents (`agy`, Gemini CLI, Claude Code, `tmux`) or any desktop app.

<p>
  <img src="https://img.shields.io/badge/Platform-Fedora%20%7C%20GNOME%20Wayland-1E1E22?style=flat-square&logo=fedora&logoColor=F5A524&labelColor=2A2A30" alt="Fedora GNOME Wayland" />
  <img src="https://img.shields.io/badge/UI-GTK4%20%2B%20libadwaita-1E1E22?style=flat-square&logo=gnome&logoColor=F5A524&labelColor=2A2A30" alt="GTK4 + libadwaita" />
  <img src="https://img.shields.io/badge/Inference-100%25%20Local%20CPU-1E1E22?style=flat-square&logoColor=F5A524&labelColor=2A2A30" alt="100% Local CPU" />
  <img src="https://img.shields.io/badge/Default%20Engine-Parakeet%200.6B%20int8-F5A524?style=flat-square&labelColor=2A2A30" alt="Parakeet 0.6B int8" />
  <img src="https://img.shields.io/badge/Privacy-Zero%20Audio%20Saved-1E1E22?style=flat-square&labelColor=2A2A30" alt="Zero Audio Saved" />
</p>

</div>

---

## Interface Gallery ("Quiet UTTER")

<div align="center">
<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/screenshot_idle.png" alt="UTTER Idle View" width="380" /><br />
      <sub><strong>Idle</strong> — Custom soundwave-"U" hero mark, live engine badge, and hotkey hint</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/screenshot_recording.png" alt="UTTER Recording View" width="380" /><br />
      <sub><strong>Recording</strong> — 60 fps 48-bar live waveform, Silero VAD chunking, and live caret</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/screenshot_review.png" alt="UTTER Review View" width="380" /><br />
      <sub><strong>Review &amp; Handoff</strong> — Editable preview, on-the-fly destination switcher, <code>Ctrl+Enter</code></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/screenshot_settings.png" alt="UTTER Settings View" width="380" /><br />
      <sub><strong>Settings</strong> — 3 local model modes, Toggle/Hold hotkeys, Auto-Paste, Vocabulary &amp; Privacy</sub>
    </td>
  </tr>
</table>
</div>

---

## Why UTTER?

> **Press `Super+Alt+Space` from anywhere → speak for 5 seconds or 10 minutes → watch text appear live at your pauses → fix anything → press `Ctrl+Enter` → pasted straight into `agy` (without ever auto-submitting).**

- **100% Local & Private:** Runs offline on a regular laptop CPU (benchmarked on **APHELION**: Intel Core i3-1115G4, 8 GB RAM, no dedicated GPU). Microphone audio lives strictly in RAM and is wiped immediately after processing — never saved to disk or logged.
- **Built for Long Dictations:** Silero VAD splits speech at natural pauses and transcribes progressively while you keep talking, keeping stop-to-review latency at **~1.1–1.9 seconds** even on multi-minute prompts.
- **Two-Process Stability:** Native GTK4/libadwaita UI runs on system Python while `utter-engine` runs in an isolated `uv` Python 3.12 worker. The UI never freezes, crashes recover automatically from the in-RAM audio buffer, and idle worker unload returns **100% of model RAM** to the OS.
- **3 Benchmark-Selected Local Model Modes:**
  1. **Parakeet 0.6B (`sherpa-onnx`, default):** Best real-voice accuracy and fastest stop wait (`0.11x` RTF — 9× faster than real time).
  2. **Whisper Small EN (`faster-whisper` int8):** Word-confidence underlining in Review + custom prompt biasing.
  3. **Whisper Base EN (`faster-whisper` int8):** Ultra-light ~430–550 MB RAM fallback for heavy multitasking.
- **Modular Local Text Cleanup:** Individually toggleable filler removal (`um`, `uh`), custom vocabulary & `wrong => right` phonetic aliases, spoken `"new line"` / `"new paragraph"`, and optional spoken punctuation (off by default).
- **Pluggable Handoff Destinations (Never Auto-Submits):**
  - **Auto-Paste (Active Window):** Uses GNOME's official `org.freedesktop.portal.RemoteDesktop` keyboard portal to paste straight into your already-open `agy`, terminal, IDE, or browser.
  - **tmux Pane:** Bracketed paste (`tmux paste-buffer -p`) directly into a running coding-agent pane without changing window focus.
  - **Clipboard Only:** Zero-permission Wayland `wl-copy` + `Gdk.Clipboard` fallback.

---

## Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Super+Alt+Space` | Global Toggle / Hold-to-Record from any desktop window |
| `Space` | Start recording (from Idle) |
| `Ctrl+Enter` | Confirm & Deliver (`Paste & Close` / `Copy & Close` / `Send to tmux`) |
| `Esc` | Cancel recording, dismiss error, pop subpage, or hide to background |
| `Ctrl+,` | Open Settings |
| `Ctrl+H` | Open opt-in History |
| `Ctrl+Q` | Quit UTTER completely |

---

## Quick Start (Fedora / GNOME Wayland)

```bash
# 1. Create the UI environment (inherits system PyGObject, GTK4, libadwaita, GStreamer)
uv venv --python /usr/bin/python3 --system-site-packages .venv
uv pip install --python .venv/bin/python -e ".[dev]"

# 2. Create the isolated speech-engine environment (Python 3.12 for prebuilt ML wheels)
uv python install 3.12
uv venv --python 3.12 engine/.venv
uv pip install --python engine/.venv/bin/python -e "./engine[bench,dev]"

# 3. Install GNOME Dock / App Grid logo + global Super+Alt+Space shortcut
./scripts/install-desktop.sh
.venv/bin/utter --install-shortcut

# 4. Launch UTTER (or press Super and type "UTTER")
.venv/bin/utter
```

---

## Architecture at a Glance

```text
├── src/utter/
│   ├── core/            # Pure-Python state machine, session model, controller
│   ├── audio/           # GStreamer pipewiresrc capture & live RMS metering
│   ├── engine_client/   # Framed stdio IPC client, supervisor & idle unload
│   ├── text/            # Toggleable local cleanup pipeline (fillers, vocab, commands)
│   ├── destinations/    # Clipboard, GNOME RemoteDesktop Auto-Paste, tmux pane
│   ├── system/          # GNOME shortcuts, XDG GlobalShortcuts portal, autostart
│   ├── config/          # XDG TOML settings & opt-in text-only History store
│   └── ui/              # Quiet UTTER GTK4/libadwaita views, CSS & 60 fps waveform
├── engine/              # Isolated uv Python 3.12 worker (`utter-engine`) + adapters
├── bench/               # APHELION voice sample recorder & isolated benchmark harness
├── tests/               # unit/, integration/ (50-cycle stress), and live GTK4 ui/ tests
├── data/                # Scalable soundwave-"U" SVG logo & GNOME .desktop entry
├── scripts/             # Local desktop icon & launcher installer
└── docs/                # Vision, PRD, SRS, Architecture, Benchmarks, Progress & ADRs
```

### Verification Commands

```bash
.venv/bin/pytest -v
engine/.venv/bin/pytest -v engine/tests
.venv/bin/ruff check src tests bench engine/src engine/tests
.venv/bin/mypy src/utter tests
engine/.venv/bin/mypy --config-file engine/pyproject.toml engine/src/utter_engine engine/tests
```

---

## Documentation

| Document | Purpose |
|---|---|
| [INSTALL.md](docs/INSTALL.md) | Step-by-step installation, setup & troubleshooting on Fedora (43 / 45) |
| [VISION.md](docs/VISION.md) · [PRD.md](docs/PRD.md) · [SRS.md](docs/SRS.md) | Product vision, requirements, and behavioral specification |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Two-process architecture, state machine, IPC protocol & design tokens |
| [BENCHMARKS.md](docs/BENCHMARKS.md) | Measured APHELION benchmarks across 6 local models on real voice |
| [PROGRESS.md](docs/PROGRESS.md) | Completed phases (`0`–`5`), branch map, and exit criteria |
| [docs/adr/](docs/adr/) | Architecture Decision Records (`0001`–`0010`) |
| [utter_design_system.md](docs/design/utter_design_system.md) | Canonical Quiet UTTER design tokens & reference screens |
| [AGENTS.md](AGENTS.md) | Coding-agent guide, boundaries, and non-negotiable rules |
