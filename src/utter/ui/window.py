"""Quiet UTTER GTK4 + libadwaita pop-up window implementing docs/design/."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from utter import APP_ID, APP_NAME  # noqa: E402
from utter.audio.capture import AudioDevice, list_microphones  # noqa: E402
from utter.config.settings import MODEL_PROFILES  # noqa: E402
from utter.core.controller import UtterController  # noqa: E402
from utter.core.session import DictationSession  # noqa: E402
from utter.core.state import AppState, EngineState, ErrorInfo  # noqa: E402
from utter.ui.widgets.waveform import WaveformWidget  # noqa: E402

CSS_PATH = Path(__file__).resolve().parent / "style.css"
LOGO_SVG_PATH = Path(__file__).resolve().parents[3] / "data" / "icons" / f"{APP_ID}.svg"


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


class UtterWindow(Adw.ApplicationWindow):
    """Compact 480x560 native GNOME dark window with Main, Settings, and History pages."""

    def __init__(
        self,
        *,
        application: Adw.Application,
        controller: UtterController,
        on_hide_requested: Callable[[], None] | None = None,
        on_quit_requested: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(application=application)
        self._controller = controller
        self._on_hide = on_hide_requested or self.hide
        self._on_quit = on_quit_requested or application.quit
        self._timer_source_id: int | None = None
        self._mic_devices: list[AudioDevice] = []
        self._updating_settings_ui = False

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

        # Keyboard shortcuts: Ctrl+Enter (copy), Esc (cancel/hide), Space (record), Ctrl+Q (quit)
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

        # Subscribe to controller state, engine state, audio levels, transcripts, notices
        controller.sm.on_state_change(self._on_state_changed)
        controller.sm.on_engine_state_change(self._on_engine_state_changed)
        controller.on_transcript_update(self._on_transcript_update)
        controller.on_level(self._waveform.push_level)
        controller.on_notice(self.show_toast)

        self._sync_ui_for_state(controller.state)
        self._sync_engine_label(controller.engine_state)

    # ------------------------------------------------------------------
    # Main Page Layout (matches docs/design/utter_*/code.html)
    # ------------------------------------------------------------------
    def _build_main_page(self) -> Adw.NavigationPage:
        toolbar = Adw.ToolbarView()

        header = Adw.HeaderBar()
        header.add_css_class("utter-header")
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)

        settings_btn = Gtk.Button(icon_name="emblem-system-symbolic")
        settings_btn.add_css_class("utter-icon-btn")
        settings_btn.set_tooltip_text("Settings")
        settings_btn.connect("clicked", lambda _b: self._open_settings())
        header.pack_start(settings_btn)

        title_lbl = Gtk.Label(label=APP_NAME)
        title_lbl.add_css_class("utter-title")
        header.set_title_widget(title_lbl)

        history_btn = Gtk.Button(icon_name="document-open-recent-symbolic")
        history_btn.add_css_class("utter-icon-btn")
        history_btn.set_tooltip_text("History")
        history_btn.connect("clicked", lambda _b: self._open_history())
        header.pack_end(history_btn)

        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        body.set_margin_start(24)
        body.set_margin_end(24)
        body.set_margin_top(6)
        body.set_margin_bottom(22)

        # 1. Status row (hidden in Review/Copied/Error where waveform collapses)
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
        self._status_right.add_css_class("utter-mono")
        self._status_right.set_halign(Gtk.Align.END)

        self._status_row.append(status_left)
        self._status_row.append(self._status_right)
        body.append(self._status_row)

        # 2. 48-bar Waveform (collapses into thin divider in Review)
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

        # 4. Transcript card (stack: empty hint in Idle vs TextView in Recording/Review)
        self._transcript_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._transcript_card.add_css_class("utter-transcript-card")
        self._transcript_card.set_vexpand(True)

        self._transcript_stack = Gtk.Stack()
        self._transcript_stack.set_vexpand(True)
        self._transcript_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._transcript_stack.set_transition_duration(120)

        # Empty idle hint with custom UTTER soundwave-"U" hero logo
        empty_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        empty_box.set_valign(Gtk.Align.CENTER)
        empty_box.set_halign(Gtk.Align.CENTER)
        if LOGO_SVG_PATH.exists():
            hero_logo: Gtk.Widget = Gtk.Image.new_from_file(str(LOGO_SVG_PATH))
        else:
            hero_logo = Gtk.Image.new_from_icon_name(APP_ID)
        hero_logo.set_pixel_size(56)
        hero_logo.add_css_class("utter-hero-logo")
        self._empty_hint_label = Gtk.Label(
            label=f"Press {self._controller.settings.shortcut} or click Record to start speaking"
        )
        self._empty_hint_label.set_wrap(True)
        self._empty_hint_label.set_justify(Gtk.Justification.CENTER)
        self._empty_hint_label.add_css_class("utter-empty-hint-title")
        empty_box.append(hero_logo)
        empty_box.append(self._empty_hint_label)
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

        self._text_buffer = self._text_view.get_buffer()
        self._tag_committed = self._text_buffer.create_tag(
            "committed",
            foreground="#F2F2F5",
        )
        self._tag_live = self._text_buffer.create_tag(
            "live",
            foreground="#C8C8D0",
        )
        self._text_buffer.connect("changed", self._on_buffer_changed)

        scroller.set_child(self._text_view)
        self._transcript_stack.add_named(scroller, "text")
        self._transcript_card.append(self._transcript_stack)
        body.append(self._transcript_card)

        # 5. Word count row (Review / Copied)
        self._word_count_label = Gtk.Label(label="0 words")
        self._word_count_label.add_css_class("utter-word-count")
        self._word_count_label.set_halign(Gtk.Align.START)
        self._word_count_label.set_visible(False)
        body.append(self._word_count_label)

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
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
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

        dismiss_btn = Gtk.Button(label="Dismiss")
        dismiss_btn.add_css_class("utter-error-secondary")
        dismiss_btn.connect("clicked", lambda _b: self._controller.dismiss_error())

        settings_btn = Gtk.Button(label="Open Settings")
        settings_btn.add_css_class("utter-error-secondary")
        settings_btn.connect("clicked", lambda _b: self._open_settings())

        actions.append(self._error_retry_btn)
        actions.append(settings_btn)
        actions.append(dismiss_btn)

        box.append(top)
        box.append(actions)
        return box

    def _build_idle_footer(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        box.set_halign(Gtk.Align.CENTER)

        self._record_btn = Gtk.Button()
        self._record_btn.add_css_class("utter-primary-pill")
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        inner.append(Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic"))
        inner.append(Gtk.Label(label="Record"))
        self._record_btn.set_child(inner)
        self._record_btn.connect("clicked", lambda _b: self._controller.start_recording())
        box.append(self._record_btn)
        return box

    def _build_recording_footer(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self._cancel_btn = Gtk.Button(label="Cancel")
        self._cancel_btn.add_css_class("utter-ghost-btn")
        self._cancel_btn.connect("clicked", lambda _b: self._controller.cancel())

        spacer_l = Gtk.Box()
        spacer_l.set_hexpand(True)

        self._stop_btn = Gtk.Button()
        self._stop_btn.add_css_class("utter-primary-pill")
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        inner.append(Gtk.Image.new_from_icon_name("media-playback-stop-symbolic"))
        inner.append(Gtk.Label(label="Stop"))
        self._stop_btn.set_child(inner)
        self._stop_btn.connect("clicked", lambda _b: self._controller.stop_recording())

        spacer_r = Gtk.Box()
        spacer_r.set_hexpand(True)

        mode_name = "Toggle" if self._controller.settings.recording_mode == "toggle" else "Hold"
        self._mode_chip = Gtk.Label(label=f"{mode_name} · {self._controller.settings.shortcut}")
        self._mode_chip.add_css_class("utter-mode-chip")

        box.append(self._cancel_btn)
        box.append(spacer_l)
        box.append(self._stop_btn)
        box.append(spacer_r)
        box.append(self._mode_chip)
        return box

    def _build_review_footer(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        discard_btn = Gtk.Button()
        discard_btn.add_css_class("utter-ghost-btn")
        d_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        d_inner.append(Gtk.Image.new_from_icon_name("user-trash-symbolic"))
        d_inner.append(Gtk.Label(label="Discard"))
        discard_btn.set_child(d_inner)
        discard_btn.connect("clicked", lambda _b: self._controller.discard())

        again_btn = Gtk.Button()
        again_btn.add_css_class("utter-ghost-btn")
        a_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        a_inner.append(Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic"))
        a_inner.append(Gtk.Label(label="Record again"))
        again_btn.set_child(a_inner)
        again_btn.connect("clicked", lambda _b: self._controller.start_recording())

        spacer = Gtk.Box()
        spacer.set_hexpand(True)

        copy_btn = Gtk.Button()
        copy_btn.add_css_class("utter-primary-pill")
        c_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        c_inner.append(Gtk.Label(label="Copy & Close"))
        kbd = Gtk.Label(label="Ctrl+Enter")
        kbd.add_css_class("utter-shortcut-badge")
        c_inner.append(kbd)
        copy_btn.set_child(c_inner)
        copy_btn.connect("clicked", lambda _b: self._do_copy_and_close())

        box.append(discard_btn)
        box.append(again_btn)
        box.append(spacer)
        box.append(copy_btn)
        return box

    # ------------------------------------------------------------------
    # Settings & History Pages (Adw.NavigationView push pages)
    # ------------------------------------------------------------------
    def _open_settings(self) -> None:
        page = self._build_settings_page()
        self._nav_view.push(page)

    def _build_settings_page(self) -> Adw.NavigationPage:
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.add_css_class("utter-header")
        header.set_show_end_title_buttons(False)
        toolbar.add_top_bar(header)

        pref_page = Adw.PreferencesPage()
        self._updating_settings_ui = True

        # Group 1: Recording
        rec_group = Adw.PreferencesGroup(title="Recording")
        self._mic_devices = list_microphones()
        mic_names = Gtk.StringList.new([d.display_name for d in self._mic_devices])
        mic_row = Adw.ComboRow(title="Microphone", model=mic_names)
        current_mic = self._controller.settings.microphone
        selected_mic_idx = next(
            (i for i, d in enumerate(self._mic_devices) if d.node_name == current_mic),
            0,
        )
        mic_row.set_selected(selected_mic_idx)
        mic_row.connect("notify::selected", self._on_mic_selected)
        rec_group.add(mic_row)

        shortcut_row = Adw.ActionRow(
            title="Global shortcut",
            subtitle=self._controller.settings.shortcut,
        )
        rec_group.add(shortcut_row)
        pref_page.add(rec_group)

        # Group 2: Speech Engine (our 3 benchmark-selected modes!)
        eng_group = Adw.PreferencesGroup(title="Speech engine")
        model_labels = Gtk.StringList.new([p.label for p in MODEL_PROFILES])
        engine_row = Adw.ComboRow(title="Model mode", model=model_labels)
        cur_profile = self._controller.settings.active_profile.key
        selected_model_idx = next(
            (i for i, p in enumerate(MODEL_PROFILES) if p.key == cur_profile),
            0,
        )
        engine_row.set_selected(selected_model_idx)
        engine_row.connect("notify::selected", self._on_model_selected)
        eng_group.add(engine_row)

        unload_row = Adw.SpinRow.new_with_range(0, 60, 1)
        unload_row.set_title("Unload model after idle (min)")
        unload_row.set_subtitle("0 keeps the model loaded; frees 100% of engine RAM when idle")
        unload_row.set_value(float(self._controller.settings.idle_unload_minutes))
        unload_row.connect("notify::value", self._on_unload_changed)
        eng_group.add(unload_row)
        pref_page.add(eng_group)

        # Group 3: Privacy
        priv_group = Adw.PreferencesGroup(
            title="Privacy",
            description=(
                "Local-first by default. Microphone audio is kept in RAM only "
                "and never saved to disk."
            ),
        )
        hist_row = Adw.SwitchRow(
            title="Keep text history",
            subtitle="Full history view arrives in Phase 4 (v0.2)",
        )
        hist_row.set_active(self._controller.settings.keep_history)
        hist_row.set_sensitive(False)
        priv_group.add(hist_row)
        pref_page.add(priv_group)

        self._updating_settings_ui = False
        toolbar.set_content(pref_page)
        return Adw.NavigationPage.new(toolbar, "Settings")

    def _on_mic_selected(self, row: Adw.ComboRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        idx = int(row.get_selected())
        if 0 <= idx < len(self._mic_devices):
            self._controller.settings.microphone = self._mic_devices[idx].node_name
            self._controller.update_settings(reload_model_if_changed=False)

    def _on_model_selected(self, row: Adw.ComboRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        idx = int(row.get_selected())
        if 0 <= idx < len(MODEL_PROFILES):
            self._controller.settings.model_profile = MODEL_PROFILES[idx].key
            self._controller.update_settings(reload_model_if_changed=True)
            self._sync_engine_label(self._controller.engine_state)

    def _on_unload_changed(self, row: Adw.SpinRow, _pspec: Any) -> None:
        if self._updating_settings_ui:
            return
        self._controller.settings.idle_unload_minutes = int(row.get_value())
        self._controller.update_settings(reload_model_if_changed=False)

    def _open_history(self) -> None:
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.add_css_class("utter-header")
        header.set_show_end_title_buttons(False)
        toolbar.add_top_bar(header)

        status = Adw.StatusPage(
            icon_name="document-open-recent-symbolic",
            title="History is off",
            description=(
                "Opt-in local text history (last 20 transcripts, never audio) unlocks in Phase 4."
            ),
        )
        toolbar.set_content(status)
        self._nav_view.push(Adw.NavigationPage.new(toolbar, "History"))

    # ------------------------------------------------------------------
    # State Synchronization & User Actions
    # ------------------------------------------------------------------
    def _on_state_changed(self, _prev: AppState, current: AppState) -> None:
        self._sync_ui_for_state(current)

    def _on_engine_state_changed(self, _prev: EngineState, current: EngineState) -> None:
        self._sync_engine_label(current)

    def _sync_engine_label(self, engine_state: EngineState) -> None:
        if self._controller.state != AppState.IDLE:
            return
        profile = self._controller.settings.active_profile
        short_name = profile.label.split("(")[0].strip()
        state_word = {
            EngineState.UNLOADED: "standby",
            EngineState.LOADING: "loading…",
            EngineState.READY: "loaded",
            EngineState.FAILED: "error",
        }[engine_state]
        self._status_right.set_text(f"Model: {short_name} · {state_word}")

    def _sync_ui_for_state(self, state: AppState) -> None:
        self._stop_timer()
        self._error_box.set_visible(state == AppState.ERROR)
        self._transcript_card.remove_css_class("review-active")

        if state == AppState.IDLE:
            self._status_row.set_visible(True)
            self._status_dot.set_visible(True)
            self._status_dot.remove_css_class("recording")
            self._spinner.set_visible(False)
            self._status_label.set_text("Ready")
            self._sync_engine_label(self._controller.engine_state)

            self._waveform.set_visible(True)
            self._waveform.set_mode("idle")
            self._divider.set_visible(False)

            self._text_view.set_editable(False)
            self._text_view.set_cursor_visible(False)
            self._text_buffer.set_text("")
            self._transcript_stack.set_visible_child_name("empty")
            self._word_count_label.set_visible(False)
            self._footer_stack.set_visible_child_name("idle")

        elif state == AppState.RECORDING:
            self._status_row.set_visible(True)
            self._status_dot.set_visible(True)
            self._status_dot.add_css_class("recording")
            self._spinner.set_visible(False)
            self._status_label.set_text("Listening…")
            self._status_right.set_text("00:00")
            self._start_timer()

            self._waveform.set_visible(True)
            self._waveform.set_mode("recording")
            self._divider.set_visible(False)

            self._text_view.set_editable(False)
            self._text_view.set_cursor_visible(False)
            self._transcript_stack.set_visible_child_name("text")
            self._word_count_label.set_visible(False)
            self._stop_btn.set_sensitive(True)
            self._footer_stack.set_visible_child_name("recording")

        elif state == AppState.FINALIZING:
            self._status_row.set_visible(True)
            self._status_dot.set_visible(False)
            self._spinner.set_visible(True)
            self._status_label.set_text("Finishing last sentence…")

            self._waveform.set_visible(True)
            self._waveform.set_mode("finalizing")
            self._divider.set_visible(False)

            self._text_view.set_editable(False)
            self._text_view.set_cursor_visible(False)
            self._transcript_stack.set_visible_child_name("text")
            self._word_count_label.set_visible(False)
            self._stop_btn.set_sensitive(False)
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
            self._word_count_label.set_visible(True)
            self._footer_stack.set_visible_child_name("review")
            self._text_view.grab_focus()

        elif state == AppState.COPIED:
            self._status_row.set_visible(False)
            self._waveform.set_visible(False)
            self._divider.set_visible(True)
            self._word_count_label.set_visible(True)
            self._footer_stack.set_visible_child_name("review")

        elif state == AppState.ERROR:
            self._status_row.set_visible(False)
            self._waveform.set_visible(False)
            self._divider.set_visible(False)
            err: ErrorInfo | None = self._controller.sm.last_error
            if err is not None:
                self._error_title.set_text(err.title)
                self._error_detail.set_text(err.detail)
                self._error_retry_btn.set_label(
                    "Retry transcription" if err.can_retry_audio else "Try again"
                )
            has_text = bool(self.get_editor_text().strip())
            self._transcript_stack.set_visible_child_name("text" if has_text else "empty")
            self._text_view.set_editable(has_text)
            self._word_count_label.set_visible(has_text)
            self._footer_stack.set_visible_child_name("idle")

    def _on_transcript_update(self, session: DictationSession) -> None:
        buf = self._text_buffer
        buf.set_text("")
        if session.edited_text is not None:
            buf.set_text(session.edited_text)
        else:
            committed = session.committed_text
            live = session.live_chunk
            end_iter = buf.get_end_iter()
            if committed:
                buf.insert_with_tags(end_iter, committed, self._tag_committed)
                end_iter = buf.get_end_iter()
            if live:
                prefix = " " if committed else ""
                buf.insert_with_tags(end_iter, f"{prefix}{live}", self._tag_live)
        self._update_word_count()

    def _on_buffer_changed(self, _buf: Gtk.TextBuffer) -> None:
        if self._controller.state == AppState.REVIEW:
            self._update_word_count()

    def get_editor_text(self) -> str:
        start, end = self._text_buffer.get_bounds()
        return str(self._text_buffer.get_text(start, end, False))

    def _update_word_count(self) -> None:
        text = self.get_editor_text().strip()
        count = len(text.split()) if text else 0
        noun = "word" if count == 1 else "words"
        self._word_count_label.set_text(f"{count} {noun}")

    def _do_copy_and_close(self) -> None:
        res = self._controller.copy_transcript(self.get_editor_text())
        if res.ok:
            self.show_toast(res.message)
            GLib.timeout_add(650, self._finish_copy_hide)

    def _finish_copy_hide(self) -> bool:
        self._controller.complete_copied_cycle()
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
        toast = Adw.Toast.new(message)
        toast.set_timeout(2)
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

    def _on_key_pressed(
        self,
        _ctrl: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        state: Gdk.ModifierType,
    ) -> bool:
        ctrl_held = bool(state & Gdk.ModifierType.CONTROL_MASK)

        if ctrl_held and keyval in (Gdk.KEY_q, Gdk.KEY_Q):
            self._on_quit()
            return True

        if (
            ctrl_held
            and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
            and self._controller.state == AppState.REVIEW
        ):
            self._do_copy_and_close()
            return True

        if keyval == Gdk.KEY_Escape:
            if self._nav_view.get_visible_page() != self._main_page:
                self._nav_view.pop()
                return True
            st = self._controller.state
            if st in (AppState.RECORDING, AppState.FINALIZING):
                self._controller.cancel()
            elif st == AppState.ERROR:
                self._controller.dismiss_error()
            else:
                self._on_hide()
            return True

        if (
            keyval == Gdk.KEY_space
            and not ctrl_held
            and self._controller.state == AppState.IDLE
            and self._nav_view.get_visible_page() == self._main_page
        ):
            self._controller.start_recording()
            return True

        return False
