"""Integration & 50-cycle reliability tests against the real `utter-engine` worker."""

from __future__ import annotations

import array
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from utter.audio.capture import AudioErrorCallback, LevelCallback, PcmCallback
from utter.config.settings import MODEL_PROFILES, PROFILES_BY_KEY, ModelProfile, UtterSettings
from utter.core.controller import UtterController
from utter.core.state import AppState, EngineState
from utter.destinations.base import DeliveryResult

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_BIN = REPO_ROOT / "engine" / ".venv" / "bin" / "utter-engine"


def make_tone_pcm(duration_s: float = 0.6, amplitude: int = 8000) -> bytes:
    n = int(16000 * duration_s)
    samples = array.array(
        "h",
        (int(amplitude * math.sin(2.0 * math.pi * 440.0 * i / 16000.0)) for i in range(n)),
    )
    return samples.tobytes()


class FakeAudioCapture:
    """In-memory audio source driving UtterController deterministically."""

    def __init__(self) -> None:
        self._capturing = False
        self._on_pcm: PcmCallback | None = None
        self._on_level: LevelCallback | None = None
        self._on_error: AudioErrorCallback | None = None
        self.start_count = 0
        self.stop_count = 0

    @property
    def is_capturing(self) -> bool:
        return self._capturing

    def start(
        self,
        *,
        device_node: str = "",
        on_pcm: PcmCallback,
        on_level: LevelCallback,
        on_error: AudioErrorCallback,
    ) -> None:
        del device_node
        self._capturing = True
        self.start_count += 1
        self._on_pcm = on_pcm
        self._on_level = on_level
        self._on_error = on_error

    def emit_pcm(self, pcm: bytes) -> None:
        if self._capturing and self._on_pcm:
            self._on_pcm(pcm)

    def emit_error(self, code: str, title: str, detail: str) -> None:
        if self._on_error:
            self._on_error(code, title, detail)

    def stop(self) -> None:
        if self._capturing:
            self._capturing = False
            self.stop_count += 1


@dataclass
class FakeDestination:
    should_fail: bool = False
    delivered: list[str] | None = None

    def __post_init__(self) -> None:
        if self.delivered is None:
            self.delivered = []

    @property
    def name(self) -> str:
        return "fake-clipboard"

    def deliver(self, text: str) -> DeliveryResult:
        if self.should_fail:
            return DeliveryResult(ok=False, message="Copy failed", error_detail="Simulated failure")
        assert self.delivered is not None
        self.delivered.append(text)
        return DeliveryResult(ok=True, message="Copied")


def _state(ctrl: UtterController) -> AppState:
    return ctrl.state


def _engine_state(ctrl: UtterController) -> EngineState:
    return ctrl.engine_state


