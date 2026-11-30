# ADR 0001: Python + GTK4 / libadwaita for the Desktop UI

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
UTTER targets Fedora Linux (GNOME 51 on Wayland) on APHELION (Intel i3-1115G4, 8 GB RAM). The UI must feel native, stay under ~120 MB RAM, and be easy for the user to inspect and steer in Python.

## Decision
Build the desktop UI in Python using **PyGObject + GTK 4 + libadwaita**, styled to match the "Quiet UTTER" design in `docs/design/utter_design_system.md`.

## Consequences
- Zero extra GUI runtime installs (Fedora ships `python3-gobject`, `gtk4`, `libadwaita`).
- Native GNOME look, Wayland clipboard, `Adw.NavigationView`, `Adw.ToastOverlay`, `Adw.ToggleGroup`, and `Adw.Application` single-instance support out of the box.
- UI code must run against the system Python (`/usr/bin/python3`) via a `--system-site-packages` venv.
