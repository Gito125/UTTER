"""Unit tests for GNOME shortcut formatting and XDG login autostart."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from utter.system.autostart import is_autostart_enabled, set_autostart
from utter.system.shortcuts import (
    HoldKeyDebouncer,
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


def test_hold_key_debouncer_absorbs_repeat_flicker_and_initial_pulse() -> None:
    now = 0.0
    events: list[str] = []
    pending: dict[int, tuple[int, Callable[[], bool]]] = {}
    next_id = 1

    def schedule(delay_ms: int, cb: Callable[[], bool]) -> int:
        nonlocal next_id
        tid = next_id
        next_id += 1
        pending[tid] = (delay_ms, cb)
        return tid

    def cancel(tid: int) -> None:
        pending.pop(tid, None)

    deb = HoldKeyDebouncer(
        on_press=lambda: events.append("press"),
        on_release=lambda: events.append("release"),
        schedule_fn=schedule,
        cancel_fn=cancel,
        clock_fn=lambda: now,
    )

    # 1. Initial press followed by immediate 2ms compositor pulse -> uses 620ms window
    deb.handle_activated()
    assert events == ["press"]
    now += 0.002
    deb.handle_deactivated()
    assert len(pending) == 1
    first_delay = next(iter(pending.values()))[0]
    assert first_delay == 620

    # 2. Key-repeat kicks in at 500ms and flickers every 30ms -> zero spurious press/release!
    now = 0.500
    for _ in range(15):
        deb.handle_activated()
        now += 0.005
        deb.handle_deactivated()
        now += 0.025
    assert events == ["press"]
    assert deb.is_held is True
    assert len(pending) == 1
    assert next(iter(pending.values()))[0] == 180

    # 3. Real release: timer expires without another Activated -> single clean release!
    _delay, cb = next(iter(pending.values()))
    pending.clear()
    cb()
    assert events == ["press", "release"]
    assert deb.is_held is False
