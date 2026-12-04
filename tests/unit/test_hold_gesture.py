"""Unit tests for pure-Python HoldGestureTracker across all compositor signal patterns."""

from __future__ import annotations

from collections.abc import Callable

from utter.core.hold_gesture import HoldGestureConfig, HoldGestureSummary, HoldGestureTracker


class FakeScheduler:
    """Deterministic monotonic clock + timer queue for replaying signal traces."""

    def __init__(self, start_ms: float = 0.0) -> None:
        self.now_ms = start_ms
        self._next_id = 1
        self._timers: dict[int, tuple[float, Callable[[], bool]]] = {}

    def clock_s(self) -> float:
        return self.now_ms / 1000.0

    def schedule(self, delay_ms: int, cb: Callable[[], bool]) -> int:
        tid = self._next_id
        self._next_id += 1
        self._timers[tid] = (self.now_ms + delay_ms, cb)
        return tid

    def cancel(self, tid: int) -> None:
        self._timers.pop(tid, None)

    def advance_to(self, target_ms: float) -> None:
        """Advance clock to `target_ms`, firing any scheduled timers in chronological order."""
        while True:
            due = [
                (fire_at, tid, cb)
                for tid, (fire_at, cb) in self._timers.items()
                if fire_at <= target_ms + 1e-9
            ]
            if not due:
                break
            due.sort(key=lambda item: (item[0], item[1]))
            fire_at, tid, cb = due[0]
            self._timers.pop(tid, None)
            self.now_ms = max(self.now_ms, fire_at)
            keep = cb()
            if keep:
                # Re-arm if repeating timer (not used by tracker, supported defensively)
                self._timers[tid] = (self.now_ms + 100.0, cb)
        self.now_ms = max(self.now_ms, target_ms)

    def advance_by(self, delta_ms: float) -> None:
        self.advance_to(self.now_ms + delta_ms)


def test_gnome51_space_first_release_repeat_stream() -> None:
    """Pattern A (GNOME 51.1 APHELION): Activated repeats every 30ms, then clean Deactivated."""
    sched = FakeScheduler()
    starts: list[str] = []
    ends: list[HoldGestureSummary] = []
    tracker = HoldGestureTracker(
        on_start=starts.append,
        on_end=ends.append,
        schedule_fn=sched.schedule,
        cancel_fn=sched.cancel,
        clock_fn=sched.clock_s,
    )

    # Initial press at t=1000ms
    sched.advance_to(1000)
    tracker.handle_activated(ts_ms=4822952, activation_token="tok-1")
    assert starts == ["tok-1"]
    assert tracker.is_held is True

    # Key repeat starts at +500ms, then every 30ms for ~2.5s
    ts = 4822952 + 500
    sched.advance_by(500)
    for _ in range(83):
        tracker.handle_activated(ts_ms=ts, activation_token="tok-rep")
        ts += 30
        sched.advance_by(30)

    assert len(starts) == 1
    assert len(ends) == 0
    assert tracker.is_held is True

    # Release Space first -> Deactivated 10ms after last Activated
    sched.advance_by(10)
    tracker.handle_deactivated(ts_ms=ts - 20)
    assert len(ends) == 0  # still inside crisp 45ms debounce

    sched.advance_by(50)
    assert tracker.is_held is False
    assert len(ends) == 1
    assert ends[0].kind == "hold"
    assert ends[0].end_reason == "deactivated"
    assert ends[0].model == "repeat_stream"
    assert ends[0].repeat_count == 83
    assert ends[0].duration_ms >= 2900


def test_gnome51_modifier_first_release_no_deactivated_never_wedges() -> None:
    """Regression for live APHELION bug: releasing Super/Alt first emits ZERO Deactivated."""
    sched = FakeScheduler()
    starts: list[str] = []
    ends: list[HoldGestureSummary] = []
    tracker = HoldGestureTracker(
        on_start=starts.append,
        on_end=ends.append,
        schedule_fn=sched.schedule,
        cancel_fn=sched.cancel,
        clock_fn=sched.clock_s,
    )

    # Hold 1: Super released before Space (zero Deactivated!)
    sched.advance_to(1000)
    tracker.handle_activated(ts_ms=10000, activation_token="tok-a")
    sched.advance_by(500)
    for i in range(40):
        tracker.handle_activated(ts_ms=10500 + i * 30, activation_token="tok-a")
        sched.advance_by(30)

    # Stream simply stops with NO Deactivated!
    assert tracker.is_held is True
    sched.advance_by(150)  # > 130ms watchdog
    assert tracker.is_held is False
    assert len(ends) == 1
    assert ends[0].kind == "hold"
    assert ends[0].end_reason == "watchdog"
    assert ends[0].model == "repeat_stream"
    assert ends[0].duration_ms == 500 + 39 * 30

    # Hold 2: Back-to-back press 300ms later MUST start immediately on first press!
    sched.advance_by(300)
    tracker.handle_activated(ts_ms=20000, activation_token="tok-b")
    assert starts == ["tok-a", "tok-b"]
    assert tracker.is_held is True


