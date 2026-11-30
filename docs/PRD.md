# UTTER --- Product Requirements Document (PRD)

*Speak. Transcribe. Create.*

**Document status:** Draft v0.1\
**Related document:** [VISION.md](VISION.md)

## 1. Product summary

UTTER is a lightweight, local-first desktop voice-to-text application
that converts spoken instructions into editable text, making it easier
to communicate with coding agents and other desktop tools. The initial
release focuses on local microphone capture, local transcription,
transcript review, and copying the result.

The first target is Fedora Linux on APHELION (8 GB RAM, Intel Core
i3-1115G4). Gemini CLI is the first intended destination for the text,
but direct integration is deferred until the transcription prototype is
proven.

## 2. Problem statement

Typing long instructions into command-line coding agents can be slow and
disruptive. Users may dictate elsewhere and manually transfer the text.
UTTER should provide a shorter, controlled workflow within the desktop
environment.

## 3. Goals

1.  Produce useful speech-to-text transcripts from the built-in or
    connected microphone.
2.  Run transcription locally by default.
3.  Provide a clear recording indicator and a simple
    waveform/audio-level display.
4.  Let users inspect and edit text before using it.
5.  Copy the corrected transcript reliably.
6.  Measure model quality and performance on APHELION before selecting a
    default model.
7.  Keep the design extensible for future coding-agent integrations.

## 4. Non-goals for the first prototype

-   Direct Gemini CLI session control or terminal injection.
-   Automatic submission of transcripts to an agent.
-   Text-to-speech output.
-   Wake-word detection or always-listening operation.
-   Full conversational voice assistant.
-   Cloud transcription.
-   Complex transcript management, accounts, synchronization, or remote
    services.

## 5. Target workflow

1.  User opens UTTER.
2.  User chooses or uses the configured recording interaction.
3.  User starts recording.
4.  UI clearly indicates recording and displays audio activity.
5.  User stops recording.
6.  UTTER processes the captured audio locally.
7.  Transcript appears in an editable text area.
8.  User edits if necessary.
9.  User copies the transcript to the clipboard.
10. User pastes it into Gemini CLI or another application.

## 6. Functional requirements

  -----------------------------------------------------------------------
  ID                      Requirement             Priority
  ----------------------- ----------------------- -----------------------
  FR-01                   The application shall   Must
                          request and capture     
                          audio from an available 
                          microphone.             

  FR-02                   The user shall be able  Must
                          to start and stop       
                          recording explicitly.   

  FR-03                   The interface shall     Must
                          clearly distinguish     
                          idle, recording,        
                          processing, success,    
                          and error states.       

  FR-04                   During recording, the   Should
                          interface shall show    
                          audio activity using a  
                          waveform or audio-level 
                          visualization.          

  FR-05                   The application shall   Must
                          transcribe captured     
                          audio using a locally   
                          running                 
                          speech-recognition      
                          engine.                 

  FR-06                   The transcript shall be Must
                          displayed in an         
                          editable text field.    

  FR-07                   The user shall be able  Must
                          to copy the edited      
                          transcript to the       
                          system clipboard.       

  FR-08                   The user shall be able  Must
                          to discard a recording  
                          and its transcript.     

  FR-09                   The application shall   Must
                          provide useful feedback 
                          when microphone access  
                          or transcription fails. 

  FR-10                   The application shall   Should
                          support a configurable  
                          recording interaction:  
                          hold-to-record or       
                          toggle-to-record.       

  FR-11                   The application shall   Should
                          allow the user to       
                          select among available  
                          local model sizes or    
                          profiles during         
                          testing.                

  FR-12                   The application shall   Could
                          expose basic settings   
                          such as microphone,     
                          model, and recording    
                          mode.                   

  FR-13                   The application may     Later
                          later deliver approved  
                          text to Gemini CLI or   
                          another agent.          
  -----------------------------------------------------------------------

## 7. Interaction modes

The product should support two possible recording modes:

### Hold-to-record

-   Recording starts when the configured key/button is pressed.
-   Recording stops when it is released.
-   The UI must make the active recording state obvious.

### Toggle-to-record

-   First activation starts recording.
-   Second activation stops recording.
-   The user must have a visible way to stop recording if the shortcut
    is unavailable.