def wait_until(predicate: Any, timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def mock_profile_registered() -> Any:
    mock_prof = ModelProfile(
        key="mock-test",
        label="Mock Engine",
        engine="mock",
        model_id="echo-test",
        description="Deterministic integration test engine",
        supports_word_confidence=True,
    )
    PROFILES_BY_KEY["mock-test"] = mock_prof
    yield mock_prof
    PROFILES_BY_KEY.pop("mock-test", None)
    assert len(MODEL_PROFILES) == 3


@pytest.mark.skipif(not ENGINE_BIN.exists(), reason="engine/.venv not installed")
def test_end_to_end_cycle_and_copy(mock_profile_registered: Any) -> None:
    del mock_profile_registered
    audio = FakeAudioCapture()
    dest = FakeDestination()
    settings = UtterSettings(model_profile="mock-test", idle_unload_minutes=0)
    ctrl = UtterController(
        settings=settings,
        audio=audio,
        destination=dest,
        engine_command=[str(ENGINE_BIN), "--serve"],
        save_config_fn=lambda _s: None,
    )
    try:
        ctrl.preload_engine()
        assert wait_until(lambda: ctrl.engine_state == EngineState.READY)

        ctrl.start_recording()
        assert _state(ctrl) == AppState.RECORDING
        audio.emit_pcm(make_tone_pcm(0.8))
        ctrl.stop_recording()

        assert wait_until(lambda: _state(ctrl) == AppState.REVIEW)
        assert ctrl.session is not None
        assert "Mock transcript" in ctrl.session.display_text
        # Transient audio must be wiped once transcription completes (ADR 0010)
        assert len(ctrl.session.pcm_buffer) == 0

        res = ctrl.copy_transcript("Edited prompt for agy.")
        assert res.ok is True
        assert _state(ctrl) == AppState.COPIED
        assert dest.delivered == ["Edited prompt for agy."]

        ctrl.complete_copied_cycle()
        assert _state(ctrl) == AppState.IDLE
    finally:
        ctrl.shutdown()


@pytest.mark.skipif(not ENGINE_BIN.exists(), reason="engine/.venv not installed")
def test_silence_and_cancel_and_mic_error_recovery(mock_profile_registered: Any) -> None:
    del mock_profile_registered
    audio = FakeAudioCapture()
    dest = FakeDestination()
    notices: list[str] = []
    ctrl = UtterController(
        settings=UtterSettings(model_profile="mock-test", idle_unload_minutes=0),
        audio=audio,
        destination=dest,
        engine_command=[str(ENGINE_BIN), "--serve"],
        save_config_fn=lambda _s: None,
    )
    ctrl.on_notice(notices.append)
    try:
        ctrl.preload_engine()
        assert wait_until(lambda: ctrl.engine_state == EngineState.READY)

        # 1. Silent recording rejected gracefully
        ctrl.start_recording()
        audio.emit_pcm(bytes(32000))
        ctrl.stop_recording()
        assert ctrl.state == AppState.IDLE
        assert notices and "No speech" in notices[-1]

        # 2. Cancel mid-recording cleans up cleanly
        ctrl.start_recording()
        audio.emit_pcm(make_tone_pcm(0.5))
        ctrl.cancel()
        assert ctrl.state == AppState.IDLE
        assert ctrl.session is None
        assert not audio.is_capturing

        # 3. Microphone error -> ERROR -> dismiss -> IDLE
        ctrl.start_recording()
        audio.emit_error("mic_unavailable", "Mic busy", "Another app uses it")
        assert _state(ctrl) == AppState.ERROR
        assert ctrl.sm.last_error is not None
        assert ctrl.sm.last_error.code == "mic_unavailable"
        ctrl.dismiss_error()
        assert _state(ctrl) == AppState.IDLE
    finally:
        ctrl.shutdown()


@pytest.mark.skipif(not ENGINE_BIN.exists(), reason="engine/.venv not installed")
def test_worker_crash_and_retry_from_ram_buffer(mock_profile_registered: Any) -> None:
    del mock_profile_registered
    audio = FakeAudioCapture()
    dest = FakeDestination()
    lock = threading.Lock()
    ctrl = UtterController(
        settings=UtterSettings(model_profile="mock-test", idle_unload_minutes=0),
        audio=audio,
        destination=dest,
        engine_command=[str(ENGINE_BIN), "--serve"],
        dispatch=lambda fn: _run_locked(lock, fn),
        save_config_fn=lambda _s: None,
    )
    try:
        ctrl.preload_engine()
        assert wait_until(lambda: ctrl.engine_state == EngineState.READY)

        ctrl.start_recording()
        audio.emit_pcm(make_tone_pcm(0.7))

        # Kill the real utter-engine subprocess mid-recording!
        assert ctrl._engine._proc is not None
        ctrl._engine._proc.kill()

        assert wait_until(lambda: ctrl.state == AppState.ERROR)
        assert ctrl.sm.last_error is not None
        assert ctrl.sm.last_error.can_retry_audio is True
        assert ctrl.session is not None and ctrl.session.has_retryable_audio()

        # Retry without re-recording: restarts worker and replays RAM audio!
        ctrl.retry_transcription()
        assert wait_until(lambda: ctrl.state == AppState.REVIEW, timeout_s=8.0)
        assert ctrl.session is not None
        assert "Mock transcript" in ctrl.session.display_text
    finally:
        ctrl.shutdown()


def _run_locked(lock: threading.Lock, fn: Any) -> None:
    with lock:
        fn()


@pytest.mark.skipif(not ENGINE_BIN.exists(), reason="engine/.venv not installed")
def test_50_consecutive_sessions_reliability_stress(mock_profile_registered: Any) -> None:
    """Phase 2 Exit Criterion: 50 back-to-back cycles with zero stuck states or leaks."""
    del mock_profile_registered
    audio = FakeAudioCapture()
    dest = FakeDestination()
    pcm = make_tone_pcm(0.4)
    ctrl = UtterController(
        settings=UtterSettings(model_profile="mock-test", idle_unload_minutes=0),
        audio=audio,
        destination=dest,
        engine_command=[str(ENGINE_BIN), "--serve"],
        save_config_fn=lambda _s: None,
    )
    try:
        ctrl.preload_engine()
        assert wait_until(lambda: ctrl.engine_state == EngineState.READY)

        for i in range(50):
            ctrl.start_recording()
            assert _state(ctrl) == AppState.RECORDING
            audio.emit_pcm(pcm)
            ctrl.stop_recording()
            assert wait_until(lambda: _state(ctrl) == AppState.REVIEW, timeout_s=3.0), (
                f"Stuck on cycle {i}: state={_state(ctrl)}"
            )
            res = ctrl.copy_transcript()
            assert res.ok is True
            ctrl.complete_copied_cycle()
            assert _state(ctrl) == AppState.IDLE
            assert not audio.is_capturing

        assert audio.start_count == 50
        assert audio.stop_count == 50
        assert dest.delivered is not None and len(dest.delivered) == 50
    finally:
        ctrl.shutdown()


@pytest.mark.skipif(not ENGINE_BIN.exists(), reason="engine/.venv not installed")
def test_idle_unload_notifies_controller_and_next_recording_succeeds(
    mock_profile_registered: Any,
) -> None:
    """Regression test for BUG-01: idle unload must not leave engine_state stuck READY."""
    del mock_profile_registered
    audio = FakeAudioCapture()
    dest = FakeDestination()
    lock = threading.Lock()
    ctrl = UtterController(
        settings=UtterSettings(model_profile="mock-test", idle_unload_minutes=0),
        audio=audio,
        destination=dest,
        engine_command=[str(ENGINE_BIN), "--serve"],
        dispatch=lambda fn: _run_locked(lock, fn),
        save_config_fn=lambda _s: None,
    )
    try:
        ctrl.preload_engine()
        assert wait_until(lambda: ctrl.engine_state == EngineState.READY)
        assert ctrl._engine.is_running is True

        # Trigger rapid idle unload
        ctrl._engine.schedule_idle_unload(0, timeout_seconds=0.12)
        assert wait_until(
            lambda: ctrl.engine_state == EngineState.UNLOADED and not ctrl._engine.is_running,
            timeout_s=4.0,
        )

        # Next recording must cleanly boot & load the model instead of failing model_not_loaded
        ctrl.start_recording()
        audio.emit_pcm(make_tone_pcm(0.6))
        ctrl.stop_recording()
        assert wait_until(lambda: _state(ctrl) == AppState.REVIEW, timeout_s=6.0)
        assert ctrl.session is not None
        assert "Mock transcript" in ctrl.session.display_text
    finally:
        ctrl.shutdown()


@pytest.mark.skipif(not ENGINE_BIN.exists(), reason="engine/.venv not installed")
def test_cold_start_recording_attaches_live_streaming_and_completes(
    mock_profile_registered: Any,
) -> None:
    """Regression test for BUG-05: recording started while model is UNLOADED/LOADING."""
    del mock_profile_registered
    audio = FakeAudioCapture()
    dest = FakeDestination()
    lock = threading.Lock()
    ctrl = UtterController(
        settings=UtterSettings(model_profile="mock-test", idle_unload_minutes=0),
        audio=audio,
        destination=dest,
        engine_command=[str(ENGINE_BIN), "--serve"],
        dispatch=lambda fn: _run_locked(lock, fn),
        save_config_fn=lambda _s: None,
    )
    try:
        assert _engine_state(ctrl) == EngineState.UNLOADED
        ctrl.start_recording()
        audio.emit_pcm(make_tone_pcm(0.4))

        # Model finishes loading mid-recording -> live streaming attaches automatically!
        assert wait_until(
            lambda: _engine_state(ctrl) == EngineState.READY and ctrl._streaming_to_engine,
            timeout_s=5.0,
        )
        audio.emit_pcm(make_tone_pcm(0.4))
        ctrl.stop_recording()

        assert wait_until(lambda: _state(ctrl) == AppState.REVIEW, timeout_s=5.0)
        assert ctrl.session is not None
        assert "Mock transcript" in ctrl.session.display_text
    finally:
        ctrl.shutdown()


@pytest.mark.skipif(not ENGINE_BIN.exists(), reason="engine/.venv not installed")
def test_model_switch_restarts_worker_and_reschedules_idle_timer() -> None:
    """Regression test for BUG-10 & BUG-11: clean RAM worker restart + live telemetry + timer."""
    prof_a = ModelProfile(
        key="mock-a",
        label="Mock A",
        engine="mock",
        model_id="echo-a",
        description="Mock A",
        supports_word_confidence=True,
    )
    prof_b = ModelProfile(
        key="mock-b",
        label="Mock B",
        engine="mock",
        model_id="echo-b",
        description="Mock B",
        supports_word_confidence=True,
    )
    PROFILES_BY_KEY["mock-a"] = prof_a
    PROFILES_BY_KEY["mock-b"] = prof_b
    audio = FakeAudioCapture()
    dest = FakeDestination()
    lock = threading.Lock()
    ctrl = UtterController(
        settings=UtterSettings(model_profile="mock-a", idle_unload_minutes=10),
        audio=audio,
        destination=dest,
        engine_command=[str(ENGINE_BIN), "--serve"],
        dispatch=lambda fn: _run_locked(lock, fn),
        save_config_fn=lambda _s: None,
    )
    try:
        ctrl.preload_engine()
        assert wait_until(lambda: ctrl.engine_state == EngineState.READY)
        assert ctrl._engine._proc is not None
        pid_a = ctrl._engine._proc.pid
        assert ctrl.engine_telemetry.load_ms is not None
        assert ctrl.engine_telemetry.rss_mb is not None
        assert ctrl._engine._idle_timer is not None

        # Switching idle_unload_minutes to 0 cancels active timer immediately
        ctrl.settings.idle_unload_minutes = 0
        ctrl.update_settings(reload_model_if_changed=False)
        assert ctrl._engine._idle_timer is None

        # Switching model cleanly restarts worker process (new PID -> 100% RAM reclaimed)
        ctrl.settings.model_profile = "mock-b"
        ctrl.update_settings(reload_model_if_changed=True)
        assert wait_until(
            lambda: (
                ctrl.engine_state == EngineState.READY
                and ctrl.engine_telemetry.profile_key == "mock-b"
            ),
            timeout_s=5.0,
        )
        assert ctrl._engine._proc is not None
        assert ctrl._engine._proc.pid != pid_a
    finally:
        ctrl.shutdown()
        PROFILES_BY_KEY.pop("mock-a", None)
        PROFILES_BY_KEY.pop("mock-b", None)


@pytest.mark.skipif(not ENGINE_BIN.exists(), reason="engine/.venv not installed")
def test_model_not_loaded_auto_recovers_and_errors_stop_mic(
    mock_profile_registered: Any,
) -> None:
    """Regression test for BUG-02 & BUG-09: auto-recover model_not_loaded & stop mic on error."""
    del mock_profile_registered
    audio = FakeAudioCapture()
    dest = FakeDestination()
    lock = threading.Lock()
    ctrl = UtterController(
        settings=UtterSettings(model_profile="mock-test", idle_unload_minutes=0),
        audio=audio,
        destination=dest,
        engine_command=[str(ENGINE_BIN), "--serve"],
        dispatch=lambda fn: _run_locked(lock, fn),
        save_config_fn=lambda _s: None,
    )
    try:
        ctrl.preload_engine()
        assert wait_until(lambda: ctrl.engine_state == EngineState.READY)

        # Simulate mid-recording engine error -> microphone MUST stop capturing immediately
        ctrl.start_recording()
        audio.emit_pcm(make_tone_pcm(0.5))
        assert audio.is_capturing is True
        ctrl._on_engine_event(
            {
                "type": "error",
                "code": "transcription_failed",
                "message": "Boom",
                "recoverable": True,
            }
        )
        assert ctrl.state == AppState.ERROR
        assert audio.is_capturing is False
        ctrl.dismiss_error()

        # Simulate model_not_loaded during FINALIZING -> auto-reloads and reaches REVIEW!
        ctrl.start_recording()
        audio.emit_pcm(make_tone_pcm(0.6))
        ctrl.sm.transition(AppState.FINALIZING)
        audio.stop()
        ctrl._on_engine_event(
            {
                "type": "error",
                "code": "model_not_loaded",
                "message": "Speech model is not loaded.",
                "recoverable": True,
            }
        )
        assert wait_until(lambda: _state(ctrl) == AppState.REVIEW, timeout_s=6.0)
        assert ctrl.session is not None
        assert "Mock transcript" in ctrl.session.display_text
    finally:
        ctrl.shutdown()
