# UTTER --- Product Vision

*Speak. Transcribe. Create.*

**Document status:** Draft v0.1\
**Project name:** UTTER\
**Initial target machine:** APHELION (Fedora Linux, 8 GB RAM, Intel Core
i3-1115G4)

## 1. Vision

UTTER is a lightweight, local-first desktop voice-to-text application
that converts spoken instructions into editable text, making it easier
to communicate with coding agents and other desktop tools.

Its central promise is simple:

> Speak your instructions instead of typing them, review the
> transcription, then send or paste it into the tool you are working
> with.

The first priority is not agent intelligence, automation, or a
complicated assistant. It is **reliable speech-to-text that feels fast,
accurate, and unobtrusive on the user's own computer**.

## 2. The problem

When working with a command-line coding agent, explaining a detailed
task by typing can interrupt the user's flow. A common workaround is to
dictate into another application, copy the resulting text, switch to the
terminal, and paste it into the agent.

That workflow creates friction: - The user has to switch between
applications. - Long instructions take time to type. - Dictation and the
coding agent are disconnected. - The user has little control over where
the dictated text goes.

UTTER aims to reduce that friction with a small desktop
capture-and-review workflow.

## 3. The intended experience

1.  The user invokes UTTER using a configurable keyboard shortcut.
2.  A compact recording interface appears.
3.  The user speaks naturally.
4.  UTTER indicates that audio is being captured.
5.  The user stops recording using the selected interaction mode.
6.  The audio is transcribed into text.
7.  The user reviews and edits the transcription.
8.  The user copies the text. Later versions may send it to a supported
    coding-agent session.

The user must remain in control. Nothing should be sent automatically in
the first version.

## 4. Product principles

-   **Local-first:** Audio transcription should run on the user's
    machine by default.
-   **Privacy:** Do not upload audio or transcription to a cloud service
    without explicit future consent.
-   **Accuracy before integrations:** Make transcription dependable
    before connecting coding agents.
-   **Resource-aware:** Work acceptably on APHELION's 8 GB RAM and
    dual-core Intel CPU.
-   **User control:** Always provide a review/edit step before text
    leaves the application.
-   **Low friction:** Keep the interface compact and the workflow short.
-   **Replaceable components:** Avoid coupling the product permanently
    to one speech model or one coding agent.

## 5. Initial target user

The initial user is a developer using Fedora Linux and command-line
coding agents. The first implementation will be tested on APHELION, an
Intel Core i3-1115G4 machine with 8 GB RAM.

The product should not assume that all users have a GPU or a high-memory
workstation.

## 6. Scope

### First prototype

-   Capture microphone audio.
-   Start and stop recording reliably.
-   Show a clear recording state and a simple audio-level or waveform
    visualization.
-   Transcribe locally.
-   Display editable transcription text.
-   Allow the user to copy the final text.
-   Let the user choose between hold-to-record and toggle-to-record
    interaction modes, if practical for the prototype.
-   Benchmark lightweight model choices on APHELION.

### Later possibilities --- not first-prototype commitments

-   Global keyboard shortcuts.
-   Sending text directly to Gemini CLI.
-   Support for other coding agents and terminals.
-   Transcription history.
-   Multiple speech-recognition engines.
-   Language and transcription settings.
-   Optional cloud transcription providers.
-   Voice commands that control desktop applications.

## 7. What success looks like

The first prototype is successful when the user can record a natural
spoken instruction, receive a useful transcription locally, correct it,
and copy it without needing another dictation service.

Success is measured by: - Transcription quality on the user's real
speech. - Time from stopping the recording to seeing the transcript. -
Stability during repeated recordings. - Memory and CPU usage on
APHELION. - Ease of correcting and copying the result.

## 8. Non-goals

The first prototype is not: - A general-purpose conversational AI
assistant. - A text-to-speech application. - A replacement for Gemini
CLI. - An autonomous agent that executes commands. - A cloud-dependent
transcription service. - A full voice-controlled operating system.

## 9. Guiding decision

Build the smallest useful speech-to-text loop first. Test it with real
usage on APHELION. Let measured accuracy and resource use---not
assumptions---determine the model and implementation choices.
