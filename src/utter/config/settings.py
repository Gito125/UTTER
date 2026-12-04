"""XDG TOML configuration and the 3 benchmark-selected speech model profiles."""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tomli_w

logger = logging.getLogger("utter.settings")


@dataclass(frozen=True, slots=True)
class ModelProfile:
    """Selectable local speech engine profile (ADR 0005)."""

    key: str
    label: str
    engine: str
    model_id: str
    description: str
    supports_word_confidence: bool


MODEL_PROFILES: tuple[ModelProfile, ...] = (
    ModelProfile(
        key="parakeet-default",
        label="Parakeet 0.6B (Best)",
        engine="sherpa-onnx",
        model_id="parakeet-tdt-0.6b-v2-int8",
        description="Best accuracy & ~1.1 s stop wait (default)",
        supports_word_confidence=False,
    ),
    ModelProfile(
        key="whisper-small",
        label="Whisper Small EN",
        engine="faster-whisper",
        model_id="small.en",
        description="Word confidence scores & vocab prompt",
        supports_word_confidence=True,
    ),
    ModelProfile(
        key="whisper-base",
        label="Whisper Base EN",
        engine="faster-whisper",
        model_id="base.en",
        description="Ultra-light ~450 MB RAM fallback",
        supports_word_confidence=True,
    ),
)

PROFILES_BY_KEY: dict[str, ModelProfile] = {p.key: p for p in MODEL_PROFILES}
DEFAULT_PROFILE_KEY = "parakeet-default"


def xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


def xdg_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))


def xdg_state_home() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))


def default_config_path() -> Path:
    return xdg_config_home() / "utter" / "config.toml"


def default_models_dir() -> Path:
    return xdg_data_home() / "utter" / "models"


def default_log_path() -> Path:
    return xdg_state_home() / "utter" / "utter.log"


