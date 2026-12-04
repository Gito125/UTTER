"""GNOME RemoteDesktop portal Auto-Paste destination (ADR 0008, SRS-TXT-06 safe).

Copies confirmed text to clipboard, hides UTTER so GNOME returns focus to the
previously active terminal/app (e.g., an already-running `agy` session), and
injects ONLY the paste chord (`Shift+Insert`, `Ctrl+Shift+V`, or `Ctrl+V`).
NEVER presses Enter.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from utter.config.settings import xdg_state_home
from utter.destinations.base import DeliveryResult
from utter.destinations.clipboard import ClipboardDestination

logger = logging.getLogger("utter.autopaste")

# Linux evdev keycodes (linux/input-event-codes.h)
KEY_LEFTCTRL = 29
KEY_LEFTSHIFT = 42
KEY_V = 47
KEY_INSERT = 110

PASTE_MODES: tuple[tuple[str, str], ...] = (
    ("universal", "Universal (Shift+Insert)"),
    ("ctrl_shift_v", "Terminal (Ctrl+Shift+V)"),
    ("ctrl_v", "Standard App (Ctrl+V)"),
)

PASTE_MODE_KEYS: frozenset[str] = frozenset(k for k, _ in PASTE_MODES)


def keycode_chord_for_mode(mode: str) -> tuple[int, ...]:
    """Return the evdev keycodes (modifiers first, key last) for a paste shortcut mode."""
    if mode == "ctrl_shift_v":
        return (KEY_LEFTCTRL, KEY_LEFTSHIFT, KEY_V)
    if mode == "ctrl_v":
        return (KEY_LEFTCTRL, KEY_V)
    # Default: Shift+Insert works in Ptyxis, GNOME Terminal, VS Code, and GUI apps
    return (KEY_LEFTSHIFT, KEY_INSERT)


def build_key_events(chord: tuple[int, ...]) -> list[tuple[int, int]]:
    """Expand a key chord into (keycode, state[1=press,0=release]) steps."""
    presses = [(kc, 1) for kc in chord]
    releases = [(kc, 0) for kc in reversed(chord)]
    return presses + releases


def default_restore_token_path() -> Path:
    return xdg_state_home() / "utter" / "portal_restore_token"


class KeyInjectorProtocol(Protocol):
    """Abstract keyboard chord injector so AutoPasteDestination is 100% unit-testable."""

    def ensure_authorized(self) -> tuple[bool, str]: ...

    def send_chord(self, chord: tuple[int, ...]) -> tuple[bool, str]: ...

    def close(self) -> None: ...


class PortalRemoteDesktopInjector:
    """XDG `org.freedesktop.portal.RemoteDesktop` keyboard injector for GNOME Wayland."""

    def __init__(self, *, token_path: Path | None = None) -> None:
        self._token_path = token_path or default_restore_token_path()
        self._bus: Any | None = None
        self._session_handle: str | None = None
        self._lock = threading.Lock()

    def _load_token(self) -> str:
        try:
            if self._token_path.exists():
                return self._token_path.read_text(encoding="utf-8").strip()
        except OSError:
            pass
        return ""

    def _save_token(self, token: str) -> None:
        if not token:
            return
        try:
            self._token_path.parent.mkdir(parents=True, exist_ok=True)
            self._token_path.write_text(token, encoding="utf-8")
            self._token_path.chmod(0o600)
        except OSError:
            pass

    def has_saved_token(self) -> bool:
        """Return True if a persisted GNOME RemoteDesktop restore token exists on disk."""
        return bool(self._load_token())

    @property
    def is_authorized(self) -> bool:
        with self._lock:
            return self._session_handle is not None and self._bus is not None

    def ensure_authorized(self) -> tuple[bool, str]:
        with self._lock:
            if self._session_handle is not None and self._bus is not None:
                return True, "Auto-Paste portal session ready."
            return self._open_session_locked()

    def _open_session_locked(self) -> tuple[bool, str]:
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib

            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._bus = bus
            sender = bus.get_unique_name().lstrip(":").replace(".", "_")

            def call_portal_request(
                method: str,
                signature: str,
                args: tuple[Any, ...],
                req_token: str,
                timeout_s: float = 30.0,
            ) -> tuple[int, dict[str, Any]]:
                req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{req_token}"
                done = threading.Event()
                holder: list[tuple[int, dict[str, Any]]] = []

                def on_response(_c: Any, _s: str, _p: str, _i: str, _sig: str, params: Any) -> None:
                    code, res = params.unpack()
                    holder.append((int(code), dict(res)))
                    done.set()

                sub_id = bus.signal_subscribe(
                    "org.freedesktop.portal.Desktop",
                    "org.freedesktop.portal.Request",
                    "Response",
                    req_path,
                    None,
                    Gio.DBusSignalFlags.NONE,
                    on_response,
                )
                try:
                    bus.call_sync(
                        "org.freedesktop.portal.Desktop",
                        "/org/freedesktop/portal/desktop",
                        "org.freedesktop.portal.RemoteDesktop",
                        method,
                        GLib.Variant(signature, args),
                        None,
                        Gio.DBusCallFlags.NONE,
                        10_000,
                        None,
                    )
                    if not done.wait(timeout_s):
                        return 2, {}
                    return holder[0] if holder else (2, {})
                finally:
                    with contextlib.suppress(Exception):
                        bus.signal_unsubscribe(sub_id)

            # 1. CreateSession
            req1 = f"utter_rd_create_{uuid.uuid4().hex[:8]}"
            sess_tok = f"utter_rd_sess_{uuid.uuid4().hex[:8]}"
            code, res = call_portal_request(
                "CreateSession",
                "(a{sv})",
                (
                    {
                        "handle_token": GLib.Variant("s", req1),
                        "session_handle_token": GLib.Variant("s", sess_tok),
                    },
                ),
                req1,
                timeout_s=10.0,
            )
            if code != 0 or "session_handle" not in res:
                return False, "Could not create GNOME RemoteDesktop portal session."
            session_handle = str(res["session_handle"])

            # 2. SelectDevices (KEYBOARD = 1, persist_mode = 2)
            req2 = f"utter_rd_dev_{uuid.uuid4().hex[:8]}"
            sel_opts: dict[str, Any] = {
                "handle_token": GLib.Variant("s", req2),
                "types": GLib.Variant("u", 1),
                "persist_mode": GLib.Variant("u", 2),
            }
            saved_token = self._load_token()
            if saved_token:
                sel_opts["restore_token"] = GLib.Variant("s", saved_token)

            code, _ = call_portal_request(
                "SelectDevices",
                "(oa{sv})",
                (session_handle, sel_opts),
                req2,
                timeout_s=10.0,
            )
            if code != 0:
                return False, "RemoteDesktop keyboard device selection declined."

            # 3. Start (may show one-time GNOME permission dialog if no restore_token)
            req3 = f"utter_rd_start_{uuid.uuid4().hex[:8]}"
            code, start_res = call_portal_request(
                "Start",
                "(osa{sv})",
                (session_handle, "", {"handle_token": GLib.Variant("s", req3)}),
                req3,
                timeout_s=45.0,
            )
            if code != 0:
                return False, "Auto-Paste permission was cancelled — text copied to clipboard."

            new_token = str(start_res.get("restore_token", ""))
            if new_token:
                self._save_token(new_token)

            self._session_handle = session_handle
            return True, "Auto-Paste permission granted."
        except Exception as exc:
            logger.warning("RemoteDesktop portal failed: %s", exc)
            self._session_handle = None
            return False, f"GNOME RemoteDesktop portal unavailable: {exc}"

    def _send_chord_locked(self, chord: tuple[int, ...]) -> tuple[bool, str]:
        assert self._bus is not None and self._session_handle is not None
        from gi.repository import Gio, GLib

        for keycode, state in build_key_events(chord):
            self._bus.call_sync(
                "org.freedesktop.portal.Desktop",
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.portal.RemoteDesktop",
                "NotifyKeyboardKeycode",
                GLib.Variant(
                    "(oa{sv}iu)",
                    (self._session_handle, {}, int(keycode), int(state)),
                ),
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            )
            time.sleep(0.015)
        return True, "Pasted into active window"

    def send_chord(self, chord: tuple[int, ...]) -> tuple[bool, str]:
        ok, msg = self.ensure_authorized()
        if not ok:
            return False, msg
        with self._lock:
            try:
                return self._send_chord_locked(chord)
            except Exception as first_exc:
                # Compositor may have invalidated the session after lock/suspend; reopen once!
                logger.info("Portal chord failed (%s); re-opening session once.", first_exc)
                self._session_handle = None
                re_ok, re_msg = self._open_session_locked()
                if not re_ok:
                    return False, f"Portal key injection failed: {re_msg}"
                try:
                    return self._send_chord_locked(chord)
                except Exception as exc:
                    self._session_handle = None
                    return False, f"Portal key injection failed: {exc}"

    def close(self) -> None:
        with self._lock:
            if self._bus is not None and self._session_handle is not None:
                with contextlib.suppress(Exception):
                    from gi.repository import Gio

                    self._bus.call_sync(
                        "org.freedesktop.portal.Desktop",
                        self._session_handle,
                        "org.freedesktop.portal.Session",
                        "Close",
                        None,
                        None,
                        Gio.DBusCallFlags.NONE,
                        2000,
                        None,
                    )
            self._session_handle = None


class AutoPasteDestination:
    """Copies text to clipboard, hides UTTER, and pastes into the active window."""

    def __init__(
        self,
        *,
        paste_mode: str = "universal",
        clipboard: ClipboardDestination | None = None,
        injector: KeyInjectorProtocol | None = None,
        before_paste: Callable[[], None] | None = None,
        are_modifiers_held: Callable[[], bool] | None = None,
        focus_delay_s: float = 0.35,
        modifier_wait_timeout_s: float = 1.5,
        modifier_poll_s: float = 0.02,
        modifier_settle_s: float = 0.06,
    ) -> None:
        self._paste_mode = paste_mode if paste_mode in PASTE_MODE_KEYS else "universal"
        self._clipboard = clipboard or ClipboardDestination(
            also_primary=(self._paste_mode == "universal")
        )
        self._injector: KeyInjectorProtocol = injector or PortalRemoteDesktopInjector()
        self._before_paste = before_paste
        self._are_modifiers_held = are_modifiers_held
        self._focus_delay_s = focus_delay_s
        self._modifier_wait_timeout_s = modifier_wait_timeout_s
        self._modifier_poll_s = modifier_poll_s
        self._modifier_settle_s = modifier_settle_s

    @property
    def name(self) -> str:
        return "autopaste"

    @property
    def injector(self) -> KeyInjectorProtocol:
        return self._injector

    def deliver(self, text: str) -> DeliveryResult:
        if not text:
            return DeliveryResult(ok=False, message="Nothing to paste", error_detail="Empty text.")

        # Step 1: Always copy safely to clipboard first so text is never lost!
        copy_res = self._clipboard.deliver(text)
        if not copy_res.ok:
            return copy_res

        # Step 2: Ensure portal permission before hiding window
        auth_ok, auth_msg = self._injector.ensure_authorized()
        if not auth_ok:
            # Graceful fallback: text is ALREADY in clipboard!
            return DeliveryResult(
                ok=True,
                message="Copied (Auto-Paste unavailable — press Ctrl+Shift+V)",
                error_detail=auth_msg,
            )

        # Step 2.5: Wait until Super/Alt modifiers are released so injected Ctrl+V never turns
        # into a mangled Super+Alt+Ctrl+V GNOME shortcut!
        if self._are_modifiers_held is not None and self._are_modifiers_held():
            deadline = time.monotonic() + self._modifier_wait_timeout_s
            while self._are_modifiers_held():
                if time.monotonic() >= deadline:
                    return DeliveryResult(
                        ok=True,
                        message="Copied (keys still held — paste with Ctrl+V)",
                        error_detail="Super/Alt modifiers still held after timeout.",
                    )
                time.sleep(self._modifier_poll_s)
            if self._modifier_settle_s > 0:
                time.sleep(self._modifier_settle_s)

        # Step 3: Hide UTTER so GNOME restores focus to the open agy/CLI window
        if self._before_paste is not None:
            self._before_paste()
        if self._focus_delay_s > 0:
            time.sleep(self._focus_delay_s)

        # Step 4: Send paste chord ONLY (never Enter!)
        chord = keycode_chord_for_mode(self._paste_mode)
        sent_ok, sent_msg = self._injector.send_chord(chord)
        if sent_ok:
            return DeliveryResult(ok=True, message="Pasted into active window")
        return DeliveryResult(
            ok=True,
            message="Copied (Auto-Paste fallback — press Ctrl+Shift+V)",
            error_detail=sent_msg,
        )
