# UTTER --- Software Requirements Specification (SRS)

*Speak. Transcribe. Create.*

**Document status:** Draft v0.1\
**Related documents:** [VISION.md](VISION.md), [PRD.md](PRD.md)

## 1. Purpose

This document defines the software behavior and quality constraints for
the first UTTER prototype. It is intended to guide
implementation and testing by a coding agent or developer.

The system converts microphone audio into editable text using a local
speech-recognition engine. The first version does not communicate
directly with Gemini CLI.

## 2. System context

### 2.1 Operating environment

Initial deployment target: - Operating system: Fedora Linux (APHELION
currently runs Fedora). - Desktop: GNOME. - Hardware: Intel Core
i3-1115G4, 8 GB RAM, 256 GB NVMe. - GPU: Integrated Intel graphics; CPU
inference must be supported. - Network: Internet may be used to obtain
dependencies and model files, but recording transcription must work
offline after setup.

The implementation must verify the actual installed Fedora and Python
versions rather than assuming them.

### 2.2 System boundary

Included: - Desktop user interface. - Microphone capture. - Audio
buffering and validation. - Local speech-to-text engine. - Transcript
editing and clipboard copy. - Basic configuration and error reporting.

Excluded from the first prototype: - Gemini CLI process control. -
Arbitrary terminal input injection. - Cloud transcription. - Speech
synthesis. - Always-on listening and wake-word detection.

## 3. High-level design constraints

The implementation should separate the user interface from audio capture
and transcription logic. The UI must not freeze while audio is being
processed.

A reasonable logical separation is:

1.  **Presentation layer:** Recording controls, status, waveform/audio
    level, transcript editor.
2.  **Audio capture layer:** Microphone selection, recording lifecycle,
    audio buffering.
3.  **Transcription layer:** Model loading, inference, result
    normalization, cleanup.
4.  **Application/controller layer:** Coordinates state transitions and
    passes data between components.
5.  **System integration layer:** Clipboard and, in a later release,
    global shortcuts and agent handoff.

These are logical responsibilities, not a requirement to use separate
services or processes.

## 4. Functional requirements

### 4.1 Application lifecycle

-   SRS-APP-01: The application shall launch into an idle state.
-   SRS-APP-02: The application shall provide a visible way to start
    recording.
-   SRS-APP-03: The application shall allow recording to be stopped or
    cancelled.
-   SRS-APP-04: The application shall not begin microphone capture
    without an explicit user action.
-   SRS-APP-05: The application shall release audio resources when
    recording ends or the application closes.

### 4.2 Audio capture

-   SRS-AUD-01: The application shall capture audio from an available
    input device.
-   SRS-AUD-02: The application shall handle microphone
    permission/device errors without crashing.
-   SRS-AUD-03: The application shall retain captured audio in memory or
    temporary storage only as needed for transcription.
-   SRS-AUD-04: The application shall validate that the recording
    contains usable audio before invoking transcription.
-   SRS-AUD-05: The application shall handle empty, extremely short, or
    failed recordings gracefully.
-   SRS-AUD-06: The audio pipeline shall use a format supported by the
    selected transcription engine, converting sample rate/channels when
    required.

### 4.3 Recording visualization

-   SRS-VIS-01: While recording, the UI shall display a clear recording
    state.
-   SRS-VIS-02: The UI should display a waveform or audio-level meter
    derived from captured audio.
-   SRS-VIS-03: The visualization shall not block the audio capture
    loop.
-   SRS-VIS-04: The UI shall return to a non-recording state after stop
    or cancellation.

### 4.4 Transcription

-   SRS-TRN-01: The application shall invoke a local speech-recognition
    engine.
-   SRS-TRN-02: The application shall not require an internet connection
    to transcribe after the required model and dependencies have been
    installed.
-   SRS-TRN-03: The application shall expose transcription progress or a
    processing state.
-   SRS-TRN-04: The transcription operation shall not block UI
    interaction.
-   SRS-TRN-05: The application shall return recognized text or a
    user-readable error.
-   SRS-TRN-06: The transcription engine shall be replaceable without
    rewriting the presentation layer.
