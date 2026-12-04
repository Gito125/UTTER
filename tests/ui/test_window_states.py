"""GTK4 / libadwaita UI state, navigation, settings, and waveform verification tests."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from utter.config.history import HistoryStore
from utter.config.settings import UtterSettings
from utter.core.controller import EngineTelemetry, UtterController
from utter.core.session import DictationSession, WordConfidence
from utter.core.state import AppState, EngineState, ErrorInfo
from utter.destinations.base import DeliveryResult


def _has_display() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


class _StubAudio:
    @property
    def is_capturing(self) -> bool:
        return False

    def start(self, **_kwargs: Any) -> None:
        pass

    def stop(self) -> None:
        pass


class _StubDest:
    @property
    def name(self) -> str:
        return "stub"

    def deliver(self, text: str) -> DeliveryResult:
        return DeliveryResult(ok=bool(text), message="Copied")


class _StubEngine:
    @property
    def is_running(self) -> bool:
        return True

    def load_model(self, **_kwargs: Any) -> None:
        pass

    def start_session(self, *_args: Any, **_kwargs: Any) -> None:
        pass

    def send_pcm(self, _pcm: bytes) -> None:
        pass

    def end_session(self, _sid: str) -> None:
        pass

    def cancel_session(self, _sid: str) -> None:
        pass

    def schedule_idle_unload(self, _mins: int) -> None:
        pass

    def stop(self) -> None:
        pass


def _init_gtk_or_skip() -> tuple[Any, Any]:
    if not _has_display():
        pytest.skip("No Wayland/X11 display available")

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, Gtk

    Gtk.init_check()
    if Gdk.Display.get_default() is None:
        pytest.skip("GTK display socket inaccessible in current environment")
    Adw.init()
    return Adw, Gtk


def test_window_renders_all_six_states_and_subpages(tmp_path: Path) -> None:
    adw, _gtk = _init_gtk_or_skip()

    from utter.ui.window import UtterWindow, load_app_css

    load_app_css()
    app = adw.Application(application_id="dev.utter.UtterTest")
    app.register(None)

    history = HistoryStore(tmp_path / "history.json")
    history.add("Run pytest on the UTTER text cleanup pipeline", limit=20)

    ctrl = UtterController(
        settings=UtterSettings(keep_history=True),
        audio=_StubAudio(),
        destination=_StubDest(),
        engine_client=_StubEngine(),  # type: ignore[arg-type]
        save_config_fn=lambda _s: None,
        history_store=history,
    )
    win = UtterWindow(application=app, controller=ctrl)

    # 1. IDLE (with model status pill and hero logo)
    ctrl.sm.set_engine_state(EngineState.READY)
    assert win._waveform.mode == "idle"
    assert win._footer_stack.get_visible_child_name() == "idle"
    assert win._transcript_stack.get_visible_child_name() == "empty"
    assert "loaded" in win._status_right.get_text()

    # 2. RECORDING (60 fps waveform + live partial + blinking caret)
    ctrl._session = DictationSession()
    ctrl.sm.transition(AppState.RECORDING)
    ctrl._session.apply_partial("Refactor the audio capture module")
    win._on_transcript_update(ctrl._session)
    win._waveform.push_level(0.75)
    win._waveform._on_tick()
    assert win._waveform.mode == "recording"
    assert win._waveform._displayed[-1] > 0.1
    assert win._footer_stack.get_visible_child_name() == "recording"
    assert win._stop_btn.get_sensitive() is True
    assert win.get_editor_text() == "Refactor the audio capture module"

    # 3. FINALIZING
    ctrl.sm.transition(AppState.FINALIZING)
    assert win._waveform.mode == "finalizing"
    assert win._spinner.get_visible() is True
    assert win._stop_btn.get_sensitive() is False

    # 4. REVIEW (with word-boundary doubtful-word underline tag applied)
    ctrl.sm.transition(AppState.REVIEW)
    assert ctrl._session is not None
    ctrl._session.set_final(
        "Refactor the pipewiresrc capture module.",
        words=[
            WordConfidence(word="Refactor", probability=0.98),
            WordConfidence(word="in", probability=0.35),
            WordConfidence(word="pipewiresrc", probability=0.41),
        ],
    )
    win._on_transcript_update(ctrl._session)
    assert win._waveform.get_visible() is False
    assert win._divider.get_visible() is True
    assert win._text_view.get_editable() is True
    assert win._word_count_label.get_text() == "5 words"
    assert win._footer_stack.get_visible_child_name() == "review"
    doubt_iter = win._text_buffer.get_iter_at_offset(14)
    assert doubt_iter.has_tag(win._tag_doubtful)
    # "in" must NOT falsely underline inside other words (word-boundary match)
    assert not win._text_buffer.get_iter_at_offset(0).has_tag(win._tag_doubtful)

    # Phase 5: Review destination chip switches destination & primary button label live
    assert win._copy_btn_label.get_text() == "Copy & Close"
    win._review_dest_dropdown.set_selected(1)  # Auto-Paste
    assert ctrl.settings.destination == "autopaste"
    assert win._copy_btn_label.get_text() == "Paste & Close"
    win._review_dest_dropdown.set_selected(2)  # tmux
    assert ctrl.settings.destination == "tmux"
    assert win._copy_btn_label.get_text() == "Send to tmux"
    win._review_dest_dropdown.set_selected(0)  # back to Clipboard
    assert win._copy_btn_label.get_text() == "Copy & Close"

    # 5. COPIED
    ctrl.sm.transition(AppState.COPIED)
    assert win._footer_stack.get_visible_child_name() == "review"

    # 6. ERROR
    ctrl.sm.transition(AppState.IDLE)
    ctrl.sm.transition(
        AppState.ERROR,
        error=ErrorInfo(
            code="mic_unavailable",
            title="Microphone is busy",
            detail="Check sound settings.",
        ),
    )
    assert win._error_box.get_visible() is True
    assert win._error_title.get_text() == "Microphone is busy"

    # 7. Settings (live worker telemetry + interactive Vocabulary add/remove) & History push/pop
    win._open_settings()
    assert win._nav_view.get_visible_page().get_title() == "Settings"
    assert win._engine_status_label is not None

    ctrl._engine_telemetry = EngineTelemetry(
        engine="sherpa-onnx",
        model="parakeet-tdt-0.6b-v2-int8",
        profile_key="parakeet-default",
        load_ms=1400,
        rss_mb=680.0,
    )
    ctrl._emit_telemetry()
    assert win._engine_status_label.get_text() == "Ready (1.4 s, 680 MB)"

    assert win._vocab_entry is not None
    win._vocab_entry.set_text("atta => UTTER")
    win._on_add_vocab_clicked()
    assert "atta => UTTER" in ctrl.settings.vocabulary
    win._on_remove_vocab_term("atta => UTTER")
    assert "atta => UTTER" not in ctrl.settings.vocabulary

    # Starting recording while Settings is open must pop back to the Main page
    ctrl.sm.transition(AppState.IDLE)
    ctrl.sm.transition(AppState.RECORDING)
    assert win._nav_view.get_visible_page() == win._main_page
    ctrl.sm.transition(AppState.IDLE)

    win._open_history()
    assert win._nav_view.get_visible_page().get_title() == "History"
    win._nav_view.pop()
    assert win._nav_view.get_visible_page() == win._main_page

    # Hold-mode UI guards: bare Space disabled in Hold mode, enabled in Toggle mode
    from gi.repository import Gdk

    ctrl.settings.recording_mode = "hold"
    win._pressed_keyvals.clear()
    handled_hold_space = win._on_key_pressed(None, Gdk.KEY_space, 0, Gdk.ModifierType(0))  # type: ignore[arg-type]
    assert handled_hold_space is False
    assert ctrl.state == AppState.IDLE

    ctrl.settings.recording_mode = "toggle"
    win._pressed_keyvals.clear()
    handled_toggle_space = win._on_key_pressed(None, Gdk.KEY_space, 0, Gdk.ModifierType(0))  # type: ignore[arg-type]
    assert handled_toggle_space is True
    assert ctrl.state == AppState.RECORDING
    # Repeated key-press while key is held down is ignored
    assert win._on_key_pressed(None, Gdk.KEY_space, 0, Gdk.ModifierType(0)) is False  # type: ignore[arg-type]
    win._on_key_released(None, Gdk.KEY_space, 0, Gdk.ModifierType(0))  # type: ignore[arg-type]
    ctrl.cancel()

    # Settings Quick-tap row visibility & Hold shortcut row status
    ctrl.settings.recording_mode = "hold"
    win._open_settings()
    assert win._hold_tap_row is not None
    assert win._hold_tap_row.get_visible() is True
    assert win._shortcut_btn is not None
    assert win._shortcut_btn.get_label() == "Hold active ✓"
    assert win._shortcut_btn.get_sensitive() is False
    win._nav_view.pop()

    win.destroy()
