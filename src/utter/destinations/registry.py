"""Destination profile registry for UTTER's pluggable handoff layer (ADR 0008)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from utter.config.settings import UtterSettings
from utter.destinations.autopaste import AutoPasteDestination, PortalRemoteDesktopInjector
from utter.destinations.base import DestinationAdapter
from utter.destinations.clipboard import ClipboardDestination
from utter.destinations.tmux import TmuxDestination


@dataclass(frozen=True, slots=True)
class DestinationProfile:
    """Selectable handoff destination shown in Settings and the Review chip."""

    key: str
    short_label: str
    label: str
    button_label: str
    description: str


DESTINATION_PROFILES: tuple[DestinationProfile, ...] = (
    DestinationProfile(
        key="clipboard",
        short_label="Clipboard",
        label="Clipboard Only",
        button_label="Copy & Close",
        description="Copy via wl-copy (zero permissions; paste with Ctrl+Shift+V)",
    ),
    DestinationProfile(
        key="autopaste",
        short_label="Auto-Paste",
        label="Auto-Paste",
        button_label="Paste & Close",
        description="Paste into open agy / terminal / app via GNOME portal (never submits)",
    ),
    DestinationProfile(
        key="tmux",
        short_label="tmux",
        label="tmux Pane",
        button_label="Send to tmux",
        description="Inject directly into a running tmux pane without changing focus",
    ),
)

DESTINATIONS_BY_KEY: dict[str, DestinationProfile] = {p.key: p for p in DESTINATION_PROFILES}
DEFAULT_DESTINATION_KEY = "clipboard"


class DestinationManager:
    """Resolves the active `DestinationAdapter` and keeps portal sessions warm."""

    def __init__(
        self,
        *,
        before_paste: Callable[[], None] | None = None,
        are_modifiers_held: Callable[[], bool] | None = None,
    ) -> None:
        self._before_paste = before_paste
        self._are_modifiers_held = are_modifiers_held
        self._portal_injector = PortalRemoteDesktopInjector()

    def set_before_paste(self, callback: Callable[[], None] | None) -> None:
        self._before_paste = callback

    @property
    def portal_injector(self) -> PortalRemoteDesktopInjector:
        return self._portal_injector

    def resolve(self, settings: UtterSettings) -> DestinationAdapter:
        key = settings.destination
        if key == "autopaste":
            return AutoPasteDestination(
                paste_mode=settings.paste_shortcut,
                injector=self._portal_injector,
                before_paste=self._before_paste,
                are_modifiers_held=self._are_modifiers_held,
            )
        if key == "tmux":
            return TmuxDestination(target_pane=settings.tmux_target)
        return ClipboardDestination()

    def close(self) -> None:
        self._portal_injector.close()