@dataclass(slots=True)
class UtterSettings:
    """User configuration persisted to ~/.config/utter/config.toml."""

    # Recording
    microphone: str = ""  # empty = System Default
    recording_mode: str = "toggle"  # "toggle" | "hold"
    hold_tap_action: str = "cancel"  # "cancel" | "toggle" (experimental hybrid tap-to-toggle)
    shortcut: str = "Super+Alt+Space"
    autostart_at_login: bool = False

    # Speech Engine
    model_profile: str = DEFAULT_PROFILE_KEY
    idle_unload_minutes: int = 10  # 0 = never unload
    cpu_threads: int = 4
    vad_threshold: float = 0.35
    vad_min_silence_ms: int = 850
    vad_max_speech_s: float = 18.0

    # Text Cleanup (Phase 4 switches; stored cleanly from v0.1)
    remove_fillers: bool = True
    apply_vocabulary: bool = True
    spoken_commands: bool = True
    spoken_punctuation: bool = False
    vocabulary: list[str] = field(
        default_factory=lambda: [
            "UTTER",
            "APHELION",
            "agy",
            "uv",
            "PyGObject",
            "GTK4",
            "libadwaita",
            "GStreamer",
            "pipewiresrc",
        ]
    )

    # Privacy (ADR 0010)
    keep_history: bool = False
    history_limit: int = 20

    # Handoff / Destination (ADR 0008, Phase 5)
    destination: str = "clipboard"  # "clipboard" | "autopaste" | "tmux"
    paste_shortcut: str = "universal"  # "universal" | "ctrl_shift_v" | "ctrl_v"
    tmux_target: str = ""  # empty = auto-select active / coding-agent pane
    auto_deliver_on_stop: bool = False  # opt-in: skip Review & paste/copy on stop (never Enter)

    @property
    def active_profile(self) -> ModelProfile:
        return PROFILES_BY_KEY.get(self.model_profile, PROFILES_BY_KEY[DEFAULT_PROFILE_KEY])

    def to_dict(self) -> dict[str, Any]:
        return {
            "recording": {
                "microphone": self.microphone,
                "mode": self.recording_mode,
                "hold_tap_action": self.hold_tap_action,
                "shortcut": self.shortcut,
                "autostart_at_login": self.autostart_at_login,
            },
            "engine": {
                "profile": self.model_profile,
                "idle_unload_minutes": self.idle_unload_minutes,
                "cpu_threads": self.cpu_threads,
                "vad_threshold": self.vad_threshold,
                "vad_min_silence_ms": self.vad_min_silence_ms,
                "vad_max_speech_s": self.vad_max_speech_s,
            },
            "text": {
                "remove_fillers": self.remove_fillers,
                "apply_vocabulary": self.apply_vocabulary,
                "spoken_commands": self.spoken_commands,
                "spoken_punctuation": self.spoken_punctuation,
                "vocabulary": list(self.vocabulary),
            },
            "privacy": {
                "keep_history": self.keep_history,
                "history_limit": self.history_limit,
            },
            "handoff": {
                "destination": self.destination,
                "paste_shortcut": self.paste_shortcut,
                "tmux_target": self.tmux_target,
                "auto_deliver_on_stop": self.auto_deliver_on_stop,
            },
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> UtterSettings:
        rec = raw.get("recording", {})
        eng = raw.get("engine", {})
        txt = raw.get("text", {})
        priv = raw.get("privacy", {})
        handoff = raw.get("handoff", {})
        defaults = cls()

        profile_key = str(eng.get("profile", defaults.model_profile))
        if profile_key not in PROFILES_BY_KEY:
            profile_key = DEFAULT_PROFILE_KEY

        mode = str(rec.get("mode", defaults.recording_mode))
        if mode not in ("toggle", "hold"):
            mode = "toggle"

        hold_tap = str(rec.get("hold_tap_action", defaults.hold_tap_action))
        if hold_tap not in ("cancel", "toggle"):
            hold_tap = "cancel"

        dest = str(handoff.get("destination", defaults.destination))
        if dest not in ("clipboard", "autopaste", "tmux"):
            dest = "clipboard"

        paste_sc = str(handoff.get("paste_shortcut", defaults.paste_shortcut))
        if paste_sc not in ("universal", "ctrl_shift_v", "ctrl_v"):
            paste_sc = "universal"

        vocab = txt.get("vocabulary", defaults.vocabulary)
        vocab_list = [str(v) for v in vocab] if isinstance(vocab, list) else defaults.vocabulary

        return cls(
            microphone=str(rec.get("microphone", defaults.microphone)),
            recording_mode=mode,
            hold_tap_action=hold_tap,
            shortcut=str(rec.get("shortcut", defaults.shortcut)),
            autostart_at_login=bool(rec.get("autostart_at_login", defaults.autostart_at_login)),
            model_profile=profile_key,
            idle_unload_minutes=max(
                0, int(eng.get("idle_unload_minutes", defaults.idle_unload_minutes))
            ),
            cpu_threads=max(1, int(eng.get("cpu_threads", defaults.cpu_threads))),
            vad_threshold=float(eng.get("vad_threshold", defaults.vad_threshold)),
            vad_min_silence_ms=int(eng.get("vad_min_silence_ms", defaults.vad_min_silence_ms)),
            vad_max_speech_s=float(eng.get("vad_max_speech_s", defaults.vad_max_speech_s)),
            remove_fillers=bool(txt.get("remove_fillers", defaults.remove_fillers)),
            apply_vocabulary=bool(txt.get("apply_vocabulary", defaults.apply_vocabulary)),
            spoken_commands=bool(txt.get("spoken_commands", defaults.spoken_commands)),
            spoken_punctuation=bool(txt.get("spoken_punctuation", defaults.spoken_punctuation)),
            vocabulary=vocab_list,
            keep_history=bool(priv.get("keep_history", defaults.keep_history)),
            history_limit=max(1, int(priv.get("history_limit", defaults.history_limit))),
            destination=dest,
            paste_shortcut=paste_sc,
            tmux_target=str(handoff.get("tmux_target", defaults.tmux_target)),
            auto_deliver_on_stop=bool(
                handoff.get(
                    "auto_deliver_on_stop",
                    handoff.get("auto_deliver_on_hold_release", defaults.auto_deliver_on_stop),
                )
            ),
        )


def load_settings(path: Path | None = None) -> UtterSettings:
    """Load UTTER settings from TOML, falling back cleanly to defaults if corrupt."""
    cfg_path = path or default_config_path()
    if not cfg_path.exists():
        return UtterSettings()
    try:
        with cfg_path.open("rb") as f:
            data = tomllib.load(f)
        return UtterSettings.from_dict(data)
    except (OSError, tomllib.TOMLDecodeError, ValueError, TypeError) as exc:
        logger.warning("Failed to parse settings at %s (%s); using defaults.", cfg_path, exc)
        backup = cfg_path.with_suffix(".toml.corrupt")
        with contextlib.suppress(OSError):
            shutil.copy2(cfg_path, backup)
        return UtterSettings()


def save_settings(settings: UtterSettings, path: Path | None = None) -> Path:
    """Write UTTER settings atomically to TOML."""
    cfg_path = path or default_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cfg_path.with_suffix(".toml.tmp")
    tmp_path.write_bytes(tomli_w.dumps(settings.to_dict()).encode("utf-8"))
    tmp_path.replace(cfg_path)
    return cfg_path
