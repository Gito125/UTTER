"""Unit tests for GNOME shortcut formatting and XDG login autostart."""

from __future__ import annotations

from pathlib import Path

from utter.system.autostart import is_autostart_enabled, set_autostart
from utter.system.shortcuts import (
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
