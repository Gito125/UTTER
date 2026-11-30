# UTTER

*Speak. Transcribe. Create.*

A lightweight, local-first desktop voice-to-text application that converts spoken instructions into editable text, making it easier to communicate with coding agents and other desktop tools.

## Highlights

- **Local-first & private:** runs offline on CPU (benchmarked on APHELION: Fedora 45, GNOME 51 Wayland, Intel i3-1115G4, 8 GB RAM). Default **Parakeet 0.6B** (`sherpa-onnx`, ~1.1 s stop wait) with **Whisper Small EN** and **Whisper Base EN** selectable in Settings. Audio is kept in RAM only and never saved to disk.
- **Live pause chunking:** Silero VAD splits speech at pauses and transcribes progressively while you keep talking.
- **Native GNOME "Quiet UTTER" UI:** GTK4 + libadwaita dark theme, 60 fps 48-bar waveform, custom soundwave-"U" logo in GNOME Dock & App Grid, `Super+Alt+Space` global hotkey (Toggle & Wayland portal Hold mode).
- **Local cleanup & opt-in history:** Toggleable filler removal, custom vocabulary + `wrong => right` aliases, spoken `"new line"` / `"new paragraph"`, optional spoken punctuation, and opt-in text-only History with search.
- **Pluggable agent handoff (never auto-submits):** Edit before sending via **Clipboard** (`wl-copy`), **Auto-Paste** (GNOME `RemoteDesktop` portal directly into your open `agy` / terminal / app), or **tmux Pane** (bracketed paste) — all behind `Ctrl+Enter`.

## Project Layout

```text
├── src/utter/          # Native GTK4/libadwaita UI & controller (system Python 3.15)
├── engine/             # Isolated speech worker (uv Python 3.12)
├── bench/              # APHELION voice benchmark harness & recording helper
├── tests/              # unit/, integration/, ui/ pytest suites
├── data/               # .desktop entry, icons, GNOME shortcut helper
└── docs/               # VISION, PRD, SRS, ARCHITECTURE, PROGRESS, ADRs, design/
```

## Quick Start (Development)

```bash
# 1. Create UI venv inheriting system PyGObject/GTK4/GStreamer
uv venv --python /usr/bin/python3 --system-site-packages .venv
uv pip install --python .venv/bin/python -e ".[dev]"

# 2. Verify CLI & tests
.venv/bin/utter --version
.venv/bin/pytest
.venv/bin/ruff check src tests bench
```

Engine setup (for Phase 1 benchmarks and local transcription):

```bash
cd engine
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[bench,dev]"
```

## Documentation

- [Product Vision](docs/VISION.md) · [PRD](docs/PRD.md) · [SRS](docs/SRS.md)
- [Architecture & Design Spec](docs/ARCHITECTURE.md)
- [Phase Progress & Exit Criteria](docs/PROGRESS.md)
- [Architecture Decision Records](docs/adr/)
- [UI Reference Screens](docs/design/utter_design_system.md)
- [Agent Guide](AGENTS.md)
