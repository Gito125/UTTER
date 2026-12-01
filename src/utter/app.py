"""Single-instance libadwaita application for UTTER (ADR 0001 & ADR 0006)."""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from utter import APP_ID, APP_NAME, __version__  # noqa: E402
from utter.audio.capture import GStreamerAudioCapture  # noqa: E402
from utter.config.settings import default_log_path, load_settings  # noqa: E402
from utter.core.controller import UtterController  # noqa: E402
from utter.core.state import AppState  # noqa: E402
from utter.destinations.clipboard import ClipboardDestination  # noqa: E402
from utter.destinations.registry import DestinationManager  # noqa: E402
from utter.system.shortcuts import (  # noqa: E402
    PortalHoldShortcut,
    cleanup_stale_utter_shortcuts,
    install_gnome_shortcut,
    is_gnome_shortcut_installed,
    remove_gnome_shortcut,
)
from utter.ui.window import UtterWindow, load_app_css  # noqa: E402


def register_app_icons() -> None:
    """Register UTTER's bundled icons with GTK and set the default window icon."""
    display = Gdk.Display.get_default()
    if display is not None:
        repo_icons = Path(__file__).resolve().parents[2] / "data" / "icons"
        if repo_icons.is_dir():
            theme = Gtk.IconTheme.get_for_display(display)
            theme.add_search_path(str(repo_icons))
    Gtk.Window.set_default_icon_name(APP_ID)


def configure_logging() -> None:
    """Configure local rotating operational logging (never logs raw audio or transcripts)."""
    log_path = default_log_path()
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = logging.handlers.RotatingFileHandler(
            log_path,
            maxBytes=1_048_576,
            backupCount=3,
            encoding="utf-8",
        )
    except OSError:
        handler = logging.StreamHandler()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[handler],
    )


def _glib_dispatch(fn: Any) -> None:
    GLib.idle_add(lambda: (fn(), False)[1])


class UtterApplication(Adw.Application):
    """Single-instance GNOME desktop application handling `--toggle` and `--show`."""

    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self._window: UtterWindow | None = None
        self._controller: UtterController | None = None
        self._portal_hold: PortalHoldShortcut | None = None
        self._background_held = False

        self.add_main_option(
            "toggle",
            ord("t"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Show UTTER and toggle recording",
            None,
        )
        self.add_main_option(
            "show",
            ord("s"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Show and focus the UTTER window",
            None,
        )
        self.add_main_option(
            "background",
            ord("b"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Start quietly in the background with model preloading",
            None,
        )
        self.add_main_option(
            "quit",
            ord("q"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Cleanly quit the running UTTER instance",
            None,
        )

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        configure_logging()
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        register_app_icons()
        load_app_css()

        settings = load_settings()
        audio = GStreamerAudioCapture(dispatch=_glib_dispatch)
        clipboard = ClipboardDestination()
        dest_mgr = DestinationManager(
            before_paste=lambda: _glib_dispatch(self._hide_window),
        )
        self._controller = UtterController(
            settings=settings,
            audio=audio,
            destination=clipboard,
            destination_manager=dest_mgr,
            dispatch=_glib_dispatch,
        )
        audio.set_notice_callback(self._controller.notify)

        # Keep single instance alive in background when window hides (ADR 0006)
        self.hold()
        self._background_held = True
        self.sync_hold_shortcut()

    def sync_hold_shortcut(self) -> None:
        """Start or stop XDG GlobalShortcuts Hold mode and keep Toggle shortcut in sync."""
        if self._controller is None:
            return
        if self._controller.settings.recording_mode == "hold":
            cleanup_stale_utter_shortcuts()
            if is_gnome_shortcut_installed():
                # Avoid GNOME custom toggle shortcut stealing the exact same Super+Alt+Space chord
                remove_gnome_shortcut()
            if self._portal_hold is None:
                self._portal_hold = PortalHoldShortcut(
                    on_press=self._on_portal_hold_press,
                    on_release=self._on_portal_hold_release,
                    on_status=self._on_portal_hold_status,
                    shortcut=self._controller.settings.shortcut,
                )
            ok = self._portal_hold.start()
            if not ok:
                self._controller.notify(
                    "Hold mode portal unavailable — switch to Toggle mode for Super+Alt+Space."
                )
        else:
            if self._portal_hold is not None:
                self._portal_hold.stop()
                self._portal_hold = None
            if not is_gnome_shortcut_installed():
                install_gnome_shortcut(self._controller.settings.shortcut)

    def _on_portal_hold_status(self, _ok: bool, message: str) -> None:
        if self._controller is not None:
            self._controller.notify(message)

    def _on_portal_hold_press(self) -> None:
        if self._controller is None or self._controller.state == AppState.RECORDING:
            return
        win = self._ensure_window()
        win.present()
        self._controller.start_recording()

    def _on_portal_hold_release(self) -> None:
        if self._controller is not None and self._controller.state == AppState.RECORDING:
            self._controller.stop_recording()

    def _ensure_window(self) -> UtterWindow:
        if self._window is None:
            assert self._controller is not None
            self._window = UtterWindow(
                application=self,
                controller=self._controller,
                on_hide_requested=self._hide_window,
                on_quit_requested=self._quit_cleanly,
                on_mode_changed=self.sync_hold_shortcut,
            )
            self._window.connect("close-request", self._on_window_close_request)
        return self._window

    def _on_window_close_request(self, _win: Any) -> bool:
        # Never leave a live microphone recording invisibly in the background on window close
        if self._controller is not None and self._controller.state == AppState.RECORDING:
            self._controller.cancel()
        self._hide_window()
        return True  # Hide to background instead of destroying window

    def _hide_window(self) -> None:
        if self._window is not None:
            self._window.set_visible(False)

    def _quit_cleanly(self) -> None:
        if self._portal_hold is not None:
            self._portal_hold.stop()
            self._portal_hold = None
        if self._controller is not None:
            self._controller.shutdown()
        if self._background_held:
            self._background_held = False
            self.release()
        self.quit()

    def do_shutdown(self) -> None:
        if self._portal_hold is not None:
            self._portal_hold.stop()
            self._portal_hold = None
        if self._controller is not None:
            self._controller.shutdown()
        Adw.Application.do_shutdown(self)

    def do_activate(self) -> None:
        win = self._ensure_window()
        assert self._controller is not None
        self._controller.preload_engine()
        win.present()

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        opts = command_line.get_options_dict()
        if opts.contains("quit"):
            self._quit_cleanly()
            return 0

        toggle = opts.contains("toggle")
        show = opts.contains("show")
        background = opts.contains("background")

        win = self._ensure_window()
        assert self._controller is not None

        if background and not toggle and not show:
            self._controller.preload_engine()
            return 0

        win.present()
        if toggle:
            self._controller.toggle_recording()
        else:
            self._controller.preload_engine()
        return 0


def run_gui(argv: list[str]) -> int:
    app = UtterApplication()
    return int(app.run(argv))


def version_string() -> str:
    return f"{APP_NAME} {__version__}"
