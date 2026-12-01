"""Opt-in local text-only transcript history store (ADR 0010).

Strictly text-only — microphone audio is NEVER stored. Disabled by default.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from utter.config.settings import xdg_data_home


def default_history_path() -> Path:
    return xdg_data_home() / "utter" / "history.json"


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """Single saved text transcript entry."""

    entry_id: str
    text: str
    created_at: float
    word_count: int

    @property
    def preview(self) -> str:
        one_line = " ".join(self.text.splitlines()).strip()
        return one_line if len(one_line) <= 120 else f"{one_line[:117].rstrip()}…"


def format_relative_time(timestamp: float, *, now: float | None = None) -> str:
    """Render human-friendly relative time matching docs/design/utter_history."""
    ref = time.time() if now is None else now
    delta = max(0, int(ref - timestamp))
    if delta < 60:
        return "Just now"
    mins = delta // 60
    if mins < 60:
        return f"{mins} min ago"
    hours = mins // 60
    if hours < 24:
        return f"{hours} hr ago"
    days = hours // 24
    if days == 1:
        return "Yesterday"
    return f"{days} days ago"


class HistoryStore:
    """Atomic JSON store for the last N local text transcripts."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or default_history_path()

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> list[HistoryEntry]:
        if not self._path.exists():
            return []
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(raw, list):
            return []
        entries: list[HistoryEntry] = []
        for item in raw:
            if not isinstance(item, dict) or not item.get("text"):
                continue
            text = str(item["text"])
            entries.append(
                HistoryEntry(
                    entry_id=str(item.get("entry_id") or uuid.uuid4().hex[:10]),
                    text=text,
                    created_at=float(item.get("created_at", 0.0)),
                    word_count=int(item.get("word_count", len(text.split()))),
                )
            )
        return entries

    def _save(self, entries: list[HistoryEntry]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        payload = [asdict(e) for e in entries]
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self._path)

    def add(self, text: str, *, limit: int = 20, now: float | None = None) -> HistoryEntry | None:
        """Prepend a new transcript entry and enforce the last-N cap."""
        cleaned = text.strip()
        if not cleaned:
            return None
        entries = self.load()
        # Avoid back-to-back duplicate if user re-copies the identical transcript
        if entries and entries[0].text == cleaned:
            return entries[0]
        entry = HistoryEntry(
            entry_id=uuid.uuid4().hex[:10],
            text=cleaned,
            created_at=time.time() if now is None else now,
            word_count=len(cleaned.split()),
        )
        updated = [entry, *entries][: max(1, limit)]
        self._save(updated)
        return entry

    def search(self, query: str = "") -> list[HistoryEntry]:
        """Return newest-first history entries filtered by case-insensitive substring."""
        entries = self.load()
        q = query.strip().lower()
        if not q:
            return entries
        return [e for e in entries if q in e.text.lower()]

    def trim(self, limit: int) -> None:
        """Trim saved history down to at most `limit` newest entries."""
        entries = self.load()
        cap = max(1, limit)
        if len(entries) > cap:
            self._save(entries[:cap])

    def clear(self) -> None:
        """Delete all saved local transcript history."""
        if self._path.exists():
            self._path.unlink()
