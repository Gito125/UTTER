"""Wayland-safe clipboard destination (wl-copy primary + Gdk.Clipboard fallback)."""

from __future__ import annotations

import shutil
import subprocess

from utter.destinations.base import DeliveryResult


class ClipboardDestination:
    """Copies confirmed transcript text to the active Wayland/GNOME clipboard.

    Prefers `wl-copy` when available because it persists clipboard ownership
    reliably even after the UTTER pop-up window hides. Optionally mirrors to
    the Wayland PRIMARY selection (`--primary`) so universal `Shift+Insert`
    pasting works across terminals and GUI apps alike.
    """

    def __init__(self, *, prefer_wl_copy: bool = True, also_primary: bool = False) -> None:
        self._prefer_wl_copy = prefer_wl_copy
        self._also_primary = also_primary

    @property
    def name(self) -> str:
        return "clipboard"

    def deliver(self, text: str) -> DeliveryResult:
        if not text:
            return DeliveryResult(
                ok=False,
                message="Nothing to copy",
                error_detail="Transcript is empty.",
            )

        wl_err = ""
        if self._prefer_wl_copy and shutil.which("wl-copy"):
            ok, wl_err = self._copy_via_wl_copy(text, primary=False)
            if ok:
                if self._also_primary:
                    # Best-effort mirror to PRIMARY selection for Shift+Insert terminals
                    self._copy_via_wl_copy(text, primary=True)
                return DeliveryResult(
                    ok=True,
                    message="Copied — paste with Ctrl+Shift+V",
                )

        ok, gdk_err = self._copy_via_gdk(text)
        if ok:
            return DeliveryResult(
                ok=True,
                message="Copied — paste with Ctrl+Shift+V",
            )

        detail = gdk_err or wl_err or "No working Wayland clipboard backend available."
        return DeliveryResult(
            ok=False,
            message="Failed to copy to clipboard",
            error_detail=detail,
        )

    @staticmethod
    def _copy_via_wl_copy(text: str, *, primary: bool = False) -> tuple[bool, str]:
        cmd = ["wl-copy", "--type", "text/plain;charset=utf-8"]
        if primary:
            cmd.insert(1, "--primary")
        try:
            # Must use DEVNULL (not capture_output=True): wl-copy forks a background
            # clipboard daemon that inherits open stdout/stderr pipes and would block run().
            proc = subprocess.run(
                cmd,
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, str(exc)
        if proc.returncode == 0:
            return True, ""
        return False, f"wl-copy exited with status {proc.returncode}"

    @staticmethod
    def _copy_via_gdk(text: str) -> tuple[bool, str]:
        try:
            import gi

            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk

            display = Gdk.Display.get_default()
            if display is None:
                return False, "No active Gdk.Display available."
            display.get_clipboard().set(text)
            return True, ""
        except Exception as exc:
            return False, str(exc)
