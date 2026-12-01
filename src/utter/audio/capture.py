"""GStreamer + PipeWire microphone capture, smart device ranking, and fallback (ADR 0003)."""

from __future__ import annotations

import array
import contextlib
import math
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH_BYTES = 2  # S16LE

AUTO_MIC_NODE = ""
SYSTEM_DEFAULT_MIC_NODE = "__system_default__"

PcmCallback = Callable[[bytes], None]
LevelCallback = Callable[[float], None]
AudioErrorCallback = Callable[[str, str, str], None]
AudioNoticeCallback = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class AudioDevice:
    """Selectable Linux PipeWire microphone source."""

    display_name: str
    node_name: str  # "" = Auto (Best Available), "__system_default__" = GNOME System Default
    priority: int = 0
    kind: str = "other"  # auto | system | usb | builtin | bluetooth | other | missing
    is_default: bool = False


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


def is_monitor_or_virtual_source(
    node_name: str,
    display_name: str = "",
    *,
    media_class: str = "",
) -> bool:
    """Return True if a PipeWire source is a speaker monitor, loopback, or dummy node."""
    low_node = node_name.strip().lower()
    low_disp = display_name.strip().lower()
    low_cls = media_class.strip().lower()
    if not low_node:
        return True
    if ".monitor" in low_node or low_node.endswith("_monitor"):
        return True
    if "monitor of " in low_disp or low_disp.startswith("monitor "):
        return True
    if any(tok in low_node for tok in ("auto_null", "dummy", "null_sink", "easyeffects_sink")):
        return True
    return bool(
        low_cls and ("virtual" in low_cls or "stream/" in low_cls or "sink" in low_cls)
    )


def classify_and_score_microphone(
    node_name: str,
    display_name: str,
    *,
    device_bus: str = "",
    form_factor: str = "",
    is_default: bool = False,
) -> tuple[str, int]:
    """Rank real microphones favoring wideband mics over narrowband Bluetooth HFP."""
    low_node = node_name.lower()
    low_disp = display_name.lower()
    low_bus = device_bus.lower()
    low_ff = form_factor.lower()
    default_bonus = 5 if is_default else 0

    if low_bus == "bluetooth" or low_node.startswith("bluez_input") or "bluetooth" in low_disp:
        return "bluetooth", 30 + default_bonus

    if (
        low_bus == "usb"
        or "usb-" in low_node
        or ".usb" in low_node
        or "usb" in low_disp
        or low_ff in ("microphone", "headset")
    ):
        return "usb", 100 + default_bonus

    if (
        low_bus == "pci"
        or low_ff == "internal"
        or low_node.startswith("alsa_input.pci")
        or "built-in" in low_disp
        or "internal" in low_disp
        or "digital microphone" in low_disp
    ):
        return "builtin", 80 + default_bonus

    return "other", 60 + default_bonus


def select_best_microphone(devices: list[AudioDevice]) -> AudioDevice | None:
    """Return the highest-ranked real hardware microphone from `devices`, if any."""
    real = [
        d
        for d in devices
        if d.node_name not in (AUTO_MIC_NODE, SYSTEM_DEFAULT_MIC_NODE)
        and d.kind != "missing"
        and not is_monitor_or_virtual_source(d.node_name, d.display_name)
    ]
    if not real:
        return None
    return max(real, key=lambda d: (d.priority, d.is_default, d.display_name))


def resolve_microphone(
    preferred_node: str,
    devices: list[AudioDevice] | None = None,
) -> tuple[str, str, str | None]:
    """Resolve `preferred_node` to `(effective_node, display_name, fallback_notice)`.

    - `""` (`AUTO_MIC_NODE`): selects the highest-ranked available wideband microphone.
    - `"__system_default__"` (`SYSTEM_DEFAULT_MIC_NODE`): delegates to PipeWire's default.
    - Explicit PipeWire `node.name`: uses that mic if present; otherwise transparently
      falls back to the best available mic (or PipeWire default) with a non-blocking notice.
    """
    available = devices if devices is not None else list_microphones()
    real_devices = [
        d
        for d in available
        if d.node_name not in (AUTO_MIC_NODE, SYSTEM_DEFAULT_MIC_NODE) and d.kind != "missing"
    ]

    if preferred_node == SYSTEM_DEFAULT_MIC_NODE:
        return "", "System Default (GNOME)", None

    if preferred_node == AUTO_MIC_NODE:
        best = select_best_microphone(real_devices)
        if best is not None:
            return best.node_name, best.display_name, None
        return "", "System Default", None

    for dev in real_devices:
        if dev.node_name == preferred_node:
            return dev.node_name, dev.display_name, None

    # Saved/pinned microphone is currently disconnected or renamed — fall back cleanly!
    best = select_best_microphone(real_devices)
    if best is not None:
        return (
            best.node_name,
            best.display_name,
            f"Saved microphone unavailable — using {best.display_name}",
        )
    return (
        "",
        "System Default",
        "Saved microphone unavailable — using System Default",
    )


