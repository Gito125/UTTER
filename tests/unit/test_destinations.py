"""Unit tests for Phase 5 pluggable handoff destinations (Auto-Paste, tmux, Clipboard)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from utter.config.settings import UtterSettings, load_settings, save_settings
from utter.destinations.autopaste import (
    KEY_INSERT,
    KEY_LEFTCTRL,
    KEY_LEFTSHIFT,
    KEY_V,
    AutoPasteDestination,
    build_key_events,
    keycode_chord_for_mode,
)
from utter.destinations.base import DeliveryResult
from utter.destinations.registry import DESTINATION_PROFILES, DestinationManager
from utter.destinations.tmux import TmuxDestination, parse_tmux_panes

KEY_ENTER = 28


class _FakeClipboard:
    def __init__(self) -> None:
        self.copied: list[str] = []

    @property
    def name(self) -> str:
        return "clipboard"

    def deliver(self, text: str) -> DeliveryResult:
        self.copied.append(text)
        return DeliveryResult(ok=True, message="Copied")


class _FakeInjector:
    def __init__(self, *, authorized: bool = True) -> None:
        self.authorized = authorized
        self.chords: list[tuple[int, ...]] = []
        self.closed = False

    def ensure_authorized(self) -> tuple[bool, str]:
        if self.authorized:
            return True, "Authorized"
        return False, "User cancelled portal dialog"

    def send_chord(self, chord: tuple[int, ...]) -> tuple[bool, str]:
        self.chords.append(chord)
        return True, "Pasted"

    def close(self) -> None:
        self.closed = True


def test_paste_chords_and_never_presses_enter() -> None:
    assert keycode_chord_for_mode("universal") == (KEY_LEFTSHIFT, KEY_INSERT)
    assert keycode_chord_for_mode("ctrl_shift_v") == (KEY_LEFTCTRL, KEY_LEFTSHIFT, KEY_V)
    assert keycode_chord_for_mode("ctrl_v") == (KEY_LEFTCTRL, KEY_V)

    for mode in ("universal", "ctrl_shift_v", "ctrl_v"):
        events = build_key_events(keycode_chord_for_mode(mode))
        # Press all in order, release in reverse order; NEVER press Enter (SRS-TXT-06)
        assert all(kc != KEY_ENTER for kc, _state in events)
        assert events[0][1] == 1
        assert events[-1][1] == 0


def test_autopaste_copies_hides_and_injects_chord() -> None:
    clip = _FakeClipboard()
    inj = _FakeInjector(authorized=True)
    events: list[str] = []

    dest = AutoPasteDestination(
        paste_mode="ctrl_shift_v",
        clipboard=clip,  # type: ignore[arg-type]
        injector=inj,
        before_paste=lambda: events.append("hidden"),
        focus_delay_s=0.0,
    )
    res = dest.deliver("Refactor the audio capture module")
    assert res.ok is True
    assert "Pasted" in res.message
    assert clip.copied == ["Refactor the audio capture module"]
    assert events == ["hidden"]
    assert inj.chords == [(KEY_LEFTCTRL, KEY_LEFTSHIFT, KEY_V)]


def test_autopaste_gracefully_falls_back_to_clipboard_when_denied() -> None:
    clip = _FakeClipboard()
    inj = _FakeInjector(authorized=False)
    hidden = []

    dest = AutoPasteDestination(
        paste_mode="universal",
        clipboard=clip,  # type: ignore[arg-type]
        injector=inj,
        before_paste=lambda: hidden.append(True),
        focus_delay_s=0.0,
    )
    res = dest.deliver("Keep my text safe")
    assert res.ok is True
    assert "Copied" in res.message
    assert clip.copied == ["Keep my text safe"]
    assert hidden == []
    assert inj.chords == []


def test_tmux_pane_parsing_and_bracketed_paste() -> None:
    raw = "dev:0.0\tbash\tterminal\ndev:0.1\tagy\tORACLE Voice Bridge\n"
    panes = parse_tmux_panes(raw)
    assert len(panes) == 2
    assert panes[1].target == "dev:0.1"
    assert panes[1].command == "agy"
    assert panes[1].label == "dev:0.1 · agy"

    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> Any:
        calls.append(cmd)
        m = MagicMock()
        m.returncode = 0
        m.stdout = raw
        m.stderr = b""
        return m

    with (
        patch("utter.destinations.tmux.shutil.which", return_value="/usr/bin/tmux"),
        patch("utter.destinations.tmux.subprocess.run", side_effect=fake_run),
    ):
        dest = TmuxDestination(target_pane="")
        res = dest.deliver("Line 1\nLine 2")
        assert res.ok is True
        assert "dev:0.1" in res.message  # Automatically picked the `agy` pane!
        assert any("load-buffer" in c for c in calls)
        paste_cmd = next(c for c in calls if "paste-buffer" in c)
        assert "-p" in paste_cmd  # Bracketed paste enabled
        assert "dev:0.1" in paste_cmd
        assert not any("send-keys" in c for c in calls)  # Never auto-submits Enter


def test_destination_registry_and_settings_round_trip(tmp_path: Path) -> None:
    assert len(DESTINATION_PROFILES) == 3
    cfg_path = tmp_path / "config.toml"
    s = UtterSettings(
        destination="autopaste",
        paste_shortcut="ctrl_shift_v",
        tmux_target="dev:0.1",
        auto_deliver_on_stop=True,
    )
    save_settings(s, cfg_path)
    loaded = load_settings(cfg_path)
    assert loaded.destination == "autopaste"
    assert loaded.paste_shortcut == "ctrl_shift_v"
    assert loaded.tmux_target == "dev:0.1"
    assert loaded.auto_deliver_on_stop is True
    assert UtterSettings().auto_deliver_on_stop is False

    # Legacy `auto_deliver_on_hold_release` key migrates cleanly
    legacy = UtterSettings.from_dict({"handoff": {"auto_deliver_on_hold_release": True}})
    assert legacy.auto_deliver_on_stop is True

    mgr = DestinationManager()
    assert mgr.resolve(UtterSettings(destination="clipboard")).name == "clipboard"
    assert mgr.resolve(UtterSettings(destination="autopaste")).name == "autopaste"
    assert mgr.resolve(UtterSettings(destination="tmux")).name == "tmux"
    mgr.close()


def test_auto_deliver_on_stop_and_toggle_key_repeat_debounce() -> None:
    from utter.core.controller import UtterController
    from utter.core.state import AppState

    class _Audio:
        def __init__(self) -> None:
            self._capturing = False

        @property
        def is_capturing(self) -> bool:
            return self._capturing

        def start(self, **_kwargs: Any) -> None:
            self._capturing = True

        def stop(self) -> None:
            self._capturing = False

    class _Engine:
        is_running = True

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

    notices: list[str] = []
    ctrl = UtterController(
        settings=UtterSettings(
            recording_mode="toggle",
            auto_deliver_on_stop=False,
        ),
        audio=_Audio(),
        destination=_FakeClipboard(),
        engine_client=_Engine(),  # type: ignore[arg-type]
        save_config_fn=lambda _s: None,
    )
    ctrl.on_notice(notices.append)
    assert ctrl.should_auto_deliver_review() is False

    # Opt-in Auto-deliver on Stop works in Toggle mode as well as Hold mode
    ctrl.settings.auto_deliver_on_stop = True
    assert ctrl.should_auto_deliver_review() is True

    def _state() -> AppState:
        return ctrl.state

    # Immediate key-repeat bounce on toggle_recording() does NOT stop an active recording
    ctrl.toggle_recording()
    assert _state() == AppState.RECORDING
    ctrl.toggle_recording()  # Within 0.65s debounce -> ignored!
    assert _state() == AppState.RECORDING

    # After debounce window passes, toggle_recording() stops cleanly
    ctrl._last_toggle_start_ts -= 1.0
    ctrl.toggle_recording()
    assert _state() == AppState.IDLE
    assert notices and "No speech" in notices[-1]

    # Quick tap in Hold mode (< 0.25 s) emits a clear Hold-mode hint & marks empty auto-hide
    ctrl.settings.recording_mode = "hold"
    ctrl.settings.auto_deliver_on_stop = False
    ctrl.start_recording(origin="hold")
    assert ctrl.should_auto_deliver_review() is True  # Hold always auto-delivers!
    ctrl.stop_hold_recording()
    assert _state() == AppState.IDLE
    assert ctrl.should_auto_hide_empty is True
    assert notices and "Hold Super+Alt+Space" in notices[-1]

    # Button/Toggle recording is NEVER stopped by stop_hold_recording(), and Toggle obeys opt-in
    ctrl.start_recording(origin="button")
    assert ctrl.should_auto_deliver_review() is False
    assert ctrl.stop_hold_recording() is False
    assert _state() == AppState.RECORDING
    ctrl.cancel()

    # cancel_hold_tap() quietly cancels Hold session without toast
    notices_before = len(notices)
    ctrl.start_recording(origin="hold")
    assert ctrl.cancel_hold_tap() is True
    assert _state() == AppState.IDLE
    assert ctrl.should_auto_hide_empty is False
    assert len(notices) == notices_before

    # Hold mode enforces 10-minute cap (600s), while Toggle allows > 600s (up to 30 min)
    ctrl.start_recording(origin="hold")
    assert ctrl.session is not None
    # Simulate 601 seconds of audio (32000 bytes/sec * 601)
    ctrl.session.pcm_buffer.extend(b"\x01\x00" * (16000 * 600))
    ctrl._on_audio_pcm(b"\x01\x00" * 16000)
    assert any("10-minute Hold limit" in n for n in notices)
    ctrl.cancel()


def test_autopaste_waits_for_modifiers_release_and_times_out_safely() -> None:
    clip = _FakeClipboard()
    inj = _FakeInjector(authorized=True)
    hidden: list[bool] = []
    checks = iter([True, True, False, False])

    dest = AutoPasteDestination(
        paste_mode="ctrl_v",
        clipboard=clip,  # type: ignore[arg-type]
        injector=inj,
        before_paste=lambda: hidden.append(True),
        are_modifiers_held=lambda: next(checks, False),
        focus_delay_s=0.0,
        modifier_wait_timeout_s=0.5,
        modifier_poll_s=0.005,
        modifier_settle_s=0.0,
    )
    res = dest.deliver("Wait for Super and Alt")
    assert res.ok is True
    assert "Pasted" in res.message
    assert hidden == [True]
    assert inj.chords == [(KEY_LEFTCTRL, KEY_V)]

    # If modifiers remain stuck past timeout, fall back to clipboard without injecting chord
    clip2 = _FakeClipboard()
    inj2 = _FakeInjector(authorized=True)
    hidden2: list[bool] = []
    dest_stuck = AutoPasteDestination(
        paste_mode="ctrl_v",
        clipboard=clip2,  # type: ignore[arg-type]
        injector=inj2,
        before_paste=lambda: hidden2.append(True),
        are_modifiers_held=lambda: True,
        focus_delay_s=0.0,
        modifier_wait_timeout_s=0.02,
        modifier_poll_s=0.005,
        modifier_settle_s=0.0,
    )
    res2 = dest_stuck.deliver("Do not send mangled chord")
    assert res2.ok is True
    assert "Copied" in res2.message
    assert clip2.copied == ["Do not send mangled chord"]
    assert hidden2 == []
    assert inj2.chords == []
