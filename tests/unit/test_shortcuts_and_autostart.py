"""Unit tests for GNOME shortcut formatting and XDG login autostart."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

from utter.cli import main as cli_main
from utter.config.settings import UtterSettings
from utter.core.hold_gesture import HoldGestureSummary
from utter.system.autostart import is_autostart_enabled, set_autostart
from utter.system.shortcuts import (
    PortalHoldShortcut,
    format_gsettings_string_list,
    parse_gsettings_string_list,
    to_gnome_binding,
    to_portal_trigger,
)


def test_shortcut_accelerator_conversions() -> None:
    assert to_gnome_binding("Super+Alt+Space") == "<Super><Alt>space"
    assert to_gnome_binding("Ctrl+Alt+Space") == "<Primary><Alt>space"
    assert to_portal_trigger("Super+Alt+Space") == "LOGO+ALT+space"
    assert to_portal_trigger("Ctrl+Shift+R") == "CTRL+SHIFT+r"


def test_gsettings_list_round_trip() -> None:
    assert parse_gsettings_string_list("@as []") == []
    assert format_gsettings_string_list([]) == "@as []"

    slots = ["/org/gnome/a/", "/org/gnome/b/"]
    encoded = format_gsettings_string_list(slots)
    assert parse_gsettings_string_list(encoded) == slots


def test_autostart_desktop_toggle(tmp_path: Path) -> None:
    assert is_autostart_enabled(tmp_path) is False

    ok, _msg = set_autostart(True, utter_bin="/opt/utter/utter", config_home=tmp_path)
    assert ok is True
    assert is_autostart_enabled(tmp_path) is True
    content = (tmp_path / "autostart" / "dev.utter.Utter.desktop").read_text(encoding="utf-8")
    assert 'Exec="/opt/utter/utter" --background' in content
    assert "Icon=dev.utter.Utter" in content

    ok2, _msg2 = set_autostart(False, config_home=tmp_path)
    assert ok2 is True
    assert is_autostart_enabled(tmp_path) is False


class _FakeVariant:
    def __init__(self, payload: Any) -> None:
        self._payload = payload

    def unpack(self) -> Any:
        return self._payload


class _FakeDBus:
    """In-memory stand-in for Gio.DBusConnection to test PortalHoldShortcut lifecycle."""

    def __init__(self, *, fail_create_call: bool = False) -> None:
        self.fail_create_call = fail_create_call
        self.next_sub = 1
        self.subs: dict[int, tuple[str, str, str | None, Callable[..., None]]] = {}
        self.sync_calls: list[tuple[str, str]] = []
        self.async_calls: list[tuple[str, str, Any]] = []

    def get_unique_name(self) -> str:
        return ":1.42"

    def signal_subscribe(
        self,
        _sender: str,
        iface: str,
        member: str,
        path: str | None,
        _arg0: str | None,
        _flags: Any,
        callback: Callable[..., None],
    ) -> int:
        sid = self.next_sub
        self.next_sub += 1
        self.subs[sid] = (iface, member, path, callback)
        return sid

    def signal_unsubscribe(self, sid: int) -> None:
        self.subs.pop(sid, None)

    def call_sync(
        self,
        _bus: str,
        _path: str,
        iface: str,
        method: str,
        *_args: Any,
    ) -> Any:
        self.sync_calls.append((iface, method))
        return ()

    def call(
        self,
        _bus: str,
        _path: str,
        iface: str,
        method: str,
        _params: Any,
        _reply: Any,
        _flags: Any,
        _timeout: int,
        _cancellable: Any,
        callback: Callable[..., None] | None,
    ) -> None:
        self.async_calls.append((iface, method, callback))
        if callback is not None:
            callback(self, method)

    def call_finish(self, method: Any) -> Any:
        if method == "CreateSession" and self.fail_create_call:
            raise RuntimeError("NotAllowed: An app id is required")
        return ()

    def emit(self, iface: str, member: str, path: str, payload: Any) -> None:
        for _sid, (s_iface, s_member, s_path, cb) in list(self.subs.items()):
            if s_iface == iface and s_member == member and (s_path is None or s_path == path):
                cb(self, ":1.1", path, iface, member, _FakeVariant(payload))


def test_portal_hold_shortcut_registers_host_app_id_binds_and_recovers_on_close() -> None:
    bus = _FakeDBus()
    scheduled: list[tuple[int, Callable[[], bool]]] = []
    presses: list[str] = []
    releases: list[HoldGestureSummary] = []
    statuses: list[tuple[bool, str]] = []

    def sched(ms: int, cb: Callable[[], bool]) -> int:
        scheduled.append((ms, cb))
        return len(scheduled)

    portal = PortalHoldShortcut(
        on_press=presses.append,
        on_release=releases.append,
        on_status=lambda ok, msg: statuses.append((ok, msg)),
        bus_factory=lambda: bus,
        schedule_fn=sched,
        cancel_fn=lambda _tid: None,
        idle_fn=lambda fn: fn(),
        repeat_reader=lambda: (True, 500, 30),
    )

    assert portal.start() is True
    # Must register host app_id before CreateSession so non-.desktop launches work!
    assert ("org.freedesktop.host.portal.Registry", "Register") in bus.sync_calls
    assert portal.state == "creating"

    # Simulate CreateSession Response -> transitions to binding
    create_path = next(
        p for iface, mem, p, _cb in bus.subs.values() if iface == "org.freedesktop.portal.Request"
    )
    assert create_path is not None
    session_path = "/org/freedesktop/portal/desktop/session/1_42/utter_sess_test"
    bus.emit(
        "org.freedesktop.portal.Request",
        "Response",
        create_path,
        (0, {"session_handle": session_path}),
    )
    assert portal.state == "binding"

    # Simulate BindShortcuts Response -> ready with bound trigger
    bind_path = next(
        p for iface, mem, p, _cb in bus.subs.values() if iface == "org.freedesktop.portal.Request"
    )
    assert bind_path is not None
    bus.emit(
        "org.freedesktop.portal.Request",
        "Response",
        bind_path,
        (0, {"shortcuts": [("utter-hold", {"trigger_description": "Press <Alt><Super>space"})]}),
    )
    assert portal.state == "ready"
    assert portal.is_active is True
    assert portal.bound_trigger == "Press <Alt><Super>space"
    assert statuses[-1][0] is True

    # Emit Activated with activation_token -> delivered to on_press
    bus.emit(
        "org.freedesktop.portal.GlobalShortcuts",
        "Activated",
        "/org/freedesktop/portal/desktop",
        (session_path, "utter-hold", 10000, {"activation_token": "wayland-tok-123"}),
    )
    assert presses == ["wayland-tok-123"]
    assert portal.is_held is True

    # Simulate Session::Closed -> resets held gesture and schedules reconnect
    bus.emit("org.freedesktop.portal.Session", "Closed", session_path, ())
    assert portal.state == "failed"
    assert portal.is_held is False
    assert any(delay == 1000 for delay, _cb in scheduled)

    portal.stop()
    assert portal.state == "idle"


def test_portal_hold_shortcut_surfaces_create_session_error_and_retries() -> None:
    bus = _FakeDBus(fail_create_call=True)
    scheduled: list[tuple[int, Callable[[], bool]]] = []
    statuses: list[tuple[bool, str]] = []

    portal = PortalHoldShortcut(
        on_press=lambda _t: None,
        on_release=lambda _s: None,
        on_status=lambda ok, msg: statuses.append((ok, msg)),
        bus_factory=lambda: bus,
        schedule_fn=lambda ms, cb: (scheduled.append((ms, cb)), len(scheduled))[1],
        cancel_fn=lambda _tid: None,
        idle_fn=lambda fn: fn(),
        repeat_reader=lambda: (True, 500, 30),
    )
    portal.start()
    assert portal.state == "failed"
    assert statuses and statuses[-1][0] is False
    assert any(delay == 1000 for delay, _cb in scheduled)
    portal.stop()


def test_cli_install_shortcut_skips_in_hold_mode_without_force(capsys: Any) -> None:
    with (
        patch(
            "utter.config.settings.load_settings", return_value=UtterSettings(recording_mode="hold")
        ),
        patch("utter.system.shortcuts.install_gnome_shortcut") as mock_install,
    ):
        rc = cli_main(["--install-shortcut"])
        assert rc == 0
        mock_install.assert_not_called()
        assert "Hold mode" in capsys.readouterr().out

        mock_install.return_value = (True, "Global shortcut Super+Alt+Space enabled.")
        rc_force = cli_main(["--install-shortcut", "--force"])
        assert rc_force == 0
        mock_install.assert_called_once()
