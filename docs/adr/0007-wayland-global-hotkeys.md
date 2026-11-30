# ADR 0007: Wayland Global Hotkey Strategy

- **Status:** Proposed (portal hold-mode probe in Phase 1)
- **Date:** 2026-11-30

## Context
GNOME on Wayland blocks legacy X11 key grabs and raw `/dev/input` listeners are a security anti-pattern. UTTER targets `Super+Alt+Space`, toggle-to-record first and hold-to-record if supported cleanly.

## Decision
1. **Toggle mode (guaranteed):** configure a GNOME custom keyboard shortcut invoking `utter --toggle` (forwarded via D-Bus to the running `Adw.Application`).
2. **Hold mode (if supported):** use `org.freedesktop.portal.GlobalShortcuts` (`Activated` + `Deactivated` signals), verified on GNOME 51 in Phase 1.

## Consequences
- Fully compliant with Wayland security boundaries.
- Reliable toggle mode works even if hold-to-record is restricted or unconfigured.
