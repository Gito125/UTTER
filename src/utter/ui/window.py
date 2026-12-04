"""Quiet UTTER GTK4 + libadwaita pop-up window (Phase 3 UI Overhaul & Fine-Tuning)."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

from utter import APP_ID, APP_NAME, APP_TAGLINE  # noqa: E402
from utter.audio.capture import (  # noqa: E402
    AUTO_MIC_NODE,
    SYSTEM_DEFAULT_MIC_NODE,
    AudioDevice,
    list_microphones,
    resolve_microphone,
)
from utter.config.history import HistoryEntry, format_relative_time  # noqa: E402
from utter.config.models import inspect_model_cache  # noqa: E402
from utter.config.settings import MODEL_PROFILES  # noqa: E402
from utter.core.controller import EngineTelemetry, UtterController  # noqa: E402
from utter.core.session import DictationSession  # noqa: E402
from utter.core.state import AppState, EngineState, ErrorInfo  # noqa: E402
from utter.destinations.autopaste import PASTE_MODES  # noqa: E402
from utter.destinations.base import DeliveryResult  # noqa: E402
from utter.destinations.registry import (  # noqa: E402
    DEFAULT_DESTINATION_KEY,
    DESTINATION_PROFILES,
    DESTINATIONS_BY_KEY,
)
from utter.destinations.tmux import TmuxPane, list_tmux_panes  # noqa: E402
from utter.system.autostart import is_autostart_enabled, set_autostart  # noqa: E402
from utter.system.shortcuts import (  # noqa: E402
    gnome_shortcut_status,
    install_gnome_shortcut,
)
from utter.ui.widgets.waveform import WaveformWidget  # noqa: E402

CSS_PATH = Path(__file__).resolve().parent / "style.css"
LOGO_SVG_PATH = Path(__file__).resolve().parents[3] / "data" / "icons" / f"{APP_ID}.svg"
_LIVE_CARET = " ▍"
HOLD_TAP_MODES: tuple[tuple[str, str], ...] = (
    ("cancel", "Cancel quietly (default)"),
    ("toggle", "Tap to toggle (experimental)"),
)


def load_app_css() -> None:
    """Install the Quiet UTTER CSS provider onto the default GDK display."""
    display = Gdk.Display.get_default()
    if display is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_path(str(CSS_PATH))
    Gtk.StyleContext.add_provider_for_display(
        display,
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )


def _set_a11y_label(widget: Gtk.Widget, label: str) -> None:
    widget.update_property([Gtk.AccessibleProperty.LABEL], [label])


class UtterWindow(Adw.ApplicationWindow):
    """Compact 480x560 native GNOME dark window with Main, Settings, and History pages."""

    def __init__(
        self,
        *,
        application: Adw.Application,
        controller: UtterController,
        on_hide_requested: Callable[[], None] | None = None,
        on_quit_requested: Callable[[], None] | None = None,
        on_mode_changed: Callable[[], None] | None = None,
        on_hold_modifiers_released: Callable[[], None] | None = None,
        on_hold_gesture_reset: Callable[[], None] | None = None,
        get_hold_status: Callable[[], tuple[str, str]] | None = None,
    ) -> None:
        super().__init__(application=application)
        self._controller = controller
        self._on_hide = on_hide_requested or self.hide
        self._on_quit = on_quit_requested or application.quit
        self._on_mode_changed_cb = on_mode_changed
        self._on_hold_modifiers_released = on_hold_modifiers_released
        self._on_hold_gesture_reset = on_hold_gesture_reset
        self._get_hold_status = get_hold_status
        self._timer_source_id: int | None = None
        self._caret_source_id: int | None = None
        self._copy_hide_source_id: int | None = None
        self._auto_deliver_source_id: int | None = None
        self._empty_hide_source_id: int | None = None
        self._active_toast: Adw.Toast | None = None
        self._caret_visible = True
        self._saw_hold_modifier = False
        self._pressed_keyvals: set[int] = set()
        self._mic_devices: list[AudioDevice] = []
        self._tmux_panes: list[TmuxPane] = []
        self._updating_settings_ui = False

        # Dynamic Settings page widget refs (cleared cleanly when Settings page is popped)
        self._mic_row: Adw.ComboRow | None = None
        self._engine_row: Adw.ComboRow | None = None
        self._engine_status_row: Adw.ActionRow | None = None
        self._engine_status_dot: Gtk.Box | None = None
        self._engine_status_spinner: Adw.Spinner | None = None
        self._engine_status_label: Gtk.Label | None = None
        self._engine_action_btn: Gtk.Button | None = None
        self._dest_settings_row: Adw.ComboRow | None = None
        self._vocab_wrap: Any | None = None
        self._vocab_entry: Gtk.Entry | None = None
        self._shortcut_row: Adw.ActionRow | None = None
        self._shortcut_btn: Gtk.Button | None = None
        self._shortcut_chip: Gtk.Label | None = None
        self._hold_tap_row: Adw.ComboRow | None = None

        self.set_title(APP_NAME)
        self.set_icon_name(APP_ID)
        self.set_default_size(480, 560)
        self.set_resizable(True)
        self.add_css_class("utter-window")

        # Toast overlay wraps the NavigationView (main <-> settings / history)
        self._toast_overlay = Adw.ToastOverlay()
        self._nav_view = Adw.NavigationView()
        self._toast_overlay.set_child(self._nav_view)
        self.set_content(self._toast_overlay)

        self._main_page = self._build_main_page()
        self._nav_view.add(self._main_page)
        self._nav_view.connect("popped", self._on_nav_popped)

        # Keyboard shortcuts: Ctrl+Enter, Esc, Space (Toggle only), Ctrl+,, Ctrl+H, Ctrl+Q
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        key_ctrl.connect("key-released", self._on_key_released)
        key_ctrl.connect("modifiers", self._on_modifiers_changed)
        self.add_controller(key_ctrl)

        self.connect("notify::is-active", self._on_is_active_changed)
        self.connect("destroy", lambda _w: self._cleanup_timers())

        # Subscribe to controller state, engine state, telemetry, audio levels, transcripts, notices
        controller.sm.on_state_change(self._on_state_changed)
        controller.sm.on_engine_state_change(self._on_engine_state_changed)
        controller.on_engine_telemetry(self._on_engine_telemetry_changed)
        controller.on_transcript_update(self._on_transcript_update)
        controller.on_level(self._waveform.push_level)
        controller.on_notice(self.show_toast)

        self._sync_ui_for_state(controller.state)
        self._sync_engine_label(controller.engine_state)

    def present_with_token(self, activation_token: str = "") -> None:
        """Present window using Wayland xdg-activation token when available."""
        if activation_token:
            with contextlib.suppress(Exception):
                self.set_startup_id(activation_token)
        self.present()

    def _cleanup_timers(self) -> None:
        self._stop_timer()
        self._stop_caret_blink()
        self._cancel_copy_hide_timer()
        self._cancel_auto_deliver_timer()
        self._cancel_empty_hide_timer()

    def _cancel_copy_hide_timer(self) -> None:
        if self._copy_hide_source_id is not None:
            GLib.source_remove(self._copy_hide_source_id)
            self._copy_hide_source_id = None

    def _cancel_auto_deliver_timer(self) -> None:
        if self._auto_deliver_source_id is not None:
            GLib.source_remove(self._auto_deliver_source_id)
            self._auto_deliver_source_id = None

    def _cancel_empty_hide_timer(self) -> None:
        if self._empty_hide_source_id is not None:
            GLib.source_remove(self._empty_hide_source_id)
            self._empty_hide_source_id = None

    def _on_nav_popped(self, _nav: Adw.NavigationView, page: Adw.NavigationPage) -> None:
        if page.get_title() == "Settings":
            self._clear_settings_refs()

    def _clear_settings_refs(self) -> None:
        self._mic_row = None
        self._engine_row = None
        self._engine_status_row = None
        self._engine_status_dot = None
        self._engine_status_spinner = None
        self._engine_status_label = None
        self._engine_action_btn = None
        self._dest_settings_row = None
        self._vocab_wrap = None
        self._vocab_entry = None
        self._shortcut_row = None
        self._shortcut_btn = None
        self._shortcut_chip = None
        self._hold_tap_row = None

    # ------------------------------------------------------------------
    # Main Page Layout (matches & elevates docs/design/utter_*/code.html)
    # ------------------------------------------------------------------
    def _build_main_page(self) -> Adw.NavigationPage:
        toolbar = Adw.ToolbarView()

        header = Adw.HeaderBar()
        header.add_css_class("utter-header")
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)

        settings_btn = Gtk.Button(icon_name="emblem-system-symbolic")
        settings_btn.add_css_class("utter-icon-btn")
        settings_btn.set_tooltip_text("Settings (Ctrl+,)")
        _set_a11y_label(settings_btn, "Open Settings")
        settings_btn.connect("clicked", lambda _b: self._open_settings())
        header.pack_start(settings_btn)

        title_lbl = Gtk.Label(label=APP_NAME)
        title_lbl.add_css_class("utter-title")
        header.set_title_widget(title_lbl)

        history_btn = Gtk.Button(icon_name="document-open-recent-symbolic")
        history_btn.add_css_class("utter-icon-btn")
        history_btn.set_tooltip_text("History (Ctrl+H)")
        _set_a11y_label(history_btn, "Open History")
        history_btn.connect("clicked", lambda _b: self._open_history())
        header.pack_end(history_btn)

        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        body.set_margin_start(24)
        body.set_margin_end(24)
        body.set_margin_top(8)
        body.set_margin_bottom(22)

        # 1. Status row (hidden in Review/Copied where waveform collapses)
        self._status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_left = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_left.set_hexpand(True)

        self._status_dot = Gtk.Box()
        self._status_dot.add_css_class("utter-status-dot")
        self._status_dot.set_valign(Gtk.Align.CENTER)

        self._spinner = Adw.Spinner()
        self._spinner.set_size_request(14, 14)
        self._spinner.set_visible(False)

        self._status_label = Gtk.Label(label="Ready")
        self._status_label.add_css_class("utter-status-label")
        self._status_label.set_halign(Gtk.Align.START)

        status_left.append(self._status_dot)
        status_left.append(self._spinner)
        status_left.append(self._status_label)

        self._status_right = Gtk.Label(label="")
        self._status_right.add_css_class("utter-model-pill")
        self._status_right.set_halign(Gtk.Align.END)

        self._status_row.append(status_left)
        self._status_row.append(self._status_right)
        body.append(self._status_row)

        # 2. 60 fps 48-bar Waveform (collapses into thin hairline divider in Review)
        self._waveform = WaveformWidget()
        body.append(self._waveform)

        self._divider = Gtk.Box()
        self._divider.add_css_class("utter-divider")
        self._divider.set_visible(False)
        body.append(self._divider)

        # 3. Error banner (visible only in ERROR state; transcript stays safe below)
        self._error_box = self._build_error_banner()
        self._error_box.set_visible(False)
        body.append(self._error_box)

        # 4. Transcript card (stack: hero Idle state vs live/editable TextView)
        self._transcript_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._transcript_card.add_css_class("utter-transcript-card")
        self._transcript_card.set_vexpand(True)

        self._transcript_stack = Gtk.Stack()
        self._transcript_stack.set_vexpand(True)
        self._transcript_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._transcript_stack.set_transition_duration(120)

        # Empty idle hero with custom UTTER soundwave-"U" logo + styled keycap
        empty_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        empty_box.set_valign(Gtk.Align.CENTER)
        empty_box.set_halign(Gtk.Align.CENTER)

        if LOGO_SVG_PATH.exists():
            hero_logo = Gtk.Image.new_from_file(str(LOGO_SVG_PATH))
        else:
            hero_logo = Gtk.Image.new_from_icon_name(APP_ID)
        hero_logo.set_pixel_size(58)
        hero_logo.add_css_class("utter-hero-logo")
        _set_a11y_label(hero_logo, "UTTER logo")

        tagline_lbl = Gtk.Label(label=APP_TAGLINE)
        tagline_lbl.add_css_class("utter-hero-tagline")

        hint_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        hint_row.set_halign(Gtk.Align.CENTER)
        hint_pre = Gtk.Label(label="Press")
        hint_pre.add_css_class("utter-empty-hint-title")
        self._idle_keycap = Gtk.Label(label=self._controller.settings.shortcut)
        self._idle_keycap.add_css_class("utter-keycap")
        hint_post = Gtk.Label(label="or click Record")
        hint_post.add_css_class("utter-empty-hint-title")
        hint_row.append(hint_pre)
        hint_row.append(self._idle_keycap)
        hint_row.append(hint_post)

        empty_box.append(hero_logo)
        empty_box.append(tagline_lbl)
        empty_box.append(hint_row)
        self._transcript_stack.add_named(empty_box, "empty")

        # Live / Editable text view
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._text_view = Gtk.TextView()
        self._text_view.add_css_class("utter-transcript-view")
        self._text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._text_view.set_editable(False)
        self._text_view.set_cursor_visible(False)
        _set_a11y_label(self._text_view, "Transcription editor")

        self._text_buffer = self._text_view.get_buffer()
        self._tag_committed = self._text_buffer.create_tag(
            "committed",
            foreground="#F2F2F5",
        )
        self._tag_live = self._text_buffer.create_tag(
            "live",
            foreground="#C8C8D0",
        )
        self._tag_caret = self._text_buffer.create_tag(
            "caret",
            foreground="#F5A524",
        )
        amber_rgba = Gdk.RGBA()
        amber_rgba.parse("#F5A524")
        self._tag_doubtful = self._text_buffer.create_tag(
            "doubtful",
            underline=Pango.Underline.ERROR,
            underline_rgba=amber_rgba,
        )
        self._text_buffer.connect("changed", self._on_buffer_changed)

        scroller.set_child(self._text_view)
        self._transcript_stack.add_named(scroller, "text")
        self._transcript_card.append(self._transcript_stack)
        body.append(self._transcript_card)

        # 5. Review metadata row (word count left + compact destination switcher right)
        self._review_meta_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._word_count_label = Gtk.Label(label="0 words")
        self._word_count_label.add_css_class("utter-word-count")
        self._word_count_label.set_halign(Gtk.Align.START)
        self._word_count_label.set_hexpand(True)
        self._word_count_label.set_valign(Gtk.Align.CENTER)

        dest_short_names = Gtk.StringList.new([p.short_label for p in DESTINATION_PROFILES])
        self._review_dest_dropdown = Gtk.DropDown(model=dest_short_names)
        self._review_dest_dropdown.add_css_class("utter-dest-dropdown")
        self._review_dest_dropdown.set_tooltip_text("Switch handoff destination")
        _set_a11y_label(self._review_dest_dropdown, "Handoff destination")
        self._sync_review_dest_dropdown()
        self._review_dest_dropdown.connect("notify::selected", self._on_review_dest_changed)

        self._review_meta_row.append(self._word_count_label)
        self._review_meta_row.append(self._review_dest_dropdown)
        self._review_meta_row.set_visible(False)
        body.append(self._review_meta_row)

        # 6. Bottom footer stack (idle / recording / review)
        self._footer_stack = Gtk.Stack()
        self._footer_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._footer_stack.set_transition_duration(120)
        self._footer_stack.add_named(self._build_idle_footer(), "idle")
        self._footer_stack.add_named(self._build_recording_footer(), "recording")
        self._footer_stack.add_named(self._build_review_footer(), "review")
        body.append(self._footer_stack)

        toolbar.set_content(body)
        return Adw.NavigationPage.new(toolbar, APP_NAME)

    def _build_error_banner(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.add_css_class("utter-error-banner")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        icon = Gtk.Image.new_from_icon_name("dialog-error-symbolic")
        icon.set_pixel_size(20)
        icon.add_css_class("utter-error-icon")
        icon.set_valign(Gtk.Align.START)

        text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._error_title = Gtk.Label(label="Error")
        self._error_title.add_css_class("utter-error-title")
        self._error_title.set_halign(Gtk.Align.START)
        self._error_title.set_wrap(True)

        self._error_detail = Gtk.Label(label="")
        self._error_detail.add_css_class("utter-error-detail")
        self._error_detail.set_halign(Gtk.Align.START)
        self._error_detail.set_wrap(True)

        text_col.append(self._error_title)
        text_col.append(self._error_detail)
        top.append(icon)
        top.append(text_col)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._error_retry_btn = Gtk.Button(label="Try again")
        self._error_retry_btn.add_css_class("utter-error-retry")
        self._error_retry_btn.connect("clicked", self._on_error_retry_clicked)

        settings_btn = Gtk.Button(label="Open Settings")
        settings_btn.add_css_class("utter-error-secondary")
        settings_btn.connect("clicked", lambda _b: self._open_settings())

        dismiss_btn = Gtk.Button(label="Dismiss")
        dismiss_btn.add_css_class("utter-ghost-btn")
        dismiss_btn.connect("clicked", lambda _b: self._controller.dismiss_error())

        actions.append(self._error_retry_btn)
        actions.append(settings_btn)
        actions.append(dismiss_btn)

        box.append(top)
        box.append(actions)
        return box

    def _build_idle_footer(self) -> Gtk.CenterBox:
        bar = Gtk.CenterBox()
        self._record_btn = Gtk.Button()
        self._record_btn.add_css_class("utter-primary-pill")
        _set_a11y_label(self._record_btn, "Start recording")
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        inner.append(Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic"))
        inner.append(Gtk.Label(label="Record"))
        self._record_btn.set_child(inner)
        self._record_btn.connect("clicked", lambda _b: self._controller.start_recording())
        bar.set_center_widget(self._record_btn)
        return bar

    def _build_recording_footer(self) -> Gtk.CenterBox:
        """Uses Gtk.CenterBox so the amber Stop pill stays dead-center."""
        bar = Gtk.CenterBox()

        self._cancel_btn = Gtk.Button(label="Cancel")
        self._cancel_btn.add_css_class("utter-ghost-btn")
        _set_a11y_label(self._cancel_btn, "Cancel recording")
        self._cancel_btn.connect("clicked", self._on_cancel_clicked)
        bar.set_start_widget(self._cancel_btn)

        self._stop_btn = Gtk.Button()
        self._stop_btn.add_css_class("utter-primary-pill")
        _set_a11y_label(self._stop_btn, "Stop recording")
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        inner.append(Gtk.Image.new_from_icon_name("media-playback-stop-symbolic"))
        inner.append(Gtk.Label(label="Stop"))
        self._stop_btn.set_child(inner)
        self._stop_btn.connect("clicked", lambda _b: self._controller.stop_recording())
        bar.set_center_widget(self._stop_btn)

        self._mode_chip = Gtk.Label(label=self._format_mode_chip())
        self._mode_chip.add_css_class("utter-mode-chip")
        self._mode_chip.set_tooltip_text(f"Shortcut: {self._controller.settings.shortcut}")
        self._mode_chip.set_valign(Gtk.Align.CENTER)
        bar.set_end_widget(self._mode_chip)
        return bar

    def _format_mode_chip(self) -> str:
        return (
            "Toggle mode" if self._controller.settings.recording_mode == "toggle" else "Hold mode"
        )

    def _build_review_footer(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        discard_btn = Gtk.Button()
        discard_btn.add_css_class("utter-ghost-btn")
        _set_a11y_label(discard_btn, "Discard transcript")
        d_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        d_inner.append(Gtk.Image.new_from_icon_name("user-trash-symbolic"))
        d_inner.append(Gtk.Label(label="Discard"))
        discard_btn.set_child(d_inner)
        discard_btn.connect("clicked", lambda _b: self._controller.discard())

        again_btn = Gtk.Button()
        again_btn.add_css_class("utter-secondary-pill")
        _set_a11y_label(again_btn, "Record again")
        a_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        a_inner.append(Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic"))
        a_inner.append(Gtk.Label(label="Record again"))
        again_btn.set_child(a_inner)
        again_btn.connect("clicked", lambda _b: self._controller.start_recording())

        spacer = Gtk.Box()
        spacer.set_hexpand(True)

        self._copy_btn = Gtk.Button()
        self._copy_btn.add_css_class("utter-primary-pill")
        _set_a11y_label(self._copy_btn, "Deliver transcript and close")
        c_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._copy_btn_label = Gtk.Label(label=self._active_dest_button_label())
        c_inner.append(self._copy_btn_label)
        kbd = Gtk.Label(label="Ctrl+Enter")
        kbd.add_css_class("utter-shortcut-badge")
        c_inner.append(kbd)
        self._copy_btn.set_child(c_inner)
        self._copy_btn.connect("clicked", lambda _b: self._do_copy_and_close())

        box.append(discard_btn)
        box.append(again_btn)
        box.append(spacer)
        box.append(self._copy_btn)
        return box

    def _active_dest_button_label(self) -> str:
        prof = DESTINATIONS_BY_KEY.get(
            self._controller.settings.destination,
            DESTINATIONS_BY_KEY[DEFAULT_DESTINATION_KEY],
        )
        return prof.button_label

    def _sync_review_dest_dropdown(self) -> None:
        cur = self._controller.settings.destination
        idx = next((i for i, p in enumerate(DESTINATION_PROFILES) if p.key == cur), 0)
        self._updating_settings_ui = True
        self._review_dest_dropdown.set_selected(idx)
        self._updating_settings_ui = False

    def _on_review_dest_changed(self, dropdown: Gtk.DropDown, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        idx = int(dropdown.get_selected())
        if 0 <= idx < len(DESTINATION_PROFILES):
            prof = DESTINATION_PROFILES[idx]
            self._controller.settings.destination = prof.key
            self._copy_btn_label.set_text(prof.button_label)
            self._controller.update_settings(reload_model_if_changed=False)

    # ------------------------------------------------------------------
    # Settings Page (complete 6-group Quiet UTTER preferences view)
    # ------------------------------------------------------------------
    def _open_settings(self) -> None:
        if self._nav_view.get_visible_page() != self._main_page:
            self._nav_view.pop_to_page(self._main_page)
        page = self._build_settings_page()
        self._nav_view.push(page)

    def _format_mic_subtitle(self) -> str:
        cfg_mic = self._controller.settings.microphone
        if cfg_mic == AUTO_MIC_NODE:
            _node, disp, _notice = resolve_microphone(AUTO_MIC_NODE, self._mic_devices)
            return f"Using: {disp}"
        if cfg_mic == SYSTEM_DEFAULT_MIC_NODE:
            return "Follows GNOME Settings → Sound"
        selected = next((d for d in self._mic_devices if d.node_name == cfg_mic), None)
        if selected is not None and selected.kind == "missing":
            return "Disconnected — falls back to best available mic automatically"
        return "Pinned input (falls back automatically if disconnected)"

    def _build_settings_page(self) -> Adw.NavigationPage:
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.add_css_class("utter-sub-header")
        header.set_show_end_title_buttons(False)
        title_lbl = Gtk.Label(label="Settings")
        title_lbl.add_css_class("utter-sub-title")
        header.set_title_widget(title_lbl)
        toolbar.add_top_bar(header)

        pref_page = Adw.PreferencesPage()
        self._updating_settings_ui = True
        cfg = self._controller.settings

        # Group 1: Recording
        rec_group = Adw.PreferencesGroup(title="Recording")
        self._mic_devices = list_microphones()
        if cfg.microphone not in (AUTO_MIC_NODE, SYSTEM_DEFAULT_MIC_NODE) and not any(
            d.node_name == cfg.microphone for d in self._mic_devices
        ):
            self._mic_devices.append(
                AudioDevice(
                    display_name=f"{cfg.microphone} (Disconnected)",
                    node_name=cfg.microphone,
                    kind="missing",
                )
            )
        mic_names = Gtk.StringList.new([d.display_name for d in self._mic_devices])
        mic_row = Adw.ComboRow(
            title="Microphone",
            subtitle=self._format_mic_subtitle(),
            model=mic_names,
        )
        selected_mic_idx = next(
            (i for i, d in enumerate(self._mic_devices) if d.node_name == cfg.microphone),
            0,
        )
        mic_row.set_selected(selected_mic_idx)
        mic_row.connect("notify::selected", self._on_mic_selected)
        self._mic_row = mic_row
        rec_group.add(mic_row)

        mode_row = Adw.ActionRow(
            title="Mode",
            subtitle="Toggle or Hold (hold to talk, release to paste &amp; close)",
        )
        mode_group = Adw.ToggleGroup()
        mode_group.add(Adw.Toggle(name="toggle", label="Toggle"))
        mode_group.add(Adw.Toggle(name="hold", label="Hold"))
        mode_group.set_active_name(cfg.recording_mode)
        mode_group.set_valign(Gtk.Align.CENTER)
        mode_group.connect("notify::active-name", self._on_mode_changed)
        mode_row.add_suffix(mode_group)
        rec_group.add(mode_row)

        tap_labels = Gtk.StringList.new([lbl for _k, lbl in HOLD_TAP_MODES])
        hold_tap_row = Adw.ComboRow(
            title="Quick tap",
            subtitle="What a brief tap under ~0.3 s does in Hold mode",
            model=tap_labels,
        )
        tap_idx = next(
            (i for i, (k, _lbl) in enumerate(HOLD_TAP_MODES) if k == cfg.hold_tap_action),
            0,
        )
        hold_tap_row.set_selected(tap_idx)
        hold_tap_row.connect("notify::selected", self._on_hold_tap_selected)
        hold_tap_row.set_visible(cfg.recording_mode == "hold")
        self._hold_tap_row = hold_tap_row
        rec_group.add(hold_tap_row)

        shortcut_row = Adw.ActionRow(title="Global shortcut")
        shortcut_suffix = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        shortcut_suffix.set_valign(Gtk.Align.CENTER)
        shortcut_chip = Gtk.Label(label=cfg.shortcut)
        shortcut_chip.add_css_class("utter-keycap")
        shortcut_btn = Gtk.Button(label="Enable")
        shortcut_btn.add_css_class("utter-secondary-pill")
        shortcut_btn.connect("clicked", self._on_install_shortcut_clicked)
        self._shortcut_row = shortcut_row
        self._shortcut_btn = shortcut_btn
        self._shortcut_chip = shortcut_chip
        shortcut_suffix.append(shortcut_chip)
        shortcut_suffix.append(shortcut_btn)
        shortcut_row.add_suffix(shortcut_suffix)
        rec_group.add(shortcut_row)
        self.sync_shortcut_row_status()

        autostart_row = Adw.SwitchRow(
            title="Start in background at login",
            subtitle="Keeps UTTER ready for sub-300 ms hotkey activation",
        )
        autostart_row.set_active(is_autostart_enabled())
        autostart_row.connect("notify::active", self._on_autostart_toggled)
        rec_group.add(autostart_row)
        pref_page.add(rec_group)

        # Group 2: Handoff / Destination (Phase 5 — ADR 0008)
        handoff_group = Adw.PreferencesGroup(
            title="Handoff &amp; destination",
            description=(
                "Deliver confirmed text into agy, any terminal, or clipboard (never auto-submits)."
            ),
        )
        dest_labels = Gtk.StringList.new([p.label for p in DESTINATION_PROFILES])
        active_dest_prof = DESTINATIONS_BY_KEY.get(
            cfg.destination, DESTINATIONS_BY_KEY[DEFAULT_DESTINATION_KEY]
        )
        dest_row = Adw.ComboRow(
            title="Destination",
            subtitle=active_dest_prof.description,
            model=dest_labels,
        )
        dest_idx = next(
            (i for i, p in enumerate(DESTINATION_PROFILES) if p.key == active_dest_prof.key),
            0,
        )
        dest_row.set_selected(dest_idx)
        dest_row.connect("notify::selected", self._on_settings_dest_selected)
        self._dest_settings_row = dest_row
        handoff_group.add(dest_row)

        paste_labels = Gtk.StringList.new([label for _key, label in PASTE_MODES])
        paste_row = Adw.ComboRow(title="Auto-Paste shortcut", model=paste_labels)
        paste_idx = next(
            (i for i, (k, _lbl) in enumerate(PASTE_MODES) if k == cfg.paste_shortcut),
            0,
        )
        paste_row.set_selected(paste_idx)
        paste_row.connect("notify::selected", self._on_paste_shortcut_selected)
        handoff_group.add(paste_row)

        self._tmux_panes = list_tmux_panes()
        tmux_labels = ["Auto (active pane)"] + [p.label for p in self._tmux_panes]
        tmux_row = Adw.ComboRow(
            title="tmux target pane",
            model=Gtk.StringList.new(tmux_labels),
        )
        tmux_idx = next(
            (i + 1 for i, p in enumerate(self._tmux_panes) if p.target == cfg.tmux_target),
            0,
        )
        tmux_row.set_selected(tmux_idx)
        tmux_row.connect("notify::selected", self._on_tmux_target_selected)
        handoff_group.add(tmux_row)

        portal_row = Adw.ActionRow(
            title="Auto-Paste permission",
            subtitle="One-time GNOME RemoteDesktop keyboard approval",
        )
        grant_label = "Grant / Test"
        mgr = self._controller.destination_manager
        if mgr is not None:
            if mgr.portal_injector.is_authorized:
                grant_label = "Authorized ✓"
            elif mgr.portal_injector.has_saved_token():
                grant_label = "Saved ✓ (Test)"
        grant_btn = Gtk.Button(label=grant_label)
        grant_btn.add_css_class("utter-secondary-pill")
        grant_btn.set_valign(Gtk.Align.CENTER)
        grant_btn.connect("clicked", self._on_grant_autopaste_clicked)
        portal_row.add_suffix(grant_btn)
        handoff_group.add(portal_row)

        auto_deliver_row = self._make_switch_row(
            "Auto-deliver on Stop",
            cfg.auto_deliver_on_stop,
            "auto_deliver_on_stop",
            subtitle="Skip Review and immediately paste/copy after stopping (never presses Enter)",
        )
        handoff_group.add(auto_deliver_row)
        pref_page.add(handoff_group)

        # Group 3: Speech engine (3 benchmark-selected modes + live status & cache telemetry)
        eng_group = Adw.PreferencesGroup(title="Speech engine")
        model_labels = Gtk.StringList.new([p.label for p in MODEL_PROFILES])
        active_cache = inspect_model_cache(cfg.active_profile)
        engine_row = Adw.ComboRow(
            title="Engine",
            subtitle=f"{cfg.active_profile.description} · {active_cache.badge_text}",
            model=model_labels,
        )
        selected_model_idx = next(
            (i for i, p in enumerate(MODEL_PROFILES) if p.key == cfg.active_profile.key),
            0,
        )
        engine_row.set_selected(selected_model_idx)
        engine_row.connect("notify::selected", self._on_model_selected)
        self._engine_row = engine_row
        eng_group.add(engine_row)

        # Live engine status & RAM/load-time feedback row
        status_row = Adw.ActionRow(title="Worker status", subtitle="")
        status_suffix = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_suffix.set_valign(Gtk.Align.CENTER)

        status_dot = Gtk.Box()
        status_dot.add_css_class("utter-status-dot")
        status_dot.set_valign(Gtk.Align.CENTER)

        status_spinner = Adw.Spinner()
        status_spinner.set_size_request(14, 14)
        status_spinner.set_visible(False)

        status_lbl = Gtk.Label(label="")
        status_lbl.add_css_class("utter-engine-status-badge")

        action_btn = Gtk.Button(label="Load")
        action_btn.add_css_class("utter-secondary-pill")
        action_btn.set_valign(Gtk.Align.CENTER)
        action_btn.connect("clicked", lambda _b: self._controller.preload_engine())

        status_suffix.append(status_dot)
        status_suffix.append(status_spinner)
        status_suffix.append(status_lbl)
        status_suffix.append(action_btn)
        status_row.add_suffix(status_suffix)

        self._engine_status_row = status_row
        self._engine_status_dot = status_dot
        self._engine_status_spinner = status_spinner
        self._engine_status_label = status_lbl
        self._engine_action_btn = action_btn
        eng_group.add(status_row)

        unload_row = Adw.SpinRow.new_with_range(0, 60, 1)
        unload_row.set_title("Unload model after idle (min)")
        unload_row.set_subtitle("0 keeps the model loaded; frees 100% of worker RAM when idle")
        unload_row.set_value(float(cfg.idle_unload_minutes))
        unload_row.connect("notify::value", self._on_unload_changed)
        eng_group.add(unload_row)
        pref_page.add(eng_group)

        # Group 4: Text cleanup (modular local pipeline toggles)
        cleanup_group = Adw.PreferencesGroup(
            title="Text cleanup",
            description="Local, deterministic post-processing applied before Review.",
        )
        cleanup_group.add(
            self._make_switch_row("Remove filler words", cfg.remove_fillers, "remove_fillers")
        )
        cleanup_group.add(
            self._make_switch_row("Apply my vocabulary", cfg.apply_vocabulary, "apply_vocabulary")
        )
        cleanup_group.add(
            self._make_switch_row(
                'Spoken commands "new line"', cfg.spoken_commands, "spoken_commands"
            )
        )
        cleanup_group.add(
            self._make_switch_row(
                "Spoken punctuation", cfg.spoken_punctuation, "spoken_punctuation"
            )
        )
        pref_page.add(cleanup_group)

        # Group 5: My vocabulary (interactive pill chips + inline add bar)
        vocab_group = Adw.PreferencesGroup(
            title="My vocabulary",
            description="Click any chip to remove it. Use 'wrong => right' for custom aliases.",
        )
        vocab_row = Adw.PreferencesRow()
        vocab_row.set_activatable(False)
        vocab_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        vocab_col.set_margin_top(12)
        vocab_col.set_margin_bottom(12)
        vocab_col.set_margin_start(14)
        vocab_col.set_margin_end(14)

        wrap_box = Adw.WrapBox()
        wrap_box.set_child_spacing(6)
        wrap_box.set_line_spacing(6)
        self._vocab_wrap = wrap_box
        self._rebuild_vocab_chips()

        add_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        vocab_entry = Gtk.Entry()
        vocab_entry.set_placeholder_text("Add term or wrong => right…")
        vocab_entry.add_css_class("utter-vocab-entry")
        vocab_entry.set_hexpand(True)
        vocab_entry.connect("activate", lambda _e: self._on_add_vocab_clicked())
        self._vocab_entry = vocab_entry

        add_btn = Gtk.Button(label="Add")
        add_btn.add_css_class("utter-secondary-pill")
        add_btn.connect("clicked", lambda _b: self._on_add_vocab_clicked())
        add_row.append(vocab_entry)
        add_row.append(add_btn)

        vocab_col.append(wrap_box)
        vocab_col.append(add_row)
        vocab_row.set_child(vocab_col)
        vocab_group.add(vocab_row)
        pref_page.add(vocab_group)

        # Group 6: Privacy (ADR 0010)
        priv_group = Adw.PreferencesGroup(title="Privacy")
        priv_group.add(self._make_switch_row("Keep text history", cfg.keep_history, "keep_history"))

        hist_limit_row = Adw.SpinRow.new_with_range(5, 100, 5)
        hist_limit_row.set_title("Keep last")
        hist_limit_row.set_subtitle("Text transcripts only — never microphone audio")
        hist_limit_row.set_value(float(cfg.history_limit))
        hist_limit_row.connect("notify::value", self._on_history_limit_changed)
        priv_group.add(hist_limit_row)

        shield_row = Adw.ActionRow(title="Audio is never saved")
        shield_row.set_subtitle("Microphone audio stays in RAM only and is wiped after processing")
        clear_btn = Gtk.Button(label="Clear history")
        clear_btn.add_css_class("utter-danger-pill")
        clear_btn.set_valign(Gtk.Align.CENTER)
        clear_btn.connect("clicked", self._on_clear_history_clicked)
        shield_row.add_suffix(clear_btn)
        priv_group.add(shield_row)
        pref_page.add(priv_group)

        self._updating_settings_ui = False
        self._sync_settings_engine_status()

        toolbar.set_content(pref_page)
        page = Adw.NavigationPage.new(toolbar, "Settings")
        page.connect("destroy", lambda _p: self._clear_settings_refs())
        return page

    def _sync_settings_engine_status(self) -> None:
        """Update live Engine row cache badge and worker telemetry inside Settings."""
        prof = self._controller.settings.active_profile
        cache_info = inspect_model_cache(prof)
        busy = self._controller.state in (AppState.RECORDING, AppState.FINALIZING)

        if self._engine_row is not None:
            self._engine_row.set_subtitle(f"{prof.description} · {cache_info.badge_text}")
            self._engine_row.set_sensitive(not busy)
            self._engine_row.set_tooltip_text(
                "Finish or cancel recording before switching models" if busy else ""
            )

        if (
            self._engine_status_row is None
            or self._engine_status_dot is None
            or self._engine_status_spinner is None
            or self._engine_status_label is None
            or self._engine_action_btn is None
        ):
            return

        eng_state = self._controller.engine_state
        telemetry = self._controller.engine_telemetry

        for cls in ("ready", "loading", "error"):
            self._engine_status_dot.remove_css_class(cls)
            self._engine_status_label.remove_css_class(cls)

        if eng_state == EngineState.LOADING:
            self._engine_status_dot.set_visible(False)
            self._engine_status_spinner.set_visible(True)
            self._engine_status_label.add_css_class("loading")
            self._engine_status_label.set_text(
                "Downloading…" if telemetry.downloading else "Loading…"
            )
            self._engine_status_row.set_subtitle(
                "Restarting worker for clean RAM reclamation"
                if cache_info.cached
                else f"First-time download ({cache_info.badge_text})"
            )
            self._engine_action_btn.set_visible(False)
        elif eng_state == EngineState.READY:
            self._engine_status_dot.set_visible(True)
            self._engine_status_dot.add_css_class("ready")
            self._engine_status_spinner.set_visible(False)
            self._engine_status_label.add_css_class("ready")
            self._engine_status_label.set_text(telemetry.format_ready_summary())
            self._engine_status_row.set_subtitle(f"{prof.label} · {cache_info.badge_text}")
            self._engine_action_btn.set_visible(False)
        elif eng_state == EngineState.FAILED:
            self._engine_status_dot.set_visible(True)
            self._engine_status_dot.add_css_class("error")
            self._engine_status_spinner.set_visible(False)
            self._engine_status_label.add_css_class("error")
            self._engine_status_label.set_text("Load failed")
            self._engine_status_row.set_subtitle(
                telemetry.error_detail or "Speech model failed to load"
            )
            self._engine_action_btn.set_label("Retry")
            self._engine_action_btn.set_visible(True)
        else:
            self._engine_status_dot.set_visible(True)
            self._engine_status_spinner.set_visible(False)
            self._engine_status_label.set_text("Standby (0 MB)")
            self._engine_status_row.set_subtitle(
                f"Worker unloaded to save RAM · {cache_info.badge_text}"
            )
            self._engine_action_btn.set_label("Load")
            self._engine_action_btn.set_visible(True)

    def _rebuild_vocab_chips(self) -> None:
        wrap = self._vocab_wrap
        if wrap is None:
            return
        child = wrap.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            wrap.remove(child)
            child = nxt
        for term in self._controller.settings.vocabulary:
            btn = Gtk.Button(label=f"{term}  \u00d7")
            btn.add_css_class("utter-vocab-chip-btn")
            btn.set_tooltip_text(f"Remove '{term}'")
            btn.connect("clicked", lambda _b, t=term: self._on_remove_vocab_term(t))
            wrap.append(btn)

    def _on_add_vocab_clicked(self) -> None:
        if self._vocab_entry is None:
            return
        raw = self._vocab_entry.get_text().strip()
        if not raw:
            return
        if raw not in self._controller.settings.vocabulary:
            self._controller.settings.vocabulary.append(raw)
            self._controller.update_settings(reload_model_if_changed=False)
            self._rebuild_vocab_chips()
        self._vocab_entry.set_text("")

    def _on_remove_vocab_term(self, term: str) -> None:
        vocab = self._controller.settings.vocabulary
        if term in vocab:
            vocab.remove(term)
            self._controller.update_settings(reload_model_if_changed=False)
            self._rebuild_vocab_chips()

    def _on_cancel_clicked(self, _btn: Gtk.Button) -> None:
        if self._on_hold_gesture_reset is not None:
            self._on_hold_gesture_reset()
        self._controller.cancel()

    def _on_install_shortcut_clicked(self, _btn: Gtk.Button) -> None:
        if self._controller.settings.recording_mode == "hold":
            # In Hold mode, reconnect the portal instead of installing a conflicting Toggle key
            if self._on_mode_changed_cb is not None:
                self._on_mode_changed_cb()
            self.sync_shortcut_row_status()
            return
        ok, msg = install_gnome_shortcut(self._controller.settings.shortcut)
        if ok:
            self.sync_shortcut_row_status()
        self.show_toast(msg)

    def _on_autostart_toggled(self, row: Adw.SwitchRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        enabled = bool(row.get_active())
        self._controller.settings.autostart_at_login = enabled
        self._controller.update_settings(reload_model_if_changed=False)
        ok, msg = set_autostart(enabled)
        if not ok:
            self.show_toast(msg)

    def _on_clear_history_clicked(self, _btn: Gtk.Button) -> None:
        self._controller.clear_history()
        self.show_toast("History cleared")

    def _on_settings_dest_selected(self, row: Adw.ComboRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        idx = int(row.get_selected())
        if 0 <= idx < len(DESTINATION_PROFILES):
            prof = DESTINATION_PROFILES[idx]
            self._controller.settings.destination = prof.key
            if self._dest_settings_row is not None:
                self._dest_settings_row.set_subtitle(prof.description)
            self._copy_btn_label.set_text(prof.button_label)
            self._sync_review_dest_dropdown()
            self._controller.update_settings(reload_model_if_changed=False)

    def _on_paste_shortcut_selected(self, row: Adw.ComboRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        idx = int(row.get_selected())
        if 0 <= idx < len(PASTE_MODES):
            self._controller.settings.paste_shortcut = PASTE_MODES[idx][0]
            self._controller.update_settings(reload_model_if_changed=False)

    def _on_tmux_target_selected(self, row: Adw.ComboRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        idx = int(row.get_selected())
        if idx == 0:
            self._controller.settings.tmux_target = ""
        elif 1 <= idx <= len(self._tmux_panes):
            self._controller.settings.tmux_target = self._tmux_panes[idx - 1].target
        self._controller.update_settings(reload_model_if_changed=False)

    def _on_grant_autopaste_clicked(self, btn: Gtk.Button) -> None:
        btn.set_sensitive(False)
        btn.set_label("Waiting…")

        def done(ok: bool, msg: str) -> None:
            btn.set_sensitive(True)
            btn.set_label("Authorized ✓" if ok else "Grant / Test")
            self.show_toast(msg)

        self._controller.authorize_autopaste_async(done)

    def _make_switch_row(
        self,
        title: str,
        active: bool,
        attr_name: str,
        *,
        subtitle: str = "",
    ) -> Adw.SwitchRow:
        row = (
            Adw.SwitchRow(title=title, subtitle=subtitle)
            if subtitle
            else Adw.SwitchRow(title=title)
        )
        row.set_active(active)
        row.connect(
            "notify::active",
            lambda r, _p, attr=attr_name: self._on_bool_setting_changed(attr, r.get_active()),
        )
        return row

    def _on_bool_setting_changed(self, attr_name: str, value: bool) -> None:
        if self._updating_settings_ui:
            return
        setattr(self._controller.settings, attr_name, bool(value))
        self._controller.update_settings(reload_model_if_changed=False)

    def _on_mic_selected(self, row: Adw.ComboRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        idx = int(row.get_selected())
        if 0 <= idx < len(self._mic_devices):
            self._controller.settings.microphone = self._mic_devices[idx].node_name
            if self._mic_row is not None:
                self._mic_row.set_subtitle(self._format_mic_subtitle())
            self._controller.update_settings(reload_model_if_changed=False)

    def _on_mode_changed(self, group: Adw.ToggleGroup, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        name = group.get_active_name()
        if name in ("toggle", "hold"):
            self._controller.settings.recording_mode = str(name)
            self._mode_chip.set_text(self._format_mode_chip())
            if self._hold_tap_row is not None:
                self._hold_tap_row.set_visible(name == "hold")
            self._controller.update_settings(reload_model_if_changed=False)
            if self._on_mode_changed_cb is not None:
                self._on_mode_changed_cb()
            self.sync_shortcut_row_status()

    def _on_hold_tap_selected(self, row: Adw.ComboRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        idx = int(row.get_selected())
        if 0 <= idx < len(HOLD_TAP_MODES):
            self._controller.settings.hold_tap_action = HOLD_TAP_MODES[idx][0]
            self._controller.update_settings(reload_model_if_changed=False)

    def sync_shortcut_row_status(self) -> None:
        if self._shortcut_btn is None or self._shortcut_row is None:
            return
        if self._controller.settings.recording_mode == "hold":
            portal_state, trigger = (
                self._get_hold_status() if self._get_hold_status is not None else ("ready", "")
            )
            if portal_state == "ready":
                self._shortcut_btn.set_label("Hold active ✓")
                self._shortcut_btn.set_sensitive(False)
                self._shortcut_row.set_subtitle("Hold to talk, release to paste &amp; close")
                self._shortcut_btn.set_tooltip_text(trigger)
            elif portal_state in ("creating", "binding"):
                self._shortcut_btn.set_label("Connecting…")
                self._shortcut_btn.set_sensitive(False)
                self._shortcut_row.set_subtitle("Connecting to GNOME GlobalShortcuts portal…")
                self._shortcut_btn.set_tooltip_text("")
            else:
                self._shortcut_btn.set_label("Reconnect")
                self._shortcut_btn.set_sensitive(True)
                self._shortcut_row.set_subtitle(
                    "Hold portal unavailable — Toggle fallback active; click Reconnect"
                )
                self._shortcut_btn.set_tooltip_text("Retry connecting to GNOME GlobalShortcuts")
            if self._shortcut_chip is not None:
                self._shortcut_chip.set_tooltip_text(trigger or self._controller.settings.shortcut)
            return

        sc_status, sc_detail = gnome_shortcut_status()
        self._shortcut_btn.set_sensitive(True)
        self._shortcut_btn.set_label(
            {
                "installed": "Enabled ✓",
                "broken": "Repair",
                "missing": "Enable",
            }[sc_status]
        )
        self._shortcut_row.set_subtitle(
            "Shortcut target is missing or moved — click Repair"
            if sc_status == "broken"
            else "Toggle UTTER from anywhere on GNOME Wayland"
        )
        self._shortcut_btn.set_tooltip_text(sc_detail if sc_status == "broken" else "")
        if self._shortcut_chip is not None:
            self._shortcut_chip.set_tooltip_text(self._controller.settings.shortcut)

    def _on_model_selected(self, row: Adw.ComboRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        idx = int(row.get_selected())
        if 0 <= idx < len(MODEL_PROFILES):
            prof = MODEL_PROFILES[idx]
            self._controller.settings.model_profile = prof.key
            self._controller.update_settings(reload_model_if_changed=True)
            self._sync_engine_label(self._controller.engine_state)
            self._sync_settings_engine_status()

    def _on_unload_changed(self, row: Adw.SpinRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        self._controller.settings.idle_unload_minutes = int(row.get_value())
        self._controller.update_settings(reload_model_if_changed=False)

    def _on_history_limit_changed(self, row: Adw.SpinRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        self._controller.settings.history_limit = int(row.get_value())
        self._controller.update_settings(reload_model_if_changed=False)

    # ------------------------------------------------------------------
    # History Page (live search + one-click copy, matching utter_history)
    # ------------------------------------------------------------------
    def _open_history(self) -> None:
        if self._nav_view.get_visible_page() != self._main_page:
            self._nav_view.pop_to_page(self._main_page)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.add_css_class("utter-sub-header")
        header.set_show_end_title_buttons(False)
        title_lbl = Gtk.Label(label="History")
        title_lbl.add_css_class("utter-sub-title")
        header.set_title_widget(title_lbl)
        toolbar.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        content.set_margin_start(24)
        content.set_margin_end(24)
        content.set_margin_top(14)
        content.set_margin_bottom(24)

        search = Gtk.SearchEntry()
        search.set_placeholder_text("Search transcripts…")
        search.add_css_class("utter-search-entry")
        _set_a11y_label(search, "Search transcripts")
        content.append(search)

        body_stack = Gtk.Stack()
        body_stack.set_vexpand(True)

        # List view inside scroller
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        listbox.add_css_class("utter-history-list")
        scroller.set_child(listbox)
        body_stack.add_named(scroller, "list")

        # Empty state card
        empty_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        empty_card.add_css_class("utter-history-empty-card")
        empty_card.set_vexpand(True)

        center_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        center_box.set_valign(Gtk.Align.CENTER)
        center_box.set_vexpand(True)
        center_box.set_halign(Gtk.Align.CENTER)

        badge = Gtk.Box()
        badge.add_css_class("utter-history-icon-badge")
        badge.set_halign(Gtk.Align.CENTER)
        icon = Gtk.Image.new_from_icon_name("document-open-recent-symbolic")
        icon.set_pixel_size(22)
        icon.set_halign(Gtk.Align.CENTER)
        icon.set_valign(Gtk.Align.CENTER)
        icon.set_hexpand(True)
        icon.set_vexpand(True)
        badge.append(icon)

        empty_lbl = Gtk.Label(label="")
        empty_lbl.add_css_class("utter-empty-hint-title")
        empty_lbl.set_wrap(True)
        empty_lbl.set_justify(Gtk.Justification.CENTER)

        open_settings_btn = Gtk.Button(label="Open Settings")
        open_settings_btn.add_css_class("utter-secondary-pill")
        open_settings_btn.set_halign(Gtk.Align.CENTER)
        open_settings_btn.connect("clicked", lambda _b: self._open_settings())

        center_box.append(badge)
        center_box.append(empty_lbl)
        center_box.append(open_settings_btn)
        empty_card.append(center_box)
        body_stack.add_named(empty_card, "empty")

        def populate(query: str = "") -> None:
            child = listbox.get_first_child()
            while child is not None:
                nxt = child.get_next_sibling()
                listbox.remove(child)
                child = nxt

            entries: list[HistoryEntry] = (
                self._controller.search_history(query)
                if self._controller.settings.keep_history
                else []
            )
            if not entries:
                if not self._controller.settings.keep_history:
                    empty_lbl.set_text("History is off — turn it on in Settings")
                    open_settings_btn.set_visible(True)
                elif query.strip():
                    empty_lbl.set_text(f'No transcripts matching "{query.strip()}"')
                    open_settings_btn.set_visible(False)
                else:
                    empty_lbl.set_text("No saved transcripts yet — copy a dictation to save it")
                    open_settings_btn.set_visible(False)
                body_stack.set_visible_child_name("empty")
                return

            for entry in entries:
                row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                text_col.set_hexpand(True)

                preview_lbl = Gtk.Label(label=entry.preview)
                preview_lbl.add_css_class("utter-history-preview")
                preview_lbl.set_halign(Gtk.Align.START)
                preview_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                preview_lbl.set_max_width_chars(40)
                preview_lbl.set_tooltip_text(entry.text)

                rel = format_relative_time(entry.created_at)
                noun = "word" if entry.word_count == 1 else "words"
                meta_lbl = Gtk.Label(label=f"{rel}  ·  {entry.word_count} {noun}")
                meta_lbl.add_css_class("utter-history-meta")
                meta_lbl.set_halign(Gtk.Align.START)

                text_col.append(preview_lbl)
                text_col.append(meta_lbl)

                copy_btn = Gtk.Button(icon_name="edit-copy-symbolic")
                copy_btn.add_css_class("utter-icon-btn")
                copy_btn.set_tooltip_text("Copy transcript")
                _set_a11y_label(copy_btn, "Copy transcript")
                copy_btn.set_valign(Gtk.Align.CENTER)
                copy_btn.connect("clicked", lambda _b, t=entry.text: self._copy_history_entry(t))

                row_box.append(text_col)
                row_box.append(copy_btn)
                listbox.append(row_box)

            body_stack.set_visible_child_name("list")

        search.connect("search-changed", lambda s: populate(s.get_text()))
        populate()

        content.append(body_stack)
        toolbar.set_content(content)
        self._nav_view.push(Adw.NavigationPage.new(toolbar, "History"))

    def _copy_history_entry(self, text: str) -> None:
        res = self._controller.copy_text(text)
        self.show_toast(res.message if res.ok else (res.error_detail or res.message))

    # ------------------------------------------------------------------
    # State Synchronization, Live Caret & User Actions
    # ------------------------------------------------------------------
    def _on_state_changed(self, _prev: AppState, current: AppState) -> None:
        self._sync_ui_for_state(current)
        self._sync_settings_engine_status()

    def _on_engine_state_changed(self, _prev: EngineState, current: EngineState) -> None:
        self._sync_engine_label(current)
        self._sync_settings_engine_status()

    def _on_engine_telemetry_changed(self, _telemetry: EngineTelemetry) -> None:
        self._sync_engine_label(self._controller.engine_state)
        self._sync_settings_engine_status()

    def _sync_engine_label(self, engine_state: EngineState) -> None:
        app_state = self._controller.state

        if app_state == AppState.RECORDING:
            self._status_label.set_text(
                "Listening · loading model…"
                if engine_state == EngineState.LOADING
                else "Listening…"
            )
            return

        if app_state == AppState.FINALIZING:
            self._status_label.set_text(
                "Loading speech model…"
                if engine_state == EngineState.LOADING
                else "Finishing last sentence…"
            )
            return

        if app_state not in (AppState.IDLE, AppState.ERROR):
            return

        profile = self._controller.settings.active_profile
        short_name = profile.label.split("(")[0].strip()
        telemetry = self._controller.engine_telemetry
        state_word = {
            EngineState.UNLOADED: "standby",
            EngineState.LOADING: "downloading…" if telemetry.downloading else "loading…",
            EngineState.READY: (
                f"loaded · {round(telemetry.rss_mb)} MB"
                if telemetry.rss_mb is not None
                else "loaded"
            ),
            EngineState.FAILED: "error",
        }[engine_state]
        self._status_right.set_text(f"{short_name} · {state_word}")

        for cls in ("ready", "loading", "recording", "error"):
            self._status_dot.remove_css_class(cls)
        if engine_state == EngineState.READY:
            self._status_dot.add_css_class("ready")
        elif engine_state == EngineState.LOADING:
            self._status_dot.add_css_class("loading")
        elif engine_state == EngineState.FAILED:
            self._status_dot.add_css_class("error")

    def _sync_ui_for_state(self, state: AppState) -> None:
        self._stop_timer()
        self._stop_caret_blink()
        if state != AppState.COPIED:
            self._cancel_copy_hide_timer()
        if state != AppState.REVIEW:
            self._cancel_auto_deliver_timer()
        if state != AppState.IDLE:
            self._cancel_empty_hide_timer()
        self._error_box.set_visible(state == AppState.ERROR)

        for cls in ("recording-active", "finalizing-active", "review-active"):
            self._transcript_card.remove_css_class(cls)
        self._status_label.remove_css_class("finalizing")

        if state == AppState.IDLE:
            self._saw_hold_modifier = False
            self._status_row.set_visible(True)
            self._status_dot.set_visible(True)
            self._spinner.set_visible(False)
            self._status_label.set_text("Ready")
            self._status_right.remove_css_class("utter-mono")
            self._status_right.add_css_class("utter-model-pill")
            self._sync_engine_label(self._controller.engine_state)

            self._waveform.set_visible(True)
            self._waveform.set_mode("idle")
            self._divider.set_visible(False)

            self._text_view.set_editable(False)
            self._text_view.set_cursor_visible(False)
            self._text_buffer.set_text("")
            self._transcript_stack.set_visible_child_name("empty")
            self._review_meta_row.set_visible(False)
            self._footer_stack.set_visible(True)
            self._footer_stack.set_visible_child_name("idle")
            if self._controller.should_auto_hide_empty and self.get_visible():
                self._cancel_empty_hide_timer()
                self._empty_hide_source_id = GLib.timeout_add(1100, self._finish_empty_hide)

        elif state == AppState.RECORDING:
            self._saw_hold_modifier = False
            # Always bring Main page forward so global hotkey never records behind Settings/History
            if self._nav_view.get_visible_page() != self._main_page:
                self._nav_view.pop_to_page(self._main_page)

            self._status_row.set_visible(True)
            self._status_dot.set_visible(True)
            for cls in ("ready", "loading", "error"):
                self._status_dot.remove_css_class(cls)
            self._status_dot.add_css_class("recording")
            self._spinner.set_visible(False)
            self._status_label.set_text(
                "Listening · loading model…"
                if self._controller.engine_state == EngineState.LOADING
                else "Listening…"
            )
            self._status_right.remove_css_class("utter-model-pill")
            self._status_right.add_css_class("utter-mono")
            self._status_right.set_text("00:00")
            self._start_timer()
            self._start_caret_blink()

            self._waveform.set_visible(True)
            self._waveform.set_mode("recording")
            self._divider.set_visible(False)
            self._transcript_card.add_css_class("recording-active")

            self._text_view.set_editable(False)
            self._text_view.set_cursor_visible(False)
            self._transcript_stack.set_visible_child_name("text")
            self._render_live_buffer()
            self._review_meta_row.set_visible(False)
            self._stop_btn.set_sensitive(True)
            self._footer_stack.set_visible(True)
            self._footer_stack.set_visible_child_name("recording")

        elif state == AppState.FINALIZING:
            self._status_row.set_visible(True)
            self._status_dot.set_visible(False)
            self._spinner.set_visible(True)
            self._status_label.set_text(
                "Loading speech model…"
                if self._controller.engine_state == EngineState.LOADING
                else "Finishing last sentence…"
            )
            self._status_label.add_css_class("finalizing")

            self._waveform.set_visible(True)
            self._waveform.set_mode("finalizing")
            self._divider.set_visible(False)
            self._transcript_card.add_css_class("finalizing-active")

            self._text_view.set_editable(False)
            self._text_view.set_cursor_visible(False)
            self._transcript_stack.set_visible_child_name("text")
            self._render_live_buffer(show_caret=False)
            self._review_meta_row.set_visible(False)
            self._stop_btn.set_sensitive(False)
            self._footer_stack.set_visible(True)
            self._footer_stack.set_visible_child_name("recording")

        elif state == AppState.REVIEW:
            self._status_row.set_visible(False)
            self._waveform.set_visible(False)
            self._divider.set_visible(True)

            self._transcript_card.add_css_class("review-active")
            self._transcript_stack.set_visible_child_name("text")
            self._text_view.set_editable(True)
            self._text_view.set_cursor_visible(True)
            self._update_word_count()
            self._sync_review_dest_dropdown()
            self._copy_btn_label.set_text(self._active_dest_button_label())
            self._copy_btn.set_sensitive(True)
            self._review_meta_row.set_visible(True)
            self._footer_stack.set_visible(True)
            self._footer_stack.set_visible_child_name("review")
            if self._controller.should_auto_deliver_review() and self.get_editor_text().strip():
                self._cancel_auto_deliver_timer()
                self._auto_deliver_source_id = GLib.idle_add(self._auto_deliver_if_in_review)
            else:
                self._text_view.grab_focus()

        elif state == AppState.COPIED:
            self._status_row.set_visible(False)
            self._waveform.set_visible(False)
            self._divider.set_visible(True)
            self._review_meta_row.set_visible(True)
            self._footer_stack.set_visible(True)
            self._footer_stack.set_visible_child_name("review")

        elif state == AppState.ERROR:
            self._status_row.set_visible(True)
            self._status_dot.set_visible(True)
            self._spinner.set_visible(False)
            self._status_label.set_text("Attention")
            self._status_right.remove_css_class("utter-mono")
            self._status_right.add_css_class("utter-model-pill")
            self._sync_engine_label(self._controller.engine_state)

            self._waveform.set_visible(False)
            self._divider.set_visible(False)
            err: ErrorInfo | None = self._controller.sm.last_error
            can_retry_audio = False
            if err is not None:
                self._error_title.set_text(err.title)
                self._error_detail.set_text(err.detail)
                can_retry_audio = err.can_retry_audio
                self._error_retry_btn.set_label(
                    "Retry transcription" if can_retry_audio else "Try again"
                )
            has_text = bool(self.get_editor_text().strip())
            self._transcript_stack.set_visible_child_name("text" if has_text else "empty")
            self._text_view.set_editable(has_text)
            self._review_meta_row.set_visible(has_text)
            self._footer_stack.set_visible_child_name("idle")
            # Hide redundant Record button when retryable audio is preserved in the banner
            self._footer_stack.set_visible(not can_retry_audio)

    def _on_transcript_update(self, session: DictationSession) -> None:
        if session.edited_text is not None:
            self._text_buffer.set_text(session.edited_text)
            self._apply_doubtful_word_underlines(session)
        else:
            self._render_live_buffer(show_caret=self._controller.state == AppState.RECORDING)
        self._update_word_count()

    def _apply_doubtful_word_underlines(self, session: DictationSession) -> None:
        """Underline low-confidence words (< 0.65) on word boundaries in Review."""
        text = self.get_editor_text()
        if not text or not session.words:
            return
        cursor = 0
        for wc in session.words:
            token = wc.word.strip()
            if not token or wc.probability is None or wc.probability >= 0.65:
                continue
            pattern = re.compile(rf"(?i)(?<!\w){re.escape(token)}(?!\w)")
            match = pattern.search(text, cursor)
            if match is None:
                continue
            start_it = self._text_buffer.get_iter_at_offset(match.start())
            end_it = self._text_buffer.get_iter_at_offset(match.end())
            self._text_buffer.apply_tag(self._tag_doubtful, start_it, end_it)
            cursor = match.end()

    def _render_live_buffer(self, *, show_caret: bool = True) -> None:
        sess = self._controller.session
        buf = self._text_buffer
        buf.set_text("")
        if sess is not None:
            committed = sess.committed_text
            live = sess.live_chunk
            end_iter = buf.get_end_iter()
            if committed:
                buf.insert_with_tags(end_iter, committed, self._tag_committed)
                end_iter = buf.get_end_iter()
            if live:
                prefix = " " if committed else ""
                buf.insert_with_tags(end_iter, f"{prefix}{live}", self._tag_live)
                end_iter = buf.get_end_iter()
        if show_caret and self._caret_visible:
            buf.insert_with_tags(buf.get_end_iter(), _LIVE_CARET, self._tag_caret)

    def _start_caret_blink(self) -> None:
        self._stop_caret_blink()
        self._caret_visible = True
        self._caret_source_id = GLib.timeout_add(530, self._on_caret_tick)

    def _stop_caret_blink(self) -> None:
        if self._caret_source_id is not None:
            GLib.source_remove(self._caret_source_id)
            self._caret_source_id = None

    def _on_caret_tick(self) -> bool:
        if self._controller.state != AppState.RECORDING:
            self._caret_source_id = None
            return False
        self._caret_visible = not self._caret_visible
        self._render_live_buffer(show_caret=True)
        return True

    def _on_buffer_changed(self, _buf: Gtk.TextBuffer) -> None:
        if self._controller.state == AppState.REVIEW:
            self._update_word_count()

    def get_editor_text(self) -> str:
        start, end = self._text_buffer.get_bounds()
        raw = str(self._text_buffer.get_text(start, end, False))
        return raw.removesuffix(_LIVE_CARET)

    def _update_word_count(self) -> None:
        text = self.get_editor_text().strip()
        count = len(text.split()) if text else 0
        noun = "word" if count == 1 else "words"
        self._word_count_label.set_text(f"{count} {noun}")

    def _auto_deliver_if_in_review(self) -> bool:
        self._auto_deliver_source_id = None
        if (
            self._controller.state == AppState.REVIEW
            and self._controller.should_auto_deliver_review()
            and self.get_editor_text().strip()
        ):
            self._do_copy_and_close()
        return False

    def _schedule_copy_hide(self, delay_ms: int) -> None:
        self._cancel_copy_hide_timer()
        self._copy_hide_source_id = GLib.timeout_add(delay_ms, self._finish_copy_hide)

    def _do_copy_and_close(self) -> None:
        if self._controller.state != AppState.REVIEW or not self._copy_btn.get_sensitive():
            return
        text = self.get_editor_text()
        is_hold = self._controller.is_hold_session
        self._copy_btn.set_sensitive(False)

        if self._controller.settings.destination == "autopaste":

            def on_done(res: DeliveryResult) -> None:
                self._copy_btn.set_sensitive(True)
                if res.ok:
                    if not self.get_visible():
                        self._controller.complete_copied_cycle()
                    elif is_hold and not res.error_detail:
                        # Hold mode: paste & close silently without toast dwell
                        self._controller.complete_copied_cycle()
                        self._on_hide()
                    else:
                        self.show_toast(res.message)
                        delay = 2000 if res.error_detail else 650
                        self._schedule_copy_hide(delay)

            self._controller.deliver_transcript_async(text, on_done)
            return

        res = self._controller.copy_transcript(text)
        if res.ok:
            if is_hold:
                self._controller.complete_copied_cycle()
                self._on_hide()
            else:
                self.show_toast(res.message)
                self._schedule_copy_hide(650)
        else:
            self._copy_btn.set_sensitive(True)

    def _finish_copy_hide(self) -> bool:
        self._copy_hide_source_id = None
        if self._controller.state != AppState.COPIED:
            return False
        self._controller.complete_copied_cycle()
        self._on_hide()
        return False

    def _finish_empty_hide(self) -> bool:
        self._empty_hide_source_id = None
        if self._controller.state == AppState.IDLE and self._controller.should_auto_hide_empty:
            self._on_hide()
        return False

    def _on_error_retry_clicked(self, _btn: Gtk.Button) -> None:
        err = self._controller.sm.last_error
        if err is not None and err.can_retry_audio:
            self._controller.retry_transcription()
        else:
            self._controller.dismiss_error()
            self._controller.start_recording()

    def show_toast(self, message: str) -> None:
        if self._active_toast is not None:
            self._active_toast.dismiss()
        toast = Adw.Toast.new(message)
        toast.set_use_markup(False)
        toast.set_timeout(2)
        self._active_toast = toast
        self._toast_overlay.add_toast(toast)

    def _start_timer(self) -> None:
        self._stop_timer()
        self._timer_source_id = GLib.timeout_add(250, self._tick_timer)

    def _stop_timer(self) -> None:
        if self._timer_source_id is not None:
            GLib.source_remove(self._timer_source_id)
            self._timer_source_id = None

    def _tick_timer(self) -> bool:
        sess = self._controller.session
        if sess is None or self._controller.state != AppState.RECORDING:
            self._timer_source_id = None
            return False
        total_s = int(sess.elapsed_s)
        mins, secs = divmod(total_s, 60)
        self._status_right.set_text(f"{mins:02d}:{secs:02d}")
        return True

    def _on_is_active_changed(self, _win: Any, _pspec: Any) -> None:
        if not self.is_active():
            self._pressed_keyvals.clear()
            return
        # When UTTER gains focus during a Hold recording, check if Super/Alt is currently held
        if self._controller.state == AppState.RECORDING and self._controller.is_hold_session:
            display = Gdk.Display.get_default()
            seat = display.get_default_seat() if display is not None else None
            kbd = seat.get_keyboard() if seat is not None else None
            if kbd is not None:
                self._check_hold_modifiers(kbd.get_modifier_state())

    def _check_hold_modifiers(self, state: Gdk.ModifierType) -> None:
        if self._controller.state != AppState.RECORDING or not self._controller.is_hold_session:
            self._saw_hold_modifier = False
            return
        mod_mask = (
            Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.META_MASK
        )
        if bool(state & mod_mask):
            self._saw_hold_modifier = True
        elif self._saw_hold_modifier:
            self._saw_hold_modifier = False
            if self._on_hold_modifiers_released is not None:
                self._on_hold_modifiers_released()

    def _on_modifiers_changed(
        self,
        _ctrl: Gtk.EventControllerKey,
        state: Gdk.ModifierType,
    ) -> bool:
        self._check_hold_modifiers(state)
        return False

    def _on_key_released(
        self,
        _ctrl: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        state: Gdk.ModifierType,
    ) -> None:
        self._pressed_keyvals.discard(keyval)
        self._check_hold_modifiers(state)

    def _on_key_pressed(
        self,
        _ctrl: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        state: Gdk.ModifierType,
    ) -> bool:
        # Ignore OS key auto-repeat for app-level shortcut triggers
        is_repeat = keyval in self._pressed_keyvals
        self._pressed_keyvals.add(keyval)
        if is_repeat:
            return False

        ctrl_held = bool(state & Gdk.ModifierType.CONTROL_MASK)
        any_mod = bool(
            state
            & (
                Gdk.ModifierType.CONTROL_MASK
                | Gdk.ModifierType.ALT_MASK
                | Gdk.ModifierType.SUPER_MASK
                | Gdk.ModifierType.META_MASK
            )
        )
        on_main = self._nav_view.get_visible_page() == self._main_page

        if ctrl_held and keyval in (Gdk.KEY_q, Gdk.KEY_Q):
            self._on_quit()
            return True

        if ctrl_held and keyval == Gdk.KEY_comma:
            self._open_settings()
            return True

        if ctrl_held and keyval in (Gdk.KEY_h, Gdk.KEY_H):
            self._open_history()
            return True

        if (
            ctrl_held
            and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
            and on_main
            and self._controller.state == AppState.REVIEW
        ):
            self._do_copy_and_close()
            return True

        if keyval == Gdk.KEY_Escape:
            if not on_main:
                self._nav_view.pop()
                return True
            st = self._controller.state
            if st in (AppState.RECORDING, AppState.FINALIZING):
                if self._on_hold_gesture_reset is not None:
                    self._on_hold_gesture_reset()
                self._controller.cancel()
            elif st == AppState.ERROR:
                self._controller.dismiss_error()
            else:
                self._on_hide()
            return True

        if (
            keyval == Gdk.KEY_space
            and not any_mod
            and on_main
            and self._controller.state == AppState.IDLE
            and self._controller.settings.recording_mode != "hold"
        ):
            self._controller.start_recording()
            return True

        return False
