"""GNOME custom keybinding (Toggle) & XDG GlobalShortcuts portal (Hold) integration.

Compliant with Wayland security boundaries (ADR 0007): zero `/dev/input` hacks.
"""

from __future__ import annotations

import ast
import contextlib
import logging
import os
import shlex
import shutil
import subprocess
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from utter import APP_ID
from utter.core.hold_gesture import HoldGestureConfig, HoldGestureSummary, HoldGestureTracker

logger = logging.getLogger("utter.shortcuts")

_DEBUG_HOLD = os.environ.get("UTTER_DEBUG_HOLD", "").strip() not in ("", "0", "false", "False")
_RETRY_BACKOFFS_MS: tuple[int, ...] = (1000, 5000, 15000)

PortalState = Literal["idle", "creating", "binding", "ready", "failed"]

MEDIA_KEYS_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM_KEY_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding"
UTTER_SLOT_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/utter-toggle/"

_MODIFIER_MAP = {
    "super": "<Super>",
    "meta": "<Super>",
    "alt": "<Alt>",
    "ctrl": "<Primary>",
    "control": "<Primary>",
    "shift": "<Shift>",
}

_KEY_MAP = {
    "space": "space",
    "return": "Return",
    "enter": "Return",
    "esc": "Escape",
    "escape": "Escape",
    "tab": "Tab",
}


def to_gnome_binding(shortcut: str) -> str:
    """Convert 'Super+Alt+Space' to GNOME GSettings accelerator '<Super><Alt>space'."""
    parts = [p.strip() for p in shortcut.split("+") if p.strip()]
    if not parts:
        return "<Super><Alt>space"
    mods: list[str] = []
    key = ""
    for part in parts:
        low = part.lower()
        if low in _MODIFIER_MAP:
            mods.append(_MODIFIER_MAP[low])
        else:
            key = _KEY_MAP.get(low, part)
    return "".join(mods) + (key or "space")


def to_portal_trigger(shortcut: str) -> str:
    """Convert 'Super+Alt+Space' to XDG GlobalShortcuts preferred_trigger 'LOGO+ALT+space'."""
    portal_mods = {
        "super": "LOGO",
        "meta": "LOGO",
        "alt": "ALT",
        "ctrl": "CTRL",
        "control": "CTRL",
        "shift": "SHIFT",
    }
    parts = [p.strip() for p in shortcut.split("+") if p.strip()]
    out: list[str] = []
    for part in parts:
        low = part.lower()
        if low in portal_mods:
            out.append(portal_mods[low])
        else:
            out.append(_KEY_MAP.get(low, part.lower()))
    return "+".join(out) if out else "LOGO+ALT+space"


def is_executable_healthy(path: Path) -> bool:
    """Return True if `path` exists, is executable, and its `#!` interpreter (if any) exists."""
    if not path.is_file() or not os.access(path, os.X_OK):
        return False
    try:
        with path.open("rb") as f:
            first = f.readline(512)
    except OSError:
        return False
    if first.startswith(b"#!"):
        raw = first[2:].decode("utf-8", errors="replace").strip()
        if raw:
            interp = raw.split()[0]
            if interp and not Path(interp).exists():
                return False
    return True


def discover_utter_bin() -> str:
    """Locate the runnable `utter` executable (preferring stable `~/.local/bin/utter`)."""
    stable_wrapper = Path.home() / ".local" / "bin" / "utter"
    if is_executable_healthy(stable_wrapper):
        return str(stable_wrapper)
    repo_root = Path(__file__).resolve().parents[3]
    local_bin = repo_root / ".venv" / "bin" / "utter"
    if local_bin.exists():
        return str(local_bin)
    on_path = shutil.which("utter")
    return on_path or str(local_bin)


def parse_gsettings_string_list(raw: str) -> list[str]:
    """Parse `gsettings get` string-array output like `@as []` or `['/a/', '/b/']`."""
    cleaned = raw.strip()
    if not cleaned or cleaned.startswith("@as"):
        cleaned = cleaned.replace("@as", "").strip()
    if not cleaned or cleaned == "[]":
        return []
    try:
        parsed = ast.literal_eval(cleaned)
        if isinstance(parsed, list):
            return [str(x) for x in parsed]
    except (SyntaxError, ValueError):
        pass
    return []