def list_microphones() -> list[AudioDevice]:
    """Enumerate available real PipeWire Audio/Source devices sorted by quality."""
    header = [
        AudioDevice(display_name="Auto (Best Available)", node_name=AUTO_MIC_NODE, kind="auto"),
        AudioDevice(
            display_name="System Default (GNOME)",
            node_name=SYSTEM_DEFAULT_MIC_NODE,
            kind="system",
        ),
    ]
    real_devices: list[AudioDevice] = []
    seen_nodes: set[str] = set()
    with contextlib.suppress(Exception):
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
                node = (props.get_string("node.name") or "") if props else ""
                if not node or node in seen_nodes:
                    continue
                disp = dev.get_display_name() or node
                media_class = (props.get_string("media.class") or "") if props else ""
                if is_monitor_or_virtual_source(node, disp, media_class=media_class):
                    continue
                device_bus = (props.get_string("device.bus") or "") if props else ""
                form_factor = (props.get_string("device.form-factor") or "") if props else ""
                is_default = False
                if props and props.has_field("is-default"):
                    ok_def, val_def = props.get_boolean("is-default")
                    is_default = bool(ok_def and val_def)
                kind, score = classify_and_score_microphone(
                    node,
                    disp,
                    device_bus=device_bus,
                    form_factor=form_factor,
                    is_default=is_default,
                )
                seen_nodes.add(node)
                real_devices.append(
                    AudioDevice(
                        display_name=disp,
                        node_name=node,
                        priority=score,
                        kind=kind,
                        is_default=is_default,
                    )
                )
        finally:
            monitor.stop()

    real_devices.sort(key=lambda d: (-d.priority, not d.is_default, d.display_name.lower()))
    return header + real_devices


def classify_audio_error(raw_detail: str) -> tuple[str, str]:
    """Convert raw GStreamer/PipeWire error strings into clear user-facing copy."""
    low = raw_detail.lower()
    if "target not found" in low or "no such" in low:
        return (
            "Selected microphone unavailable",
            f"The microphone may have disconnected or changed profile. "
            f"Check Settings → Microphone. ({raw_detail})",
        )
    if "permission" in low or "access denied" in low or "not permitted" in low:
        return (
            "Microphone access denied",
            f"Allow microphone access in GNOME Settings → Privacy → Microphone. ({raw_detail})",
        )
    return (
        "Microphone is busy or unavailable",
        f"Check Settings → Sound, then try again. ({raw_detail})",
    )


