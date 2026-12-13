"""Animated semicircular gauge widget rendered on a Tk Canvas."""

from __future__ import annotations

import tkinter as tk
import customtkinter as ctk

import theme as T


class Gauge(ctk.CTkCanvas):
    """A 270-degree arc gauge with a center value label.

    Use `set_value()` to update the displayed value; the arc smoothly
    animates between the previous and new value.
    """

    def __init__(
        self,
        master,
        size: int = 180,
        minimum: float = 0.0,
        maximum: float = 100.0,
        unit: str = "",
        fmt: str = "{:.0f}",
        thickness: int = 14,
        color: str = T.ACCENT,
        bg: str = T.BG_CARD,
    ):
        super().__init__(
            master,
            width=size,
            height=size,
            bg=bg,
            highlightthickness=0,
            bd=0,
        )
        self._size = size
        self._min = minimum
        self._max = maximum
        self._unit = unit
        self._fmt = fmt
        self._thickness = thickness
        self._color = color
        self._bg = bg

        self._value = minimum
        self._target = minimum
        self._anim_job: str | None = None

        # Geometry: arc spans 225° -> -45° clockwise (270° total arc).
        pad = thickness // 2 + 4
        self._bbox = (pad, pad, size - pad, size - pad)
        self._start = 225  # tk arc start angle
        self._extent_full = -270  # negative = clockwise

        self._draw_static()

        self._arc_id = self.create_arc(
            *self._bbox,
            start=self._start, extent=0,
            outline=self._color, width=thickness,
            style="arc",
        )

        cx = cy = size // 2
        self._value_id = self.create_text(
            cx, cy - 6,
            text=self._fmt.format(minimum),
            fill=T.FG_PRIMARY,
            font=T.FONT_BIG_NUM,
        )
        self._unit_id = self.create_text(
            cx, cy + 26,
            text=self._unit,
            fill=T.FG_SECONDARY,
            font=T.FONT_SMALL,
        )

    # -------- public API ------------------------------------------------

    def set_value(self, value: float, animate: bool = True) -> None:
        v = max(self._min, min(value, self._max))
        self._target = v
        if animate:
            if self._anim_job is None:
                self._step()
        else:
            self._value = v
            self._render()

    def set_color(self, color: str) -> None:
        self._color = color
        self.itemconfigure(self._arc_id, outline=color)

    def set_unit(self, unit: str) -> None:
        self._unit = unit
        self.itemconfigure(self._unit_id, text=unit)

    def set_range(self, minimum: float, maximum: float) -> None:
        self._min = minimum
        self._max = max(maximum, minimum + 1)
        self._render()

    def apply_theme(self, bg: str | None = None) -> None:
        if bg is not None:
            self._bg = bg
        self.configure(bg=self._bg)
        self.delete("all")
        self._draw_static()
        self._arc_id = self.create_arc(
            *self._bbox,
            start=self._start, extent=0,
            outline=self._color, width=self._thickness,
            style="arc",
        )
        cx = cy = self._size // 2
        self._value_id = self.create_text(
            cx, cy - 6,
            text=self._fmt.format(self._value),
            fill=T.FG_PRIMARY,
            font=T.FONT_BIG_NUM,
        )
        self._unit_id = self.create_text(
            cx, cy + 26,
            text=self._unit,
            fill=T.FG_SECONDARY,
            font=T.FONT_SMALL,
        )
        self._render()

    # -------- internals -------------------------------------------------

    def _draw_static(self) -> None:
        self.create_arc(
            *self._bbox,
            start=self._start, extent=self._extent_full,
            outline=T.RING_BG, width=self._thickness,
            style="arc",
        )

    def _step(self) -> None:
        diff = self._target - self._value
        if abs(diff) < 0.5:
            self._value = self._target
            self._render()
            self._anim_job = None
            return
        # Ease toward target (~16ms ticks, 18% per frame).
        self._value += diff * 0.18
        self._render()
        self._anim_job = self.after(16, self._step)

    def _render(self) -> None:
        span = self._max - self._min
        ratio = 0.0 if span <= 0 else (self._value - self._min) / span
        ratio = max(0.0, min(1.0, ratio))
        extent = self._extent_full * ratio
        self.itemconfigure(self._arc_id, extent=extent, outline=self._color)
        self.itemconfigure(self._value_id, text=self._fmt.format(self._value))
