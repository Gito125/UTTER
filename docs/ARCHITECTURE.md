# UTTER — System Architecture & Design Specification

*Speak. Transcribe. Create.*

## 1. High-Level Architecture

UTTER splits responsibilities across **two local processes** connected over stdio pipes (ADR 0002):

```mermaid
flowchart TB
    subgraph UI["utter (UI process) — System Python 3.15 + GTK4 / libadwaita"]
        APP["UtterApplication\n(Adw.Application, single-instance D-Bus,\n--toggle / --show / --version)"]
        WIN["Pop-up Window (480×560)\nAdw.NavigationView: Main · Settings · History"]
        SM["State Machine\n(pure Python, unit-tested)"]
        CTRL["Controller"]
        CAP["AudioCapture\nGStreamer: pipewiresrc → 16 kHz S16 mono → level → appsink"]
        BUF["Session Audio Buffer (RAM only)"]
        TXT["Text Cleanup Pipeline\nfillers · vocabulary · spoken commands"]
        DST["Destinations\nClipboard (v0.1) · agy / tmux (v0.3)"]
        CFG["Config (XDG TOML) · Opt-in History (text only)"]
        EC["EngineClient\nspawns, supervises, retries, idle-unloads"]

        APP --> WIN --> CTRL
        CTRL <--> SM
        CAP --> BUF --> EC
        CAP -- "RMS / peak levels" --> WIN
        EC -- "partial / final text + word confidences" --> TXT --> WIN
        CTRL --> DST
        CTRL --> CFG
    end

    subgraph ENG["utter-engine (worker) — uv Python 3.12"]
        PROTO["Framed Stdio Server"]
        VAD["Silero VAD + Pause Chunker"]
        AD["EngineAdapter Interface"]
        A1["faster-whisper"]
        A2["sherpa-onnx\n(Parakeet / Moonshine)"]
        A3["whisper.cpp (optional)"]
        A4["(Future) Opt-in Cloud Adapter"]

        PROTO --> VAD --> AD
        AD --> A1
        AD --> A2
        AD --> A3
        AD -.-> A4
    end

    EC <-- "Length-prefixed frames:\nJSON control + raw PCM16" --> PROTO
```

### Why This Split Works on APHELION (Fedora 45, i3-1115G4, 8 GB RAM)
- **Python compatibility:** Fedora ships PyGObject/GTK4 on system Python 3.15; ML runtimes ship prebuilt wheels for Python 3.12.
- **Zero UI freezes:** CPU inference never contends with the GTK main loop or Python GIL.
- **Guaranteed memory reclamation:** Killing the idle worker returns 100% of model RAM immediately to the OS.
- **Fault isolation & retry:** Audio stays buffered in UI RAM for the active session. If the worker crashes or OOMs, the UI displays an error and can retry without losing spoken words.

---

## 2. Application State Machine

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> RECORDING: hotkey / Record button
    RECORDING --> FINALIZING: hotkey again / Stop button
    RECORDING --> IDLE: Esc (Cancel) / silence-only
    FINALIZING --> REVIEW: final chunk transcribed
    FINALIZING --> ERROR: engine crash / timeout / failure
    REVIEW --> COPIED: Ctrl+Enter / Copy & Close
    COPIED --> IDLE: hide window after toast
    REVIEW --> IDLE: Discard / Esc
    REVIEW --> RECORDING: Record again
    ERROR --> FINALIZING: Retry (from RAM audio buffer)
    ERROR --> IDLE: Dismiss / Esc