class GStreamerAudioCapture:
    """Non-blocking GStreamer `pipewiresrc` audio capture with RMS metering and fallback."""

    def __init__(
        self,
        *,
        dispatch: Callable[[Callable[[], None]], None] | None = None,
        on_notice: AudioNoticeCallback | None = None,
    ) -> None:
        self._dispatch = dispatch or (lambda fn: fn())
        self._on_notice = on_notice
        self._pipeline: Any | None = None
        self._bus_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.RLock()
        self._capturing = False
        self._active_node = ""
        self._active_display = "System Default"

    def set_notice_callback(self, callback: AudioNoticeCallback | None) -> None:
        self._on_notice = callback

    @property
    def is_capturing(self) -> bool:
        return self._capturing

    @property
    def active_device_name(self) -> str:
        return self._active_display

    def _emit_notice(self, message: str) -> None:
        cb = self._on_notice
        if cb is not None and message:

            def _send(m: str = message, fn: AudioNoticeCallback = cb) -> None:
                fn(m)

            self._dispatch(_send)

    def start(
        self,
        *,
        device_node: str = "",
        on_pcm: PcmCallback,
        on_level: LevelCallback,
        on_error: AudioErrorCallback,
    ) -> None:
        effective_node, effective_display, fallback_notice = resolve_microphone(device_node)
        if fallback_notice:
            self._emit_notice(fallback_notice)

        err_payload = self._start_pipeline(
            effective_node=effective_node,
            effective_display=effective_display,
            allow_default_fallback=bool(effective_node),
            on_pcm=on_pcm,
            on_level=on_level,
            on_error=on_error,
        )
        # Never invoke `on_error` while holding `self._lock` (prevents re-entrant stop deadlock!)
        if err_payload is not None:
            code, title, detail = err_payload
            on_error(code, title, detail)

    def _start_pipeline(
        self,
        *,
        effective_node: str,
        effective_display: str,
        allow_default_fallback: bool,
        on_pcm: PcmCallback,
        on_level: LevelCallback,
        on_error: AudioErrorCallback,
    ) -> tuple[str, str, str] | None:
        with self._lock:
            if self._capturing or self._pipeline is not None:
                self._stop_locked()

            try:
                import gi

                gi.require_version("Gst", "1.0")
                from gi.repository import Gst

                Gst.init(None)
            except Exception as exc:
                return ("audio_init_failed", "Audio system unavailable", str(exc))

            escaped_node = effective_node.replace('"', "")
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
                return ("audio_init_failed", "Failed to initialize microphone pipeline", str(exc))

            sink = pipeline.get_by_name("sink")
            if sink is None:
                pipeline.set_state(Gst.State.NULL)
                return ("audio_init_failed", "Audio sink unavailable", "Missing GStreamer appsink")

            # Dedicated per-capture stop event prevents old bus/sample threads racing new starts!
            session_stop = threading.Event()

            def on_new_sample(appsink: Any) -> Any:
                if session_stop.is_set():
                    return Gst.FlowReturn.OK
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
                    if chunk and not session_stop.is_set():
                        on_pcm(chunk)
                return Gst.FlowReturn.OK

            sink.connect("new-sample", on_new_sample)

            ret = pipeline.set_state(Gst.State.PLAYING)
            if ret == Gst.StateChangeReturn.FAILURE:
                pipeline.set_state(Gst.State.NULL)
                if allow_default_fallback and effective_node:
                    self._emit_notice(
                        f"{effective_display} unavailable — falling back to System Default"
                    )
                    return self._start_pipeline(
                        effective_node="",
                        effective_display="System Default",
                        allow_default_fallback=False,
                        on_pcm=on_pcm,
                        on_level=on_level,
                        on_error=on_error,
                    )
                return (
                    "mic_unavailable",
                    "Microphone is busy or unavailable",
                    "Another app may be using it. Check Settings → Sound, then try again.",
                )

            self._pipeline = pipeline
            self._stop_event = session_stop
            self._capturing = True
            self._active_node = effective_node
            self._active_display = effective_display

            bus = pipeline.get_bus()
            self._bus_thread = threading.Thread(
                target=self._poll_bus,
                args=(
                    Gst,
                    pipeline,
                    bus,
                    session_stop,
                    allow_default_fallback and bool(effective_node),
                    effective_display,
                    on_pcm,
                    on_level,
                    on_error,
                ),
                name="utter-gst-bus",
                daemon=True,
            )
            self._bus_thread.start()
            return None

    def _poll_bus(
        self,
        gst: Any,
        pipeline: Any,
        bus: Any,
        stop_event: threading.Event,
        allow_default_fallback: bool,
        device_display: str,
        on_pcm: PcmCallback,
        on_level: LevelCallback,
        on_error: AudioErrorCallback,
    ) -> None:
        while not stop_event.is_set():
            msg = bus.timed_pop(40 * gst.MSECOND)
            if msg is None or stop_event.is_set():
                continue
            with self._lock:
                if self._pipeline is not pipeline:
                    break
            if msg.type == gst.MessageType.ELEMENT:
                struct = msg.get_structure()
                if struct and struct.get_name() == "level":
                    rms_vals = struct.get_value("rms")
                    if rms_vals:
                        db = float(rms_vals[0])
                        norm = max(0.0, min(1.0, (db + 55.0) / 48.0))

                        def _emit_lvl(n: float = norm, fn: LevelCallback = on_level) -> None:
                            fn(n)

                        self._dispatch(_emit_lvl)
            elif msg.type == gst.MessageType.ERROR:
                err, _dbg = msg.parse_error()
                detail = str(err)
                stop_event.set()
                low = detail.lower()
                if allow_default_fallback and ("target not found" in low or "no such" in low):
                    # Transparently retry once on PipeWire System Default!
                    self._emit_notice(
                        f"{device_display} disconnected — falling back to System Default"
                    )

                    def _do_fallback(p: Any = pipeline) -> None:
                        self._fallback_to_default(
                            failed_pipeline=p,
                            on_pcm=on_pcm,
                            on_level=on_level,
                            on_error=on_error,
                        )

                    self._dispatch(_do_fallback)
                    break

                title, friendly_detail = classify_audio_error(detail)

                def _emit_err(
                    t: str = title,
                    d: str = friendly_detail,
                    fn: AudioErrorCallback = on_error,
                ) -> None:
                    fn("mic_unavailable", t, d)

                self._dispatch(_emit_err)
                break

    def _fallback_to_default(
        self,
        *,
        failed_pipeline: Any,
        on_pcm: PcmCallback,
        on_level: LevelCallback,
        on_error: AudioErrorCallback,
    ) -> None:
        with self._lock:
            if self._pipeline is not failed_pipeline or not self._capturing:
                return
        err_payload = self._start_pipeline(
            effective_node="",
            effective_display="System Default",
            allow_default_fallback=False,
            on_pcm=on_pcm,
            on_level=on_level,
            on_error=on_error,
        )
        if err_payload is not None:
            code, title, detail = err_payload
            on_error(code, title, detail)

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        self._stop_event.set()
        self._capturing = False
        if self._pipeline is not None:
            with contextlib.suppress(Exception):
                import gi

                gi.require_version("Gst", "1.0")
                from gi.repository import Gst

                self._pipeline.set_state(Gst.State.NULL)
            self._pipeline = None
