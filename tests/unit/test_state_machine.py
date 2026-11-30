"""Unit tests for UTTER's pure-Python state machine."""

from __future__ import annotations

import pytest

from utter.core.state import (
    AppState,
    EngineState,
    ErrorInfo,
    InvalidTransitionError,
    StateMachine,
)


def test_happy_path_transitions() -> None:
    sm = StateMachine()
    history: list[tuple[AppState, AppState]] = []
    sm.on_state_change(lambda prev, cur: history.append((prev, cur)))

    assert sm.state == AppState.IDLE
    sm.transition(AppState.RECORDING)
    sm.transition(AppState.FINALIZING)
    sm.transition(AppState.REVIEW)
    sm.transition(AppState.COPIED)
    sm.transition(AppState.IDLE)

    assert history == [
        (AppState.IDLE, AppState.RECORDING),
        (AppState.RECORDING, AppState.FINALIZING),
        (AppState.FINALIZING, AppState.REVIEW),
        (AppState.REVIEW, AppState.COPIED),
        (AppState.COPIED, AppState.IDLE),
    ]


def test_illegal_transitions_raise() -> None:
    sm = StateMachine()
    with pytest.raises(InvalidTransitionError):
        sm.transition(AppState.REVIEW)
    with pytest.raises(InvalidTransitionError):
        sm.transition(AppState.FINALIZING)

    sm.transition(AppState.RECORDING)
    with pytest.raises(InvalidTransitionError):
        sm.transition(AppState.COPIED)


def test_error_transition_requires_payload_and_clears_on_recovery() -> None:
    sm = StateMachine()
    with pytest.raises(ValueError, match="ErrorInfo"):
        sm.transition(AppState.ERROR)

    err = ErrorInfo(code="mic_busy", title="Mic busy", detail="Check sound", can_retry_audio=True)
    sm.transition(AppState.ERROR, error=err)
    assert sm.state == AppState.ERROR
    assert sm.last_error == err

    new_state = sm.transition(AppState.FINALIZING)
    assert new_state == AppState.FINALIZING
    assert sm.last_error is None


def test_orthogonal_engine_state() -> None:
    sm = StateMachine()
    seen: list[EngineState] = []
    sm.on_engine_state_change(lambda _p, c: seen.append(c))

    sm.set_engine_state(EngineState.LOADING)
    sm.set_engine_state(EngineState.LOADING)  # duplicate ignored
    sm.set_engine_state(EngineState.READY)
    sm.set_engine_state(EngineState.UNLOADED)

    assert seen == [EngineState.LOADING, EngineState.READY, EngineState.UNLOADED]