```

Engine worker lifecycle runs orthogonally: `UNLOADED → LOADING → READY → UNLOADED` (after configurable idle timeout). If the user starts recording while the model is still `LOADING`, audio capture begins immediately and chunks queue for transcription once `READY`.

---

## 3. IPC Protocol Specification (UI ↔ Engine)

Transport: `stdin` / `stdout` of the child process (`stderr` reserved for structured diagnostic logs without transcript text).

Frame format:
- 4-byte big-endian unsigned length `N`
- 1-byte frame type: `0x01` = UTF-8 JSON control message, `0x02` = raw PCM16 mono 16 kHz audio payload
- `N - 1` bytes payload

### Messages (UI → Engine)
| `type` | Fields | Purpose |
|---|---|---|
| `hello` | `protocol_version`, `sample_rate` (16000) | Handshake |
| `load` | `engine`, `model`, `device` (`cpu`), `threads` | Load model into worker RAM |
| `session_start` | `session_id`, `vocab_prompt`, `chunking` (`bool`) | Start a dictation session |
| *(binary `0x02`)* | raw PCM16 LE bytes | Stream audio frames during recording |
| `session_end` | `session_id` | Flush VAD & transcribe trailing audio |
| `cancel` | `session_id` | Abort in-flight session & discard buffers |
| `unload` | — | Unload model |
| `shutdown` | — | Clean worker exit |

### Messages (Engine → UI)
| `type` | Fields | Purpose |
|---|---|---|
| `ready` | `protocol_version`, `engines` | Worker booted |
| `loaded` | `engine`, `model`, `load_ms`, `rss_mb`, `supports_word_confidence` | Model ready |
| `partial` | `session_id`, `seq`, `text`, `words` (optional confidence list) | Committed VAD chunk |
| `final` | `session_id`, `text`, `words`, `timings` | Completed transcript |
| `error` | `code`, `message`, `recoverable` | Structured failure |
| `stats` | `rss_mb`, `state` | Health & memory telemetry |

---

## 4. Storage & XDG Paths

- **Config:** `~/.config/utter/config.toml`
- **Downloaded models:** `~/.local/share/utter/models/`
- **Opt-in text history:** `~/.local/share/utter/history.json` (disabled by default; text only, never audio)
- **Logs:** `~/.local/state/utter/utter.log` (errors and timings only — never audio or transcripts)

---

## 5. Visual Design Specification ("Quiet UTTER")

Canonical reference: `docs/design/utter_design_system.md` and the 8 HTML screens in `docs/design/utter_*/code.html`.

### Tokens
| Token | Value | Usage |
|---|---|---|
| `surface` | `#1E1E22` | Window background |
| `surface-container` | `#2A2A30` | Transcription card, chips, header icon buttons |
| `surface-container-high` | `#34343C` | Interactive hover surface |
| `outline-variant` | `#36363E` | Subtle 1 px borders |
| `on-surface` | `#F2F2F5` | Committed transcript text, primary labels |
| `on-surface-live` | `#C8C8D0` | Active live chunk text + caret |
| `on-surface-variant` | `#9A9AA5` | Timers, hints, secondary labels |
| `amber` | `#F5A524` | Active recording dot, 48-bar waveform, primary action pill |
| `amber-hover` | `#FFB957` | Primary pill hover |
| `on-amber` | `#2A1800` | High-contrast text/icon on amber |
| `error` / `error-surface` | `#E5484D` / `#3C2529` | Error banner and icon |

### Native GTK4 / libadwaita Mapping & Visual Polish Spec
- **App Identity & Dock Icon:** Scalable GNOME HIG squircle SVG (`data/icons/dev.utter.Utter.svg`: deep `#1E1E22` charcoal tile + warm `#F5A524` vertical soundwave bars forming a minimal **"U"**) installed into `~/.local/share/icons/hicolor/scalable/apps/` alongside `~/.local/share/applications/dev.utter.Utter.desktop` (`Icon=dev.utter.Utter`, `StartupWMClass=dev.utter.Utter`) so GNOME Wayland displays the custom logo in the Dock, Taskbar, and App Grid. The same logo mark renders as the hero mark on the Idle screen.
- **Window:** `480 × 560 px` main card (Settings `480 × 640`), `12 px` corners, `Adw.HeaderBar` (flat), `Adw.NavigationView` for Settings & History push pages.
- **Proportions & Layout Balance:** Bottom recording bar uses `Gtk.CenterBox` so the primary amber `Stop` pill stays dead-center regardless of the right-hand mode chip width; transcription card uses generous internal padding (`18–20 px`) and subtle `1 px` `#36363E` surface stepping & depth.
- **Typography:** Adwaita Sans (16 px / 1.5 line-height body) + Adwaita Mono (13 px tabular-nums timers & styled keycap shortcut chips `Super+Alt+Space`, `Ctrl+Enter`).
- **Icons:** Native Adwaita symbolic icons for UI actions; custom soundwave-"U" SVG for UTTER branding.
- **Waveform & Live Motion:** Custom `Gtk.DrawingArea` running smooth 60 fps interpolated physics across 48 centered vertical pill bars (3 px wide, 64 px area), paired with an animated pulsing amber listening dot, a live blinking caret on incoming partial text, and a gentle finalizing pulse while the last chunk completes.
- **Settings & History Chrome:** Grouped `#2A2A30` preference cards (`Adw.ToggleGroup` for `Toggle | Hold`, 3-mode Engine picker, Mic dropdown, `Adw.WrapBox` vocabulary pill chips, Privacy shield callout) and styled History search + boxed-list layout matching `docs/design/utter_settings` and `docs/design/utter_history`.
- **Keyboard Flow:** `Super+Alt+Space` toggle or hold-to-talk (Hold: press starts capture immediately, release transcribes, delivers to active destination, and closes silently; quick tap cancels quietly or optionally taps-to-toggle) · `Ctrl+Enter` Copy & Close · `Esc` cancel/hide · `Space` record from Idle (Toggle mode only) · `Ctrl+Q` quit.
