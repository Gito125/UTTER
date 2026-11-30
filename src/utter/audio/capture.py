"""GStreamer + PipeWire microphone capture and real-time audio metering (ADR 0003)."""

from __future__ import annotations

import array
import math
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH_BYTES = 2  # S16LE

PcmCallback = Callable[[bytes], None]
LevelCallback = Callable[[float], None]
AudioErrorCallback = Callable[[str, str, str], None]


@dataclass(frozen=True, slots=True)
class AudioDevice:
    """Selectable Linux PipeWire microphone source."""

    display_name: str
    node_name: str  # empty string = system default


class AudioCaptureProtocol(Protocol):
    """Abstract microphone capture interface so UtterController stays pure & testable."""

    @property
    def is_capturing(self) -> bool: ...

    def start(
        self,
        *,
        device_node: str = "",
        on_pcm: PcmCallback,
        on_level: LevelCallback,
        on_error: AudioErrorCallback,
    ) -> None: ...

    def stop(self) -> None: ...


def compute_pcm_rms_dbfs(pcm: bytes) -> float:
    """Return average RMS loudness in dBFS for 16-bit mono S16LE PCM."""
    num_samples = len(pcm) // SAMPLE_WIDTH_BYTES
    if num_samples == 0:
        return -99.0
    samples = array.array("h")
    samples.frombytes(pcm[: num_samples * SAMPLE_WIDTH_BYTES])
    mean_sq = sum(s * s for s in samples) / float(num_samples)
    rms = math.sqrt(mean_sq) / 32768.0
    return 20.0 * math.log10(rms) if rms > 1e-9 else -99.0


def list_microphones() -> list[AudioDevice]:
    """Enumerate available PipeWire Audio/Source devices via GStreamer."""
    devices: list[AudioDevice] = [AudioDevice(display_name="System Default", node_name="")]
    try:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        Gst.init(None)
        monitor = Gst.DeviceMonitor()
        monitor.add_filter("Audio/Source", None)
        monitor.start()
        try:
            for dev in monitor.get_devices():
                props = dev.get_properties()
                node = props.get_string("node.name") if props else ""
                if node:
                    devices.append(AudioDevice(display_name=dev.get_display_name(), node_name=node))
        finally:
            monitor.stop()
    except Exception:
        pass
    return devices


class GStreamerAudioCapture:
    """Non-blocking GStreamer `pipewiresrc` audio capture with RMS level emission."""

    def __init__(self, *, dispatch: Callable[[Callable[[], None]], None] | None = None) -> None:
        self._dispatch = dispatch or (lambda fn: fn())
        self._pipeline: Any | None = None
        self._bus_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._capturing = False

    @property
    def is_capturing(self) -> bool:
        return self._capturing

    def start(
        self,
        *,
        device_node: str = "",
        on_pcm: PcmCallback,
        on_level: LevelCallback,
        on_error: AudioErrorCallback,
    ) -> None:
        with self._lock:
            if self._capturing:
                self._stop_locked()

            try:
                import gi

                gi.require_version("Gst", "1.0")
                from gi.repository import Gst

                Gst.init(None)
            except Exception as exc:
                on_error("audio_init_failed", "Audio system unavailable", str(exc))
                return

            escaped_node = device_node.replace('"', "")
            target_prop = f' target-object="{escaped_node}"' if escaped_node else ""
            pipeline_desc = (
                f"pipewiresrc{target_prop} ! audioconvert ! audioresample ! "
                f"audio/x-raw,format=S16LE,channels={CHANNELS},rate={SAMPLE_RATE} ! "
                "level name=lvl interval=50000000 post-messages=true ! "
                "appsink name=sink emit-signals=true sync=false drop=false"
            )
            try:
                pipeline = Gst.parse_launch(pipeline_desc)
            except Exception as exc:
                on_error("audio_init_failed", "Failed to initialize microphone pipeline", str(exc))
                return

            sink = pipeline.get_by_name("sink")
            if sink is None:
                pipeline.set_state(Gst.State.NULL)
                on_error("audio_init_failed", "Audio sink unavailable", "Missing GStreamer appsink")
                return

            def on_new_sample(appsink: Any) -> Any:
                sample = appsink.emit("pull-sample")
                if sample is None:
                    return Gst.FlowReturn.OK
                buf = sample.get_buffer()
                ok, map_info = buf.map(Gst.MapFlags.READ)
                if ok:
                    try:
                        chunk = bytes(map_info.data)
                    finally:
                        buf.unmap(map_info)
                    if chunk:
                        on_pcm(chunk)
                return Gst.FlowReturn.OK

            sink.connect("new-sample", on_new_sample)

            ret = pipeline.set_state(Gst.State.PLAYING)
            if ret == Gst.StateChangeReturn.FAILURE:
                pipeline.set_state(Gst.State.NULL)
                on_error(
                    "mic_unavailable",
                    "Microphone is busy or unavailable",
                    "Another app may be using it. Check Settings → Sound, then try again.",
                )
                return

            self._pipeline = pipeline
            self._stop_event.clear()
            self._capturing = True

            bus = pipeline.get_bus()
            self._bus_thread = threading.Thread(
                target=self._poll_bus,
                args=(Gst, bus, on_level, on_error),
                name="utter-gst-bus",
                daemon=True,
            )
            self._bus_thread.start()

    def _poll_bus(
        self,
        gst: Any,
        bus: Any,
        on_level: LevelCallback,
        on_error: AudioErrorCallback,
    ) -> None:
        while not self._stop_event.is_set():
            msg = bus.timed_pop(40 * gst.MSECOND)
            if msg is None:
                continue
            if msg.type == gst.MessageType.ELEMENT:
                struct = msg.get_structure()
                if struct and struct.get_name() == "level":
                    rms_vals = struct.get_value("rms")
                    if rms_vals:
                        db = float(rms_vals[0])
                        norm = max(0.0, min(1.0, (db + 55.0) / 48.0))
                        self._dispatch(lambda n=norm: on_level(n))  # type: ignore[misc]
            elif msg.type == gst.MessageType.ERROR:
                err, _dbg = msg.parse_error()
                detail = str(err)
                self._stop_event.set()
                self._dispatch(
                    lambda d=detail: on_error(  # type: ignore[misc]
                        "mic_unavailable",
                        "Microphone is busy or unavailable",
                        f"Check Settings → Sound, then try again. ({d})",
                    )
                )
                break

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        self._stop_event.set()
        self._capturing = False
        if self._pipeline is not None:
            try:
                import gi

                gi.require_version("Gst", "1.0")
                from gi.repository import Gst

                self._pipeline.set_state(Gst.State.NULL)
            except Exception:
                pass
            self._pipeline = None
