#!/usr/bin/env python3
"""Interactive GStreamer + PipeWire voice sample recorder for UTTER Phase 1 benchmarks.

Run with the UI environment (which inherits system PyGObject/GStreamer):
    .venv/bin/python bench/record_samples.py
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH_BYTES = 2  # S16LE

ROOT_DIR = Path(__file__).resolve().parent.parent
PROMPTS_PATH = ROOT_DIR / "bench" / "prompts.json"
SAMPLES_DIR = ROOT_DIR / "bench" / "samples"
MANIFEST_PATH = SAMPLES_DIR / "manifest.json"


@dataclass(slots=True)
class MicDevice:
    display_name: str
    node_name: str | None


def list_microphones() -> list[MicDevice]:
    """Enumerate available PipeWire/GStreamer Audio/Source input devices."""
    monitor = Gst.DeviceMonitor()
    monitor.add_filter("Audio/Source", None)
    monitor.start()
    devices: list[MicDevice] = [MicDevice(display_name="System Default Microphone", node_name=None)]
    try:
        for dev in monitor.get_devices():
            props = dev.get_properties()
            node_name = props.get_string("node.name") if props else None
            devices.append(MicDevice(display_name=dev.get_display_name(), node_name=node_name))
    finally:
        monitor.stop()
    return devices


def choose_microphone(devices: list[MicDevice], requested: str | None) -> MicDevice:
    if requested is not None:
        for dev in devices:
            if dev.node_name == requested or dev.display_name == requested:
                return dev
        print(f"Warning: microphone '{requested}' not found; using system default.")
        return devices[0]

    print("\nAvailable microphones:")
    for idx, dev in enumerate(devices):
        suffix = f" ({dev.node_name})" if dev.node_name else ""
        print(f"  [{idx}] {dev.display_name}{suffix}")
    while True:
        raw = input("Choose microphone index [0]: ").strip()
        if raw == "":
            return devices[0]
        if raw.isdigit() and 0 <= int(raw) < len(devices):
            return devices[int(raw)]
        print("Invalid selection, try again.")


def record_clip(node_name: str | None) -> bytes:
    """Record 16 kHz S16LE mono PCM until the user presses Enter."""
    target_prop = f' target-object="{node_name}"' if node_name else ""
    pipeline_desc = (
        f"pipewiresrc{target_prop} ! audioconvert ! audioresample ! "
        f"audio/x-raw,format=S16LE,channels={CHANNELS},rate={SAMPLE_RATE} ! "
        "level name=lvl interval=100000000 post-messages=true ! "
        "appsink name=sink emit-signals=true sync=false drop=false"
    )
    pipeline = Gst.parse_launch(pipeline_desc)
    sink = pipeline.get_by_name("sink")
    bus = pipeline.get_bus()

    pcm = bytearray()
    pcm_lock = threading.Lock()
    stop_event = threading.Event()
    latest_db = [-60.0]

    def on_new_sample(appsink: Any) -> Any:
        sample = appsink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        buf = sample.get_buffer()
        ok, map_info = buf.map(Gst.MapFlags.READ)
        if ok:
            try:
                with pcm_lock:
                    pcm.extend(map_info.data)
            finally:
                buf.unmap(map_info)
        return Gst.FlowReturn.OK

    sink.connect("new-sample", on_new_sample)

    def wait_for_enter() -> None:
        input()
        stop_event.set()

    ret = pipeline.set_state(Gst.State.PLAYING)
    if ret == Gst.StateChangeReturn.FAILURE:
        pipeline.set_state(Gst.State.NULL)
        raise RuntimeError("Failed to start GStreamer recording pipeline (check mic permissions).")

    start_time = time.monotonic()
    input_thread = threading.Thread(target=wait_for_enter, daemon=True)
    input_thread.start()

    try:
        while not stop_event.is_set():
            msg = bus.timed_pop(50 * Gst.MSECOND)
            if msg is not None:
                if msg.type == Gst.MessageType.ELEMENT:
                    struct = msg.get_structure()
                    if struct and struct.get_name() == "level":
                        rms = struct.get_value("rms")
                        if rms:
                            latest_db[0] = float(rms[0])
                elif msg.type == Gst.MessageType.ERROR:
                    err, dbg = msg.parse_error()
                    raise RuntimeError(f"GStreamer error: {err} ({dbg})")

            elapsed = time.monotonic() - start_time
            norm = max(0.0, min(1.0, (latest_db[0] + 60.0) / 55.0))
            bars = round(norm * 24)
            meter = "#" * bars + "-" * (24 - bars)
            sys.stdout.write(
                f"\r  ● REC  {elapsed:5.1f}s  [{meter}] {latest_db[0]:5.1f} dB  (Enter to stop)"
            )
            sys.stdout.flush()
    finally:
        pipeline.set_state(Gst.State.NULL)
        sys.stdout.write("\n")
        sys.stdout.flush()

    with pcm_lock:
        return bytes(pcm)


def pcm_stats(pcm: bytes) -> tuple[float, float]:
    """Return (duration_seconds, rms_dbfs) for S16LE mono 16 kHz PCM."""
    num_samples = len(pcm) // SAMPLE_WIDTH_BYTES
    if num_samples == 0:
        return 0.0, -99.0
    duration = num_samples / float(SAMPLE_RATE)
    import array

    samples = array.array("h")
    samples.frombytes(pcm[: num_samples * 2])
    mean_sq = sum(s * s for s in samples) / float(num_samples)
    rms = math.sqrt(mean_sq) / 32768.0
    dbfs = 20.0 * math.log10(rms) if rms > 1e-9 else -99.0
    return duration, dbfs


def save_wav(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH_BYTES)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)


def load_manifest() -> dict[str, Any]:
    if MANIFEST_PATH.exists():
        return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    return {"microphone": "", "samples": []}


def save_manifest(manifest: dict[str, Any]) -> None:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Record UTTER Phase 1 benchmark voice samples.")
    parser.add_argument("--mic", default=None, help="PipeWire node.name or display name.")
    parser.add_argument("--only", nargs="*", default=None, help="Specific prompt IDs (e.g. S01).")
    parser.add_argument("--overwrite", action="store_true", help="Re-record existing clips.")
    parser.add_argument("--list-mics", action="store_true", help="List microphones and exit.")
    args = parser.parse_args()

    Gst.init(None)
    devices = list_microphones()
    if args.list_mics:
        for idx, dev in enumerate(devices):
            print(f"[{idx}] {dev.display_name} | {dev.node_name or 'default'}")
        return 0

    prompts: list[dict[str, Any]] = json.loads(PROMPTS_PATH.read_text(encoding="utf-8"))
    if args.only:
        wanted = set(args.only)
        prompts = [p for p in prompts if p["id"] in wanted]

    mic = choose_microphone(devices, args.mic)
    manifest = load_manifest()
    manifest["microphone"] = mic.display_name
    existing_by_id: dict[str, dict[str, Any]] = {
        s["id"]: s for s in manifest.get("samples", []) if "id" in s
    }

    print(f"\nUsing microphone: {mic.display_name}")
    print(f"Saving clips to:  {SAMPLES_DIR}\n")

    for prompt in prompts:
        pid = prompt["id"]
        wav_path = SAMPLES_DIR / f"{pid}.wav"
        if pid in existing_by_id and wav_path.exists() and not args.overwrite:
            print(f"[{pid}] Already recorded ({wav_path.name}) — skipping (use --overwrite).")
            continue

        print("=" * 72)
        print(f"Prompt {pid}  ({prompt['category']} · target {prompt['target_seconds']})")
        print("-" * 72)
        print(prompt["reference"])
        print("-" * 72)

        while True:
            cmd = input("Press Enter to START recording (or 's' to skip, 'q' to quit): ").strip()
            if cmd.lower() == "q":
                save_manifest(manifest)
                return 0
            if cmd.lower() == "s":
                break

            pcm = record_clip(mic.node_name)
            dur, dbfs = pcm_stats(pcm)
            print(f"  Captured {dur:.2f}s  (avg RMS {dbfs:.1f} dBFS)")
            if dur < 0.5 or dbfs < -55.0:
                print("  Warning: clip looks very short or nearly silent.")

            choice = input("  [k]eep (default) / [r]e-record / [s]kip / [q]uit: ").strip().lower()
            if choice == "r":
                continue
            if choice == "q":
                save_manifest(manifest)
                return 0
            if choice == "s":
                break

            save_wav(wav_path, pcm)
            ref_text = prompt["reference"]
            if prompt["category"] == "long_free_speech":
                print("  Note: edit 'reference' for L03 in bench/samples/manifest.json later.")
                ref_text = ""

            existing_by_id[pid] = {
                "id": pid,
                "category": prompt["category"],
                "wav": wav_path.name,
                "duration_s": round(dur, 2),
                "rms_dbfs": round(dbfs, 1),
                "reference": ref_text,
                "tech_terms": prompt.get("tech_terms", []),
            }
            manifest["samples"] = [
                existing_by_id[p["id"]] for p in prompts if p["id"] in existing_by_id
            ] + [v for k, v in existing_by_id.items() if k not in {p["id"] for p in prompts}]
            save_manifest(manifest)
            print(f"  Saved {wav_path.name} ✓\n")
            break

    print(f"Done! Manifest saved to {MANIFEST_PATH}")
    print("Next step: engine/.venv/bin/python bench/run_benchmark.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
