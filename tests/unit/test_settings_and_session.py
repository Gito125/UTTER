"""Unit tests for TOML settings, 3 model modes, audio RMS, and DictationSession."""

from __future__ import annotations

import array
import math
from pathlib import Path

from utter.audio.capture import compute_pcm_rms_dbfs
from utter.config.settings import (
    DEFAULT_PROFILE_KEY,
    MODEL_PROFILES,
    UtterSettings,
    load_settings,
    save_settings,
)
from utter.core.session import DictationSession


def test_three_model_profiles_and_parakeet_default() -> None:
    assert len(MODEL_PROFILES) == 3
    settings = UtterSettings()
    assert settings.model_profile == DEFAULT_PROFILE_KEY == "parakeet-default"
    assert settings.active_profile.engine == "sherpa-onnx"
    assert settings.active_profile.model_id == "parakeet-tdt-0.6b-v2-int8"


def test_settings_toml_round_trip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "utter" / "config.toml"
    s = UtterSettings(
        microphone="alsa_input.pci-0000_00_1f.3.analog-stereo",
        recording_mode="hold",
        hold_tap_action="toggle",
        model_profile="whisper-small",
        idle_unload_minutes=5,
        keep_history=True,
        history_limit=15,
    )
    save_settings(s, cfg_path)
    loaded = load_settings(cfg_path)

    assert loaded.microphone == s.microphone
    assert loaded.recording_mode == "hold"
    assert loaded.hold_tap_action == "toggle"
    assert loaded.model_profile == "whisper-small"
    assert loaded.active_profile.engine == "faster-whisper"
    assert loaded.active_profile.model_id == "small.en"
    assert loaded.idle_unload_minutes == 5
    assert loaded.keep_history is True
    assert loaded.history_limit == 15


def test_unknown_profile_and_hold_tap_action_fall_back_to_defaults() -> None:
    loaded = UtterSettings.from_dict(
        {"engine": {"profile": "deleted-model"}, "recording": {"hold_tap_action": "bogus"}}
    )
    assert loaded.model_profile == DEFAULT_PROFILE_KEY
    assert loaded.hold_tap_action == "cancel"


def test_session_partials_final_and_ram_cleanup() -> None:
    sess = DictationSession()
    sess.append_pcm(b"\x00\x01" * 16000)  # 1.0 s at 16 kHz S16LE
    assert abs(sess.audio_duration_s - 1.0) < 0.01
    assert sess.has_retryable_audio() is True

    sess.apply_partial("First chunk.")
    assert sess.committed_text == ""
    assert sess.live_chunk == "First chunk."

    sess.apply_partial("Second chunk.")
    assert sess.committed_text == "First chunk."
    assert sess.live_chunk == "Second chunk."
    assert sess.display_text == "First chunk. Second chunk."

    sess.set_final("First chunk. Second chunk. Done.")
    assert sess.word_count == 5

    sess.clear_audio()
    assert len(sess.pcm_buffer) == 0
    assert sess.has_retryable_audio() is False


def test_pcm_rms_distinguishes_silence_from_tone() -> None:
    silence = bytes(32000)
    assert compute_pcm_rms_dbfs(silence) < -90.0

    # 440 Hz sine wave at 0.25 amplitude (~ -15 dBFS)
    samples = array.array(
        "h",
        (int(8192 * math.sin(2.0 * math.pi * 440.0 * i / 16000.0)) for i in range(16000)),
    )
    dbfs = compute_pcm_rms_dbfs(samples.tobytes())
    assert -20.0 < dbfs < -10.0
