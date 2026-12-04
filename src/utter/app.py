"""Single-instance libadwaita application for UTTER (ADR 0001 & ADR 0006)."""

from __future__ import annotations

import logging
import logging.handlers
import threading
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
from utter.core.hold_gesture import HoldGestureSummary  # noqa: E402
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


def _are_hold_modifiers_held() -> bool:
    """Thread-safe query of whether Super/Alt/Meta are currently held on the GTK seat."""
    done = threading.Event()
    held = False

    def _query() -> bool:
        nonlocal held
        try:
            display = Gdk.Display.get_default()
            seat = display.get_default_seat() if display is not None else None
            kbd = seat.get_keyboard() if seat is not None else None
            if kbd is not None:
                state = kbd.get_modifier_state()
                held = bool(
                    state
                    & (
                        Gdk.ModifierType.SUPER_MASK
                        | Gdk.ModifierType.ALT_MASK
                        | Gdk.ModifierType.META_MASK
                    )
                )
        except Exception:
            held = False
        done.set()
        return False

    GLib.idle_add(_query)
    done.wait(timeout=0.1)
    return held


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
        self._pending_hold_start = False
        self._pending_hold_token = ""
        self._hybrid_toggle_active = False
        self._suppress_next_hold_release = False
        self._hold_repeat_warned = False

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
            are_modifiers_held=_are_hold_modifiers_held,
        )
        self._controller = UtterController(
            settings=settings,
            audio=audio,
            destination=clipboard,
            destination_manager=dest_mgr,
            dispatch=_glib_dispatch,
        )
        self._controller.sm.on_state_change(self._on_controller_state_changed)
        audio.set_notice_callback(self._controller.notify)

        # Keep single instance alive in background when window hides (ADR 0006)
        self.hold()
        self._background_held = True
        self.sync_hold_shortcut()

    def _on_controller_state_changed(self, _prev: AppState, current: AppState) -> None:
        if current == AppState.IDLE and self._pending_hold_start:
            token = self._pending_hold_token
            self._pending_hold_start = False
            self._pending_hold_token = ""
            if self._portal_hold is not None and self._portal_hold.is_held:
                self._on_portal_hold_press(token)

    def sync_hold_shortcut(self) -> None:
        """Start or stop XDG GlobalShortcuts Hold mode and keep Toggle shortcut in sync."""
        if self._controller is None:
            return
        if self._controller.settings.recording_mode == "hold":
            cleanup_stale_utter_shortcuts()
            removed_toggle = False
            if is_gnome_shortcut_installed():
                # Temporarily free Super+Alt+Space so GNOME lets GlobalShortcuts claim it cleanly
                remove_gnome_shortcut()
                removed_toggle = True
            if self._portal_hold is None:
                self._portal_hold = PortalHoldShortcut(
                    on_press=self._on_portal_hold_press,
                    on_release=self._on_portal_hold_release,
                    on_status=self._on_portal_hold_status,
                    shortcut=self._controller.settings.shortcut,
                )
            ok = self._portal_hold.start()
            if not ok:
                if removed_toggle or not is_gnome_shortcut_installed():
                    install_gnome_shortcut(self._controller.settings.shortcut)
                self._controller.notify(
                    "Hold mode portal unavailable — Toggle shortcut kept active."
                )
        else:
            self._pending_hold_start = False
            self._pending_hold_token = ""
            self._hybrid_toggle_active = False
            self._suppress_next_hold_release = False
            if self._portal_hold is not None:
                self._portal_hold.stop()
                self._portal_hold = None
            if not is_gnome_shortcut_installed():
                install_gnome_shortcut(self._controller.settings.shortcut)
        if self._window is not None:
            self._window.sync_shortcut_row_status()

    def _portal_hold_status_info(self) -> tuple[str, str]:
        """Expose current Hold portal state & bound trigger to Settings UI."""
        if self._portal_hold is None:
            return "idle", ""
        return self._portal_hold.state, self._portal_hold.bound_trigger

    def _on_portal_hold_status(self, ok: bool, message: str) -> None:
        if self._controller is None:
            return
        if ok:
            # Ensure no conflicting Toggle binding remains once Hold is confirmed active
            if is_gnome_shortcut_installed():
                remove_gnome_shortcut()
            if (
                self._portal_hold is not None
                and not self._portal_hold.repeat_enabled
                and not self._hold_repeat_warned
            ):
                self._hold_repeat_warned = True
                self._controller.notify(
                    "Keyboard repeat is off — Hold mode uses Tap-to-Toggle fallback."
                )
            else:
                self._controller.notify(message)
        else:
            # Never leave the user with zero working global shortcut if Hold fails
            if not is_gnome_shortcut_installed():
                install_gnome_shortcut(self._controller.settings.shortcut)
            self._controller.notify(message)
        if self._window is not None:
            self._window.sync_shortcut_row_status()

    def _on_portal_hold_press(self, activation_token: str = "") -> None:
        if self._controller is None:
            return

        # Hybrid tap-to-toggle: 2nd press stops the hands-free recording
        if self._hybrid_toggle_active and self._controller.state == AppState.RECORDING:
            self._hybrid_toggle_active = False
            self._suppress_next_hold_release = True
            self._controller.stop_hold_recording()
            return

        # Press arrived while previous clip is finalizing or delivering -> queue it!
        if self._controller.state in (AppState.FINALIZING, AppState.COPIED):
            self._pending_hold_start = True
            self._pending_hold_token = activation_token
            return

        if self._controller.state == AppState.RECORDING:
            return

        self._suppress_next_hold_release = False
        self._hybrid_toggle_active = False
        win = self._ensure_window()
        # Start audio capture BEFORE presenting window so first syllable is never clipped
        self._controller.start_recording(origin="hold")
        win.present_with_token(activation_token)

    def _on_portal_hold_release(self, summary: HoldGestureSummary) -> None:
        self._pending_hold_start = False
        self._pending_hold_token = ""

        if self._suppress_next_hold_release:
            self._suppress_next_hold_release = False
            return

        if (
            self._controller is None
            or self._controller.state != AppState.RECORDING
            or self._controller.recording_origin != "hold"
        ):
            return

        if summary.kind == "tap":
            repeat_off = self._portal_hold is not None and not self._portal_hold.repeat_enabled
            effective_tap = "toggle" if repeat_off else self._controller.settings.hold_tap_action
            if effective_tap == "toggle":
                self._hybrid_toggle_active = True
                return
            self._controller.cancel_hold_tap()
            self._hide_window()
            return

        self._controller.stop_hold_recording()

    def _on_window_modifiers_released(self) -> None:
        if self._portal_hold is not None and self._portal_hold.is_held:
            self._portal_hold.notify_modifiers_released()

    def _on_window_gesture_reset(self) -> None:
        self._pending_hold_start = False
        self._pending_hold_token = ""
        self._hybrid_toggle_active = False
        self._suppress_next_hold_release = False
        if self._portal_hold is not None:
            self._portal_hold.reset_gesture()

    def _ensure_window(self) -> UtterWindow:
        if self._window is None:
            assert self._controller is not None
            self._window = UtterWindow(
                application=self,
                controller=self._controller,
                on_hide_requested=self._hide_window,
                on_quit_requested=self._quit_cleanly,
                on_mode_changed=self.sync_hold_shortcut,
                on_hold_modifiers_released=self._on_window_modifiers_released,
                on_hold_gesture_reset=self._on_window_gesture_reset,
                get_hold_status=self._portal_hold_status_info,
            )
            self._window.connect("close-request", self._on_window_close_request)
        return self._window

    def _on_window_close_request(self, _win: Any) -> bool:
        self._on_window_gesture_reset()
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
