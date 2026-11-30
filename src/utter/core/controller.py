"""Pure-Python UTTER application controller (no GTK widget coupling)."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from utter.audio.capture import AudioCaptureProtocol, compute_pcm_rms_dbfs
from utter.config.history import HistoryEntry, HistoryStore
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

TranscriptCallback = Callable[[DictationSession], None]
LevelCallback = Callable[[float], None]
NoticeCallback = Callable[[str], None]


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
            dispatch=self._dispatch,
        )

        self._session: DictationSession | None = None
        self._pending_finalize_replay: bool = False
        self._loaded_profile_key: str | None = None
        self._streaming_to_engine: bool = False

        self._transcript_listeners: list[TranscriptCallback] = []
        self._level_listeners: list[LevelCallback] = []
        self._notice_listeners: list[NoticeCallback] = []

    @property
    def session(self) -> DictationSession | None:
        return self._session

    @property
    def state(self) -> AppState:
        return self.sm.state

    @property
    def engine_state(self) -> EngineState:
        return self.sm.engine_state

    def on_transcript_update(self, cb: TranscriptCallback) -> None:
        self._transcript_listeners.append(cb)

    def on_level(self, cb: LevelCallback) -> None:
        self._level_listeners.append(cb)

    def on_notice(self, cb: NoticeCallback) -> None:
        self._notice_listeners.append(cb)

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

    def preload_engine(self) -> None:
        """Start the isolated worker and load the active speech model in the background."""
        profile = self.settings.active_profile
        if (
            self._engine.is_running
            and self.sm.engine_state == EngineState.READY
            and self._loaded_profile_key == profile.key
        ):
            return
        if self.sm.engine_state == EngineState.LOADING and self._loaded_profile_key == profile.key:
            return

        self._loaded_profile_key = profile.key
        self.sm.set_engine_state(EngineState.LOADING)
        try:
            self._engine.load_model(
                engine=profile.engine,
                model=profile.model_id,
                threads=self.settings.cpu_threads,
            )
        except Exception as exc:
            self.sm.set_engine_state(EngineState.FAILED)
            logger.error("Engine load dispatch failed: %s", exc)
            self.sm.transition(
                AppState.ERROR,
                error=ErrorInfo(
                    code="engine_start_failed",
                    title="Speech engine failed to start",
                    detail=str(exc),
                    recoverable=True,
                ),
            )

    def toggle_recording(self) -> None:
        """Toggle recording cleanly (for hotkey and primary pill button)."""
        if self.sm.state in (AppState.IDLE, AppState.REVIEW, AppState.COPIED, AppState.ERROR):
            self.start_recording()
        elif self.sm.state == AppState.RECORDING:
            self.stop_recording()

    def start_recording(self) -> None:
        """Begin microphone capture immediately (even while model is still loading)."""
        if self.sm.state == AppState.FINALIZING:
            return

        # Release any prior completed session's transient PCM
        if self._session is not None:
            self._session.clear_audio()

        self._session = DictationSession()
        self._pending_finalize_replay = False
        self._streaming_to_engine = False

        # Ensure worker is booted/loading without blocking microphone start
        if self.sm.engine_state != EngineState.READY:
            self.preload_engine()

        self.sm.transition(AppState.RECORDING)
        self._emit_transcript()

        if self.sm.engine_state == EngineState.READY:
            self._begin_engine_session(self._session)

        self._audio.start(
            device_node=self.settings.microphone,
            on_pcm=self._on_audio_pcm,
            on_level=self._emit_level,
            on_error=self._on_audio_error,
        )

    def _begin_engine_session(self, sess: DictationSession) -> None:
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

    def stop_recording(self) -> None:
        """Stop microphone capture, validate audio, and finalize transcription."""
        if self.sm.state != AppState.RECORDING:
            return

        self._audio.stop()
        sess = self._session
        if sess is None:
            self.sm.transition(AppState.IDLE)
            return

        sess.stopped_at = time.monotonic()
        duration = sess.audio_duration_s
        rms_db = compute_pcm_rms_dbfs(bytes(sess.pcm_buffer))

        # SRS-AUD-04 / SRS-AUD-05: reject empty, too-short, or pure-silence recordings gracefully
        if duration < MIN_AUDIO_DURATION_S or rms_db < MIN_SPEECH_RMS_DBFS:
            if self._streaming_to_engine:
                self._engine.cancel_session(sess.session_id)
                self._streaming_to_engine = False
            sess.clear_audio()
            self._session = None
            self.sm.transition(AppState.IDLE)
            self._emit_notice("No speech detected — try speaking closer to the microphone.")
            return

        self.sm.transition(AppState.FINALIZING)

        if self.sm.engine_state == EngineState.READY:
            if self._streaming_to_engine:
                self._engine.end_session(sess.session_id)
            else:
                self._replay_session_to_engine(sess)
        elif self.sm.engine_state == EngineState.LOADING:
            # Model still warming up — replay RAM buffer automatically as soon as `loaded` arrives
            self._pending_finalize_replay = True
        else:
            self._pending_finalize_replay = True
            self.preload_engine()

    def _replay_session_to_engine(self, sess: DictationSession) -> None:
        """Send buffered RAM audio to worker in clean chunks and finalize."""
        self._begin_engine_session(sess)
        if not self._streaming_to_engine:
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
        data = bytes(sess.pcm_buffer)
        step = 32000  # ~1 second per PCM frame
        for offset in range(0, len(data), step):
            self._engine.send_pcm(data[offset : offset + step])
        self._engine.end_session(sess.session_id)

    def cancel(self) -> None:
        """Cancel active recording or finalization and release audio resources."""
        if self._audio.is_capturing:
            self._audio.stop()
        if self._session is not None:
            if self._streaming_to_engine:
                self._engine.cancel_session(self._session.session_id)
                self._streaming_to_engine = False
            self._session.clear_audio()
            self._session = None
        self._pending_finalize_replay = False
        if self.sm.state != AppState.IDLE:
            self.sm.transition(AppState.IDLE)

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
        self.sm.transition(AppState.FINALIZING)

        if self.sm.engine_state == EngineState.READY and self._engine.is_running:
            self._replay_session_to_engine(sess)
        else:
            self._pending_finalize_replay = True
            self.preload_engine()

    def active_destination(self) -> DestinationAdapter:
        """Resolve the currently selected handoff destination (Clipboard / Auto-Paste / tmux)."""
        if self.destination_manager is not None:
            return self.destination_manager.resolve(self.settings)
        return self._destination

    def _finish_delivery(self, cleaned: str, result: DeliveryResult) -> DeliveryResult:
        if result.ok:
            if self.settings.keep_history and cleaned:
                self.history.add(cleaned, limit=self.settings.history_limit)
            if self._session is not None:
                self._session.clear_audio()
            if self.sm.can_transition(AppState.COPIED):
                self.sm.transition(AppState.COPIED)
            self._engine.schedule_idle_unload(self.settings.idle_unload_minutes)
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
        self._engine.schedule_idle_unload(self.settings.idle_unload_minutes)

    def dismiss_error(self) -> None:
        """Recover cleanly from ERROR back to IDLE (clearing transient audio)."""
        if self.sm.state == AppState.ERROR:
            if self._session is not None:
                self._session.clear_audio()
            self.sm.transition(AppState.IDLE)

    def complete_copied_cycle(self) -> None:
        """Reset from COPIED back to IDLE after toast/hide."""
        if self.sm.state == AppState.COPIED:
            self._session = None
            self.sm.transition(AppState.IDLE)

    def update_settings(self, *, reload_model_if_changed: bool = True) -> None:
        """Persist settings and reload speech engine if the selected profile changed."""
        self._save_config(self.settings)
        if reload_model_if_changed and self._loaded_profile_key != self.settings.active_profile.key:
            self.preload_engine()

    def shutdown(self) -> None:
        """Release microphone, RAM audio buffers, portal sessions, and worker cleanly."""
        self._audio.stop()
        if self._session is not None:
            self._session.clear_audio()
            self._session = None
        if self.destination_manager is not None:
            self.destination_manager.close()
        self._engine.stop()
        self.sm.set_engine_state(EngineState.UNLOADED)

    def _on_audio_pcm(self, pcm: bytes) -> None:
        sess = self._session
        if sess is None or self.sm.state != AppState.RECORDING:
            return
        sess.append_pcm(pcm)
        if self._streaming_to_engine:
            self._engine.send_pcm(pcm)

    def _on_audio_error(self, code: str, title: str, detail: str) -> None:
        self._audio.stop()
        if self._session is not None and self._streaming_to_engine:
            self._engine.cancel_session(self._session.session_id)
            self._streaming_to_engine = False
        self._fail(
            ErrorInfo(
                code=code,
                title=title,
                detail=detail,
                recoverable=True,
                can_retry_audio=False,
            )
        )

    def _on_engine_event(self, msg: dict[str, Any]) -> None:
        mtype = str(msg.get("type", ""))
        if mtype == "loaded":
            self.sm.set_engine_state(EngineState.READY)
            if self._pending_finalize_replay and self._session is not None:
                self._pending_finalize_replay = False
                if self.sm.state == AppState.FINALIZING:
                    self._replay_session_to_engine(self._session)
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
                    self.sm.transition(AppState.IDLE)
                    self._emit_notice("No recognizable speech found in recording.")
                    return
                sess.set_final(final_text, words=words)
                sess.clear_audio()  # Audio no longer needed once transcript succeeds!
                self._emit_transcript()
                if self.sm.can_transition(AppState.REVIEW):
                    self.sm.transition(AppState.REVIEW)
                self._engine.schedule_idle_unload(self.settings.idle_unload_minutes)
        elif mtype == "error":
            self._streaming_to_engine = False
            code = str(msg.get("code", "engine_error"))
            message = str(msg.get("message", "Transcription engine error"))
            if code in ("model_missing", "model_load_failed", "out_of_memory"):
                self.sm.set_engine_state(EngineState.FAILED)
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
        self._streaming_to_engine = False
        self.sm.set_engine_state(EngineState.UNLOADED)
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
        logger.warning("UTTER error [%s]: %s", err.code, err.title)
        if self.sm.can_transition(AppState.ERROR) or self.sm.state == AppState.ERROR:
            self.sm.transition(AppState.ERROR, error=err)
