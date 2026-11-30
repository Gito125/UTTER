"""60 fps 48-bar live audio-level waveform widget matching the Quiet UTTER design."""

from __future__ import annotations

import math
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

BAR_COUNT = 48
BAR_WIDTH_PX = 3.0
MIN_BAR_HEIGHT_PX = 4.0
WIDGET_HEIGHT_PX = 64
FRAME_INTERVAL_MS = 16  # ~60 fps smooth interpolation

# Design tokens from docs/design/utter_design_system.md
_AMBER_TOP = (0xFF / 255.0, 0xBE / 255.0, 0x5E / 255.0)
_AMBER_MID = (0xF5 / 255.0, 0xA5 / 255.0, 0x24 / 255.0)
_IDLE_RGB = (0x3A / 255.0, 0x3A / 255.0, 0x44 / 255.0)


class WaveformWidget(Gtk.DrawingArea):
    """Draws 48 centered vertical rounded pill bars with smooth 60 fps lerp physics."""

    def __init__(self) -> None:
        super().__init__()
        self.set_content_height(WIDGET_HEIGHT_PX)
        self.set_hexpand(True)
        self.set_accessible_role(Gtk.AccessibleRole.METER)
        self.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Live audio input level"],
        )

        self._mode: str = "idle"  # "idle" | "recording" | "finalizing"
        self._targets: list[float] = [0.0] * BAR_COUNT
        self._displayed: list[float] = [0.0] * BAR_COUNT
        self._phase: float = 0.0
        self._latest_level: float = 0.0
        self._tick_source_id: int | None = None

        self.set_draw_func(self._on_draw)
        self.connect("destroy", lambda _w: self._stop_animation())

    @property
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        """Switch visual mode: 'idle', 'recording', or 'finalizing'."""
        self._mode = mode
        if mode == "idle":
            self._stop_animation()
            self._targets = [0.0] * BAR_COUNT
            self._displayed = [0.0] * BAR_COUNT
            self._latest_level = 0.0
        elif mode == "recording":
            self._start_animation()
        elif mode == "finalizing":
            # Freeze current silhouette at 30% opacity (matching utter_finalizing/code.html)
            self._stop_animation()
        self.queue_draw()

    def push_level(self, normalized_level: float) -> None:
        """Push a normalized audio amplitude in [0.0, 1.0] from GStreamer `level`."""
        if self._mode != "recording":
            return
        clamped = max(0.0, min(1.0, normalized_level))
        self._latest_level = clamped
        # Shift history left and inject the fresh voice amplitude at the right edge
        self._targets.pop(0)
        self._targets.append(max(0.08, clamped))

    def _start_animation(self) -> None:
        if self._tick_source_id is None:
            self._tick_source_id = GLib.timeout_add(FRAME_INTERVAL_MS, self._on_tick)

    def _stop_animation(self) -> None:
        if self._tick_source_id is not None:
            GLib.source_remove(self._tick_source_id)
            self._tick_source_id = None

    def _on_tick(self) -> bool:
        if self._mode != "recording":
            self._tick_source_id = None
            return False

        self._phase += 0.11
        # Smooth spring-like interpolation toward target bar heights + gentle ambient wave
        for i in range(BAR_COUNT):
            ambient = 0.06 + 0.04 * math.sin(self._phase + i * 0.36)
            target = max(ambient, self._targets[i])
            cur = self._displayed[i]
            # Fast attack (0.35), smooth natural decay (0.16)
            rate = 0.35 if target > cur else 0.16
            self._displayed[i] = cur + (target - cur) * rate

        self.queue_draw()
        return True

    def _on_draw(self, _area: Any, cr: Any, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            return

        gap = max(2.5, (width - BAR_COUNT * BAR_WIDTH_PX) / max(1, BAR_COUNT - 1))
        total_w = BAR_COUNT * BAR_WIDTH_PX + (BAR_COUNT - 1) * gap
        start_x = (width - total_w) / 2.0
        center_y = height / 2.0
        max_bar_h = float(height) - 6.0
        radius = BAR_WIDTH_PX / 2.0

        for idx in range(BAR_COUNT):
            # Balanced bell-curve envelope tapering softly toward edges
            pos = (idx / max(1, BAR_COUNT - 1)) * 2.0 - 1.0
            taper = 0.30 + 0.70 * math.cos(pos * math.pi * 0.45)

            if self._mode == "idle":
                bar_h = MIN_BAR_HEIGHT_PX + 2.0 * taper
                cr.set_source_rgba(*_IDLE_RGB, 0.85)
            else:
                lvl = self._displayed[idx]
                bar_h = MIN_BAR_HEIGHT_PX + (max_bar_h - MIN_BAR_HEIGHT_PX) * lvl * taper
                alpha = 0.30 if self._mode == "finalizing" else 0.96
                # Subtle luminosity boost on louder central peaks
                mix = min(1.0, lvl * 1.15)
                r = _AMBER_MID[0] + (_AMBER_TOP[0] - _AMBER_MID[0]) * mix
                g = _AMBER_MID[1] + (_AMBER_TOP[1] - _AMBER_MID[1]) * mix
                b = _AMBER_MID[2] + (_AMBER_TOP[2] - _AMBER_MID[2]) * mix
                cr.set_source_rgba(r, g, b, alpha)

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
