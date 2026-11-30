# ADR 0008: Clipboard-First Pluggable Destination Layer

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
Wayland blocks arbitrary synthetic typing into other windows, and the user primarily targets Antigravity CLI (`agy`) today inside Ptyxis, GNOME Terminal, or VS Code, while wanting flexibility to use other coding agents later.

## Decision
Define a `DestinationAdapter` interface in `src/utter/destinations/`:
- **`ClipboardDestination` (default / zero-permission fallback):** `wl-copy` (optionally also `--primary`) with `Gdk.Clipboard` fallback.
- **`AutoPasteDestination` (Phase 5 — GNOME `RemoteDesktop` portal):** copies to clipboard (and primary for universal `Shift+Insert`), hides UTTER so focus returns to the already-open `agy` / terminal / GUI window, and injects the configured paste chord (`Shift+Insert`, `Ctrl+Shift+V`, or `Ctrl+V`) via `org.freedesktop.portal.RemoteDesktop.NotifyKeyboardKeycode` with `persist_mode=2` restore token. **Never presses Enter** (SRS-TXT-06).
- **`TmuxDestination` (Phase 5):** discovers active `tmux` panes and delivers confirmed text via bracketed `tmux load-buffer` + `tmux paste-buffer -p` (safe for multi-line prompts, **never presses Enter**).
- Every handoff requires explicit user confirmation (`Ctrl+Enter` / primary action pill) in Review, where a compact destination chip allows switching on the fly.

## Consequences
- Zero brittle terminal-injection hacks in v0.1.
- Clean extensibility for `agy`, Gemini CLI, or future agents.
