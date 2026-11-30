---
name: "UTTER — GNOME Adwaita Dark"
description: "Calm, native Linux GNOME / libadwaita dark design system for UTTER (Speak. Transcribe. Create.), a lightweight, local-first desktop voice-to-text application."
---

## Overview

UTTER is a quiet, minimal, native Linux GNOME (libadwaita) desktop voice-to-text application that converts spoken instructions into editable text, making it easier to communicate with coding agents and other desktop tools. The interface prioritizes calm readability and focused utility: a deep charcoal canvas, subtle tonal card separation without gradients, crisp Inter typography paired with JetBrains Mono for technical precision, and a single warm amber accent reserved strictly for active recording and the primary stop action.

## Brand Identity & App Logo

- **Mark:** Minimal stylized **"U"** formed from vertical rounded soundwave pill bars — directly echoing UTTER's 48-bar live waveform.
- **Palette:** Deep charcoal (`#1E1E22`) GNOME HIG rounded squircle with a subtle `1 px` `#36363E` rim and warm amber (`#F5A524`) vertical pill bars.
- **Asset paths:**
  - Full-color scalable icon: `data/icons/dev.utter.Utter.svg` (installed to `~/.local/share/icons/hicolor/scalable/apps/dev.utter.Utter.svg`)
  - Symbolic monochrome icon: `data/icons/dev.utter.Utter-symbolic.svg`
  - Desktop entry: `data/dev.utter.Utter.desktop` (installed to `~/.local/share/applications/dev.utter.Utter.desktop` with `StartupWMClass=dev.utter.Utter`)
- **Placements:**
  1. **GNOME Dock / Taskbar & App Grid** (via `APP_ID=dev.utter.Utter` + `.desktop` + hicolor icon theme).
  2. **Idle screen hero mark** (replacing the generic system microphone icon above the shortcut hint).

## Colors

The palette is strictly dark-mode native, anchored by GNOME's cool charcoal surfaces and a single warm amber accent (`#F5A524`) used exclusively to signal active listening and the primary recording control.

- **Surfaces:** `#1E1E22` window ground, `#2A2A30` elevated transcription card, `#34343C` subtle interactive hover surface.
- **Text:** `#F2F2F5` primary text for committed sentences, `#C8C8D0` slightly dimmed text for the active live transcription chunk, and `#9A9AA5` secondary text for timers, shortcuts, and muted labels.
- **Amber Accent:** `#F5A524` reserved exclusively for the pulsing listening indicator, audio-level waveform bars, and the primary Stop pill button, paired with `#2A1800` high-contrast dark text/icons.

```yaml
colors:
  surface: "#1E1E22"
  on-surface: "#F2F2F5"
  surface-container: "#2A2A30"
  on-surface-container: "#F2F2F5"
  surface-container-high: "#34343C"
  on-surface-variant: "#9A9AA5"
  on-surface-live: "#C8C8D0"
  outline-variant: "#36363E"
  amber: "#F5A524"
  on-amber: "#2A1800"
  amber-hover: "#FFB957"
  error: "#E5484D"
  error-surface: "#3C2529"
```

## Typography

**Inter** serves as the UI and transcription typeface to match GNOME's Adwaita Sans, while **JetBrains Mono** handles elapsed timers, technical identifiers, and keyboard shortcut hints. Transcription body copy is set at 16 px with a 1.5 line-height (24 px) for effortless scanning during speech.

```yaml
typography:
  headline-sm:
    fontFamily: "Inter"
    fontSize: 15px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0.02em
  body-lg:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-md:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0px
  label-md:
    fontFamily: "Inter"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0px
  label-sm:
    fontFamily: "Inter"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0px
  mono-sm:
    fontFamily: "JetBrains Mono"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0px
```

## Layout & Spacing

The application lives inside a compact, single vertical card window (480 px × 560 px) with a flat libadwaita header bar and no extra window chrome. Generous spacing follows a 6 px base rhythm (12 px, 18 px, 24 px) so the header, status row, waveform, transcription panel, and bottom action bar breathe cleanly without visual clutter.

```yaml
spacing:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 18px
  xl: 24px
```

## Elevation & Depth

Hierarchy relies on tonal surface stepping (`#1E1E22` window ground → `#2A2A30` transcription card) and soft, subtle shadows only. No gradients, no neon glows, and no heavy borders are used; a barely-there 1 px hairline (`#36363E`) defines the outer window edge in native GNOME style.

## Shapes

The outer window uses 12 px rounded corners (`md`), matching libadwaita window geometry. Internal cards use 12 px corners, header icon buttons and primary action buttons are full pills (`9999px`), and waveform bars are slim vertical pills.

```yaml
rounded:
  sm: 6px
  DEFAULT: 10px
  md: 12px
  lg: 16px
  full: 9999px
```

## Motion & Micro-interaction

Motion is quiet and purposeful. Interactive button hovers transition in 120 ms with `ease-out`. During active recording, only the small status dot pulses gently and the audio-level bars respond to voice amplitude; no decorative looping animations appear elsewhere.

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 200ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
```

## Voice & Content Strategy

Copy is concise, technical, and calm—never promotional or chatty. Status labels use sentence case with an ellipsis for ongoing states (`Listening…`), controls use clear single-word or short verb-noun labels (`Stop`, `Cancel`), and keyboard shortcuts are shown in muted, scannable pairs (`Toggle mode · Super+Alt+Space`).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