-   SRS-TRN-07: Model size/runtime selection shall be configurable
    during evaluation or documented as an implementation setting.
-   SRS-TRN-08: The application shall avoid loading duplicate model
    instances unnecessarily.

### 4.5 Transcript review and handoff

-   SRS-TXT-01: On successful transcription, the application shall
    display the recognized text.
-   SRS-TXT-02: The transcript shall be editable before handoff.
-   SRS-TXT-03: The user shall be able to copy the current edited
    transcript to the system clipboard.
-   SRS-TXT-04: The application shall provide a visible success or
    failure indication for the copy action.
-   SRS-TXT-05: The user shall be able to clear the transcript and
    record again.
-   SRS-TXT-06: The application shall not automatically execute, submit,
    or transmit dictated text.

### 4.6 Recording interaction modes

-   SRS-MOD-01: The design shall accommodate hold-to-record and
    toggle-to-record modes.
-   SRS-MOD-02: In hold mode, recording shall stop when the activation
    control is released.
-   SRS-MOD-03: In toggle mode, one activation shall start recording and
    a subsequent activation shall stop it.
-   SRS-MOD-04: The active mode shall be visible or discoverable to the
    user.
-   SRS-MOD-05: A visible stop control shall remain available as a
    fallback.
-   SRS-MOD-06: If global keyboard shortcuts are not reliable in the
    initial environment, the first prototype may use in-window controls
    and defer global shortcut support.

## 5. State model

The application should use explicit states. Suggested states:

  -------------------------------------------------------------------------
  State                   Meaning                 Expected user-facing
                                                  behavior
  ----------------------- ----------------------- -------------------------
  IDLE                    No active recording or  Show start control
                          transcription           

  RECORDING               Microphone capture is   Show recording indicator
                          active                  and live audio activity

  PROCESSING              Audio is being          Show progress/processing
                          transcribed             feedback; prevent
                                                  duplicate submissions

  REVIEW                  Transcript is ready     Show editable text and
                                                  copy/clear/record-again
                                                  actions

  ERROR                   An operation failed     Explain the failure and
                                                  provide a recovery action
  -------------------------------------------------------------------------

Expected transitions:

-   IDLE → RECORDING: User starts recording.
-   RECORDING → PROCESSING: User stops recording and audio is valid.
-   RECORDING → IDLE: User cancels or recording is unusable.
-   PROCESSING → REVIEW: Transcription succeeds.
-   PROCESSING → ERROR: Transcription fails.
-   ERROR → IDLE: User dismisses or retries.
-   REVIEW → IDLE: User clears the result or starts a new recording.

The implementation may refine these states, but it must avoid ambiguous
or contradictory UI states.

## 6. Data requirements

### 6.1 Audio data

-   Audio is transient input to the transcription pipeline.
-   The prototype should not maintain a permanent recording library.
-   Temporary audio files, if required by the chosen engine, must be
    created in a controlled temporary location and removed after
    processing where practical.

### 6.2 Transcript data

-   Transcript text remains available for editing while the review view
    is open.
-   No account or remote database is required.
-   Persistent history is out of scope for the first prototype.

### 6.3 Settings

Potential local settings: - Selected microphone. - Recording interaction
mode. - Selected model/profile. - Optional language preference. -
Shortcut configuration when global shortcuts are implemented.

Settings storage should use an appropriate per-user application
configuration location on Linux. Do not store secrets because the first
prototype requires no API keys.

## 7. External interface requirements

### 7.1 Microphone

The application shall use a supported Linux audio capture
interface/library and report unavailable or inaccessible input devices
clearly.

### 7.2 Local transcription engine

The transcription engine shall accept captured audio in a supported
format and return recognized text or a structured error. The engine
adapter should hide runtime-specific details from the rest of the
application.

Candidate technologies may include Whisper-family models and optimized
CPU runtimes. The implementation agent must compare practical options
rather than assuming one is best.

### 7.3 Clipboard

The application shall copy edited transcript text to the desktop
clipboard using a method compatible with the active Fedora desktop
session. Clipboard behavior must be tested under the actual
Wayland/GNOME environment.

### 7.4 Future coding-agent integration

