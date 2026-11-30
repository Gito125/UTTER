"""GNOME custom keybinding (Toggle) & XDG GlobalShortcuts portal (Hold) integration.

Compliant with Wayland security boundaries (ADR 0007): zero `/dev/input` hacks.
"""

from __future__ import annotations

import ast
import contextlib
import logging
import shutil
import subprocess
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger("utter.shortcuts")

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


def discover_utter_bin() -> str:
    """Locate the runnable `utter` executable for .desktop and GNOME shortcuts."""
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


def is_gnome_shortcut_installed() -> bool:
    """Return True if UTTER's custom toggle shortcut is registered in GNOME."""
    if not shutil.which("gsettings"):
        return False
    ok, out = _run_gsettings("get", MEDIA_KEYS_SCHEMA, "custom-keybindings")
    if not ok:
        return False
    return UTTER_SLOT_PATH in parse_gsettings_string_list(out)


def install_gnome_shortcut(
    shortcut: str = "Super+Alt+Space",
    utter_bin: str | None = None,
) -> tuple[bool, str]:
    """Register UTTER's toggle shortcut in GNOME without clobbering existing shortcuts."""
    if not shutil.which("gsettings"):
        return False, "gsettings not available on this system."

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


class PortalHoldShortcut:
    """XDG GlobalShortcuts portal v2 client for Wayland Hold-to-Record (ADR 0007).

    Listens for `Activated` (press -> start recording) and `Deactivated`
    (release -> stop recording) signals on the GNOME 51 portal session.
    """

    def __init__(
        self,
        *,
        on_press: Callable[[], None],
        on_release: Callable[[], None],
        shortcut: str = "Super+Alt+Space",
    ) -> None:
        self._on_press = on_press
        self._on_release = on_release
        self._shortcut = shortcut
        self._bus: Any | None = None
        self._session_handle: str | None = None
        self._sub_ids: list[int] = []

    @property
    def is_active(self) -> bool:
        return self._session_handle is not None

    def start(self) -> bool:
        """Create a GlobalShortcuts portal session and bind UTTER's hold shortcut."""
        if self._bus is not None:
            return True
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib

            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._bus = bus

            # Subscribe to Activated & Deactivated signals globally for our shortcut ID
            for sig_name, cb in (
                ("Activated", self._on_activated),
                ("Deactivated", self._on_deactivated),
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

            token = f"utter_sess_{uuid.uuid4().hex[:8]}"
            req_token = f"utter_req_{uuid.uuid4().hex[:8]}"
            options = {
                "handle_token": GLib.Variant("s", req_token),
                "session_handle_token": GLib.Variant("s", token),
            }
            sender = bus.get_unique_name().lstrip(":").replace(".", "_")
            req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{req_token}"

            # Listen for CreateSession Response to receive session_handle and bind shortcuts
            resp_sub = bus.signal_subscribe(
                "org.freedesktop.portal.Desktop",
                "org.freedesktop.portal.Request",
                "Response",
                req_path,
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_create_session_response,
            )
            self._sub_ids.append(int(resp_sub))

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
                None,
            )
            return True
        except Exception as exc:
            logger.warning("GlobalShortcuts portal unavailable: %s", exc)
            self.stop()
            return False

    def _on_create_session_response(
        self,
        _conn: Any,
        _sender: str,
        _path: str,
        _iface: str,
        _sig: str,
        params: Any,
    ) -> None:
        code, results = params.unpack()
        if code != 0 or "session_handle" not in results:
            return
        self._session_handle = str(results["session_handle"])
        self._bind_hold_shortcut()

    def _bind_hold_shortcut(self) -> None:
        if self._bus is None or self._session_handle is None:
            return
        try:
            from gi.repository import Gio, GLib

            req_token = f"utter_bind_{uuid.uuid4().hex[:8]}"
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
                None,
            )
        except Exception as exc:
            logger.warning("Failed to bind portal hold shortcut: %s", exc)

    def _on_activated(
        self,
        _conn: Any,
        _sender: str,
        _path: str,
        _iface: str,
        _sig: str,
        params: Any,
    ) -> None:
        session_handle, shortcut_id, _ts, _opts = params.unpack()
        if session_handle == self._session_handle and shortcut_id == "utter-hold":
            self._on_press()

    def _on_deactivated(
        self,
        _conn: Any,
        _sender: str,
        _path: str,
        _iface: str,
        _sig: str,
        params: Any,
    ) -> None:
        session_handle, shortcut_id, _ts, _opts = params.unpack()
        if session_handle == self._session_handle and shortcut_id == "utter-hold":
            self._on_release()

    def stop(self) -> None:
        if self._bus is not None:
            for sid in self._sub_ids:
                with contextlib.suppress(Exception):
                    self._bus.signal_unsubscribe(sid)
            if self._session_handle is not None:
                try:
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
                except Exception:
                    pass
        self._sub_ids.clear()
        self._session_handle = None
        self._bus = None
