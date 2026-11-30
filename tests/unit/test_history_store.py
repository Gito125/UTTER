"""Unit tests for UTTER's opt-in text-only History store (ADR 0010)."""

from __future__ import annotations

from pathlib import Path

from utter.config.history import HistoryStore, format_relative_time


def test_history_add_search_cap_dedup_and_clear(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path / "history.json")
    assert store.load() == []

    e1 = store.add("Refactor GStreamer capture", limit=3, now=1000.0)
    assert e1 is not None and e1.word_count == 3

    # Consecutive duplicate ignored
    dup = store.add("Refactor GStreamer capture", limit=3, now=1010.0)
    assert dup is not None and dup.entry_id == e1.entry_id
    assert len(store.load()) == 1

    store.add("Fix agy clipboard fallback", limit=3, now=1100.0)
    store.add("Tune Silero VAD threshold", limit=3, now=1200.0)
    store.add("Verify Wayland portal shortcut", limit=3, now=1300.0)

    # Capped at last 3, newest first
    entries = store.load()
    assert len(entries) == 3
    assert entries[0].text == "Verify Wayland portal shortcut"
    assert entries[-1].text == "Fix agy clipboard fallback"

    # Case-insensitive search
    hits = store.search("silero")
    assert len(hits) == 1
    assert hits[0].text == "Tune Silero VAD threshold"

    # Clear removes file cleanly
    store.clear()
    assert store.load() == []
    assert not store.path.exists()


def test_relative_time_formatting() -> None:
    now = 10_000_000.0
    assert format_relative_time(now - 20, now=now) == "Just now"
    assert format_relative_time(now - 12 * 60, now=now) == "12 min ago"
    assert format_relative_time(now - 3 * 3600, now=now) == "3 hr ago"
    assert format_relative_time(now - 26 * 3600, now=now) == "Yesterday"
    assert format_relative_time(now - 3 * 86400, now=now) == "3 days ago"