def format_gsettings_string_list(items: list[str]) -> str:
    if not items:
        return "@as []"
    escaped = ", ".join(repr(x) for x in items)
    return f"[{escaped}]"


def extract_command_executable(gsettings_command: str) -> str:
    """Parse the executable path from a GSettings custom-keybinding `command` string."""
    raw = gsettings_command.strip()
    if not raw:
        return ""
    with contextlib.suppress(SyntaxError, ValueError):
        unquoted = ast.literal_eval(raw)
        if isinstance(unquoted, str):
            raw = unquoted
    try:
        parts = shlex.split(raw)
    except ValueError:
        parts = raw.split()
    return parts[0] if parts else ""


def _run_gsettings(*args: str) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            ["gsettings", *args],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if proc.returncode == 0:
        return True, proc.stdout.strip()
    return False, (proc.stderr or proc.stdout).strip()


def gnome_shortcut_status() -> tuple[str, str]:
    """Inspect GNOME's UTTER toggle shortcut: `'installed'`, `'broken'`, or `'missing'`."""
    if not shutil.which("gsettings"):
        return "missing", "gsettings unavailable"
    ok, out = _run_gsettings("get", MEDIA_KEYS_SCHEMA, "custom-keybindings")
    if not ok or UTTER_SLOT_PATH not in parse_gsettings_string_list(out):
        return "missing", "Not registered"

    slot_schema = f"{CUSTOM_KEY_SCHEMA}:{UTTER_SLOT_PATH}"
    ok_cmd, cmd_raw = _run_gsettings("get", slot_schema, "command")
    if not ok_cmd:
        return "broken", "Could not inspect shortcut command"
    exe = extract_command_executable(cmd_raw)
    if not exe:
        return "broken", "Shortcut command is empty"
    resolved = Path(exe)
    if not resolved.is_absolute():
        found = shutil.which(exe)
        resolved = Path(found) if found else resolved
    if not is_executable_healthy(resolved):
        return "broken", f"Points to missing or broken launcher: {exe}"
    return "installed", exe


def is_gnome_shortcut_installed() -> bool:
    """Return True if UTTER's custom toggle shortcut is registered AND points to a valid binary."""
    status, _detail = gnome_shortcut_status()
    return status == "installed"


def cleanup_stale_utter_shortcuts() -> list[str]:
    """Remove any dead/duplicate GNOME custom keybindings pointing to missing `utter` binaries."""
    if not shutil.which("gsettings"):
        return []
    ok, out = _run_gsettings("get", MEDIA_KEYS_SCHEMA, "custom-keybindings")
    if not ok:
        return []
    slots = parse_gsettings_string_list(out)
    kept: list[str] = []
    removed: list[str] = []
    for slot in slots:
        if slot == UTTER_SLOT_PATH:
            kept.append(slot)
            continue
        slot_schema = f"{CUSTOM_KEY_SCHEMA}:{slot}"
        ok_cmd, cmd_raw = _run_gsettings("get", slot_schema, "command")
        ok_name, name_raw = _run_gsettings("get", slot_schema, "name")
        exe = extract_command_executable(cmd_raw) if ok_cmd else ""
        slot_name = name_raw.lower() if ok_name else ""
        is_utter_slot = "utter" in (exe.lower() if exe else "") or "utter" in slot_name
        if is_utter_slot and (not exe or not is_executable_healthy(Path(exe))):
            removed.append(slot)
            continue
        kept.append(slot)
    if removed:
        _run_gsettings(
            "set",
            MEDIA_KEYS_SCHEMA,
            "custom-keybindings",
            format_gsettings_string_list(kept),
        )
    return removed


