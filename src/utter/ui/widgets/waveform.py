"""48-bar live audio-level waveform widget matching the Quiet UTTER design."""

from __future__ import annotations

import math
from collections import deque
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

BAR_COUNT = 48
BAR_WIDTH_PX = 3.0
MIN_BAR_HEIGHT_PX = 4.0
WIDGET_HEIGHT_PX = 64

# Design tokens from docs/design/utter_design_system.md
_AMBER_RGB = (0xF5 / 255.0, 0xA5 / 255.0, 0x24 / 255.0)
_IDLE_RGB = (0x36 / 255.0, 0x36 / 255.0, 0x3E / 255.0)


class WaveformWidget(Gtk.DrawingArea):
    """Draws 48 centered vertical rounded pill bars driven by microphone RMS levels."""

    def __init__(self) -> None:
        super().__init__()
        self.set_content_height(WIDGET_HEIGHT_PX)
        self.set_hexpand(True)
        self.set_accessible_role(Gtk.AccessibleRole.METER)

        self._mode: str = "idle"  # "idle" | "recording" | "finalizing"
        self._levels: deque[float] = deque([0.0] * BAR_COUNT, maxlen=BAR_COUNT)
        self._phase: float = 0.0
        self.set_draw_func(self._on_draw)

    @property
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        """Switch visual mode: 'idle', 'recording', or 'finalizing'."""
        self._mode = mode
        if mode == "idle":
            self._levels = deque([0.0] * BAR_COUNT, maxlen=BAR_COUNT)
        self.queue_draw()

    def push_level(self, normalized_level: float) -> None:
        """Push a normalized audio amplitude in [0.0, 1.0] into the scrolling ring."""
        if self._mode != "recording":
            return
        clamped = max(0.0, min(1.0, normalized_level))
        self._phase += 0.35
        # Subtle organic envelope so adjacent bars feel fluid rather than jagged
        modulated = clamped * (0.85 + 0.15 * math.sin(self._phase))
        self._levels.append(max(0.05, min(1.0, modulated)))
        self.queue_draw()

    def _on_draw(self, _area: Any, cr: Any, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            return

        gap = max(2.0, (width - BAR_COUNT * BAR_WIDTH_PX) / max(1, BAR_COUNT - 1))
        total_w = BAR_COUNT * BAR_WIDTH_PX + (BAR_COUNT - 1) * gap
        start_x = (width - total_w) / 2.0
        center_y = height / 2.0
        max_bar_h = float(height) - 4.0

        if self._mode == "idle":
            r, g, b = _IDLE_RGB
            alpha = 1.0
        elif self._mode == "finalizing":
            r, g, b = _AMBER_RGB
            alpha = 0.30
        else:
            r, g, b = _AMBER_RGB
            alpha = 1.0

        cr.set_source_rgba(r, g, b, alpha)
        radius = BAR_WIDTH_PX / 2.0

        for idx, lvl in enumerate(self._levels):
            # Bell-curve taper at edges for a balanced silhouette like utter_recording/code.html
            pos = (idx / max(1, BAR_COUNT - 1)) * 2.0 - 1.0
            taper = 0.35 + 0.65 * (1.0 - pos * pos)
            if self._mode == "idle":
                bar_h = MIN_BAR_HEIGHT_PX
            else:
                bar_h = MIN_BAR_HEIGHT_PX + (max_bar_h - MIN_BAR_HEIGHT_PX) * lvl * taper

            x = start_x + idx * (BAR_WIDTH_PX + gap)
            y = center_y - bar_h / 2.0
            self._rounded_pill(cr, x, y, BAR_WIDTH_PX, bar_h, radius)
            cr.fill()

    @staticmethod
    def _rounded_pill(cr: Any, x: float, y: float, w: float, h: float, r: float) -> None:
        r = min(r, w / 2.0, h / 2.0)
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2.0, 0.0)
        cr.arc(x + w - r, y + h - r, r, 0.0, math.pi / 2.0)
        cr.arc(x + r, y + h - r, r, math.pi / 2.0, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3.0 * math.pi / 2.0)
        cr.close_path()
