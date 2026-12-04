# Installing UTTER on Fedora (GNOME Wayland)

Tested on **Fedora 45 (GNOME 51)** and designed to work seamlessly on **Fedora 43 (GNOME 49+)** with zero `/dev/input` hacks or background servers.

---

## 1. Prerequisites

Install the required system libraries (most are already included on Fedora Workstation / GNOME):

```bash
sudo dnf install -y \
  git python3 python3-gobject gtk4 libadwaita \
  gstreamer1 gstreamer1-plugins-base gstreamer1-plugins-good \
  pipewire-gstreamer wl-clipboard
```

Install [`uv`](https://docs.astral.sh/uv/) if you don't already have it:

```bash
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
```

*(If `uv` was just installed, open a new terminal or run `export PATH="$HOME/.local/bin:$PATH"`.)*

---

## 2. Clone & One-Command Install

```bash
git clone https://github.com/Gito125/UTTER.git
cd UTTER
./scripts/install-desktop.sh --repair
```

What `./scripts/install-desktop.sh --repair` does automatically:
1. Creates `.venv/` on system Python (`--system-site-packages` so GTK4, libadwaita, and GStreamer work natively) and installs UTTER.
2. Installs Python 3.12 via `uv`, creates `engine/.venv/`, and installs the isolated speech worker (`sherpa-onnx` + `faster-whisper`).
3. Installs the stable launcher at `~/.local/bin/utter`, the GNOME Dock / App Grid icon, `.desktop` entry, and shortcut/autostart sync.

> **Moved the repo folder later?** Just re-run `./scripts/install-desktop.sh --repair` from the new location — it detects broken venv shebangs and repairs everything automatically.

---

## 3. First Launch & Recommended Setup

1. Launch **UTTER** from the GNOME App Grid (or run `utter` in a terminal).
2. The default **Parakeet 0.6B (`sherpa-onnx`, int8)** model (~640 MB) downloads automatically into your local cache on first use. After that, UTTER works **100% offline**.
3. Press `Ctrl+,` to open **Settings** and configure:
   - **Recording → Mode:**
     - **Hold** (push-to-talk): hold `Super+Alt+Space` to record, release to transcribe, paste into your active app, and close silently. Approve the GNOME GlobalShortcuts prompt once.
     - **Quick tap** (shown in Hold mode): defaults to **Cancel quietly**, or try **Tap to toggle (experimental)**.
     - **Toggle**: press `Super+Alt+Space` to start, press again to stop and review.
   - **Recording → Start in background at login:** turn **On** so Hold mode is immediately ready after every login.
   - **Handoff & destination → Destination:** choose **Auto-Paste**, click **Grant / Test** once to authorize GNOME's RemoteDesktop portal (never presses Enter), and pick your preferred paste chord (`Standard App (Ctrl+V)`, `Terminal (Ctrl+Shift+V)`, or `Universal (Shift+Insert)`).

---

## 4. Copying Your Existing Settings (Optional)

To carry over your custom vocabulary, mode, and handoff preferences from another machine, copy:

```text
~/.config/utter/config.toml
```

to the same path on the new machine before launching UTTER.

---

## 5. Updating Later

```bash
cd /path/to/UTTER
git pull
./scripts/install-desktop.sh --repair
utter --quit 2>/dev/null || true
utter --background &
```

---

## 6. Troubleshooting

- **Hold mode doesn't respond after quitting UTTER:** Hold mode uses GNOME's GlobalShortcuts portal session, which stays active while UTTER runs in the background. Press `Esc` to hide the window instead of `Ctrl+Q` (which exits the background app), and enable **Start in background at login**.
- **Check Hold shortcut signals on a new Fedora / GNOME version:**
  ```bash
  ./scripts/probe-hold-shortcut.sh
  ```
  Records only D-Bus shortcut press/release timing into `TMP/` (never audio or transcripts).
- **Check operational logs:**
  ```bash
  tail -n 40 ~/.local/state/utter/utter.log
  ```
  *(Operational metadata only — raw audio and transcripts are never logged.)*
- **Run self-checks:**
  ```bash
  .venv/bin/pytest -v
  ```