def install_gnome_shortcut(
    shortcut: str = "Super+Alt+Space",
    utter_bin: str | None = None,
) -> tuple[bool, str]:
    """Register UTTER's toggle shortcut in GNOME without clobbering existing shortcuts."""
    if not shutil.which("gsettings"):
        return False, "gsettings not available on this system."

    cleanup_stale_utter_shortcuts()

    ok, out = _run_gsettings("get", MEDIA_KEYS_SCHEMA, "custom-keybindings")
    if not ok:
        return False, f"Could not read GNOME custom keybindings: {out}"

    slots = parse_gsettings_string_list(out)
    if UTTER_SLOT_PATH not in slots:
        slots.append(UTTER_SLOT_PATH)
        ok_set, err = _run_gsettings(
            "set",
            MEDIA_KEYS_SCHEMA,
            "custom-keybindings",
            format_gsettings_string_list(slots),
        )
        if not ok_set:
            return False, f"Failed to update GNOME custom-keybindings: {err}"

    bin_path = utter_bin or discover_utter_bin()
    # Wrap in single quotes so GVariant parses embedded double quotes cleanly
    escaped_bin = bin_path.replace("'", "\\'")
    command = f"'\"{escaped_bin}\" --toggle'"
    binding = f"'{to_gnome_binding(shortcut)}'"
    slot_schema = f"{CUSTOM_KEY_SCHEMA}:{UTTER_SLOT_PATH}"

    for key, val in (
        ("name", "'UTTER Toggle Recording'"),
        ("command", command),
        ("binding", binding),
    ):
        ok_k, err_k = _run_gsettings("set", slot_schema, key, val)
        if not ok_k:
            return False, f"Failed to set shortcut {key}: {err_k}"

    return True, f"Global shortcut {shortcut} enabled."


def remove_gnome_shortcut() -> tuple[bool, str]:
    """Remove only UTTER's custom keybinding slot from GNOME settings."""
    if not shutil.which("gsettings"):
        return False, "gsettings not available."
    ok, out = _run_gsettings("get", MEDIA_KEYS_SCHEMA, "custom-keybindings")
    if not ok:
        return False, out
    slots = [s for s in parse_gsettings_string_list(out) if s != UTTER_SLOT_PATH]
    ok_set, err = _run_gsettings(
        "set",
        MEDIA_KEYS_SCHEMA,
        "custom-keybindings",
        format_gsettings_string_list(slots),
    )
    if not ok_set:
        return False, err
    return True, "Global shortcut removed."


def read_gnome_keyboard_repeat() -> tuple[bool, int, int]:
    """Read GNOME desktop keyboard repeat settings `(enabled, delay_ms, interval_ms)`."""
    try:
        from gi.repository import Gio

        schema_source = Gio.SettingsSchemaSource.get_default()
        if (
            schema_source is not None
            and schema_source.lookup("org.gnome.desktop.peripherals.keyboard", True) is not None
        ):
            kbd = Gio.Settings.new("org.gnome.desktop.peripherals.keyboard")
            enabled = bool(kbd.get_boolean("repeat"))
            delay_ms = int(kbd.get_uint("delay"))
            interval_ms = int(kbd.get_uint("repeat-interval"))
            return enabled, max(100, delay_ms), max(10, interval_ms)
    except Exception:
        pass
    return True, 500, 30


