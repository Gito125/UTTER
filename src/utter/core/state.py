"""Pure-Python explicit state machine for UTTER (no GUI dependencies)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class AppState(StrEnum):
    """Top-level user-facing application states (SRS §5 + ARCHITECTURE §2)."""

    IDLE = "idle"
    RECORDING = "recording"
    FINALIZING = "finalizing"
    REVIEW = "review"
    COPIED = "copied"
    ERROR = "error"


class EngineState(StrEnum):
    """Orthogonal lifecycle state of the isolated utter-engine worker."""

    UNLOADED = "unloaded"
    LOADING = "loading"
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ErrorInfo:
    """User-readable structured error displayed in the Error banner."""

    code: str
    title: str
    detail: str
    recoverable: bool = True
    can_retry_audio: bool = False


ALLOWED_TRANSITIONS: dict[AppState, frozenset[AppState]] = {
    AppState.IDLE: frozenset({AppState.RECORDING, AppState.ERROR}),
    AppState.RECORDING: frozenset({AppState.FINALIZING, AppState.IDLE, AppState.ERROR}),
    AppState.FINALIZING: frozenset({AppState.REVIEW, AppState.IDLE, AppState.ERROR}),
    AppState.REVIEW: frozenset(
        {AppState.COPIED, AppState.IDLE, AppState.RECORDING, AppState.ERROR}
    ),
    AppState.COPIED: frozenset({AppState.IDLE, AppState.RECORDING, AppState.REVIEW}),
    AppState.ERROR: frozenset({AppState.IDLE, AppState.FINALIZING, AppState.RECORDING}),
}


class InvalidTransitionError(ValueError):
    """Raised when attempting an illegal state transition."""


StateListener = Callable[[AppState, AppState], None]
EngineStateListener = Callable[[EngineState, EngineState], None]


class StateMachine:
    """Validates and broadcasts UTTER application and engine state transitions."""

    def __init__(self) -> None:
        self._state: AppState = AppState.IDLE
        self._engine_state: EngineState = EngineState.UNLOADED
        self._last_error: ErrorInfo | None = None
        self._listeners: list[StateListener] = []
        self._engine_listeners: list[EngineStateListener] = []

    @property
    def state(self) -> AppState:
        return self._state

    @property
    def engine_state(self) -> EngineState:
        return self._engine_state

    @property
    def last_error(self) -> ErrorInfo | None:
        return self._last_error

    def on_state_change(self, listener: StateListener) -> None:
        self._listeners.append(listener)

    def on_engine_state_change(self, listener: EngineStateListener) -> None:
        self._engine_listeners.append(listener)

    def can_transition(self, target: AppState) -> bool:
        return target in ALLOWED_TRANSITIONS[self._state]

    def transition(self, target: AppState, *, error: ErrorInfo | None = None) -> AppState:
        """Transition to `target` if permitted by the state table."""
        if target == self._state and target != AppState.ERROR:
            return self._state
        if target not in ALLOWED_TRANSITIONS[self._state]:
            raise InvalidTransitionError(
                f"Illegal state transition: {self._state.value} -> {target.value}"
            )
        if target == AppState.ERROR and error is None:
            raise ValueError("Transitioning to ERROR requires an ErrorInfo payload")

        prev = self._state
        self._state = target
        self._last_error = error if target == AppState.ERROR else None
        for cb in list(self._listeners):
            cb(prev, target)
        return self._state

    def set_engine_state(self, target: EngineState) -> EngineState:
        """Update orthogonal engine worker state and notify listeners."""
        if target == self._engine_state:
            return self._engine_state
        prev = self._engine_state
        self._engine_state = target
        for cb in list(self._engine_listeners):
            cb(prev, target)
        return self._engine_state
