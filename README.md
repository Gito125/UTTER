# UTTER

*Speak. Transcribe. Create.*

A lightweight, local-first desktop voice-to-text application that converts spoken instructions into editable text, making it easier to communicate with coding agents and other desktop tools.

## Highlights

- **Local-first & private:** runs offline on CPU (tested on APHELION: Fedora Linux, GNOME Wayland, Intel i3-1115G4, 8 GB RAM). Audio is never uploaded or saved to disk.
- **Fast on long dictations:** voice-activity detection (VAD) splits speech at pauses and transcribes live while you keep talking.
- **Native GNOME UI:** built with GTK4 + libadwaita dark theme ("Quiet UTTER").
- **Review-before-handoff:** edit the transcript before copying (`Ctrl+Enter` copies and hides). Pluggable destinations keep UTTER independent of any single coding agent.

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
