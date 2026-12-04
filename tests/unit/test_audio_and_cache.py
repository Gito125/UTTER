"""Unit tests for smart microphone ranking, model cache inspection, and resilience helpers."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from utter.audio.capture import (
    AUTO_MIC_NODE,
    SYSTEM_DEFAULT_MIC_NODE,
    AudioDevice,
    classify_and_score_microphone,
    classify_audio_error,
    is_monitor_or_virtual_source,
    resolve_microphone,
    select_best_microphone,
)
from utter.config.history import HistoryStore
from utter.config.models import inspect_model_cache
from utter.config.settings import PROFILES_BY_KEY, load_settings
from utter.system.shortcuts import extract_command_executable, is_executable_healthy


def test_monitor_and_virtual_sources_are_filtered_out() -> None:
    assert is_monitor_or_virtual_source("alsa_output.pci.analog-stereo.monitor") is True
    assert is_monitor_or_virtual_source("node_1", "Monitor of Built-in Audio") is True
    assert is_monitor_or_virtual_source("auto_null", "Dummy Output") is True
    assert is_monitor_or_virtual_source("virt_mic", "Virtual", media_class="Audio/Source/Virtual")
    assert (
        is_monitor_or_virtual_source(
            "alsa_input.pci-0000_00_1f.3.analog-stereo",
            "Built-in Audio Analog Stereo",
            media_class="Audio/Source",
        )
        is False
    )


def test_microphone_ranking_prefers_wideband_over_bluetooth() -> None:
    usb_kind, usb_score = classify_and_score_microphone(
        "alsa_input.usb-Blue_Yeti-00.mono-fallback",
        "Blue Yeti USB Microphone",
        device_bus="usb",
    )
    builtin_kind, builtin_score = classify_and_score_microphone(
        "alsa_input.pci-0000_00_1f.3.analog-stereo",
        "Built-in Audio Analog Stereo",
        device_bus="pci",
    )
    bt_kind, bt_score = classify_and_score_microphone(
        "bluez_input.AA_BB_CC_DD_EE_FF.0",
        "Bluetooth Headset",
        device_bus="bluetooth",
        is_default=True,
    )
    assert usb_kind == "usb"
    assert builtin_kind == "builtin"
    assert bt_kind == "bluetooth"
    assert usb_score > builtin_score > bt_score

    devices = [
        AudioDevice("Bluetooth Headset", "bluez_input.1", priority=bt_score, kind="bluetooth"),
        AudioDevice("Built-in Audio", "alsa_input.pci.1", priority=builtin_score, kind="builtin"),
        AudioDevice("Blue Yeti USB", "alsa_input.usb.1", priority=usb_score, kind="usb"),
    ]
    best = select_best_microphone(devices)
    assert best is not None and best.node_name == "alsa_input.usb.1"


def test_resolve_microphone_auto_system_and_missing_fallback() -> None:
    devices = [
        AudioDevice("Auto (Best Available)", AUTO_MIC_NODE, kind="auto"),
        AudioDevice("System Default (GNOME)", SYSTEM_DEFAULT_MIC_NODE, kind="system"),
        AudioDevice("Built-in Audio", "alsa_input.pci.1", priority=80, kind="builtin"),
        AudioDevice("BT Headset", "bluez_input.1", priority=35, kind="bluetooth"),
    ]

    # Auto picks best wideband mic (Built-in over BT HFP)
    node, disp, notice = resolve_microphone(AUTO_MIC_NODE, devices)
    assert node == "alsa_input.pci.1"
    assert disp == "Built-in Audio"
    assert notice is None

    # System Default delegates to PipeWire default
    node_sys, _disp_sys, notice_sys = resolve_microphone(SYSTEM_DEFAULT_MIC_NODE, devices)
    assert node_sys == ""
    assert notice_sys is None

    # Pinned available mic is respected
    node_bt, disp_bt, notice_bt = resolve_microphone("bluez_input.1", devices)
    assert node_bt == "bluez_input.1"
    assert disp_bt == "BT Headset"
    assert notice_bt is None

    # Missing pinned mic falls back cleanly with an informational notice
    node_fb, disp_fb, notice_fb = resolve_microphone("alsa_input.disconnected", devices)
    assert node_fb == "alsa_input.pci.1"
    assert disp_fb == "Built-in Audio"
    assert notice_fb is not None and "Built-in Audio" in notice_fb


def test_audio_error_classification() -> None:
    title, detail = classify_audio_error(
        "gst-resource-error-quark: stream error: target not found (1)"
    )
    assert "unavailable" in title.lower()
    assert "target not found" in detail.lower()


def test_model_cache_inspector_sherpa_and_whisper(tmp_path: Path) -> None:
    parakeet = PROFILES_BY_KEY["parakeet-default"]
    whisper_small = PROFILES_BY_KEY["whisper-small"]

    # Initially empty
    st_empty = inspect_model_cache(parakeet, models_root=tmp_path)
    assert st_empty.cached is False
    assert "Downloads on first use" in st_empty.badge_text

    # Partial sherpa dir missing joiner -> still not cached
    pdir = tmp_path / "sherpa-onnx" / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
    pdir.mkdir(parents=True)
    (pdir / "tokens.txt").write_text("a\n", encoding="utf-8")
    (pdir / "encoder.int8.onnx").write_bytes(b"x" * 1024)
    (pdir / "decoder.int8.onnx").write_bytes(b"y" * 1024)
    assert inspect_model_cache(parakeet, models_root=tmp_path).cached is False

    # Complete sherpa dir
    (pdir / "joiner.int8.onnx").write_bytes(b"z" * 2048)
    st_p = inspect_model_cache(parakeet, models_root=tmp_path)
    assert st_p.cached is True
    assert st_p.size_bytes > 4000
    assert "Cached locally" in st_p.badge_text

    # Incomplete faster-whisper HF snapshot (missing model.bin, like aborted download)
    snap = (
        tmp_path
        / "faster-whisper"
        / "small.en"
        / "models--Systran--faster-whisper-small.en"
        / "snapshots"
        / "abc123"
    )
    snap.mkdir(parents=True)
    refs = snap.parents[1] / "refs"
    refs.mkdir(parents=True)
    (refs / "main").write_text("abc123\n", encoding="utf-8")
    (snap / "config.json").write_text("{}", encoding="utf-8")
    (snap / "tokenizer.json").write_text("{}", encoding="utf-8")
    (snap / "vocabulary.txt").write_text("a\n", encoding="utf-8")
    assert inspect_model_cache(whisper_small, models_root=tmp_path).cached is False

    # Add non-empty model.bin -> now cached
    (snap / "model.bin").write_bytes(b"m" * 4096)
    st_w = inspect_model_cache(whisper_small, models_root=tmp_path)
    assert st_w.cached is True
    assert "Cached locally" in st_w.badge_text


def test_corrupt_settings_toml_falls_back_to_defaults(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text("[recording\nbroken = ===\n", encoding="utf-8")
    loaded = load_settings(cfg_path)
    assert loaded.model_profile == "parakeet-default"
    assert cfg_path.with_suffix(".toml.corrupt").exists()


def test_history_trim_enforces_lower_limit(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path / "history.json")
    for idx in range(6):
        store.add(f"Transcript number {idx}", limit=10)
    assert len(store.load()) == 6
    store.trim(3)
    trimmed = store.load()
    assert len(trimmed) == 3
    assert trimmed[0].text == "Transcript number 5"


def test_shortcut_command_parser_and_shebang_health(tmp_path: Path) -> None:
    assert (
        extract_command_executable("'\"/home/user/.local/bin/utter\" --toggle'")
        == "/home/user/.local/bin/utter"
    )
    broken_script = tmp_path / "utter-broken"
    broken_script.write_text(
        "#!/nonexistent/moved/venv/bin/python\nprint('hi')\n",
        encoding="utf-8",
    )
    os.chmod(broken_script, stat.S_IRWXU)
    assert is_executable_healthy(broken_script) is False

    good_script = tmp_path / "utter-ok"
    good_script.write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
    os.chmod(good_script, stat.S_IRWXU)
    assert is_executable_healthy(good_script) is True
