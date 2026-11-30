# ADR 0006: Single-Instance Pop-Up Window Lifecycle

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
UTTER must open in ≤ 300 ms from a global hotkey without spawning duplicate model instances (SRS-TRN-08) and stay out of the way after text is copied.

## Decision
Implement UTTER as a single-instance `Adw.Application` (`dev.utter.Utter`) that runs quietly in the background (with `hold()`):
- First hotkey press shows/focuses the compact `480 × 560` window and begins recording.
- Second press stops recording and transitions to finalizing/review.
- `Ctrl+Enter` copies the transcript, shows a brief toast, and hides the window back to background.
- `Esc` cancels or hides (no header close `X` button); `Ctrl+Q` quits completely.

## Consequences
- Sub-300 ms activation without reloading GTK or the speech model.
- Prevents duplicate processes and duplicate model memory usage.