def test_gnome51_quick_taps_classified_as_tap() -> None:
    """Quick 125-145ms taps (Gestures 4 & 5 from APHELION probe) produce kind='tap'."""
    sched = FakeScheduler()
    starts: list[str] = []
    ends: list[HoldGestureSummary] = []
    tracker = HoldGestureTracker(
        on_start=starts.append,
        on_end=ends.append,
        schedule_fn=sched.schedule,
        cancel_fn=sched.cancel,
        clock_fn=sched.clock_s,
    )

    # Tap 1: 126ms
    sched.advance_to(1000)
    tracker.handle_activated(ts_ms=4839349, activation_token="t1")
    sched.advance_by(125)
    tracker.handle_deactivated(ts_ms=4839475)
    sched.advance_by(50)

    # Tap 2: 144ms
    sched.advance_by(1000)
    tracker.handle_activated(ts_ms=4840634, activation_token="t2")
    sched.advance_by(144)
    tracker.handle_deactivated(ts_ms=4840778)
    sched.advance_by(50)

    assert starts == ["t1", "t2"]
    assert [e.kind for e in ends] == ["tap", "tap"]
    assert [e.duration_ms for e in ends] == [126, 144]


def test_pulse_model_survives_main_loop_stall() -> None:
    """Regression B1: main-loop stall delaying a 2ms compositor pulse must NOT cause early stop."""
    sched = FakeScheduler()
    starts: list[str] = []
    ends: list[HoldGestureSummary] = []
    tracker = HoldGestureTracker(
        on_start=starts.append,
        on_end=ends.append,
        schedule_fn=sched.schedule,
        cancel_fn=sched.cancel,
        clock_fn=sched.clock_s,
    )

    # Press at t=0 (compositor ts=50000)
    tracker.handle_activated(ts_ms=50000, activation_token="tok-p")
    assert starts == ["tok-p"]

    # Simulate a 300ms GTK/GStreamer stall before the queued 2ms pulse Deactivated is processed!
    sched.advance_by(300)
    tracker.handle_deactivated(ts_ms=50002)  # compositor delta is ONLY 2ms!

    # Advance 250ms (past the old broken 180ms debounce, total 550ms -> repeat arrives at 500ms)
    sched.advance_by(200)
    assert tracker.is_held is True
    assert ends == []

    # Now pulse-pair repeats arrive every 30ms
    ts = 50500
    for _ in range(20):
        tracker.handle_activated(ts_ms=ts)
        sched.advance_by(5)
        tracker.handle_deactivated(ts_ms=ts + 5)
        sched.advance_by(25)
        ts += 30

    assert len(starts) == 1
    assert ends == []
    assert tracker.is_held is True

    # User finally releases
    sched.advance_by(150)
    assert tracker.is_held is False
    assert len(ends) == 1
    assert ends[0].kind == "hold"
    assert ends[0].model == "pulse"


def test_clean_non_repeating_compositor_pattern_c() -> None:
    """Pattern C (e.g. compositor with zero auto-repeat Activated) holds 5s without false stop."""
    sched = FakeScheduler()
    starts: list[str] = []
    ends: list[HoldGestureSummary] = []
    tracker = HoldGestureTracker(
        on_start=starts.append,
        on_end=ends.append,
        schedule_fn=sched.schedule,
        cancel_fn=sched.cancel,
        clock_fn=sched.clock_s,
    )

    tracker.handle_activated(ts_ms=1000, activation_token="c1")
    # Hold for 5 full seconds with ZERO repeat Activated events
    sched.advance_by(5000)
    assert tracker.is_held is True
    assert ends == []

    tracker.handle_deactivated(ts_ms=6000)
    sched.advance_by(60)
    assert tracker.is_held is False
    assert tracker.compositor_repeats is False
    assert len(ends) == 1
    assert ends[0].kind == "hold"
    assert ends[0].model == "clean"
    assert ends[0].duration_ms == 5000


def test_gtk_modifiers_released_ends_hold_immediately() -> None:
    """GTK focus backup ends hold immediately when Super/Alt are released."""
    sched = FakeScheduler()
    starts: list[str] = []
    ends: list[HoldGestureSummary] = []
    tracker = HoldGestureTracker(
        on_start=starts.append,
        on_end=ends.append,
        schedule_fn=sched.schedule,
        cancel_fn=sched.cancel,
        clock_fn=sched.clock_s,
    )

    tracker.handle_activated(ts_ms=1000)
    sched.advance_by(1200)
    tracker.handle_modifiers_released()
    assert tracker.is_held is False
    assert len(ends) == 1
    assert ends[0].kind == "hold"
    assert ends[0].end_reason == "modifiers_released"

    # Late Deactivated after modifiers_released must be ignored
    sched.advance_by(20)
    tracker.handle_deactivated(ts_ms=2220)
    sched.advance_by(200)
    assert len(ends) == 1


