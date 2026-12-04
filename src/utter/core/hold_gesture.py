"""Pure-Python Hold-to-Talk gesture tracker for Wayland GlobalShortcuts (no GI imports).

Auto-adapts to all three Wayland GlobalShortcuts compositor patterns:
- Pattern A (GNOME 51 / Mutter 51, verified on APHELION):
    Press emits `Activated`, auto-repeat emits `Activated` every `repeat_interval_ms`,
    releasing Space first emits `Deactivated`, and releasing Super/Alt first emits NO
    `Deactivated` at all (the `Activated` stream simply stops).
- Pattern B (pulse-pair compositors):
    Press emits `Activated` + immediate pulse `Deactivated` (<= 35 ms compositor time),
    followed by `Activated`/`Deactivated` pairs at the key-repeat rate.
- Pattern C (clean press/release compositors):
    Single `Activated` on press, single `Deactivated` on release (no repeat stream).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

GestureKind = Literal["hold", "tap"]
GestureModel = Literal["repeat_stream", "pulse", "clean"]

_MAX_SANE_TS_DELTA_MS = 3_600_000  # 1 hour upper bound for compositor timestamp deltas


@dataclass(frozen=True, slots=True)
class HoldGestureConfig:
    """Timing parameters for `HoldGestureTracker` (synced from GNOME keyboard settings)."""

    repeat_enabled: bool = True
    repeat_delay_ms: int = 500
    repeat_interval_ms: int = 30
    tap_threshold_ms: int = 320
    pulse_threshold_ms: int = 35
    deactivated_debounce_ms: int = 45
    initial_grace_ms: int = 180
    repeat_watchdog_multiplier: int = 4
    min_repeat_watchdog_ms: int = 130

    @property
    def initial_watchdog_ms(self) -> int:
        return max(self.repeat_delay_ms + self.initial_grace_ms, 250)

    @property
    def repeat_watchdog_ms(self) -> int:
        return max(
            self.repeat_watchdog_multiplier * self.repeat_interval_ms,
            self.min_repeat_watchdog_ms,
        )

    @property
    def normal_deactivated_debounce_ms(self) -> int:
        # Must exceed one repeat interval so Pattern B repeat pairs cancel the debounce,
        # while staying snappy (~45 ms) for Pattern A/C real releases.
        return max(self.repeat_interval_ms + 15, self.deactivated_debounce_ms)


@dataclass(frozen=True, slots=True)
class HoldGestureSummary:
    """Telemetry summary produced when a hold/tap gesture ends (zero user text)."""

    duration_ms: int
    repeat_count: int
    kind: GestureKind
    end_reason: str
    model: GestureModel


class HoldGestureTracker:
    """Tracks press/hold/release gestures from portal signals + optional GTK modifier backup."""

    def __init__(
        self,
        *,
        on_start: Callable[[str], None],
        on_end: Callable[[HoldGestureSummary], None],
        schedule_fn: Callable[[int, Callable[[], bool]], int],
        cancel_fn: Callable[[int], None],
        clock_fn: Callable[[], float] = time.monotonic,
        config: HoldGestureConfig | None = None,
    ) -> None:
        self._on_start = on_start
        self._on_end = on_end
        self._schedule = schedule_fn
        self._cancel = cancel_fn
        self._clock = clock_fn
        self._config = config or HoldGestureConfig()

        self._active = False
        self._pulse_mode = False
        self._compositor_repeats: bool | None = None
        self._repeat_count = 0

        self._press_ts_ms: int | None = None
        self._press_mono_ms: float = 0.0
        self._last_act_ts_ms: int | None = None
        self._last_act_mono_ms: float = 0.0
        self._deact_ts_ms: int | None = None
        self._deact_mono_ms: float | None = None

        self._watchdog_id: int | None = None
        self._deact_timer_id: int | None = None

    @property
    def is_held(self) -> bool:
        return self._active

    @property
    def config(self) -> HoldGestureConfig:
        return self._config

    @property
    def compositor_repeats(self) -> bool | None:
        return self._compositor_repeats

    def update_repeat_settings(
        self,
        *,
        repeat_enabled: bool,
        repeat_delay_ms: int,
        repeat_interval_ms: int,
    ) -> None:
        """Update keyboard repeat timing dynamically (e.g. from GNOME desktop settings)."""
        delay = max(100, min(int(repeat_delay_ms), 2500))
        interval = max(10, min(int(repeat_interval_ms), 500))
        self._config = HoldGestureConfig(
            repeat_enabled=bool(repeat_enabled),
            repeat_delay_ms=delay,
            repeat_interval_ms=interval,
            tap_threshold_ms=self._config.tap_threshold_ms,
            pulse_threshold_ms=self._config.pulse_threshold_ms,
            deactivated_debounce_ms=self._config.deactivated_debounce_ms,
            initial_grace_ms=self._config.initial_grace_ms,
            repeat_watchdog_multiplier=self._config.repeat_watchdog_multiplier,
            min_repeat_watchdog_ms=self._config.min_repeat_watchdog_ms,
        )

    def _now_ms(self) -> float:
        return self._clock() * 1000.0

    def _cancel_watchdog(self) -> None:
        if self._watchdog_id is not None:
            self._cancel(self._watchdog_id)
            self._watchdog_id = None

    def _cancel_deact_timer(self) -> None:
        if self._deact_timer_id is not None:
            self._cancel(self._deact_timer_id)
            self._deact_timer_id = None

    def _arm_watchdog(self, delay_ms: int) -> None:
        self._cancel_watchdog()
        self._watchdog_id = self._schedule(delay_ms, self._on_watchdog_expired)

    def _arm_deact_timer(self, delay_ms: int) -> None:
        self._cancel_deact_timer()
        self._deact_timer_id = self._schedule(delay_ms, self._on_deact_debounce_expired)

    def _ts_delta_ms(self, start_ts: int | None, end_ts: int | None) -> int | None:
        if start_ts is None or end_ts is None or start_ts <= 0 or end_ts < start_ts:
            return None
        delta = end_ts - start_ts
        if delta > _MAX_SANE_TS_DELTA_MS:
            return None
        return int(delta)

    def _compute_elapsed_ms(
        self,
        *,
        end_ts_ms: int | None,
        end_mono_ms: float,
    ) -> int:
        ts_delta = self._ts_delta_ms(self._press_ts_ms, end_ts_ms)
        if ts_delta is not None:
            return ts_delta
        return max(0, round(end_mono_ms - self._press_mono_ms))

    def handle_activated(
        self,
        ts_ms: int | None = None,
        activation_token: str = "",
    ) -> None:
        """Process a GlobalShortcuts `Activated` signal."""
        now_ms = self._now_ms()

        # Self-heal if a prior gesture never got a release (e.g. very first Super-first tap
        # before repeat behavior was learned) and a clearly separate new press arrives.
        if self._active and self._repeat_count == 0 and self._deact_timer_id is None:
            stale_gap = max(self._config.repeat_delay_ms + 300, 800)
            since_last = self._compute_elapsed_ms(end_ts_ms=ts_ms, end_mono_ms=now_ms)
            if since_last > stale_gap:
                self._finish_gesture(
                    end_reason="new_press_recovery",
                    duration_ms=0,
                )

        if not self._active:
            self._active = True
            self._pulse_mode = False
            self._repeat_count = 0
            self._press_ts_ms = ts_ms
            self._press_mono_ms = now_ms
            self._last_act_ts_ms = ts_ms
            self._last_act_mono_ms = now_ms
            self._deact_ts_ms = None
            self._deact_mono_ms = None
            self._cancel_deact_timer()
            if self._compositor_repeats is True and self._config.repeat_enabled:
                self._arm_watchdog(self._config.initial_watchdog_ms)
            else:
                self._cancel_watchdog()
            self._on_start(activation_token)
            return

        # Repeat `Activated` arrived while held!
        if self._deact_timer_id is not None:
            # A `Deactivated` had arrived and was followed by another `Activated` -> pulse model!
            self._cancel_deact_timer()
            self._pulse_mode = True
            self._deact_ts_ms = None
            self._deact_mono_ms = None

        self._repeat_count += 1
        self._compositor_repeats = True
        self._last_act_ts_ms = ts_ms
        self._last_act_mono_ms = now_ms
        self._arm_watchdog(self._config.repeat_watchdog_ms)

    def handle_deactivated(self, ts_ms: int | None = None) -> None:
        """Process a GlobalShortcuts `Deactivated` signal."""
        if not self._active:
            return

        now_ms = self._now_ms()
        self._deact_ts_ms = ts_ms
        self._deact_mono_ms = now_ms
        self._cancel_watchdog()

        elapsed_ms = self._compute_elapsed_ms(end_ts_ms=ts_ms, end_mono_ms=now_ms)

        if (
            self._repeat_count == 0
            and self._config.repeat_enabled
            and elapsed_ms <= self._config.pulse_threshold_ms
        ):
            # Initial synthetic compositor pulse (Pattern B) — wait past repeat_delay
            self._arm_deact_timer(self._config.initial_watchdog_ms)
        elif self._pulse_mode:
            self._arm_deact_timer(self._config.repeat_watchdog_ms)
        else:
            self._arm_deact_timer(self._config.normal_deactivated_debounce_ms)

    def handle_modifiers_released(self) -> None:
        """GTK focus backup: immediately end the active hold when Super/Alt are released."""
        if not self._active:
            return
        now_ms = self._now_ms()
        duration_ms = max(0, round(now_ms - self._press_mono_ms))
        self._finish_gesture(end_reason="modifiers_released", duration_ms=duration_ms)

    def _on_deact_debounce_expired(self) -> bool:
        self._deact_timer_id = None
        if not self._active:
            return False
        end_mono = self._deact_mono_ms if self._deact_mono_ms is not None else self._now_ms()
        duration_ms = self._compute_elapsed_ms(
            end_ts_ms=self._deact_ts_ms,
            end_mono_ms=end_mono,
        )
        # Learn Pattern C (clean non-repeating compositor) if a long hold had zero repeats
        if (
            self._repeat_count == 0
            and not self._pulse_mode
            and self._config.repeat_enabled
            and duration_ms >= self._config.repeat_delay_ms + 250
        ):
            self._compositor_repeats = False
        self._finish_gesture(end_reason="deactivated", duration_ms=duration_ms)
        return False

    def _on_watchdog_expired(self) -> bool:
        self._watchdog_id = None
        if not self._active:
            return False
        # Duration is the actual held time up to the last `Activated` (excluding watchdog wait)
        duration_ms = self._compute_elapsed_ms(
            end_ts_ms=self._last_act_ts_ms,
            end_mono_ms=self._last_act_mono_ms,
        )
        self._finish_gesture(end_reason="watchdog", duration_ms=duration_ms)
        return False

    def _finish_gesture(self, *, end_reason: str, duration_ms: int) -> None:
        self._cancel_watchdog()
        self._cancel_deact_timer()
        repeat_count = self._repeat_count
        pulse_mode = self._pulse_mode

        self._active = False
        self._pulse_mode = False
        self._repeat_count = 0
        self._press_ts_ms = None
        self._last_act_ts_ms = None
        self._deact_ts_ms = None
        self._deact_mono_ms = None

        model: GestureModel
        if pulse_mode:
            model = "pulse"
        elif repeat_count > 0 or self._compositor_repeats is True:
            model = "repeat_stream"
        else:
            model = "clean"

        kind: GestureKind = "tap" if duration_ms < self._config.tap_threshold_ms else "hold"
        self._on_end(
            HoldGestureSummary(
                duration_ms=max(0, duration_ms),
                repeat_count=repeat_count,
                kind=kind,
                end_reason=end_reason,
                model=model,
            )
        )

    def reset(self) -> None:
        """Abort any active gesture silently (e.g. session closed, Esc, mode change)."""
        self._cancel_watchdog()
        self._cancel_deact_timer()
        self._active = False
        self._pulse_mode = False
        self._repeat_count = 0
        self._press_ts_ms = None
        self._last_act_ts_ms = None
        self._deact_ts_ms = None
        self._deact_mono_ms = None