The architecture should leave room for a destination/agent adapter. No
direct Gemini CLI integration is required for this SRS version. Any
future integration must use a reliable supported interface and must
preserve user confirmation before sending.

## 8. Non-functional requirements

### 8.1 Performance

-   The application should remain responsive during recording and
    transcription.
-   Audio capture must not depend on UI repaint timing.
-   Model loading and inference should occur outside the UI's main event
    loop.
-   Measure model load time, transcription duration, peak memory, and
    CPU impact on APHELION.
-   Avoid running inference continuously while idle.

### 8.2 Reliability

-   Repeated record/transcribe cycles should work in one application
    session.
-   Errors should not leave the microphone locked or the UI stuck in
    RECORDING/PROCESSING.
-   Cleanup should run on normal stop, cancellation, and recoverable
    failure.

### 8.3 Privacy

-   Local inference is mandatory for the first prototype.
-   No audio or transcript upload is permitted in the first prototype.
-   No always-listening behavior.
-   No permanent audio retention by default.

### 8.4 Usability

-   Recording state and controls must be obvious.
-   The user must be able to review and edit text.
-   Errors must be understandable and actionable.
-   The interface should remain compact and visually clear.

### 8.5 Maintainability

-   Keep audio capture, transcription, UI, and system integration
    responsibilities separated.
-   Avoid hard-coding the application to Gemini CLI.
-   Document setup, model installation, execution, and troubleshooting.
-   Include tests for state transitions and non-hardware-dependent
    logic.

## 9. Error handling requirements

The application should handle at least: - No microphone detected. -
Microphone access denied or device busy. - Audio capture initialization
failure. - Empty or silent recording. - Unsupported/corrupt audio
input. - Model missing or not downloaded. - Insufficient memory or model
initialization failure. - Transcription runtime failure. - Clipboard
integration failure. - User cancellation during recording or processing,
where supported.

Errors should be logged locally without recording sensitive audio or
unnecessarily dumping transcript content.

## 10. Testing requirements

### 10.1 Functional tests

-   Start and stop a recording.
-   Cancel a recording.
-   Record silence.
-   Record a short phrase.
-   Record a longer instruction with pauses.
-   Transcribe and edit the result.
-   Copy edited text.
-   Clear and repeat the workflow.
-   Simulate unavailable microphone/model errors where practical.

### 10.2 Performance tests on APHELION

For each candidate model/runtime, record: - Model identifier and
quantization, if applicable. - Model disk size. - Model load time. -
Recording duration. - Transcription duration. - Peak RAM usage. -
Approximate CPU utilization. - Subjective responsiveness of the
desktop. - Transcript quality and notable errors.

Use the same sample recordings when comparing models. Include technical
vocabulary and ordinary conversational speech.

### 10.3 Acceptance tests

The first prototype is ready for review when: 1. The user can explicitly
start and stop microphone recording. 2. A recording indicator and audio
activity visualization work. 3. A local model transcribes the recording
without a network connection. 4. The UI stays responsive during
inference. 5. The result is editable. 6. The edited result can be
copied. 7. Errors are presented clearly and do not prevent a later
retry. 8. Repeated use does not leave audio devices or model resources
in a broken state. 9. A short performance report is recorded for
APHELION.

## 11. Open implementation decisions

The implementation agent should investigate and document these choices
before committing to a stack:

-   Desktop UI framework best suited to a compact Fedora/ GNOME utility.
-   Whether a browser-based UI is justified or whether a native Python
    desktop UI is simpler for the first prototype.
-   Audio capture library and supported sample formats.
-   Local transcription runtime and model candidates.
-   Whether the model should remain loaded between recordings or be
    unloaded to save memory.
-   Best clipboard integration method for Wayland.
-   How global shortcuts can be registered reliably under GNOME/Wayland.

Prefer the least complex implementation that satisfies the requirements.
Do not add a web server, database, cloud API, or agent framework unless
a concrete requirement justifies it.

## 12. Definition of done

Prototype 0.1 is done when all acceptance tests pass on APHELION, setup
instructions are documented, and the chosen transcription configuration
is supported by actual accuracy and resource measurements.