class PortalHoldShortcut:
    """XDG GlobalShortcuts portal v2 client for Wayland Hold-to-Record (ADR 0007).

    Features:
    - Calls `org.freedesktop.host.portal.Registry.Register(APP_ID, {})` so Hold mode works
      even when launched outside GNOME's `.desktop` systemd scope (e.g. CLI or `--toggle`).
    - Uses `HoldGestureTracker` with compositor timestamps + liveness watchdog so releasing
      Super/Alt before Space (which emits zero `Deactivated` on GNOME 51) never wedges Hold.
    - Tracks portal lifecycle (`idle -> creating -> binding -> ready | failed`), handles
      `Session::Closed` and portal restarts with bounded exponential backoff.
    - Logs one clean INFO summary per gesture (zero transcripts, zero audio, zero 60 Hz spam).
    """

    def __init__(
        self,
        *,
        on_press: Callable[[str], None],
        on_release: Callable[[HoldGestureSummary], None],
        on_status: Callable[[bool, str], None] | None = None,
        shortcut: str = "Super+Alt+Space",
        app_id: str = APP_ID,
        bus_factory: Callable[[], Any] | None = None,
        schedule_fn: Callable[[int, Callable[[], bool]], int] | None = None,
        cancel_fn: Callable[[int], None] | None = None,
        idle_fn: Callable[[Callable[[], None]], None] | None = None,
        repeat_reader: Callable[[], tuple[bool, int, int]] | None = None,
    ) -> None:
        self._on_press = on_press
        self._on_release = on_release
        self._on_status = on_status
        self._shortcut = shortcut
        self._app_id = app_id
        self._bus_factory = bus_factory
        self._schedule_override = schedule_fn
        self._cancel_override = cancel_fn
        self._idle_override = idle_fn
        self._repeat_reader = repeat_reader or read_gnome_keyboard_repeat

        self._bus: Any | None = None
        self._owns_bus = False
        self._session_handle: str | None = None
        self._bound_trigger: str = ""
        self._state: PortalState = "idle"
        self._stopped = False

        self._sub_ids: list[int] = []
        self._session_closed_sub: int | None = None
        self._create_resp_sub: int | None = None
        self._bind_resp_sub: int | None = None
        self._retry_timer_id: int | None = None
        self._retry_attempt = 0

        self._kbd_settings: Any | None = None
        self._kbd_signal_id: int | None = None
        self._tracker: HoldGestureTracker | None = None

    def _schedule(self, delay_ms: int, cb: Callable[[], bool]) -> int:
        if self._schedule_override is not None:
            return self._schedule_override(delay_ms, cb)
        from gi.repository import GLib

        return int(GLib.timeout_add(delay_ms, cb))

    def _cancel(self, source_id: int) -> None:
        if self._cancel_override is not None:
            self._cancel_override(source_id)
            return
        from gi.repository import GLib

        GLib.source_remove(source_id)

    def _dispatch_idle(self, fn: Callable[[], None]) -> None:
        if self._idle_override is not None:
            self._idle_override(fn)
            return
        from gi.repository import GLib

        def _run() -> bool:
            fn()
            return False

        GLib.idle_add(_run)

    def _ensure_tracker(self) -> HoldGestureTracker:
        if self._tracker is None:
            rep_on, delay_ms, interval_ms = self._repeat_reader()
            self._tracker = HoldGestureTracker(
                on_start=self._dispatch_press,
                on_end=self._dispatch_release,
                schedule_fn=self._schedule,
                cancel_fn=self._cancel,
                config=HoldGestureConfig(
                    repeat_enabled=rep_on,
                    repeat_delay_ms=delay_ms,
                    repeat_interval_ms=interval_ms,
                ),
            )
            self._watch_keyboard_repeat()
        return self._tracker

    def _watch_keyboard_repeat(self) -> None:
        if self._kbd_settings is not None or self._repeat_reader is not read_gnome_keyboard_repeat:
            return
        try:
            from gi.repository import Gio

            schema_source = Gio.SettingsSchemaSource.get_default()
            if (
                schema_source is not None
                and schema_source.lookup("org.gnome.desktop.peripherals.keyboard", True) is not None
            ):
                kbd = Gio.Settings.new("org.gnome.desktop.peripherals.keyboard")
                self._kbd_settings = kbd
                self._kbd_signal_id = int(kbd.connect("changed", self._on_keyboard_repeat_changed))
        except Exception:
            pass

    def _on_keyboard_repeat_changed(self, _settings: Any, key: str) -> None:
        if key not in ("repeat", "delay", "repeat-interval") or self._tracker is None:
            return
        rep_on, delay_ms, interval_ms = self._repeat_reader()
        self._tracker.update_repeat_settings(
            repeat_enabled=rep_on,
            repeat_delay_ms=delay_ms,
            repeat_interval_ms=interval_ms,
        )
        logger.info(
            "Updated Hold keyboard repeat config: repeat=%s delay=%dms interval=%dms",
            rep_on,
            delay_ms,
            interval_ms,
        )

    def _dispatch_press(self, activation_token: str) -> None:
        # Always dispatch off the D-Bus signal handler so queued signals never stall
        self._dispatch_idle(lambda: self._on_press(activation_token))

    def _dispatch_release(self, summary: HoldGestureSummary) -> None:
        logger.info(
            "Hold gesture: model=%s dur=%dms repeats=%d kind=%s reason=%s",
            summary.model,
            summary.duration_ms,
            summary.repeat_count,
            summary.kind,
            summary.end_reason,
        )
        self._dispatch_idle(lambda: self._on_release(summary))

    def _report_status(self, ok: bool, message: str) -> None:
        if self._on_status is not None:
            self._on_status(ok, message)

    @property
    def state(self) -> PortalState:
        return self._state

    @property
    def is_active(self) -> bool:
        return self._state == "ready" and self._session_handle is not None

    @property
    def is_held(self) -> bool:
        return self._tracker.is_held if self._tracker is not None else False

    @property
    def bound_trigger(self) -> str:
        return self._bound_trigger

    @property
    def repeat_enabled(self) -> bool:
        return self._ensure_tracker().config.repeat_enabled

    def notify_modifiers_released(self) -> None:
        """Notify tracker that Super/Alt modifiers were released while UTTER had focus."""
        if self._tracker is not None:
            self._tracker.handle_modifiers_released()

    def reset_gesture(self) -> None:
        """Reset any in-flight gesture cleanly (e.g. Esc cancel or window close)."""
        if self._tracker is not None:
            self._tracker.reset()

    def _cancel_retry_timer(self) -> None:
        if self._retry_timer_id is not None:
            with contextlib.suppress(Exception):
                self._cancel(self._retry_timer_id)
            self._retry_timer_id = None

    def _unsubscribe(self, sid: int | None) -> None:
        if sid is not None and self._bus is not None:
            with contextlib.suppress(Exception):
                self._bus.signal_unsubscribe(sid)

    def _schedule_retry(self, reason: str) -> None:
        if self._stopped or self._retry_timer_id is not None:
            return
        if self._retry_attempt >= len(_RETRY_BACKOFFS_MS):
            logger.warning(
                "GlobalShortcuts portal retry limit reached after %d attempts (%s)",
                self._retry_attempt,
                reason,
            )
            return
        delay_ms = _RETRY_BACKOFFS_MS[self._retry_attempt]
        self._retry_attempt += 1
        logger.info(
            "Scheduling GlobalShortcuts reconnect #%d in %dms (%s)",
            self._retry_attempt,
            delay_ms,
            reason,
        )

        def _retry_cb() -> bool:
            self._retry_timer_id = None
            if not self._stopped:
                self._teardown_bus_session()
                self.start()
            return False

        self._retry_timer_id = self._schedule(delay_ms, _retry_cb)

    def _open_session_bus(self) -> tuple[Any, bool]:
        """Open a dedicated session D-Bus connection so `host.portal.Registry.Register` runs first.

        GTK4/libadwaita touches `org.freedesktop.portal.Settings` on the shared session bus during
        import/init, which locks the shared connection to an empty app_id when launched outside a
        `.desktop` systemd scope. A private connection avoids that completely.
        """
        if self._bus_factory is not None:
            return self._bus_factory(), False
        from gi.repository import Gio

        try:
            addr = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
            if addr:
                flags = (
                    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                    | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
                )
                conn = Gio.DBusConnection.new_for_address_sync(addr, flags, None, None)
                return conn, True
        except Exception as exc:
            logger.debug("Private session bus unavailable (%s); falling back to shared bus.", exc)
        return Gio.bus_get_sync(Gio.BusType.SESSION, None), False

    def _register_host_app_id(self, bus: Any) -> None:
        """Register host app_id via `org.freedesktop.host.portal.Registry` (x-d-p 1.18+)."""
        try:
            from gi.repository import Gio, GLib

            bus.call_sync(
                "org.freedesktop.portal.Desktop",
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.host.portal.Registry",
                "Register",
                GLib.Variant("(sa{sv})", (self._app_id, {})),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
        except Exception as exc:
            # AlreadyRegistered or older portal without Registry interface -> safe to continue
            logger.debug("host.portal.Registry.Register note: %s", exc)

    def start(self) -> bool:
        """Create a GlobalShortcuts portal session and bind UTTER's hold shortcut."""
        self._stopped = False
        if self._state in ("creating", "binding", "ready") and self._bus is not None:
            return True

        self._cancel_retry_timer()
        self._teardown_bus_session()
        self._ensure_tracker()

        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib

            bus, owns_bus = self._open_session_bus()
            self._bus = bus
            self._owns_bus = owns_bus
            self._state = "creating"

            # Ensure non-.desktop launches (CLI, --toggle) still get a valid portal app_id
            self._register_host_app_id(bus)

            # Subscribe to Activated, Deactivated, and ShortcutsChanged signals
            for sig_name, cb in (
                ("Activated", self._on_activated),
                ("Deactivated", self._on_deactivated),
                ("ShortcutsChanged", self._on_shortcuts_changed),
            ):
                sid = bus.signal_subscribe(
                    "org.freedesktop.portal.Desktop",
                    "org.freedesktop.portal.GlobalShortcuts",
                    sig_name,
                    "/org/freedesktop/portal/desktop",
                    None,
                    Gio.DBusSignalFlags.NONE,
                    cb,
                )
                self._sub_ids.append(int(sid))

            # Watch for xdg-desktop-portal restarts so Hold recovers automatically
            owner_sid = bus.signal_subscribe(
                "org.freedesktop.DBus",
                "org.freedesktop.DBus",
                "NameOwnerChanged",
                "/org/freedesktop/DBus",
                "org.freedesktop.portal.Desktop",
                Gio.DBusSignalFlags.NONE,
                self._on_portal_owner_changed,
            )
            self._sub_ids.append(int(owner_sid))

            token = f"utter_sess_{uuid.uuid4().hex[:8]}"
            req_token = f"utter_req_{uuid.uuid4().hex[:8]}"
            options = {
                "handle_token": GLib.Variant("s", req_token),
                "session_handle_token": GLib.Variant("s", token),
            }
            sender = bus.get_unique_name().lstrip(":").replace(".", "_")
            req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{req_token}"

            self._create_resp_sub = int(
                bus.signal_subscribe(
                    "org.freedesktop.portal.Desktop",
                    "org.freedesktop.portal.Request",
                    "Response",
                    req_path,
                    None,
                    Gio.DBusSignalFlags.NONE,
                    self._on_create_session_response,
                )
            )

            bus.call(
                "org.freedesktop.portal.Desktop",
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.portal.GlobalShortcuts",
                "CreateSession",
                GLib.Variant("(a{sv})", (options,)),
                None,
                Gio.DBusCallFlags.NONE,
                5000,
                None,
                self._on_create_session_call_done,
            )
            return True
        except Exception as exc:
            logger.warning("GlobalShortcuts portal unavailable: %s", exc)
            self._state = "failed"
            self._teardown_bus_session()
            self._report_status(
                False,
                "Hold mode portal unavailable — Toggle shortcut kept active.",
            )
            return False

    def _on_create_session_call_done(self, bus: Any, res: Any) -> None:
        try:
            bus.call_finish(res)
        except Exception as exc:
            logger.warning("GlobalShortcuts CreateSession D-Bus error: %s", exc)
            self._unsubscribe(self._create_resp_sub)
            self._create_resp_sub = None
            self._state = "failed"
            self._report_status(
                False,
                "Hold mode unavailable on this launch — Toggle shortcut kept active.",
            )
            self._schedule_retry("create_session_error")

    def _on_create_session_response(
        self,
        _conn: Any,
        _sender: str,
        _path: str,
        _iface: str,
        _sig: str,
        params: Any,
    ) -> None:
        self._unsubscribe(self._create_resp_sub)
        self._create_resp_sub = None
        if self._stopped or self._bus is None:
            return

        code, results = params.unpack()
        if code != 0 or "session_handle" not in results:
            logger.warning("GlobalShortcuts CreateSession failed (code=%s)", code)
            self._state = "failed"
            self._report_status(
                False,
                "Hold mode unavailable on this desktop session — Toggle shortcut kept active.",
            )
            self._schedule_retry(f"create_code_{code}")
            return

        self._session_handle = str(results["session_handle"])
        self._state = "binding"
        logger.info("GlobalShortcuts session created: %s", self._session_handle)

        # Subscribe to Session::Closed so we recover if GNOME/portal terminates the session
        from gi.repository import Gio

        self._unsubscribe(self._session_closed_sub)
        self._session_closed_sub = int(
            self._bus.signal_subscribe(
                "org.freedesktop.portal.Desktop",
                "org.freedesktop.portal.Session",
                "Closed",
                self._session_handle,
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_session_closed,
            )
        )
        self._bind_hold_shortcut()

    def _on_bind_call_done(self, bus: Any, res: Any) -> None:
        try:
            bus.call_finish(res)
        except Exception as exc:
            logger.warning("GlobalShortcuts BindShortcuts D-Bus error: %s", exc)
            self._unsubscribe(self._bind_resp_sub)
            self._bind_resp_sub = None
            self._state = "failed"
            self._report_status(
                False,
                "Hold mode shortcut bind failed — Toggle shortcut kept active.",
            )
            self._schedule_retry("bind_call_error")

    def _extract_trigger(self, shortcuts_list: Any) -> str:
        for item in shortcuts_list or []:
            if isinstance(item, (tuple, list)) and len(item) >= 2 and item[0] == "utter-hold":
                meta = item[1]
                if isinstance(meta, dict):
                    return str(meta.get("trigger_description", "")).strip()
        return ""

    def _on_bind_response(
        self,
        _conn: Any,
        _sender: str,
        _path: str,
        _iface: str,
        _sig: str,
        params: Any,
    ) -> None:
        self._unsubscribe(self._bind_resp_sub)
        self._bind_resp_sub = None
        if self._stopped:
            return

        code, results = params.unpack()
        if code != 0:
            logger.warning("GlobalShortcuts BindShortcuts declined or failed (code=%s)", code)
            self._state = "failed"
            self._bound_trigger = ""
            self._report_status(
                False,
                "Hold-mode shortcut was declined — approve the GNOME prompt or use Toggle mode.",
            )
            return

        trigger = self._extract_trigger(results.get("shortcuts", []))
        self._bound_trigger = trigger
        if trigger:
            self._state = "ready"
            self._retry_attempt = 0
            logger.info("GlobalShortcuts Hold trigger active: %s", trigger)
            self._report_status(True, f"Hold mode ready ({trigger})")
        else:
            self._state = "failed"
            logger.warning("GlobalShortcuts bound with empty trigger_description")
            self._report_status(
                False,
                "Hold mode has no key assigned — bind it in GNOME Settings → Apps → UTTER.",
            )

    def _on_shortcuts_changed(
        self,
        _conn: Any,
        _sender: str,
        _path: str,
        _iface: str,
        _sig: str,
        params: Any,
    ) -> None:
        session_handle, shortcuts_list = params.unpack()
        if session_handle != self._session_handle:
            return
        trigger = self._extract_trigger(shortcuts_list)
        if trigger and trigger != self._bound_trigger:
            self._bound_trigger = trigger
            logger.info("GlobalShortcuts trigger updated: %s", trigger)

    def _on_session_closed(
        self,
        _conn: Any,
        _sender: str,
        path: str,
        _iface: str,
        _sig: str,
        _params: Any,
    ) -> None:
        if path != self._session_handle or self._stopped:
            return
        logger.warning("GlobalShortcuts session closed externally: %s", path)
        self.reset_gesture()
        self._session_handle = None
        self._bound_trigger = ""
        self._state = "failed"
        self._schedule_retry("session_closed")

    def _on_portal_owner_changed(
        self,
        _conn: Any,
        _sender: str,
        _path: str,
        _iface: str,
        _sig: str,
        params: Any,
    ) -> None:
        _name, _old_owner, new_owner = params.unpack()
        if self._stopped or not new_owner:
            return
        if self._state in ("ready", "binding", "failed"):
            logger.warning("xdg-desktop-portal restarted (owner=%s); rebinding Hold", new_owner)
            self.reset_gesture()
            self._session_handle = None
            self._bound_trigger = ""
            self._state = "failed"
            self._retry_attempt = 0
            self._schedule_retry("portal_restarted")

    def _bind_hold_shortcut(self) -> None:
        if self._bus is None or self._session_handle is None:
            return
        try:
            from gi.repository import Gio, GLib

            req_token = f"utter_bind_{uuid.uuid4().hex[:8]}"
            sender = self._bus.get_unique_name().lstrip(":").replace(".", "_")
            req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{req_token}"
            self._unsubscribe(self._bind_resp_sub)
            self._bind_resp_sub = int(
                self._bus.signal_subscribe(
                    "org.freedesktop.portal.Desktop",
                    "org.freedesktop.portal.Request",
                    "Response",
                    req_path,
                    None,
                    Gio.DBusSignalFlags.NONE,
                    self._on_bind_response,
                )
            )

            shortcuts = [
                (
                    "utter-hold",
                    {
                        "description": GLib.Variant("s", "Hold to dictate with UTTER"),
                        "preferred_trigger": GLib.Variant("s", to_portal_trigger(self._shortcut)),
                    },
                )
            ]
            self._bus.call(
                "org.freedesktop.portal.Desktop",
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.portal.GlobalShortcuts",
                "BindShortcuts",
                GLib.Variant(
                    "(oa(sa{sv})sa{sv})",
                    (
                        self._session_handle,
                        shortcuts,
                        "",
                        {"handle_token": GLib.Variant("s", req_token)},
                    ),
                ),
                None,
                Gio.DBusCallFlags.NONE,
                5000,
                None,
                self._on_bind_call_done,
            )
        except Exception as exc:
            logger.warning("Failed to bind portal hold shortcut: %s", exc)
            self._state = "failed"
            self._schedule_retry("bind_exception")

    def _on_activated(
        self,
        _conn: Any,
        _sender: str,
        _path: str,
        _iface: str,
        _sig: str,
        params: Any,
    ) -> None:
        session_handle, shortcut_id, ts, opts = params.unpack()
        if session_handle != self._session_handle or shortcut_id != "utter-hold":
            return
        ts_ms = int(ts) if isinstance(ts, (int, float)) and ts > 0 else None
        token = ""
        if isinstance(opts, dict):
            raw_tok = opts.get("activation_token", "")
            if isinstance(raw_tok, str):
                token = raw_tok
        if _DEBUG_HOLD:
            logger.debug(
                "GlobalShortcuts Activated: ts=%s has_token=%s held=%s",
                ts_ms,
                bool(token),
                self.is_held,
            )
        self._ensure_tracker().handle_activated(ts_ms=ts_ms, activation_token=token)

    def _on_deactivated(
        self,
        _conn: Any,
        _sender: str,
        _path: str,
        _iface: str,
        _sig: str,
        params: Any,
    ) -> None:
        session_handle, shortcut_id, ts, _opts = params.unpack()
        if session_handle != self._session_handle or shortcut_id != "utter-hold":
            return
        ts_ms = int(ts) if isinstance(ts, (int, float)) and ts > 0 else None
        if _DEBUG_HOLD:
            logger.debug("GlobalShortcuts Deactivated: ts=%s held=%s", ts_ms, self.is_held)
        self._ensure_tracker().handle_deactivated(ts_ms=ts_ms)

    def _teardown_bus_session(self) -> None:
        if self._tracker is not None:
            self._tracker.reset()
        if self._bus is not None:
            for sid in (
                *self._sub_ids,
                self._session_closed_sub,
                self._create_resp_sub,
                self._bind_resp_sub,
            ):
                self._unsubscribe(sid)
            if self._session_handle is not None:
                with contextlib.suppress(Exception):
                    from gi.repository import Gio

                    self._bus.call(
                        "org.freedesktop.portal.Desktop",
                        self._session_handle,
                        "org.freedesktop.portal.Session",
                        "Close",
                        None,
                        None,
                        Gio.DBusCallFlags.NONE,
                        2000,
                        None,
                        None,
                    )
            if self._owns_bus:
                with contextlib.suppress(Exception):
                    self._bus.close(None, None)
        self._sub_ids.clear()
        self._session_closed_sub = None
        self._create_resp_sub = None
        self._bind_resp_sub = None
        self._session_handle = None
        self._bound_trigger = ""
        self._bus = None
        self._owns_bus = False

    def stop(self) -> None:
        """Stop listening, cancel retries, disconnect keyboard watcher, and close session."""
        self._stopped = True
        self._cancel_retry_timer()
        self._teardown_bus_session()
        if self._kbd_settings is not None and self._kbd_signal_id is not None:
            with contextlib.suppress(Exception):
                self._kbd_settings.disconnect(self._kbd_signal_id)
        self._kbd_settings = None
        self._kbd_signal_id = None
        self._state = "idle"
        self._retry_attempt = 0
