# UTTER Phase 1 — Voice Recording Guide

This guide walks you through recording **10 realistic voice samples** on APHELION so we can benchmark every candidate local speech-to-text model on **your real voice, microphone, accent, and developer vocabulary**.

> **Privacy note:** Recordings stay strictly local in `bench/samples/` (gitignored — never committed or uploaded). You can delete them after Phase 1.

## How to Record

Run the interactive recorder from the project root:

```bash
.venv/bin/python bench/record_samples.py
```

### Tips for Honest Benchmarks
1. **Use the microphone you will actually use day-to-day** (the script lets you pick between your Built-in mic and Bluetooth mic).
2. **Speak naturally** — normal pace, normal pauses, same distance from the mic as when coding. Don't over-enunciate!
3. **Prompts `S01`–`L02`** are scripted developer instructions (3 short, 4 medium, 2 long) containing real tech terms (`uv`, `PyGObject`, `GStreamer`, `pipewiresrc`, `agy`, `APHELION`, `UTTER`, `Wayland`, `D-Bus`).
4. **Prompt `L03`** is **free speech** (1–3 minutes): talk naturally about any coding task with ordinary pauses, just like you dictate to `agy`. After recording `L03`, open `bench/samples/manifest.json` and paste/edit the exact words you actually spoke (or tell me and I'll transcribe a draft for you to correct!).
5. You can pause and resume anytime: `record_samples.py` skips already-recorded clips unless you pass `--overwrite` or `--only S01`.

## After Recording

Once your samples are saved in `bench/samples/`, run (or tell me to run):

```bash
engine/.venv/bin/python bench/run_benchmark.py
```

This tests every candidate engine in **isolated subprocesses** (whole-file + Silero VAD chunked), measures **WER, tech-term accuracy, RTF, stop-to-final latency, peak RAM, CPU load, load time, disk size, and word confidence**, and generates `docs/BENCHMARKS.md`.