def test_custom_repeat_settings_and_reset() -> None:
    sched = FakeScheduler()
    starts: list[str] = []
    ends: list[HoldGestureSummary] = []
    tracker = HoldGestureTracker(
        on_start=starts.append,
        on_end=ends.append,
        schedule_fn=sched.schedule,
        cancel_fn=sched.cancel,
        clock_fn=sched.clock_s,
        config=HoldGestureConfig(repeat_delay_ms=250, repeat_interval_ms=50),
    )

    tracker.update_repeat_settings(
        repeat_enabled=True,
        repeat_delay_ms=650,
        repeat_interval_ms=45,
    )
    assert tracker.config.repeat_delay_ms == 650
    assert tracker.config.repeat_interval_ms == 45
    assert tracker.config.repeat_watchdog_ms == 180  # 4 * 45

    tracker.handle_activated(ts_ms=100)
    assert tracker.is_held is True
    tracker.reset()
    assert tracker.is_held is False
    sched.advance_by(1000)
    assert ends == []


def test_stale_first_tap_self_heals_on_next_press() -> None:
    """If the very first gesture is a Super-first tap with no Deactivated, next press heals."""
    sched = FakeScheduler()
    starts: list[str] = []
    ends: list[HoldGestureSummary] = []
    tracker = HoldGestureTracker(
        on_start=starts.append,
        on_end=ends.append,
        schedule_fn=sched.schedule,
        cancel_fn=sched.cancel,
        clock_fn=sched.clock_s,
    )

    # First tap emits Activated and never emits Deactivated or repeats
    tracker.handle_activated(ts_ms=1000, activation_token="stale")
    sched.advance_by(1500)
    # User presses again 1.5s later
    tracker.handle_activated(ts_ms=2500, activation_token="fresh")
    assert starts == ["stale", "fresh"]
    assert len(ends) == 1
    assert ends[0].end_reason == "new_press_recovery"
    assert ends[0].kind == "tap"
    assert tracker.is_held is True


def test_replay_aphelion_11_gesture_probe_sequence() -> None:
    """Replay the exact 11-gesture structure recorded live on APHELION (GNOME 51.1)."""
    sched = FakeScheduler()
    starts: list[str] = []
    ends: list[HoldGestureSummary] = []
    tracker = HoldGestureTracker(
        on_start=starts.append,
        on_end=ends.append,
        schedule_fn=sched.schedule,
        cancel_fn=sched.cancel,
        clock_fn=sched.clock_s,
    )

    # (initial_gap_ms, repeat_count, has_deactivated, deact_after_ms, expected_kind)
    # Matches the exact 11 gestures from TMP/hold-probe-aphelion.log
    gestures = [
        (500, 83, True, 10, "hold"),  # G1: Space first
        (500, 50, True, 2, "hold"),  # G2: Space first
        (30, 120, True, 25, "hold"),  # G3: immediate repeat, Space first
        (0, 0, True, 126, "tap"),  # G4: quick tap 126ms
        (0, 0, True, 144, "tap"),  # G5: quick tap 144ms
        (500, 91, False, 0, "hold"),  # G6: Super/Alt first (NO Deactivated!)
        (30, 107, False, 0, "hold"),  # G7: Super/Alt first (NO Deactivated!)
        (500, 34, False, 0, "hold"),  # G8: Super/Alt first (NO Deactivated!)
        (30, 59, False, 0, "hold"),  # G9: Super/Alt first (NO Deactivated!)
        (30, 45, True, 10, "hold"),  # G10: Space first
        (30, 237, True, 25, "hold"),  # G11: 7s hold, Space first
    ]

    ts = 4822952
    for idx, (first_gap, reps, has_deact, deact_after, _expected_kind) in enumerate(gestures):
        sched.advance_by(1200)
        ts += 1200
        tracker.handle_activated(ts_ms=ts, activation_token=f"tok-{idx}")
        if reps > 0:
            sched.advance_by(first_gap)
            ts += first_gap
            tracker.handle_activated(ts_ms=ts, activation_token=f"tok-{idx}")
            for _ in range(reps - 1):
                sched.advance_by(30)
                ts += 30
                tracker.handle_activated(ts_ms=ts, activation_token=f"tok-{idx}")
        if has_deact:
            sched.advance_by(deact_after)
            ts += deact_after
            tracker.handle_deactivated(ts_ms=ts)

    sched.advance_by(500)
    assert tracker.is_held is False
    assert len(starts) == 11
    assert len(ends) == 11
    assert [e.kind for e in ends] == [g[4] for g in gestures]
