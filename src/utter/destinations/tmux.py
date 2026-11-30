"""Direct tmux pane destination using bracketed paste (ADR 0008, SRS-TXT-06 safe)."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass

from utter.destinations.base import DeliveryResult


@dataclass(frozen=True, slots=True)
class TmuxPane:
    """Represents a live tmux target pane."""

    target: str  # e.g. "dev:0.0"
    command: str  # e.g. "agy" or "bash"
    title: str

    @property
    def label(self) -> str:
        cmd = self.command or "shell"
        return f"{self.target} · {cmd}"


def parse_tmux_panes(raw_stdout: str) -> list[TmuxPane]:
    """Parse `tmux list-panes -a -F '#{session_name}:#{window_index}.#{pane_index}\\t...'`."""
    panes: list[TmuxPane] = []
    for line in raw_stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        target = parts[0].strip()
        cmd = parts[1].strip() if len(parts) > 1 else ""
        title = parts[2].strip() if len(parts) > 2 else ""
        if target:
            panes.append(TmuxPane(target=target, command=cmd, title=title))
    return panes


def list_tmux_panes() -> list[TmuxPane]:
    """Return all currently running tmux panes on the local machine."""
    if not shutil.which("tmux"):
        return []
    fmt = "#{session_name}:#{window_index}.#{pane_index}\t#{pane_current_command}\t#{pane_title}"
    try:
        proc = subprocess.run(
            ["tmux", "list-panes", "-a", "-F", fmt],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    return parse_tmux_panes(proc.stdout)


class TmuxDestination:
    """Injects confirmed text into a tmux pane using bracketed paste (NEVER hits Enter)."""

    def __init__(self, *, target_pane: str = "") -> None:
        self._target_pane = target_pane.strip()

    @property
    def name(self) -> str:
        return "tmux"

    def deliver(self, text: str) -> DeliveryResult:
        if not text:
            return DeliveryResult(ok=False, message="Nothing to send", error_detail="Empty text.")
        if not shutil.which("tmux"):
            return DeliveryResult(
                ok=False,
                message="tmux not installed",
                error_detail="Install tmux or switch destination to Auto-Paste / Clipboard.",
            )

        target = self._target_pane
        if not target:
            panes = list_tmux_panes()
            if not panes:
                return DeliveryResult(
                    ok=False,
                    message="No active tmux session found",
                    error_detail="Start a tmux session first, or switch to Auto-Paste / Clipboard.",
                )
            # Prefer a pane running agy/claude/gemini if present, else first pane
            preferred = next(
                (p for p in panes if p.command.lower() in ("agy", "gemini", "claude", "node")),
                panes[0],
            )
            target = preferred.target

        buf_name = "utter_handoff"
        try:
            load_proc = subprocess.run(
                ["tmux", "load-buffer", "-b", buf_name, "-"],
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=3.0,
                check=False,
            )
            if load_proc.returncode != 0:
                err = load_proc.stderr.decode("utf-8", errors="replace").strip()
                return DeliveryResult(
                    ok=False,
                    message="Failed to load tmux buffer",
                    error_detail=err or "tmux server rejected buffer.",
                )

            # `-p` enables bracketed paste (safe for multi-line prompts); `-d` deletes buffer after
            paste_proc = subprocess.run(
                ["tmux", "paste-buffer", "-p", "-d", "-b", buf_name, "-t", target],
                capture_output=True,
                timeout=3.0,
                check=False,
            )
            if paste_proc.returncode != 0:
                err = paste_proc.stderr.decode("utf-8", errors="replace").strip()
                return DeliveryResult(
                    ok=False,
                    message=f"Could not paste into tmux pane {target}",
                    error_detail=err or "Target pane may have closed.",
                )
        except (OSError, subprocess.SubprocessError) as exc:
            return DeliveryResult(ok=False, message="tmux handoff failed", error_detail=str(exc))

        return DeliveryResult(ok=True, message=f"Sent to tmux ({target}) — press Enter to submit")
