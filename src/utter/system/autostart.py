"""Opt-in XDG login autostart helper (~/.config/autostart/dev.utter.Utter.desktop)."""

from __future__ import annotations

from pathlib import Path

from utter import APP_ID, APP_NAME, APP_TAGLINE
from utter.config.settings import xdg_config_home
from utter.system.shortcuts import discover_utter_bin


def autostart_desktop_path(config_home: Path | None = None) -> Path:
    base = config_home if config_home is not None else xdg_config_home()
    return base / "autostart" / f"{APP_ID}.desktop"


def is_autostart_enabled(config_home: Path | None = None) -> bool:
    return autostart_desktop_path(config_home).exists()


def render_autostart_desktop(utter_bin: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={APP_NAME}\n"
        f"Comment={APP_TAGLINE} Start UTTER quietly in the background.\n"
        f'Exec="{utter_bin}" --background\n'
        f"Icon={APP_ID}\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def set_autostart(
    enabled: bool,
    *,
    utter_bin: str | None = None,
    config_home: Path | None = None,
) -> tuple[bool, str]:
    """Create or remove the XDG autostart entry for UTTER."""
    path = autostart_desktop_path(config_home)
    try:
        if enabled:
            path.parent.mkdir(parents=True, exist_ok=True)
            bin_path = utter_bin or discover_utter_bin()
            path.write_text(render_autostart_desktop(bin_path), encoding="utf-8")
            return True, "Autostart at login enabled."
        if path.exists():
            path.unlink()
        return True, "Autostart at login disabled."
    except OSError as exc:
        return False, f"Could not update autostart entry: {exc}"
