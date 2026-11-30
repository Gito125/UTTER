# ADR 0008: Clipboard-First Pluggable Destination Layer

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
Wayland blocks arbitrary synthetic typing into other windows, and the user primarily targets Antigravity CLI (`agy`) today inside Ptyxis, GNOME Terminal, or VS Code, while wanting flexibility to use other coding agents later.

## Decision
Define a `DestinationAdapter` interface in `src/utter/destinations/`:
- **v0.1 / v0.2:** `ClipboardDestination` (`Gdk.Clipboard` with `wl-copy` fallback so clipboard contents persist reliably after the window hides).
- **v0.3 (Phase 5):** Supported agent/terminal adapters (`agy`, tmux, etc.) added without changing the UI or transcription pipeline. Every handoff requires explicit user confirmation.

## Consequences
- Zero brittle terminal-injection hacks in v0.1.
- Clean extensibility for `agy`, Gemini CLI, or future agents.