The mode should be configurable. The prototype may initially implement
the simplest reliable interaction and add the second mode after the
audio pipeline works.

## 8. User interface requirements

The interface should be compact, clean, and functional rather than
decorative.

### Recording view

-   Application identity/name.
-   Recording status.
-   Microphone/audio activity indicator.
-   Start/stop control.
-   Clear indication of the active interaction mode.

### Transcription view

-   Editable transcript area.
-   Copy action.
-   Record again action.
-   Clear/discard action.
-   Processing and error feedback.

### Design direction

A restrained dark interface is acceptable, but visual polish must not
compromise readability, accessibility, or responsiveness. The waveform
is an indicator of microphone activity, not a claim that speech has been
understood.

## 9. Quality requirements and measurable targets

These are initial targets to validate, not guaranteed performance
claims.

-   The application should run on APHELION without requiring a dedicated
    GPU.
-   It should not continuously consume significant CPU while idle.
-   Audio should be retained only as long as needed for transcription
    unless the user explicitly chooses otherwise.
-   A typical short recording should complete without crashing or
    freezing the interface.
-   The interface should remain responsive while transcription runs.
-   Model selection should be based on tests using the user's real
    speech, including ordinary pauses and longer instructions.
-   The user must be able to correct transcription mistakes before
    copying.

## 10. Model evaluation

Test candidate local speech-recognition configurations, beginning with
lightweight options. Candidates may include Whisper-family models in
small variants or optimized runtimes such as whisper.cpp or
faster-whisper.

Evaluate: - Word accuracy on representative recordings. - Handling of
names, technical terms, code vocabulary, and punctuation. - Time to
transcribe relative to recording duration. - Peak RAM use. - CPU load
and effect on desktop responsiveness. - Model download size and startup
time.

Do not assume that the smallest model is automatically best or that a
larger model is usable on APHELION. Record measurements and choose based
on the trade-off.

## 11. Privacy and security requirements

-   Local transcription is the default.
-   No audio should be sent to a remote service in the first prototype.
-   Do not store recordings permanently by default.
-   Do not log microphone audio or full transcripts unnecessarily.
-   Make any future cloud-processing option explicit and opt-in.
-   Do not execute dictated text as a shell command.
-   Do not automatically send a transcript to a coding agent in the
    first prototype.

## 12. Risks and mitigations

  -----------------------------------------------------------------------
  Risk                                Mitigation
  ----------------------------------- -----------------------------------
  Local model is too slow             Benchmark tiny/lightweight
                                      configurations first; consider
                                      optimized inference runtimes.

  Model accuracy is poor for          Use an editable preview and
  technical vocabulary                evaluate with real coding prompts.

  RAM pressure on an 8 GB machine     Measure peak memory; avoid loading
                                      multiple models; release resources
                                      when practical.

  Audio-device differences            Test microphone selection and
                                      provide clear errors.

  Global shortcuts conflict with      Make shortcuts configurable and
  desktop shortcuts                   defer global hotkeys until the core
                                      loop works.

  Direct terminal integration is      Keep it out of the first prototype;
  brittle                             use clipboard as the initial
                                      handoff.
  -----------------------------------------------------------------------

## 13. Release stages

### Prototype 0.1 --- Speech-to-text loop

-   Microphone capture.
-   Start/stop recording.
-   Recording activity visualization.
-   Local transcription.
-   Editable preview.
-   Copy transcript.
-   Basic error handling.
-   Model/performance notes from APHELION testing.

### Prototype 0.2 --- Workflow refinement

-   Configurable hold/toggle mode.
-   Global shortcut, if reliable on Fedora/GNOME.
-   Better settings and microphone selection.
-   Improved status and error handling.

### Prototype 0.3 --- Agent handoff

-   Gemini CLI handoff investigation.
-   Clipboard-first integration.
-   Direct integration only if a reliable, supported method exists.
-   Keep other agents possible through a replaceable destination layer.

## 14. Acceptance criteria for Prototype 0.1

The prototype is accepted when: - A user can record audio from a
microphone. - Recording can be stopped intentionally. - The application
displays a recording activity indicator. - The captured audio is
transcribed locally. - The transcript appears in an editable field. -
The user can copy the edited text. - Errors are visible and
understandable. - Repeated recordings work without restarting the
application. - Basic CPU, RAM, and transcription-time observations are
documented on APHELION.
