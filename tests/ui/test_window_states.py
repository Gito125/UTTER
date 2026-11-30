"""GTK4 / libadwaita UI state & widget verification tests."""

from __future__ import annotations

import os
from typing import Any

import pytest

from utter.config.settings import UtterSettings
from utter.core.controller import UtterController
from utter.core.state import AppState, ErrorInfo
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


def test_window_renders_all_six_states() -> None:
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

    from utter.ui.window import UtterWindow, load_app_css

    load_app_css()
    app = Adw.Application(application_id="dev.utter.UtterTest")
    app.register(None)

    ctrl = UtterController(
        settings=UtterSettings(),
        audio=_StubAudio(),
        destination=_StubDest(),
        engine_client=_StubEngine(),  # type: ignore[arg-type]
        save_config_fn=lambda _s: None,
    )
    win = UtterWindow(application=app, controller=ctrl)

    # 1. IDLE
    assert win._waveform.mode == "idle"
    assert win._footer_stack.get_visible_child_name() == "idle"
    assert win._transcript_stack.get_visible_child_name() == "empty"

    # 2. RECORDING
    ctrl.sm.transition(AppState.RECORDING)
    win._waveform.push_level(0.75)
    assert win._waveform.mode == "recording"
    assert win._footer_stack.get_visible_child_name() == "recording"
    assert win._stop_btn.get_sensitive() is True

    # 3. FINALIZING
    ctrl.sm.transition(AppState.FINALIZING)
    assert win._waveform.mode == "finalizing"
    assert win._spinner.get_visible() is True
    assert win._stop_btn.get_sensitive() is False

    # 4. REVIEW
    ctrl.sm.transition(AppState.REVIEW)
    win._text_buffer.set_text("Refactor the audio capture module.")
    assert win._waveform.get_visible() is False
    assert win._divider.get_visible() is True
    assert win._text_view.get_editable() is True
    assert win._word_count_label.get_text() == "5 words"
    assert win._footer_stack.get_visible_child_name() == "review"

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

    win.destroy()
