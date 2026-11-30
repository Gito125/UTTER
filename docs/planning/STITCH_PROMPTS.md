# UTTER: Two Google Stitch design concepts

**How to use:** in Stitch, choose **Web / Desktop** mode. Paste a concept's **Main prompt** first, then send its **follow-up prompts** one at a time to generate the remaining screens. Then do the same for the other concept in a new project.

> [!NOTE]
> Both prompts stay within what **GTK4 on GNOME** can actually build: solid or gradient fills, rounded corners, shadows inside the window, a custom-drawn waveform, and animations. Neither uses frosted-glass or background blur, or a window floating over the desktop, because GNOME can't do those for normal apps.

---

## Concept A: "Quiet UTTER" (calm, native, content-first)

**Idea:** it looks like an official GNOME app, as if it shipped with Fedora. Calm and nearly invisible. Your words are the focus. A single warm amber accent marks "UTTER is listening".

### Main prompt (paste first)

```
Design a compact desktop utility app called "UTTER" for Linux GNOME (libadwaita style). It is a private, local speech-to-text tool for developers: the user presses a global hotkey, speaks, watches their words appear live, edits them, then copies the text into a coding agent in the terminal.

Window: a single vertical card, 480 px wide × 560 px tall, 12 px rounded corners, dark mode. Follow GNOME / libadwaita design language exactly: flat header bar with the title "UTTER" centered in small semibold text, a round icon button on the left (gear for settings) and on the right (clock icon for history). No window chrome other than the header bar.

Visual style: calm, minimal, native, very readable. Background #1E1E22, cards #2A2A30, primary text #F2F2F5, secondary text #9A9AA5, a single warm accent amber #F5A524 used ONLY for the recording state and the primary action. Font: Inter (to match GNOME's Adwaita Sans), monospace for any code: JetBrains Mono. Generous spacing (12/18/24 px), no gradients, soft subtle shadows only.

Screen to design now: the RECORDING state.
- Top area (below header): a status row with a small pulsing amber dot and the label "Listening…", timer "01:42" right-aligned in secondary text.
- A horizontal audio-level visualization: 48 thin vertical rounded bars, centered, heights varying with voice, amber colored, 64 px tall area.
- Main area: a large rounded text panel (#2A2A30) showing live transcription in 16 px Inter, line-height 1.5. Earlier sentences in primary white, the most recent chunk slightly dimmed (#C8C8D0) with a soft blinking caret at the end. Example text: "Okay, so I want you to refactor the audio capture module so that it uses GStreamer with pipewiresrc, and make sure the waveform widget doesn't block the main loop."
- Bottom bar: a large pill-shaped amber "Stop" button with a square stop icon, centered; on the left a small ghost "Cancel" text button; on the right a muted label chip "Toggle mode · Super+Alt+Space".
Keep it quiet, elegant and obviously a GNOME app.
```

### Follow-up prompts (one at a time)

```
Create the IDLE state of the same UTTER window: the waveform area shows a flat row of dim grey bars, the status row says "Ready" with a grey dot and "Model: Parakeet · loaded" in small secondary text. The text panel is empty with a centered hint: a microphone icon and "Press Super+Alt+Space or click Record to start speaking". Bottom: a large amber pill "Record" button with a microphone icon.
```

```
Create the FINALIZING state: recording just stopped. The waveform bars freeze and fade to 30% opacity. Status row: a small spinner and "Finishing last sentence…". The text panel still shows the transcript, with the final sentence shimmering subtly as a loading placeholder. Bottom buttons are disabled except a ghost "Cancel".
```

```
Create the REVIEW state: the waveform area collapses into a thin divider to give the text more room. The text panel becomes an editable text editor with a visible focus ring in amber, the full transcript shown, one misrecognized word ("pipe wire src") underlined with a dotted line as a suggestion. Footer: primary amber button "Copy & Close" with the shortcut hint "Ctrl+Enter", secondary buttons "Record again" (microphone icon) and "Discard" (trash icon, ghost style). Small character/word count in secondary text, left aligned: "68 words".
```

```
Create the COPIED confirmation: same as Review but a libadwaita-style toast at the bottom center reads "Copied — paste with Ctrl+Shift+V" with a checkmark icon, and the window is about to hide.
```

```
Create the ERROR state: a libadwaita-style banner at the top of the content area in muted red (#E5484D at 15% background, red icon) saying "Microphone is busy or unavailable". Below, helpful secondary text: "Another app may be using it. Check Settings → Sound, then try again." Buttons: "Try again" (primary) and "Open Settings" (secondary). The transcript, if any, remains visible and safe below.
```

```
Create the SETTINGS screen as a libadwaita preferences window (480×640) with grouped boxed lists: "Recording" (Microphone dropdown, Mode: Toggle / Hold segmented control, Shortcut row showing "Super+Alt+Space"), "Speech engine" (Engine dropdown "Parakeet 0.6B (local)", Unload model after idle: "10 min"), "Text cleanup" (switches: Remove filler words, Apply my vocabulary, Spoken commands "new line", Spoken punctuation), "My vocabulary" (row that opens a list editor with chips: uv, PyGObject, agy, APHELION, GStreamer), "Privacy" (switch: Keep text history, spin "Last 20", button "Clear history"; note "Audio is never saved").
```

