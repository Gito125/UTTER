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
