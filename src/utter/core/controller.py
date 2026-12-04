"""Pure-Python UTTER application controller (no GTK widget coupling)."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from utter.audio.capture import AudioCaptureProtocol, compute_pcm_rms_dbfs
from utter.config.history import HistoryEntry, HistoryStore
from utter.config.models import inspect_model_cache
from utter.config.settings import UtterSettings, save_settings
from utter.core.session import DictationSession, WordConfidence
from utter.core.state import AppState, EngineState, ErrorInfo, StateMachine
from utter.destinations.base import DeliveryResult, DestinationAdapter
from utter.destinations.registry import DestinationManager
from utter.engine_client.client import EngineClient
from utter.text.pipeline import CleanupOptions, clean_transcript

logger = logging.getLogger("utter.controller")

MIN_AUDIO_DURATION_S = 0.25
MIN_SPEECH_RMS_DBFS = -58.0
MAX_RECORDING_DURATION_S = 1800.0  # 30-minute safety cap for Toggle (~57 MB PCM RAM)
MAX_HOLD_DURATION_S = 600.0  # 10-minute safety cap for Hold mode
TOGGLE_REPEAT_DEBOUNCE_S = 0.65  # Ignore accidental GNOME key-repeat bounce on Super+Alt+Space

RecordingOrigin = Literal["hold", "toggle", "button"]


@dataclass(frozen=True, slots=True)
class EngineTelemetry:
    """Latest live status and resource telemetry for the speech worker."""

    engine: str | None = None
    model: str | None = None
    profile_key: str | None = None
    load_ms: int | None = None
    rss_mb: float | None = None
    downloading: bool = False
    error_detail: str = ""

    def format_ready_summary(self) -> str:
        if self.load_ms is not None and self.rss_mb is not None:
            return f"Ready ({self.load_ms / 1000.0:.1f} s, {round(self.rss_mb)} MB)"
        if self.rss_mb is not None:
            return f"Ready ({round(self.rss_mb)} MB)"
        return "Ready"


TranscriptCallback = Callable[[DictationSession], None]
LevelCallback = Callable[[float], None]
NoticeCallback = Callable[[str], None]
TelemetryCallback = Callable[[EngineTelemetry], None]


class UtterController:
    """Coordinates state machine, audio capture, isolated engine worker, and destinations."""

    def __init__(
        self,
        *,
        settings: UtterSettings,
        audio: AudioCaptureProtocol,
        destination: DestinationAdapter,
        destination_manager: DestinationManager | None = None,
        engine_client: EngineClient | None = None,
        engine_command: list[str] | None = None,
        dispatch: Callable[[Callable[[], None]], None] | None = None,
        save_config_fn: Callable[[UtterSettings], Any] | None = None,
        history_store: HistoryStore | None = None,
    ) -> None:
        self.settings = settings
        self.sm = StateMachine()
        self.history = history_store or HistoryStore()
        self._audio = audio
        self._destination = destination
        self.destination_manager = destination_manager
        self._dispatch = dispatch or (lambda fn: fn())
        self._save_config = save_config_fn or save_settings
        self._engine = engine_client or EngineClient(
            command=engine_command,
            on_event=self._on_engine_event,
            on_unexpected_exit=self._on_engine_exit,
            on_idle_unload=self._on_engine_idle_unload,
            dispatch=self._dispatch,
        )

        self._stream_lock = threading.Lock()
        self._session: DictationSession | None = None
        self._pending_finalize_replay: bool = False
        self._loaded_profile_key: str | None = None
        self._streaming_to_engine: bool = False
        self._auto_recovery_attempted: bool = False
        self._max_duration_triggered: bool = False
        self._deferred_model_reload: bool = False
        self._last_toggle_start_ts: float = 0.0
        self._recording_origin: RecordingOrigin = "button"
        self._last_ended_empty_hold: bool = False
        self._engine_telemetry: EngineTelemetry = EngineTelemetry()

        self._transcript_listeners: list[TranscriptCallback] = []
        self._level_listeners: list[LevelCallback] = []
        self._notice_listeners: list[NoticeCallback] = []
        self._telemetry_listeners: list[TelemetryCallback] = []

    @property
    def session(self) -> DictationSession | None:
        return self._session

    @property
    def state(self) -> AppState:
        return self.sm.state

    @property
    def engine_state(self) -> EngineState:
        return self.sm.engine_state

    @property
    def engine_telemetry(self) -> EngineTelemetry:
        return self._engine_telemetry

    @property
    def recording_origin(self) -> RecordingOrigin:
        return self._recording_origin

    @property
    def should_auto_hide_empty(self) -> bool:
        """True when a Hold-mode recording ended with silence/no recognizable speech."""
        return self._last_ended_empty_hold

    @property
    def is_hold_session(self) -> bool:
        """True if the active or just-completed dictation cycle originated from Hold mode."""
        return self._recording_origin == "hold"

    def on_transcript_update(self, cb: TranscriptCallback) -> None:
        self._transcript_listeners.append(cb)

    def on_level(self, cb: LevelCallback) -> None:
        self._level_listeners.append(cb)

    def on_notice(self, cb: NoticeCallback) -> None:
        self._notice_listeners.append(cb)

    def on_engine_telemetry(self, cb: TelemetryCallback) -> None:
        self._telemetry_listeners.append(cb)

    def notify(self, msg: str) -> None:
        """Broadcast a user-facing informational toast/notice."""
        self._emit_notice(msg)

    def _emit_transcript(self) -> None:
        if self._session is None:
            return
        for cb in list(self._transcript_listeners):
            cb(self._session)

    def _emit_level(self, level: float) -> None:
        for cb in list(self._level_listeners):
            cb(level)

    def _emit_notice(self, msg: str) -> None:
        for cb in list(self._notice_listeners):
            cb(msg)

    def _emit_telemetry(self) -> None:
        for cb in list(self._telemetry_listeners):
            cb(self._engine_telemetry)

    def _sync_idle_timer(self) -> None:
        """Arm or cancel the worker idle-unload timer to match current settings."""
        if (
            self.sm.engine_state == EngineState.READY
            and self._engine.is_running
            and self.sm.state in (AppState.IDLE, AppState.REVIEW, AppState.COPIED)
        ):
            self._engine.schedule_idle_unload(self.settings.idle_unload_minutes)

    def _apply_deferred_model_reload_if_needed(self) -> None:
        if self._deferred_model_reload and self.sm.state not in (
            AppState.RECORDING,
            AppState.FINALIZING,
        ):
            self._deferred_model_reload = False
            self.preload_engine(force_restart=True)

    def preload_engine(self, *, force_restart: bool = False) -> None:
        """Start (or restart) the isolated worker and load the active speech model."""
        profile = self.settings.active_profile

        if force_restart and self.sm.state in (AppState.RECORDING, AppState.FINALIZING):
            self._deferred_model_reload = True
            return

        if (
            not force_restart
            and self._engine.is_running
            and self.sm.engine_state == EngineState.READY
            and self._loaded_profile_key == profile.key
        ):
            return
        if (
            not force_restart
            and self._engine.is_running
            and self.sm.engine_state == EngineState.LOADING
            and self._loaded_profile_key == profile.key
        ):
            return

        should_restart = force_restart or (
            self._engine.is_running
            and self._loaded_profile_key is not None
            and self._loaded_profile_key != profile.key
        )
        cache_info = inspect_model_cache(profile)

        self._loaded_profile_key = profile.key
        self._engine_telemetry = EngineTelemetry(
            engine=profile.engine,
            model=profile.model_id,
            profile_key=profile.key,
            downloading=not cache_info.cached,
        )
        self.sm.set_engine_state(EngineState.LOADING)
        self._emit_telemetry()

        try:
            if should_restart:
                self._engine.load_model(
                    engine=profile.engine,
                    model=profile.model_id,
                    threads=self.settings.cpu_threads,
                    restart=True,
                )
            else:
                self._engine.load_model(
                    engine=profile.engine,
                    model=profile.model_id,
                    threads=self.settings.cpu_threads,
                )
        except Exception as exc:
            self._loaded_profile_key = None
            self._engine_telemetry = EngineTelemetry(
                engine=profile.engine,
                model=profile.model_id,
                profile_key=profile.key,
                error_detail=str(exc),
            )
            self.sm.set_engine_state(EngineState.FAILED)
            self._emit_telemetry()
            logger.error("Engine load dispatch failed: %s", exc)
            self._fail(
                ErrorInfo(
                    code="engine_start_failed",
                    title="Speech engine failed to start",
                    detail=str(exc),
                    recoverable=True,
                )
            )

    def toggle_recording(self) -> None:
        """Toggle recording cleanly with key-repeat bounce protection."""
        if self.sm.state in (AppState.IDLE, AppState.REVIEW, AppState.COPIED, AppState.ERROR):
            self._last_toggle_start_ts = time.monotonic()
            self.start_recording(origin="toggle")
        elif self.sm.state == AppState.RECORDING:
            if (time.monotonic() - self._last_toggle_start_ts) < TOGGLE_REPEAT_DEBOUNCE_S:
                return
            self.stop_recording()

    def start_recording(self, *, origin: RecordingOrigin = "button") -> None:
        """Begin microphone capture immediately (even while model is still loading)."""
        if self.sm.state == AppState.FINALIZING:
            return

        self._recording_origin = origin
        self._last_ended_empty_hold = False

        # Release any prior completed session's transient PCM
        with self._stream_lock:
            if self._session is not None:
                self._session.clear_audio()
            self._session = DictationSession()
            self._streaming_to_engine = False

        self._pending_finalize_replay = False
        self._auto_recovery_attempted = False
        self._max_duration_triggered = False

        # Ensure worker is alive & loaded (guard against post-idle-unload blank workers)
        engine_ready = (
            self.sm.engine_state == EngineState.READY
            and self._engine.is_running
            and self._loaded_profile_key == self.settings.active_profile.key
        )
        if not engine_ready:
            if not self._engine.is_running and self.sm.engine_state == EngineState.READY:
                self._loaded_profile_key = None
                self.sm.set_engine_state(EngineState.UNLOADED)
            self.preload_engine()
            if self.sm.engine_state == EngineState.FAILED and self.sm.state == AppState.ERROR:
                return

        self.sm.transition(AppState.RECORDING)
        self._emit_transcript()

        if engine_ready and self._session is not None:
            with self._stream_lock:
                self._begin_engine_session_locked(self._session)

        self._audio.start(
            device_node=self.settings.microphone,
            on_pcm=self._on_audio_pcm,
            on_level=self._emit_level,
            on_error=self._on_audio_error,
        )

    def _begin_engine_session_locked(self, sess: DictationSession) -> None:
        vocab_prompt = ", ".join(self.settings.vocabulary) if self.settings.apply_vocabulary else ""
        try:
            self._engine.start_session(
                sess.session_id,
                vocab_prompt=vocab_prompt,
                chunking=True,
                vad_threshold=self.settings.vad_threshold,
                vad_min_silence_ms=self.settings.vad_min_silence_ms,
                vad_max_speech_s=self.settings.vad_max_speech_s,
            )
            self._streaming_to_engine = True
        except Exception as exc:
            logger.error("Failed to send session_start: %s", exc)
            self._streaming_to_engine = False

    def _attach_live_streaming_mid_recording(self, sess: DictationSession) -> None:
        """Attach live VAD streaming once cold-start model load completes during recording."""
        with self._stream_lock:
            if (
                self._session is not sess
                or self.sm.state != AppState.RECORDING
                or self._streaming_to_engine
            ):
                return
            buffered = sess.snapshot_pcm()
            self._begin_engine_session_locked(sess)
            if self._streaming_to_engine and buffered:
                step = 32000
                for offset in range(0, len(buffered), step):
                    self._engine.send_pcm(buffered[offset : offset + step])

    def _on_max_duration_reached(self) -> None:
        if self.sm.state == AppState.RECORDING:
            if self._recording_origin == "hold":
                self._emit_notice("Reached 10-minute Hold limit — finalizing transcription.")
            else:
                self._emit_notice("Reached 30-minute recording limit — finalizing transcription.")
            self.stop_recording()

    def stop_hold_recording(self) -> bool:
        """Stop recording ONLY if the active session was started by Hold mode."""
        if self.sm.state != AppState.RECORDING or self._recording_origin != "hold":
            return False
        self.stop_recording()
        return True

    def cancel_hold_tap(self) -> bool:
        """Quietly cancel an accidental quick tap without showing a warning toast."""
        if self.sm.state != AppState.RECORDING or self._recording_origin != "hold":
            return False
        self._last_ended_empty_hold = False
        self.cancel()
        return True

    def stop_recording(self) -> None:
        """Stop microphone capture, validate audio, and finalize transcription."""
        if self.sm.state != AppState.RECORDING:
            return

        self._audio.stop()
        sess = self._session
        if sess is None:
            self.sm.transition(AppState.IDLE)
            self._apply_deferred_model_reload_if_needed()
            return

        sess.stopped_at = time.monotonic()
        pcm_bytes = sess.snapshot_pcm()
        duration = sess.audio_duration_s
        rms_db = compute_pcm_rms_dbfs(pcm_bytes)

        # SRS-AUD-04 / SRS-AUD-05: reject empty, too-short, or pure-silence recordings gracefully
        if duration < MIN_AUDIO_DURATION_S or rms_db < MIN_SPEECH_RMS_DBFS:
            with self._stream_lock:
                was_streaming = self._streaming_to_engine
                self._streaming_to_engine = False
            if was_streaming:
                self._engine.cancel_session(sess.session_id)
            sess.clear_audio()
            self._session = None
            self._last_ended_empty_hold = self._recording_origin == "hold"
            self.sm.transition(AppState.IDLE)
            self._sync_idle_timer()
            self._apply_deferred_model_reload_if_needed()
            if duration < MIN_AUDIO_DURATION_S and self._recording_origin == "hold":
                self._emit_notice(
                    f"Hold {self.settings.shortcut} while speaking, then release "
                    "(or switch to Toggle mode)."
                )
            else:
                self._emit_notice("No speech detected — try speaking closer to the microphone.")
            return

        self.sm.transition(AppState.FINALIZING)

        if self.sm.engine_state == EngineState.READY and self._engine.is_running:
            with self._stream_lock:
                streaming = self._streaming_to_engine
            if streaming:
                try:
                    self._engine.end_session(sess.session_id)
                except Exception as exc:
                    logger.warning("end_session failed (%s); reloading engine and replaying.", exc)
                    self._streaming_to_engine = False
                    self._loaded_profile_key = None
                    self.sm.set_engine_state(EngineState.UNLOADED)
                    self._pending_finalize_replay = True
                    self.preload_engine()
            else:
                self._replay_session_to_engine(sess)
        elif self.sm.engine_state == EngineState.LOADING and self._engine.is_running:
            # Model still warming up — replay RAM buffer automatically as soon as `loaded` arrives
            self._pending_finalize_replay = True
        else:
            if not self._engine.is_running and self.sm.engine_state == EngineState.READY:
                self._loaded_profile_key = None
                self.sm.set_engine_state(EngineState.UNLOADED)
            self._pending_finalize_replay = True
            self.preload_engine()

    def _replay_session_to_engine(self, sess: DictationSession) -> None:
        """Send buffered RAM audio to worker via non-blocking writer queue and finalize."""
        with self._stream_lock:
            self._begin_engine_session_locked(sess)
            streaming = self._streaming_to_engine
        if not streaming:
            self._fail(
                ErrorInfo(
                    code="engine_unavailable",
                    title="Speech engine unavailable",
                    detail="Could not send recorded audio to utter-engine. Hit Try again.",
                    recoverable=True,
                    can_retry_audio=sess.has_retryable_audio(),
                )
            )
            return
        data = sess.snapshot_pcm()
        step = 32000  # ~1 second per PCM frame
        for offset in range(0, len(data), step):
            self._engine.send_pcm(data[offset : offset + step])
        try:
            self._engine.end_session(sess.session_id)
        except Exception as exc:
            self._streaming_to_engine = False
            self._fail(
                ErrorInfo(
                    code="engine_unavailable",
                    title="Speech engine unavailable",
                    detail=f"Failed to finalize transcription ({exc}). Hit Retry transcription.",
                    recoverable=True,
                    can_retry_audio=sess.has_retryable_audio(),
                )
            )

    def cancel(self) -> None:
        """Cancel active recording or finalization and release audio resources."""
        if self._audio.is_capturing:
            self._audio.stop()
        with self._stream_lock:
            sess = self._session
            was_streaming = self._streaming_to_engine
            self._streaming_to_engine = False
            self._session = None
        if sess is not None:
            if was_streaming:
                self._engine.cancel_session(sess.session_id)
            sess.clear_audio()
        self._pending_finalize_replay = False
        self._last_ended_empty_hold = False
        if self.sm.state != AppState.IDLE:
            self.sm.transition(AppState.IDLE)
        self._sync_idle_timer()
        self._apply_deferred_model_reload_if_needed()

    def retry_transcription(self) -> None:
        """Retry transcription from the in-RAM audio buffer after an engine failure."""
        if self.sm.state != AppState.ERROR:
            return
        sess = self._session
        if sess is None or not sess.has_retryable_audio():
            self.sm.transition(AppState.IDLE)
            return

        sess.committed_chunks.clear()
        sess.live_chunk = ""
        sess.edited_text = None
        self._auto_recovery_attempted = False
        self.sm.transition(AppState.FINALIZING)

        if (
            self.sm.engine_state == EngineState.READY
            and self._engine.is_running
            and self._loaded_profile_key == self.settings.active_profile.key
        ):
            self._replay_session_to_engine(sess)
        else:
            if not self._engine.is_running and self.sm.engine_state == EngineState.READY:
                self._loaded_profile_key = None
                self.sm.set_engine_state(EngineState.UNLOADED)
            self._pending_finalize_replay = True
            self.preload_engine()

    def active_destination(self) -> DestinationAdapter:
        """Resolve the currently selected handoff destination (Clipboard / Auto-Paste / tmux)."""
        if self.destination_manager is not None:
            return self.destination_manager.resolve(self.settings)
        return self._destination

    def should_auto_deliver_review(self) -> bool:
        """Return True for Hold-mode sessions or when opt-in auto-delivery on stop is enabled."""
        return self._recording_origin == "hold" or bool(self.settings.auto_deliver_on_stop)

    def _finish_delivery(self, cleaned: str, result: DeliveryResult) -> DeliveryResult:
        if result.ok:
            if self.settings.keep_history and cleaned:
                self.history.add(cleaned, limit=self.settings.history_limit)
            if self._session is not None:
                self._session.clear_audio()
            if self.sm.can_transition(AppState.COPIED):
                self.sm.transition(AppState.COPIED)
            self._sync_idle_timer()
        else:
            self._fail(
                ErrorInfo(
                    code="handoff_failed",
                    title=result.message or "Handoff failed",
                    detail=result.error_detail or result.message,
                    recoverable=True,
                    can_retry_audio=False,
                )
            )
        return result

    def copy_transcript(self, text_override: str | None = None) -> DeliveryResult:
        """Deliver user-confirmed edited transcript to the active destination."""
        if self._session is not None and text_override is not None:
            self._session.edited_text = text_override
        text = (
            text_override
            if text_override is not None
            else (self._session.display_text if self._session else "")
        )
        cleaned = text.strip()
        result = self.active_destination().deliver(cleaned)
        return self._finish_delivery(cleaned, result)

    def deliver_transcript_async(
        self,
        text_override: str | None,
        on_complete: Callable[[DeliveryResult], None],
    ) -> None:
        """Run destination handoff off the GTK main thread (prevents portal dialog freezes)."""
        if self._session is not None and text_override is not None:
            self._session.edited_text = text_override
        text = (
            text_override
            if text_override is not None
            else (self._session.display_text if self._session else "")
        )
        cleaned = text.strip()
        adapter = self.active_destination()

        def worker() -> None:
            res = adapter.deliver(cleaned)

            def finish() -> None:
                self._finish_delivery(cleaned, res)
                on_complete(res)

            self._dispatch(finish)

        threading.Thread(target=worker, name="utter-handoff", daemon=True).start()

    def authorize_autopaste_async(
        self,
        on_complete: Callable[[bool, str], None],
    ) -> None:
        """Pre-authorize GNOME RemoteDesktop Auto-Paste off the GTK main thread."""
        mgr = self.destination_manager
        if mgr is None:
            self._dispatch(lambda: on_complete(False, "Auto-Paste manager not configured."))
            return

        def worker() -> None:
            ok, msg = mgr.portal_injector.ensure_authorized()
            self._dispatch(lambda: on_complete(ok, msg))

        threading.Thread(target=worker, name="utter-portal-auth", daemon=True).start()

    def copy_text(self, text: str) -> DeliveryResult:
        """Copy an arbitrary saved history transcript without changing app state."""
        return self._destination.deliver(text.strip())

    def search_history(self, query: str = "") -> list[HistoryEntry]:
        return self.history.search(query)

    def clear_history(self) -> None:
        self.history.clear()

    def cleanup_options(self) -> CleanupOptions:
        return CleanupOptions(
            remove_fillers=self.settings.remove_fillers,
            apply_vocabulary=self.settings.apply_vocabulary,
            spoken_commands=self.settings.spoken_commands,
            spoken_punctuation=self.settings.spoken_punctuation,
            vocabulary=tuple(self.settings.vocabulary),
        )

    def discard(self) -> None:
        """Discard the reviewed transcript and return to IDLE."""
        if self._session is not None:
            self._session.clear_audio()
            self._session = None
        if self.sm.state != AppState.IDLE:
            self.sm.transition(AppState.IDLE)
        self._sync_idle_timer()
        self._apply_deferred_model_reload_if_needed()

    def dismiss_error(self) -> None:
        """Recover cleanly from ERROR back to IDLE (clearing transient audio)."""
        if self.sm.state == AppState.ERROR:
            if self._session is not None:
                self._session.clear_audio()
            self.sm.transition(AppState.IDLE)
            self._sync_idle_timer()
            self._apply_deferred_model_reload_if_needed()

    def complete_copied_cycle(self) -> None:
        """Reset from COPIED back to IDLE after toast/hide."""
        if self.sm.state == AppState.COPIED:
            self._session = None
            self._last_ended_empty_hold = False
            self.sm.transition(AppState.IDLE)
            self._sync_idle_timer()
            self._apply_deferred_model_reload_if_needed()

    def update_settings(self, *, reload_model_if_changed: bool = True) -> None:
        """Persist settings, restart worker on model change, and sync idle unload timer."""
        self._save_config(self.settings)
        if self.settings.keep_history:
            self.history.trim(self.settings.history_limit)

        if reload_model_if_changed and self._loaded_profile_key != self.settings.active_profile.key:
            self.preload_engine(force_restart=True)
        else:
            # Immediately reschedule or cancel the worker idle timer when settings change!
            self._sync_idle_timer()

    def shutdown(self) -> None:
        """Release microphone, RAM audio buffers, portal sessions, and worker cleanly."""
        self._audio.stop()
        with self._stream_lock:
            self._streaming_to_engine = False
            if self._session is not None:
                self._session.clear_audio()
                self._session = None
        if self.destination_manager is not None:
            self.destination_manager.close()
        self._engine.stop()
        self._loaded_profile_key = None
        self._engine_telemetry = EngineTelemetry()
        self.sm.set_engine_state(EngineState.UNLOADED)
        self._emit_telemetry()

    def _on_audio_pcm(self, pcm: bytes) -> None:
        with self._stream_lock:
            sess = self._session
            if sess is None or self.sm.state != AppState.RECORDING:
                return
            sess.append_pcm(pcm)
            should_stream = self._streaming_to_engine
            duration_s = sess.audio_duration_s
        if should_stream:
            self._engine.send_pcm(pcm)
        max_duration = (
            MAX_HOLD_DURATION_S if self._recording_origin == "hold" else MAX_RECORDING_DURATION_S
        )
        if duration_s >= max_duration and not self._max_duration_triggered:
            self._max_duration_triggered = True
            self._dispatch(self._on_max_duration_reached)

    def _on_audio_error(self, code: str, title: str, detail: str) -> None:
        self._audio.stop()
        with self._stream_lock:
            sess = self._session
            was_streaming = self._streaming_to_engine
            self._streaming_to_engine = False
        if sess is not None and was_streaming:
            self._engine.cancel_session(sess.session_id)
        self._fail(
            ErrorInfo(
                code=code,
                title=title,
                detail=detail,
                recoverable=True,
                can_retry_audio=False,
            )
        )

    def _on_engine_idle_unload(self) -> None:
        """Sync controller state when the worker stops cleanly after idle timeout."""
        if self._engine.is_running or self.sm.state in (AppState.RECORDING, AppState.FINALIZING):
            return
        with self._stream_lock:
            self._streaming_to_engine = False
        self._loaded_profile_key = None
        self._engine_telemetry = EngineTelemetry()
        self.sm.set_engine_state(EngineState.UNLOADED)
        self._emit_telemetry()

    def _on_engine_event(self, msg: dict[str, Any]) -> None:
        mtype = str(msg.get("type", ""))
        if mtype == "loaded":
            active = self.settings.active_profile
            msg_engine = msg.get("engine")
            msg_model = msg.get("model")
            # Ignore stale `loaded` frames from a superseded profile during rapid switching
            if (
                msg_engine is not None
                and msg_model is not None
                and (str(msg_engine) != active.engine or str(msg_model) != active.model_id)
            ):
                return

            load_ms_raw = msg.get("load_ms")
            rss_mb_raw = msg.get("rss_mb")
            self._loaded_profile_key = active.key
            self._engine_telemetry = EngineTelemetry(
                engine=str(msg_engine) if msg_engine is not None else active.engine,
                model=str(msg_model) if msg_model is not None else active.model_id,
                profile_key=active.key,
                load_ms=int(load_ms_raw) if load_ms_raw is not None else None,
                rss_mb=float(rss_mb_raw) if rss_mb_raw is not None else None,
                downloading=False,
                error_detail="",
            )
            self.sm.set_engine_state(EngineState.READY)
            self._emit_telemetry()

            if self._pending_finalize_replay and self._session is not None:
                self._pending_finalize_replay = False
                if self.sm.state == AppState.FINALIZING:
                    self._replay_session_to_engine(self._session)
            elif self.sm.state == AppState.RECORDING and self._session is not None:
                # Cold-start recording: attach live VAD chunking seamlessly!
                self._attach_live_streaming_mid_recording(self._session)
            else:
                self._sync_idle_timer()

        elif mtype == "partial":
            sess = self._session
            if sess is not None and msg.get("session_id") == sess.session_id:
                raw_partial = str(msg.get("text", ""))
                cleaned_partial = clean_transcript(raw_partial, self.cleanup_options())
                sess.apply_partial(cleaned_partial or raw_partial)
                self._emit_transcript()

        elif mtype == "final":
            sess = self._session
            if sess is not None and msg.get("session_id") == sess.session_id:
                with self._stream_lock:
                    self._streaming_to_engine = False
                raw_words = msg.get("words", [])
                words = [
                    WordConfidence(
                        word=str(w.get("word", "")),
                        probability=(
                            float(w["probability"]) if w.get("probability") is not None else None
                        ),
                    )
                    for w in raw_words
                    if isinstance(w, dict)
                ]
                raw_final = str(msg.get("text", "")).strip()
                final_text = (
                    clean_transcript(raw_final, self.cleanup_options()) if raw_final else ""
                )
                if not final_text:
                    sess.clear_audio()
                    self._session = None
                    self._last_ended_empty_hold = self._recording_origin == "hold"
                    self.sm.transition(AppState.IDLE)
                    self._sync_idle_timer()
                    self._apply_deferred_model_reload_if_needed()
                    self._emit_notice("No recognizable speech found in recording.")
                    return
                sess.set_final(final_text, words=words)
                sess.clear_audio()  # Audio no longer needed once transcript succeeds!
                self._emit_transcript()
                if self.sm.can_transition(AppState.REVIEW):
                    self.sm.transition(AppState.REVIEW)
                self._sync_idle_timer()
                self._apply_deferred_model_reload_if_needed()

        elif mtype == "error":
            if self._audio.is_capturing:
                self._audio.stop()
            with self._stream_lock:
                self._streaming_to_engine = False
            code = str(msg.get("code", "engine_error"))
            message = str(msg.get("message", "Transcription engine error"))

            if code == "model_not_loaded":
                self._loaded_profile_key = None
                self._engine_telemetry = EngineTelemetry()
                self.sm.set_engine_state(EngineState.UNLOADED)
                self._emit_telemetry()
                if (
                    self._session is not None
                    and self._session.has_retryable_audio()
                    and not self._auto_recovery_attempted
                ):
                    self._auto_recovery_attempted = True
                    self._pending_finalize_replay = True
                    if self.sm.state != AppState.FINALIZING and self.sm.can_transition(
                        AppState.FINALIZING
                    ):
                        self.sm.transition(AppState.FINALIZING)
                    self.preload_engine()
                    return

            if code in ("model_missing", "model_load_failed", "out_of_memory"):
                self._loaded_profile_key = None
                self._engine_telemetry = EngineTelemetry(
                    engine=self.settings.active_profile.engine,
                    model=self.settings.active_profile.model_id,
                    profile_key=self.settings.active_profile.key,
                    error_detail=message,
                )
                self.sm.set_engine_state(EngineState.FAILED)
                self._emit_telemetry()

            can_retry = self._session is not None and self._session.has_retryable_audio()
            self._fail(
                ErrorInfo(
                    code=code,
                    title="Transcription error",
                    detail=message,
                    recoverable=bool(msg.get("recoverable", True)),
                    can_retry_audio=can_retry,
                )
            )

    def _on_engine_exit(self, returncode: int | None, stderr_tail: str) -> None:
        with self._stream_lock:
            self._streaming_to_engine = False
        self._loaded_profile_key = None
        self._engine_telemetry = EngineTelemetry()
        self.sm.set_engine_state(EngineState.UNLOADED)
        self._emit_telemetry()
        if self.sm.state in (AppState.RECORDING, AppState.FINALIZING):
            self._audio.stop()
            can_retry = self._session is not None and self._session.has_retryable_audio()
            detail = f"Worker exited unexpectedly (code {returncode})."
            if stderr_tail:
                detail = f"{detail} {stderr_tail}"
            self._fail(
                ErrorInfo(
                    code="engine_crashed",
                    title="Speech engine stopped unexpectedly",
                    detail=detail,
                    recoverable=True,
                    can_retry_audio=can_retry,
                )
            )

    def _fail(self, err: ErrorInfo) -> None:
        if self._audio.is_capturing:
            self._audio.stop()
        logger.warning("UTTER error [%s]: %s", err.code, err.title)
        if self.sm.can_transition(AppState.ERROR) or self.sm.state == AppState.ERROR:
            self.sm.transition(AppState.ERROR, error=err)
        self._apply_deferred_model_reload_if_needed()
