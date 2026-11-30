# ADR 0003: GStreamer + PipeWire for Microphone Capture

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
UTTER needs reliable Linux microphone capture on Fedora/PipeWire, automatic 16 kHz mono conversion, device enumeration, and live audio-level metering without blocking the GTK event loop.

## Decision
Use **GStreamer 1.28** (`pipewiresrc → audioconvert → audioresample → audio/x-raw,format=S16LE,channels=1,rate=16000 → level → appsink`) via `gi.repository.Gst` in the UI process, holding the active session's PCM buffer in UI RAM.

## Consequences
- Built into Fedora; zero extra audio daemons or compiled Python audio extensions (`pyaudio`/`sounddevice` unnecessary).
- Native PipeWire device switching and accurate real-time RMS/peak levels for the 48-bar waveform.
- Holding session PCM in UI RAM enables crash recovery/retry if `utter-engine` fails mid-session.
