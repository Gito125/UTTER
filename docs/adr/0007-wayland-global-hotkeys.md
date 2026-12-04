# ADR 0007: Wayland Global Hotkey Strategy

- **Status:** Accepted (verified on GNOME 51 / Fedora 45)
- **Date:** 2026-11-30

## Context
GNOME on Wayland blocks legacy X11 key grabs and raw `/dev/input` listeners are a security anti-pattern. UTTER targets `Super+Alt+Space`, toggle-to-record first and hold-to-record if supported cleanly.

## Phase 1 Probe Results (APHELION, GNOME 51.1)
- `org.freedesktop.portal.GlobalShortcuts` **version 2** is exposed and active on the session bus (`CreateSession`, `BindShortcuts`, `ListShortcuts`, `ConfigureShortcuts`).
- `org.gnome.settings-daemon.plugins.media-keys custom-keybindings` is available and currently empty (`@as []`).

## Decision
1. **Toggle mode (guaranteed):** configure a GNOME custom keyboard shortcut invoking `utter --toggle` (forwarded via D-Bus to the running `Adw.Application`).
2. **Hold mode:** use `org.freedesktop.portal.GlobalShortcuts` v2 (`Activated` + `Deactivated` signals) for press-and-hold recording.

## Consequences
- Fully compliant with Wayland security boundaries.
- Both Toggle and Hold modes are natively supported on Fedora 45 / GNOME 51 without workarounds.

## Amendment (2026-12-04 — Live APHELION Probe & Cross-GNOME Hardening)
Live `GlobalShortcuts` signal probing on APHELION (GNOME Shell 51.1 / mutter 51.1 / xdg-desktop-portal 1.22.1) revealed three critical Wayland portal behaviors that Hold mode must handle explicitly:
1. **Non-`.desktop` app-ID requirement:** `CreateSession` fails with `org.freedesktop.portal.Error.NotAllowed: An app id is required` unless the process is inside a `.desktop` systemd scope OR calls `org.freedesktop.host.portal.Registry.Register("dev.utter.Utter", {})` first. `PortalHoldShortcut` now registers the host app ID on startup so Hold mode works regardless of how UTTER was launched.
2. **Modifier-first release emits zero `Deactivated`:** On GNOME 51.1, holding emits repeat `Activated` every `repeat-interval` (~30 ms). Releasing Space first emits `Deactivated`, but releasing Super or Alt first stops the `Activated` stream with **no `Deactivated` signal**. `src/utter/core/hold_gesture.py` (`HoldGestureTracker`) auto-adapts across repeat-stream (GNOME 51), pulse-pair, and clean press/release compositors (Fedora 43 / GNOME 49 compatible) using compositor millisecond timestamps, dynamic GNOME keyboard repeat settings, a liveness watchdog, and a GTK focus modifier-release backup.
3. **Focus & shortcut safety:** `PortalHoldShortcut` forwards the portal `activation_token` (`Gtk.Window.set_startup_id`), subscribes to `Session::Closed` and `NameOwnerChanged` for automatic recovery, and restores the GNOME Toggle binding if portal setup fails so the user is never left without a global shortcut.