```
Create the HISTORY screen: a list of the last transcripts, each row showing the first line of text, relative time ("12 min ago"), word count, and a copy icon button on the right. A search field at top. Empty state: clock icon with "History is off — turn it on in Settings".
```

---

## Concept B: "UTTER Command Bar" (bold, futuristic, built for keyboard users)

**Idea:** a wide, short **command palette** (like Raycast or Spotlight) built around a glowing **"utter orb"** that reacts to your voice. The transcript uses a terminal-style monospace font, since it's going into a terminal agent anyway. Keyboard hint chips everywhere. It has a strong identity of its own.

### Main prompt (paste first)

```
Design a desktop speech-to-text utility called "UTTER" for developers, shaped like a command palette (similar to Raycast or Spotlight): a wide, short, horizontal bar, 760 px wide, that grows downward when there is text. Dark, bold, futuristic but clean and highly readable. It is used by pressing a global hotkey, speaking instructions for a terminal coding agent, then copying the text.

Visual identity: near-black background #0B0D12, surface #12151D, hairline borders #232838, text #E8ECF5, secondary #7C859C. Signature element: the "utter orb" — a 56 px circular visualizer on the left of the bar with a cyan-to-violet gradient (#22D3EE → #8B5CF6), radial pulsing rings that expand with voice loudness, a soft outer glow drawn inside the window (no background blur, no transparency through the window). Typography: transcript in JetBrains Mono 15 px, UI labels in Inter. Rounded corners 16 px. Subtle 1 px gradient border on the main bar.

Screen to design now: the RECORDING state.
- Main bar (760×96): orb on the left actively glowing and pulsing; next to it, a single line of the latest live transcript in mono text with a blinking block cursor ▍; on the far right, a timer "01:42" and a red-tinted "● REC" chip.
- Below the bar, an expanded transcript panel (760×260, same surface color) showing the previous sentences in mono text, older lines slightly dimmer, newest chunk fading in. Example: "refactor the audio capture module to use GStreamer with pipewiresrc, and make sure the waveform widget never blocks the main loop."
- Bottom strip of keyboard hint chips (small rounded rectangles with key caps): "Super+Alt+Space  Stop", "Esc  Cancel", "⏎  Copy". Chips in #1A1E29 with #7C859C text.
Make it feel like a powerful developer tool: sharp, focused, keyboard-first.
```

### Follow-up prompts (one at a time)

```
Create the IDLE state of the UTTER command bar: only the 760×96 bar is visible. The orb is dim and breathing slowly (static frame: soft violet glow at 40%). Placeholder text in the bar in secondary mono: "Speak an instruction…  (Super+Alt+Space)". On the right, a small engine chip "parakeet-0.6b · local · ready" with a green dot. Hint chips below: "Space  Record", "Ctrl+,  Settings", "Ctrl+H  History".
```

```
Create the FINALIZING state: the orb stops pulsing and turns into a rotating gradient ring (loading). The bar text says "transcribing last segment…" in secondary mono. The transcript panel remains, with the last line shown as an animated shimmer placeholder.
```

```
Create the REVIEW state: the bar's orb becomes a small checkmark inside the gradient ring. The transcript panel becomes an editable code-editor-like area: line numbers in a faint gutter, mono text, a thin cyan caret, one low-confidence phrase highlighted with a subtle violet underline. A footer row with chips: "Ctrl+⏎  Copy & close" (primary, gradient border glow), "R  Record again", "⌫  Discard", and on the right "68 words · 0:42".
```

```
Create the COPIED state: the whole bar border flashes the cyan→violet gradient once, and a compact inline confirmation replaces the footer: "✓ Copied — paste into agy with Ctrl+Shift+V". The panel begins collapsing upward.
```

```
Create the ERROR state: the orb turns a solid muted red with no glow, the bar text reads in mono: "error: microphone busy or unavailable". Below in the panel, a short helpful explanation in Inter: "Another app may be using the mic. Check Settings → Sound." Chips: "⏎  Retry", "Ctrl+,  Settings", "Esc  Dismiss". The previous transcript (if any) stays visible and safe.
```

```
Create the SETTINGS view inside the same command-palette window (760×520): a left sidebar with sections (Recording, Engine, Text cleanup, Vocabulary, Privacy, Shortcuts) and a right content area with dark form rows: microphone selector, mode segmented control "Toggle | Hold", engine dropdown, idle-unload slider "10 min", toggles for filler removal / vocabulary / spoken "new line" / spoken punctuation, vocabulary as editable mono chips (uv, PyGObject, agy, APHELION, GStreamer), privacy toggle "Keep text history (last 20) — audio never saved".
```

```
Create the HISTORY view as a palette list: a search input at the top ("Search transcripts…"), results as rows with mono first-line preview, relative time, word count, and a "⏎ Copy" chip shown on the highlighted row. Keyboard navigation feel, highlighted row with a subtle gradient left border.
```

---

## How to judge them (score each 1–5 in Stitch)

| Criterion | A | B |
|---|---|---|
| I can read my transcript easily, even long ones | | |
| The recording state is unmistakable from across the room | | |
| It feels fast and gets out of my way | | |
| I'd enjoy seeing it 50 times a day | | |
| It fits next to my terminal / agy workflow | | |
| Editing text feels natural | | |

You can **mix them**, for example B's orb and keyboard chips inside A's calm card layout. Tell me which parts you like.
