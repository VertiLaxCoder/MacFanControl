"""Main UI for the Mac Fan Control app (Bootcamp Windows)."""

from __future__ import annotations

import threading
import time
import tkinter as tk
import json
import os
from queue import Queue, Empty
from pathlib import Path
from typing import Callable

import customtkinter as ctk

import theme as T
from gauge import Gauge
from smc import SMC, SMCError

FAN_UI_MIN_RPM = 1200.0
FAN_UI_NORMAL_MAX_RPM = 6500.0
FAN_UI_EMERGENCY_MAX_RPM = 7500.0
DEFAULT_CURVE_POINTS: list[tuple[float, float]] = [
    (45.0, 2500.0),
    (60.0, 3800.0),
    (75.0, 5200.0),
    (85.0, 6500.0),
]
CURVE_TEMP_PREFIXES = ("TC", "TG")


# --------------------------------------------------------------------- helpers

def _card(parent, **kw) -> ctk.CTkFrame:
    return ctk.CTkFrame(
        parent,
        fg_color=T.BG_CARD,
        corner_radius=T.CARD_RADIUS,
        **kw,
    )


def _settings_path() -> Path:
    root = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MacFanControl"
    root.mkdir(parents=True, exist_ok=True)
    return root / "settings.json"


def _load_settings() -> dict:
    try:
        return json.loads(_settings_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_settings(settings: dict) -> None:
    try:
        _settings_path().write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except Exception:
        pass


def _interpolate_curve(points: list[tuple[float, float]], temp_c: float) -> float:
    pts = sorted(points)
    if not pts:
        return FAN_UI_MIN_RPM
    if temp_c <= pts[0][0]:
        return pts[0][1]
    for (t0, r0), (t1, r1) in zip(pts, pts[1:]):
        if temp_c <= t1:
            span = max(1.0, t1 - t0)
            ratio = (temp_c - t0) / span
            return r0 + (r1 - r0) * ratio
    return pts[-1][1]


class GradientStrip(tk.Canvas):
    """Tiny gradient canvas used as an accent because CTk has no gradient fill."""

    def __init__(self, master, height: int = 4):
        super().__init__(master, height=height, highlightthickness=0, bd=0)
        self._colors = T.active_theme().gradient
        self.bind("<Configure>", lambda _e: self.redraw())

    def set_colors(self, colors: tuple[str, str, str]) -> None:
        self._colors = colors
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        width = max(1, self.winfo_width())
        height = max(1, self.winfo_height())
        first, mid, last = self._colors
        for x in range(width):
            ratio = x / max(1, width - 1)
            if ratio < 0.5:
                color = self._mix(first, mid, ratio * 2)
            else:
                color = self._mix(mid, last, (ratio - 0.5) * 2)
            self.create_line(x, 0, x, height, fill=color)

    @staticmethod
    def _mix(a: str, b: str, ratio: float) -> str:
        ar, ag, ab = int(a[1:3], 16), int(a[3:5], 16), int(a[5:7], 16)
        br, bg, bb = int(b[1:3], 16), int(b[3:5], 16), int(b[5:7], 16)
        r = round(ar + (br - ar) * ratio)
        g = round(ag + (bg - ag) * ratio)
        bl = round(ab + (bb - ab) * ratio)
        return f"#{r:02x}{g:02x}{bl:02x}"


# --------------------------------------------------------------- temperature row

class TempRow(ctk.CTkFrame):
    """A row displaying one temperature sensor with a thin progress bar."""

    def __init__(self, master, label: str, key: str):
        super().__init__(master, fg_color="transparent")
        self.key = key

        self.columnconfigure(1, weight=1)

        self._label = ctk.CTkLabel(
            self, text=label, anchor="w",
            text_color=T.FG_SECONDARY, font=T.FONT_LABEL,
        )
        self._label.grid(row=0, column=0, sticky="w", padx=(0, 12))

        self._bar = ctk.CTkProgressBar(
            self, height=8, corner_radius=4,
            fg_color=T.BG_TRACK, progress_color=T.ACCENT_GOOD,
        )
        self._bar.set(0)
        self._bar.grid(row=0, column=1, sticky="ew")

        self._value = ctk.CTkLabel(
            self, text="--",
            text_color=T.FG_PRIMARY, font=(T.FONT_FAMILY, 12, "bold"),
            width=60, anchor="e",
        )
        self._value.grid(row=0, column=2, sticky="e", padx=(12, 0))

    def set_temp(self, c: float | None) -> None:
        if c is None:
            self._value.configure(text="--", text_color=T.FG_MUTED)
            self._bar.set(0)
            self._bar.configure(progress_color=T.RING_BG)
            return
        ratio = max(0.0, min(1.0, (c - 20) / 80.0))   # map 20..100 °C
        color = T.temp_color(c)
        self._bar.set(ratio)
        self._bar.configure(progress_color=color)
        self._value.configure(text=f"{c:.1f} °C", text_color=T.FG_PRIMARY)

    def apply_theme(self) -> None:
        self._label.configure(text_color=T.FG_SECONDARY)
        self._bar.configure(fg_color=T.BG_TRACK)
        self._value.configure(text_color=T.FG_PRIMARY)


# ----------------------------------------------------------------- fan card

class FanCard(ctk.CTkFrame):
    """One card per fan: gauge + mode toggle + manual slider."""

    def __init__(
        self,
        master,
        index: int,
        on_mode_change: Callable[[int, bool], None],
        on_target_change: Callable[[int, float], None],
    ):
        super().__init__(master, fg_color=T.BG_CARD, corner_radius=T.CARD_RADIUS)
        self.index = index
        self._on_mode_change = on_mode_change
        self._on_target_change = on_target_change

        self._min = 0.0
        self._max = 6500.0
        self._target = 0.0
        self._actual = 0.0
        self._user_dragging = False
        self._pending_target: float | None = None
        self._applied_target: float | None = None
        self._syncing_slider = False
        self._emergency_override = False
        self._theme_widgets: list[ctk.CTkBaseClass] = []

        self.grid_columnconfigure(0, weight=1)

        # Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 4))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header, text=f"Fan {index + 1}",
            font=T.FONT_HEADING, text_color=T.FG_PRIMARY, anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self._mode_var = tk.StringVar(value="Auto")
        self._mode_seg = ctk.CTkSegmentedButton(
            header,
            values=["Auto", "Manual"],
            variable=self._mode_var,
            command=self._mode_changed,
            fg_color=T.BG_TRACK,
            selected_color=T.ACCENT,
            selected_hover_color=T.ACCENT,
            unselected_color=T.BG_TRACK,
            unselected_hover_color=T.BG_CARD_HI,
            text_color=T.FG_PRIMARY,
            font=(T.FONT_FAMILY, 10, "bold"),
            height=26,
        )
        self._mode_seg.grid(row=0, column=1, sticky="e")

        # Gauge
        self._gauge = Gauge(
            self, size=200, minimum=0, maximum=6500,
            unit="RPM", fmt="{:.0f}", thickness=14,
            color=T.ACCENT, bg=T.BG_CARD,
        )
        self._gauge.grid(row=1, column=0, pady=(8, 4))

        # Min / Max labels
        rng = ctk.CTkFrame(self, fg_color="transparent")
        rng.grid(row=2, column=0, sticky="ew", padx=22)
        rng.grid_columnconfigure(0, weight=1)
        rng.grid_columnconfigure(1, weight=1)
        self._min_lbl = ctk.CTkLabel(
            rng, text="min --", text_color=T.FG_MUTED,
            font=T.FONT_SMALL, anchor="w",
        )
        self._min_lbl.grid(row=0, column=0, sticky="w")
        self._max_lbl = ctk.CTkLabel(
            rng, text="max --", text_color=T.FG_MUTED,
            font=T.FONT_SMALL, anchor="e",
        )
        self._max_lbl.grid(row=0, column=1, sticky="e")

        # Slider
        slider_box = ctk.CTkFrame(self, fg_color="transparent")
        slider_box.grid(row=3, column=0, sticky="ew", padx=18, pady=(10, 6))
        slider_box.grid_columnconfigure(0, weight=1)

        self._slider = ctk.CTkSlider(
            slider_box, from_=0, to=6500,
            command=self._slider_moved,
            button_color=T.ACCENT, button_hover_color="#7FB3FF",
            progress_color=T.ACCENT, fg_color=T.BG_TRACK,
            height=14,
        )
        self._slider.set(0)
        self._slider.grid(row=0, column=0, sticky="ew")
        self._slider.bind("<Button-1>",        lambda e: self._begin_drag())
        self._slider.bind("<ButtonRelease-1>", lambda e: self._end_drag())

        self._target_lbl = ctk.CTkLabel(
            slider_box, text="Target: -- RPM",
            text_color=T.FG_SECONDARY, font=T.FONT_SMALL,
        )
        self._target_lbl.grid(row=1, column=0, sticky="w", pady=(6, 12))

        self._apply_btn = ctk.CTkButton(
            slider_box,
            text="Apply",
            width=86,
            height=28,
            command=self._apply_target,
            fg_color=T.ACCENT,
            hover_color="#7FB3FF",
            text_color=T.FG_PRIMARY,
            corner_radius=9,
            font=(T.FONT_FAMILY, 11, "bold"),
        )
        self._apply_btn.grid(row=1, column=0, sticky="e", pady=(4, 10))

        self._set_slider_enabled(False)

    def apply_theme(self) -> None:
        self.configure(fg_color=T.BG_CARD)
        self._mode_seg.configure(
            fg_color=T.BG_TRACK,
            selected_color=T.ACCENT,
            selected_hover_color=T.ACCENT,
            unselected_color=T.BG_TRACK,
            unselected_hover_color=T.BG_CARD_HI,
            text_color=T.FG_PRIMARY,
        )
        self._gauge.apply_theme(T.BG_CARD)
        self._slider.configure(
            button_color=T.ACCENT,
            button_hover_color=T.ACCENT_COOL,
            progress_color=T.ACCENT,
            fg_color=T.BG_TRACK,
        )
        self._apply_btn.configure(
            fg_color=T.ACCENT,
            hover_color=T.ACCENT_COOL,
            text_color=T.FG_PRIMARY,
        )
        self._min_lbl.configure(text_color=T.FG_MUTED)
        self._max_lbl.configure(text_color=T.FG_MUTED)
        self._target_lbl.configure(text_color=T.FG_SECONDARY)

    # -- drag tracking ---------------------------------------------------

    def _begin_drag(self) -> None:
        self._user_dragging = True

    def _end_drag(self) -> None:
        self._user_dragging = False

    def _slider_moved(self, value: float) -> None:
        rpm = float(value)
        if self._syncing_slider:
            self._target_lbl.configure(text=f"Target: {rpm:.0f} RPM")
            return
        self._pending_target = rpm
        self._target_lbl.configure(text=f"Pending: {rpm:.0f} RPM")
        if self._mode_var.get() == "Manual":
            self._apply_btn.configure(
                fg_color=T.ACCENT_WARN,
                hover_color="#FFC878",
                text="Apply",
            )

    def _apply_target(self) -> None:
        if self._mode_var.get() != "Manual":
            self._mode_var.set("Manual")
            self._set_slider_enabled(True)
            self._on_mode_change(self.index, True)
        rpm = float(self._slider.get())
        self._pending_target = None
        self._applied_target = rpm
        self._target_lbl.configure(text=f"Target: {rpm:.0f} RPM")
        self._apply_btn.configure(
            fg_color=T.ACCENT,
            hover_color="#7FB3FF",
            text="Applied",
        )
        self._on_target_change(self.index, rpm)

    def apply_external_target(self, rpm: float) -> None:
        rpm = max(self._min, min(float(rpm), self._max))
        self._mode_var.set("Manual")
        self._set_slider_enabled(True)
        self._pending_target = None
        self._applied_target = rpm
        self._syncing_slider = True
        try:
            self._slider.set(rpm)
        finally:
            self._syncing_slider = False
        self._target_lbl.configure(text=f"Target: {rpm:.0f} RPM")
        self._apply_btn.configure(
            fg_color=T.ACCENT,
            hover_color="#7FB3FF",
            text="Applied",
        )

    def show_auto_state(self) -> None:
        self._mode_var.set("Auto")
        self._pending_target = None
        self._applied_target = None
        self._set_slider_enabled(False)
        self._apply_btn.configure(
            fg_color=T.ACCENT,
            hover_color="#7FB3FF",
            text="Apply",
        )

    def _set_slider_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self._slider.configure(state=state)
        self._apply_btn.configure(state=state)

    def set_emergency_override(self, enabled: bool) -> None:
        self._emergency_override = enabled
        ceiling = FAN_UI_EMERGENCY_MAX_RPM if enabled else FAN_UI_NORMAL_MAX_RPM
        self._max = ceiling
        if self._applied_target is not None and self._applied_target > ceiling:
            self._applied_target = ceiling
        if self._pending_target is not None and self._pending_target > ceiling:
            self._pending_target = ceiling
        self._slider.configure(to=max(ceiling, self._min + 1))
        if float(self._slider.get()) > ceiling:
            self._syncing_slider = True
            try:
                self._slider.set(ceiling)
            finally:
                self._syncing_slider = False
        self._gauge.set_range(self._min, ceiling)
        self._max_lbl.configure(text=f"max {ceiling:.0f}")

    def _mode_changed(self, value: str) -> None:
        forced = value == "Manual"
        if not forced:
            self._pending_target = None
            self._applied_target = None
            self._apply_btn.configure(fg_color=T.ACCENT, hover_color="#7FB3FF", text="Apply")
        self._set_slider_enabled(forced)
        self._on_mode_change(self.index, forced)

    # -- update from monitor --------------------------------------------

    def update_data(self, info: dict) -> None:
        mn = float(info.get("min")  or 0.0)
        mx = float(info.get("max")  or 6500.0)
        tg = float(info.get("target") or 0.0)
        ac = float(info.get("actual") or 0.0)
        md = int(info.get("mode") or 0)

        ceiling = FAN_UI_EMERGENCY_MAX_RPM if self._emergency_override else FAN_UI_NORMAL_MAX_RPM
        if mn < 500 or mn > ceiling:
            mn = FAN_UI_MIN_RPM
        mx = ceiling
        if tg < mn:
            tg = mn
        if tg > mx:
            tg = mx

        if (mn, mx) != (self._min, self._max):
            self._min, self._max = mn, mx
            self._gauge.set_range(mn, mx)
            self._slider.configure(from_=mn, to=max(mx, mn + 1))
            self._min_lbl.configure(text=f"min {mn:.0f}")
            self._max_lbl.configure(text=f"max {mx:.0f}")

        self._actual = ac
        self._target = tg
        self._gauge.set_value(ac)
        self._gauge.set_color(T.rpm_color(ac, mx))

        if self._mode_var.get() == "Manual" and self._applied_target is not None:
            display_target = self._applied_target
        else:
            display_target = tg

        if not self._user_dragging and self._pending_target is None:
            self._syncing_slider = True
            try:
                self._slider.set(display_target)
            finally:
                self._syncing_slider = False
            self._target_lbl.configure(text=f"Target: {display_target:.0f} RPM")

        ui_auto = bool(info.get("ui_auto", False))
        desired_mode = "Auto" if ui_auto else (
            "Manual" if (md or self._applied_target is not None or self._pending_target is not None) else "Auto"
        )
        if self._mode_var.get() != desired_mode:
            self._mode_var.set(desired_mode)
            self._set_slider_enabled(desired_mode == "Manual" and not ui_auto)
            if desired_mode == "Auto":
                self._pending_target = None
                self._applied_target = None
        elif ui_auto:
            self._set_slider_enabled(False)
            self._pending_target = None
            self._applied_target = None


# ----------------------------------------------------------------- main app

class FanControlApp(ctk.CTk):
    DEFAULT_FAN_POLL_S = 1.0
    DEFAULT_TEMP_POLL_S = 2.0

    def __init__(self) -> None:
        super().__init__()

        self._settings = _load_settings()
        T.set_theme(str(self._settings.get("theme", "midnight")))
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")

        self.title("Mac Fan Control")
        self.geometry("1180x820")
        self.minsize(1080, 760)
        self.configure(fg_color=T.BG_WINDOW)

        self._smc: SMC | None = None
        self._connected = False
        self._fan_count = 0
        self._temp_keys: list[tuple[str, str]] = []
        self._latest_temps: dict[str, float | None] = {}
        self._probe_report: list[dict[str, str]] = []
        self._emergency_var = tk.BooleanVar(value=bool(self._settings.get("emergency_override", False)))
        self._curve_enabled_var = tk.BooleanVar(value=bool(self._settings.get("curve_enabled", False)))
        self._theme_var = tk.StringVar(value=T.active_theme().label)
        self._emergency_enabled = self._emergency_var.get()
        self._curve_enabled = bool(self._settings.get("curve_enabled", False))
        self._fan_poll_s = self._settings_float("fan_poll_s", self.DEFAULT_FAN_POLL_S, 0.25, 10.0)
        self._temp_poll_s = self._settings_float("temp_poll_s", self.DEFAULT_TEMP_POLL_S, 0.5, 15.0)
        self._curve_points = self._load_curve_points()
        self._curve_last_target = 0.0
        self._global_syncing = False
        self._closing = False

        self._cmd_queue: Queue = Queue()
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._settings_window: ctk.CTkToplevel | None = None

        self._build_layout()
        self._start_workers()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ----- layout ------------------------------------------------------

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(1, weight=1)

        # Top bar
        topbar = ctk.CTkFrame(self, fg_color="transparent")
        topbar.grid(row=0, column=0, columnspan=2, sticky="ew", padx=20, pady=(18, 8))
        topbar.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            topbar, text="Mac Fan Control",
            font=T.FONT_TITLE, text_color=T.FG_PRIMARY,
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(
            topbar, text="Bootcamp / Windows",
            font=(T.FONT_FAMILY, 11), text_color=T.FG_MUTED,
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        self._settings_btn = ctk.CTkButton(
            topbar,
            text="⚙",
            command=self._open_settings,
            fg_color=T.BG_CARD_HI,
            hover_color=T.BG_TRACK,
            text_color=T.FG_PRIMARY,
            width=42,
            height=34,
            font=(T.FONT_FAMILY, 18, "bold"),
            corner_radius=12,
        )
        self._settings_btn.grid(row=0, column=2, rowspan=2, sticky="e", padx=(0, 16))

        self._status_dot = tk.Canvas(
            topbar, width=12, height=12,
            bg=T.BG_WINDOW, highlightthickness=0,
        )
        self._status_dot.create_oval(2, 2, 10, 10, fill=T.FG_MUTED, outline="")
        self._status_dot.grid(row=0, column=3, padx=(0, 8))
        self._status_lbl = ctk.CTkLabel(
            topbar, text="Connecting…",
            font=(T.FONT_FAMILY, 12, "bold"), text_color=T.FG_SECONDARY,
            width=250,
            anchor="e",
        )
        self._status_lbl.grid(row=0, column=4, sticky="e")

        self._gradient_strip = GradientStrip(topbar, height=4)
        self._gradient_strip.grid(row=2, column=0, columnspan=5, sticky="ew", pady=(12, 0))

        # Fans area (left)
        self._fans_holder = ctk.CTkScrollableFrame(
            self, fg_color="transparent", scrollbar_button_color=T.BG_CARD_HI,
        )
        self._fans_holder.grid(row=1, column=0, sticky="nsew", padx=(20, 10), pady=10)
        self._fans_holder.grid_columnconfigure(0, weight=1)
        self._fans_holder.grid_columnconfigure(1, weight=1)
        self._fan_cards: list[FanCard] = []

        # Temperatures panel (right)
        self._temps_card = _card(self)
        self._temps_card.grid(row=1, column=1, sticky="nsew", padx=(10, 20), pady=10)
        self._temps_card.grid_columnconfigure(0, weight=1)
        self._temps_card.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(
            self._temps_card, text="Temperatures",
            font=T.FONT_HEADING, text_color=T.FG_PRIMARY, anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 4))

        ctk.CTkLabel(
            self._temps_card, text="SMC sensor readings. Internal CPU/PECI sensors can read hot.",
            font=T.FONT_SMALL, text_color=T.FG_MUTED, anchor="w",
            wraplength=360,
            justify="left",
        ).grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 10))

        self._temp_holder = ctk.CTkScrollableFrame(
            self._temps_card, fg_color="transparent",
            scrollbar_button_color=T.BG_CARD_HI,
        )
        self._temp_holder.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self._temp_holder.grid_columnconfigure(0, weight=1)
        self._temp_rows: dict[str, TempRow] = {}

        # Global fan control (left, below individual fan cards)
        self._global_card = _card(self)
        self._global_card.grid(row=2, column=0, sticky="ew", padx=(20, 10), pady=(0, 10))
        self._global_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self._global_card,
            text="Both Fans",
            font=T.FONT_HEADING,
            text_color=T.FG_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(14, 2))

        self._emergency_check = ctk.CTkCheckBox(
            self._global_card,
            text="Emergency override (7500 RPM)",
            variable=self._emergency_var,
            command=self._emergency_changed,
            fg_color=T.ACCENT_WARN,
            hover_color="#FFC878",
            text_color=T.FG_SECONDARY,
            font=T.FONT_SMALL,
        )
        self._emergency_check.grid(row=0, column=1, sticky="e", padx=18, pady=(14, 2))

        self._global_slider = ctk.CTkSlider(
            self._global_card,
            from_=FAN_UI_MIN_RPM,
            to=FAN_UI_NORMAL_MAX_RPM,
            command=self._global_slider_moved,
            button_color=T.ACCENT,
            button_hover_color="#7FB3FF",
            progress_color=T.ACCENT,
            fg_color=T.BG_TRACK,
            height=14,
        )
        self._global_slider.set(4200)
        self._global_slider.grid(row=1, column=0, columnspan=2, sticky="ew", padx=18, pady=(10, 6))

        self._global_target_lbl = ctk.CTkLabel(
            self._global_card,
            text="Both target: 4200 RPM",
            text_color=T.FG_SECONDARY,
            font=T.FONT_SMALL,
            anchor="w",
        )
        self._global_target_lbl.grid(row=2, column=0, sticky="w", padx=18, pady=(0, 14))

        self._global_apply_btn = ctk.CTkButton(
            self._global_card,
            text="Apply To Both",
            width=130,
            height=30,
            command=self._apply_global_target,
            fg_color=T.ACCENT,
            hover_color="#7FB3FF",
            text_color=T.FG_PRIMARY,
            corner_radius=10,
            font=(T.FONT_FAMILY, 11, "bold"),
        )
        self._global_apply_btn.grid(row=2, column=1, sticky="e", padx=18, pady=(0, 14))
        self._set_global_enabled(False)

        # Fan curve editor (right, below temperatures)
        self._curve_card = _card(self)
        self._curve_card.grid(row=2, column=1, sticky="ew", padx=(10, 20), pady=(0, 10))
        self._curve_card.grid_columnconfigure(0, weight=1)
        self._curve_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self._curve_card,
            text="Fan Curve",
            font=T.FONT_HEADING,
            text_color=T.FG_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(14, 2))

        self._curve_switch = ctk.CTkSwitch(
            self._curve_card,
            text="Enable Fan Curve",
            variable=self._curve_enabled_var,
            command=self._curve_enabled_changed,
            progress_color=T.ACCENT,
            button_color=T.FG_PRIMARY,
            button_hover_color=T.ACCENT_COOL,
            text_color=T.FG_SECONDARY,
            font=T.FONT_SMALL,
        )
        self._curve_switch.grid(row=0, column=1, sticky="e", padx=18, pady=(14, 2))

        self._curve_entries: list[tuple[ctk.CTkEntry, ctk.CTkEntry]] = []
        for row, (temp, rpm) in enumerate(self._curve_points, start=1):
            temp_entry = ctk.CTkEntry(
                self._curve_card,
                width=80,
                fg_color=T.BG_TRACK,
                border_color=T.BG_CARD_HI,
                text_color=T.FG_PRIMARY,
            )
            temp_entry.insert(0, f"{temp:.0f}")
            temp_entry.grid(row=row, column=0, sticky="ew", padx=(18, 6), pady=4)
            rpm_entry = ctk.CTkEntry(
                self._curve_card,
                width=90,
                fg_color=T.BG_TRACK,
                border_color=T.BG_CARD_HI,
                text_color=T.FG_PRIMARY,
            )
            rpm_entry.insert(0, f"{rpm:.0f}")
            rpm_entry.grid(row=row, column=1, sticky="ew", padx=(6, 18), pady=4)
            self._curve_entries.append((temp_entry, rpm_entry))

        ctk.CTkLabel(
            self._curve_card,
            text="Left: temp C   Right: target RPM. Uses hottest CPU/GPU/package sensor.",
            text_color=T.FG_MUTED,
            font=T.FONT_SMALL,
            anchor="w",
        ).grid(row=5, column=0, columnspan=2, sticky="ew", padx=18, pady=(6, 4))

        self._curve_apply_btn = ctk.CTkButton(
            self._curve_card,
            text="Save Curve",
            command=self._save_curve_from_entries,
            fg_color=T.ACCENT,
            hover_color=T.ACCENT_COOL,
            text_color=T.FG_PRIMARY,
            corner_radius=10,
            height=30,
            font=(T.FONT_FAMILY, 11, "bold"),
        )
        self._curve_apply_btn.grid(row=6, column=1, sticky="e", padx=18, pady=(0, 14))

        self._apple_curve_btn = ctk.CTkButton(
            self._curve_card,
            text="Apple Auto",
            command=self._use_apple_curve,
            fg_color=T.BG_CARD_HI,
            hover_color=T.BG_TRACK,
            text_color=T.FG_PRIMARY,
            corner_radius=10,
            height=30,
            font=(T.FONT_FAMILY, 11, "bold"),
        )
        self._apple_curve_btn.grid(row=6, column=0, sticky="w", padx=18, pady=(0, 14))

        # Footer
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=3, column=0, columnspan=2, sticky="ew", padx=20, pady=(0, 14))
        footer.grid_columnconfigure(0, weight=1)
        self._footer_lbl = ctk.CTkLabel(
            footer,
            text="Tip: switch a fan to Manual to drag the slider. "
                 "Auto returns control to the SMC.",
            font=T.FONT_SMALL, text_color=T.FG_MUTED, anchor="w",
        )
        self._footer_lbl.grid(row=0, column=0, sticky="w")

        self._all_auto_btn = ctk.CTkButton(
            footer, text="All Auto", width=110, height=30,
            command=lambda: self._send_all_auto(),
            fg_color=T.BG_CARD_HI, hover_color=T.BG_TRACK,
            text_color=T.FG_PRIMARY, corner_radius=10,
            font=(T.FONT_FAMILY, 11, "bold"),
        )
        self._all_auto_btn.grid(row=0, column=1, sticky="e", padx=(8, 0))

    # ----- status ------------------------------------------------------

    def _set_status(self, ok: bool, text: str) -> None:
        color = T.ACCENT_GOOD if ok else T.ACCENT_HOT
        self._status_dot.delete("all")
        self._status_dot.create_oval(2, 2, 10, 10, fill=color, outline="")
        self._status_lbl.configure(text=text, text_color=color)

    def _open_settings(self) -> None:
        if self._settings_window and self._settings_window.winfo_exists():
            self._settings_window.lift()
            self._settings_window.focus_force()
            return

        width, height = 440, 430
        win = ctk.CTkToplevel(self)
        self._settings_window = win
        win.overrideredirect(True)
        win.transient(self)
        win.geometry(self._settings_popover_geometry(width, height))
        win.resizable(False, False)
        win.configure(fg_color=T.BG_CARD)
        win.lift()
        win.focus_force()
        win.attributes("-topmost", True)
        win.after(250, lambda: win.attributes("-topmost", False) if win.winfo_exists() else None)
        win.grid_columnconfigure(0, weight=1)
        win.grid_rowconfigure(0, weight=1)
        before_theme = T.active_theme().name
        draft_theme = tk.StringVar(value=T.active_theme().label)
        fan_poll_var = tk.StringVar(value=f"{self._fan_poll_s:g}")
        temp_poll_var = tk.StringVar(value=f"{self._temp_poll_s:g}")

        card = ctk.CTkFrame(win, fg_color=T.BG_CARD, corner_radius=22, border_width=1, border_color=T.BG_CARD_HI)
        card.grid(row=0, column=0, sticky="nsew", padx=0, pady=0)
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(5, weight=1)

        header = ctk.CTkFrame(card, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=20, pady=(18, 6))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="Settings", font=T.FONT_HEADING, text_color=T.FG_PRIMARY).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkButton(
            header,
            text="X",
            command=lambda: cancel(),
            fg_color=T.BG_CARD_HI,
            hover_color=T.BG_TRACK,
            text_color=T.FG_PRIMARY,
            width=34,
            height=30,
            corner_radius=10,
        ).grid(row=0, column=1, sticky="e")
        drag = {"x": 0, "y": 0}

        def start_drag(event) -> None:
            drag["x"] = event.x
            drag["y"] = event.y

        def move_drag(event) -> None:
            win.geometry(f"+{event.x_root - drag['x']}+{event.y_root - drag['y']}")

        header.bind("<Button-1>", start_drag)
        header.bind("<B1-Motion>", move_drag)
        card.bind("<Button-1>", start_drag)
        card.bind("<B1-Motion>", move_drag)

        theme_row = ctk.CTkFrame(card, fg_color="transparent")
        theme_row.grid(row=1, column=0, sticky="ew", padx=20, pady=(6, 16))
        theme_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(theme_row, text="Theme", text_color=T.FG_PRIMARY, font=T.FONT_LABEL).grid(
            row=0, column=0, sticky="w", padx=(0, 14)
        )
        theme_picker = ctk.CTkSegmentedButton(
            theme_row,
            values=T.theme_labels(),
            variable=draft_theme,
            command=lambda label: self._theme_changed(label, persist=False),
            fg_color=T.BG_CARD_HI,
            selected_color=T.ACCENT,
            selected_hover_color=T.ACCENT_COOL,
            unselected_color=T.BG_CARD_HI,
            unselected_hover_color=T.BG_TRACK,
            text_color=T.FG_PRIMARY,
            height=32,
            corner_radius=10,
            font=T.FONT_SMALL,
        )
        theme_picker.grid(row=0, column=1, sticky="ew")

        poll = ctk.CTkFrame(card, fg_color=T.BG_CARD_HI, corner_radius=16)
        poll.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 12))
        poll.grid_columnconfigure(1, weight=1)
        poll.grid_columnconfigure(2, weight=0)

        ctk.CTkLabel(poll, text="Polling", text_color=T.FG_PRIMARY, font=T.FONT_LABEL).grid(
            row=0, column=0, sticky="w", padx=14, pady=(12, 2)
        )
        ctk.CTkLabel(
            poll,
            text="Seconds. Lower is snappier, higher is quieter.",
            text_color=T.FG_MUTED,
            font=T.FONT_SMALL,
        ).grid(row=1, column=0, columnspan=3, sticky="w", padx=14, pady=(0, 8))

        ctk.CTkLabel(poll, text="Fan speed", text_color=T.FG_SECONDARY, font=T.FONT_LABEL).grid(
            row=2, column=0, sticky="w", padx=14, pady=6
        )
        fan_entry = ctk.CTkEntry(
            poll,
            textvariable=fan_poll_var,
            fg_color=T.BG_CARD,
            border_color=T.BG_TRACK,
            text_color=T.FG_PRIMARY,
            width=96,
            height=30,
            corner_radius=9,
        )
        fan_entry.grid(row=2, column=1, sticky="e", padx=(16, 6), pady=6)
        ctk.CTkLabel(poll, text="sec", text_color=T.FG_MUTED, font=T.FONT_SMALL).grid(
            row=2, column=2, sticky="w", padx=(0, 14), pady=6
        )

        ctk.CTkLabel(poll, text="Temperature", text_color=T.FG_SECONDARY, font=T.FONT_LABEL).grid(
            row=3, column=0, sticky="w", padx=14, pady=(6, 12)
        )
        temp_entry = ctk.CTkEntry(
            poll,
            textvariable=temp_poll_var,
            fg_color=T.BG_CARD,
            border_color=T.BG_TRACK,
            text_color=T.FG_PRIMARY,
            width=96,
            height=30,
            corner_radius=9,
        )
        temp_entry.grid(row=3, column=1, sticky="e", padx=(16, 6), pady=(6, 12))
        ctk.CTkLabel(poll, text="sec", text_color=T.FG_MUTED, font=T.FONT_SMALL).grid(
            row=3, column=2, sticky="w", padx=(0, 14), pady=(6, 12)
        )

        ctk.CTkLabel(
            card,
            text="Temps use the same working AppleSMC connection, with a separate timer.",
            text_color=T.FG_MUTED,
            font=T.FONT_SMALL,
            wraplength=390,
            justify="left",
        ).grid(row=3, column=0, sticky="ew", padx=20, pady=(0, 4))

        error_lbl = ctk.CTkLabel(card, text="", text_color=T.ACCENT_HOT, font=T.FONT_SMALL, anchor="w")
        error_lbl.grid(row=4, column=0, sticky="ew", padx=20, pady=(0, 2))

        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.grid(row=6, column=0, sticky="ew", padx=20, pady=(8, 18))
        actions.grid_columnconfigure(0, weight=1)

        def cancel() -> None:
            self._theme_var.set(T.THEMES[before_theme].label)
            self._theme_changed(self._theme_var.get(), persist=False)
            win.destroy()

        def save() -> None:
            try:
                fan_value = float(fan_poll_var.get())
                temp_value = float(temp_poll_var.get())
            except ValueError:
                error_lbl.configure(text="Polling values must be numbers.")
                return
            if not 0.1 <= fan_value <= 30:
                error_lbl.configure(text="Fan polling must be between 0.1 and 30 seconds.")
                return
            if not 0.25 <= temp_value <= 60:
                error_lbl.configure(text="Temperature polling must be between 0.25 and 60 seconds.")
                return
            self._theme_var.set(draft_theme.get())
            self._theme_changed(draft_theme.get(), persist=False)
            self._fan_poll_s = fan_value
            self._temp_poll_s = temp_value
            self._remember_settings()
            win.destroy()

        ctk.CTkButton(
            actions,
            text="Cancel",
            command=cancel,
            fg_color=T.BG_CARD_HI,
            hover_color=T.BG_TRACK,
            text_color=T.FG_PRIMARY,
            corner_radius=10,
            width=100,
            height=32,
        ).grid(row=0, column=1, sticky="e", padx=(8, 0))
        ctk.CTkButton(
            actions,
            text="Apply",
            command=save,
            fg_color=T.ACCENT,
            hover_color=T.ACCENT_COOL,
            text_color=T.FG_PRIMARY,
            corner_radius=10,
            width=100,
            height=32,
        ).grid(row=0, column=2, sticky="e", padx=(8, 0))
        win.bind("<Escape>", lambda _event: cancel())

    def _settings_popover_geometry(self, width: int, height: int) -> str:
        self.update_idletasks()
        x = self._settings_btn.winfo_rootx() + self._settings_btn.winfo_width() - width
        y = self._settings_btn.winfo_rooty() + self._settings_btn.winfo_height() + 10
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        x = max(8, min(x, screen_w - width - 8))
        y = max(8, min(y, screen_h - height - 48))
        return f"{width}x{height}+{x}+{y}"

    def _load_curve_points(self) -> list[tuple[float, float]]:
        raw = self._settings.get("curve_points", DEFAULT_CURVE_POINTS)
        points: list[tuple[float, float]] = []
        try:
            for temp, rpm in raw:
                points.append((float(temp), float(rpm)))
        except Exception:
            points = DEFAULT_CURVE_POINTS.copy()
        return (points or DEFAULT_CURVE_POINTS.copy())[:4]

    def _settings_float(self, key: str, default: float, minimum: float, maximum: float) -> float:
        try:
            value = float(self._settings.get(key, default))
        except (TypeError, ValueError):
            value = default
        return max(minimum, min(value, maximum))

    def _remember_settings(self) -> None:
        self._settings.update(
            theme=T.active_theme().name,
            emergency_override=self._emergency_enabled,
            curve_enabled=self._curve_enabled_var.get(),
            curve_points=self._curve_points,
            fan_poll_s=self._fan_poll_s,
            temp_poll_s=self._temp_poll_s,
        )
        _save_settings(self._settings)

    def _theme_changed(self, label: str, persist: bool = True) -> None:
        T.set_theme(T.theme_name_for_label(label))
        self.configure(fg_color=T.BG_WINDOW)
        self._gradient_strip.configure(bg=T.BG_WINDOW)
        self._gradient_strip.set_colors(T.active_theme().gradient)
        self._status_dot.configure(bg=T.BG_WINDOW)
        self._settings_btn.configure(fg_color=T.BG_CARD_HI, hover_color=T.BG_TRACK, text_color=T.FG_PRIMARY)
        for card in self._fan_cards:
            card.apply_theme()
        for row in self._temp_rows.values():
            row.apply_theme()
        for widget in (self._temps_card, self._global_card, self._curve_card):
            widget.configure(fg_color=T.BG_CARD)
        self._global_slider.configure(
            button_color=T.ACCENT,
            button_hover_color=T.ACCENT_COOL,
            progress_color=T.ACCENT,
            fg_color=T.BG_TRACK,
        )
        self._global_apply_btn.configure(fg_color=T.ACCENT, hover_color=T.ACCENT_COOL)
        self._emergency_check.configure(fg_color=T.ACCENT_WARN, hover_color=T.ACCENT_COOL)
        self._curve_switch.configure(progress_color=T.ACCENT, button_hover_color=T.ACCENT_COOL)
        self._curve_apply_btn.configure(fg_color=T.ACCENT, hover_color=T.ACCENT_COOL)
        self._apple_curve_btn.configure(fg_color=T.BG_CARD_HI, hover_color=T.BG_TRACK, text_color=T.FG_PRIMARY)
        for temp_entry, rpm_entry in self._curve_entries:
            temp_entry.configure(fg_color=T.BG_TRACK, border_color=T.BG_CARD_HI, text_color=T.FG_PRIMARY)
            rpm_entry.configure(fg_color=T.BG_TRACK, border_color=T.BG_CARD_HI, text_color=T.FG_PRIMARY)
        if persist:
            self._remember_settings()

    def _save_curve_from_entries(self) -> None:
        points: list[tuple[float, float]] = []
        ceiling = self._global_ceiling()
        try:
            for temp_entry, rpm_entry in self._curve_entries:
                temp = float(temp_entry.get())
                rpm = max(FAN_UI_MIN_RPM, min(float(rpm_entry.get()), ceiling))
                points.append((temp, rpm))
        except ValueError:
            self._set_status(False, "Curve has invalid numbers")
            return
        self._curve_points = sorted(points)
        self._curve_apply_btn.configure(text="Saved")
        self._remember_settings()

    def _curve_enabled_changed(self) -> None:
        self._curve_enabled = self._curve_enabled_var.get()
        if self._curve_enabled:
            self._save_curve_from_entries()
            self._show_cards_auto()
            self._set_status(True, "Connected: AppleSMC device")
            self._footer_lbl.configure(text="Custom curve is active. Fan cards show Auto because the curve is controlling targets.")
        else:
            self._use_apple_curve()
        self._remember_settings()

    def _show_cards_auto(self) -> None:
        for card in self._fan_cards:
            card.show_auto_state()

    def _use_apple_curve(self) -> None:
        self._curve_enabled = False
        self._curve_enabled_var.set(False)
        self._curve_last_target = 0.0
        self._show_cards_auto()
        self._global_apply_btn.configure(text="Apply To Both", fg_color=T.ACCENT, hover_color=T.ACCENT_COOL)
        for i in range(self._fan_count):
            self._cmd_queue.put(("mode", i, False))
        self._footer_lbl.configure(text="Apple automatic fan curve is active. Move a manual slider to take control again.")
        self._remember_settings()

    # ----- global controls --------------------------------------------

    def _global_ceiling(self) -> float:
        return FAN_UI_EMERGENCY_MAX_RPM if self._emergency_enabled else FAN_UI_NORMAL_MAX_RPM

    def _set_global_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self._global_slider.configure(state=state)
        self._global_apply_btn.configure(state=state)
        self._emergency_check.configure(state=state)

    def _global_slider_moved(self, value: float) -> None:
        if self._global_syncing:
            return
        rpm = float(value)
        self._global_target_lbl.configure(text=f"Both target: {rpm:.0f} RPM")
        self._global_apply_btn.configure(
            text="Apply To Both",
            fg_color=T.ACCENT_WARN,
            hover_color="#FFC878",
        )

    def _apply_global_target(self) -> None:
        if self._curve_enabled:
            self._curve_enabled = False
            self._curve_enabled_var.set(False)
            self._curve_last_target = 0.0
            self._remember_settings()
        rpm = max(FAN_UI_MIN_RPM, min(float(self._global_slider.get()), self._global_ceiling()))
        self._global_target_lbl.configure(text=f"Both target: {rpm:.0f} RPM")
        self._global_apply_btn.configure(
            text="Applied",
            fg_color=T.ACCENT,
            hover_color="#7FB3FF",
        )
        for card in self._fan_cards[:self._fan_count]:
            card.apply_external_target(rpm)
        for i in range(self._fan_count):
            self._cmd_queue.put(("target", i, rpm))

    def _emergency_changed(self) -> None:
        self._emergency_enabled = self._emergency_var.get()
        ceiling = self._global_ceiling()
        if float(self._global_slider.get()) > ceiling:
            self._global_syncing = True
            try:
                self._global_slider.set(ceiling)
            finally:
                self._global_syncing = False
            self._global_target_lbl.configure(text=f"Both target: {ceiling:.0f} RPM")
        self._global_slider.configure(to=ceiling)
        for card in self._fan_cards:
            card.set_emergency_override(self._emergency_enabled)
        self._remember_settings()

    # ----- fan cards ---------------------------------------------------

    def _ensure_fan_cards(self, n: int) -> None:
        while len(self._fan_cards) < n:
            idx = len(self._fan_cards)
            card = FanCard(
                self._fans_holder,
                index=idx,
                on_mode_change=self._enqueue_mode_change,
                on_target_change=self._enqueue_target_change,
            )
            card.set_emergency_override(self._emergency_enabled)
            r, c = divmod(idx, 2)
            card.grid(row=r, column=c, sticky="nsew", padx=8, pady=8)
            self._fans_holder.grid_rowconfigure(r, weight=1)
            self._fan_cards.append(card)
        for extra in self._fan_cards[n:]:
            extra.grid_forget()

    def _ensure_temp_rows(self, keys: list[tuple[str, str]]) -> None:
        wanted = {k for k, _ in keys}
        for k in list(self._temp_rows):
            if k not in wanted:
                self._temp_rows[k].destroy()
                del self._temp_rows[k]
        for i, (key, label) in enumerate(keys):
            if key not in self._temp_rows:
                row = TempRow(self._temp_holder, label=label, key=key)
                row.grid(row=i, column=0, sticky="ew", padx=8, pady=6)
                self._temp_rows[key] = row
            else:
                self._temp_rows[key].grid_configure(row=i)

    # ----- commands from UI -> worker ---------------------------------

    def _enqueue_mode_change(self, idx: int, forced: bool) -> None:
        if forced and self._curve_enabled:
            self._curve_enabled = False
            self._curve_enabled_var.set(False)
            self._curve_last_target = 0.0
            self._footer_lbl.configure(text="Manual fan control active. Custom curve is paused.")
            self._remember_settings()
        self._cmd_queue.put(("mode", idx, forced))

    def _enqueue_target_change(self, idx: int, rpm: float) -> None:
        if self._curve_enabled:
            self._curve_enabled = False
            self._curve_enabled_var.set(False)
            self._curve_last_target = 0.0
            self._footer_lbl.configure(text="Manual fan control active. Custom curve is paused.")
            self._remember_settings()
        self._cmd_queue.put(("target", idx, rpm))

    def _send_all_auto(self) -> None:
        self._use_apple_curve()

    # ----- worker thread ----------------------------------------------

    def _start_workers(self) -> None:
        self._worker = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker.start()

    def _worker_loop(self) -> None:
        # Connect
        try:
            self._smc = SMC()
            self._smc.open()
            self._connected = True
            self._fan_count = self._smc.fan_count()
            if self._fan_count == 0:
                self._probe_report = self._smc.fan_probe_report()
            self.after(0, lambda: self._on_connected())
            self._temp_keys = self._smc.discover_temps()
            self.after(0, lambda: self._on_temps_discovered())

        except SMCError as e:
            msg = str(e)
            self.after(0, lambda: self._on_connect_failed(msg))
            return

        next_poll = 0.0
        next_temp_poll = 0.0
        while not self._stop.is_set():
            now = time.monotonic()

            # Drain command queue first so user actions feel snappy.
            try:
                while True:
                    cmd = self._cmd_queue.get_nowait()
                    self._handle_command(cmd)
            except Empty:
                pass

            if now >= next_poll:
                self._poll_once()
                next_poll = now + self._fan_poll_s
            if now >= next_temp_poll:
                self._poll_temps_once()
                next_temp_poll = now + self._temp_poll_s

            time.sleep(0.05)

    def _poll_temps_once(self) -> None:
        if not self._smc or not self._temp_keys:
            return
        temps: dict[str, float | None] = {}
        for key, _label in self._temp_keys:
            try:
                v = self._smc.read(key)
                temps[key] = float(v) if isinstance(v, (int, float)) else None
            except SMCError:
                temps[key] = None
        self._latest_temps = temps
        self.after(0, lambda snapshot=temps: self._apply_temps(snapshot))

    def _handle_command(self, cmd: tuple) -> None:
        if not self._smc:
            return
        try:
            if cmd[0] == "mode":
                _, idx, forced = cmd
                self._smc.set_fan_mode(idx, forced)
            elif cmd[0] == "target":
                _, idx, rpm = cmd
                # Setting a target implies forced mode; ensure it's on.
                self._smc.set_fan_mode(idx, True)
                self._smc.set_fan_target(idx, rpm)
        except SMCError as e:
            self.after(0, lambda: self._set_status(False, f"Write failed: {e}"))

    def _poll_once(self) -> None:
        if not self._smc:
            return
        try:
            fans = [self._smc.fan_info(i) for i in range(self._fan_count)]
            temps = dict(self._latest_temps)
            if self._curve_enabled:
                self._apply_curve_control(temps)
                for info in fans:
                    info["ui_auto"] = True
            self.after(0, lambda: self._apply_snapshot(fans))
        except SMCError as e:
            self.after(0, lambda: self._set_status(False, f"Read failed: {e}"))

    def _apply_curve_control(self, temps: dict[str, float | None]) -> None:
        if not self._smc:
            return
        valid = [
            temp
            for key, temp in temps.items()
            if key.startswith(CURVE_TEMP_PREFIXES) and isinstance(temp, (int, float))
        ]
        if not valid:
            return
        hottest = max(valid)
        ceiling = FAN_UI_EMERGENCY_MAX_RPM if self._emergency_enabled else FAN_UI_NORMAL_MAX_RPM
        rpm = max(FAN_UI_MIN_RPM, min(_interpolate_curve(self._curve_points, hottest), ceiling))
        if abs(rpm - self._curve_last_target) < 75:
            return
        self._curve_last_target = rpm
        for idx in range(self._fan_count):
            self._smc.set_fan_mode(idx, True)
            self._smc.set_fan_target(idx, rpm)
        self.after(
            0,
            lambda: self._footer_lbl.configure(
                text=f"Custom curve active: hottest {hottest:.0f} C -> {rpm:.0f} RPM."
            ),
        )

    # ----- UI thread updates ------------------------------------------

    def _on_connected(self) -> None:
        backend = self._smc.backend if self._smc else "SMC"
        self._set_status(True, f"Connected: {backend}")
        self._ensure_fan_cards(self._fan_count)
        self._ensure_temp_rows(self._temp_keys)
        self._set_global_enabled(self._fan_count > 0)
        self._emergency_changed()
        if self._fan_count == 0:
            backend = self._smc.backend if self._smc else "SMC"
            self._footer_lbl.configure(
                text=f"Connected through {backend}, but no fan keys were detected. "
                     "Showing direct SMC fan-key probe results below."
            )
            self._show_probe_report()

    def _on_temps_discovered(self) -> None:
        self._ensure_temp_rows(self._temp_keys)

    def _show_probe_report(self) -> None:
        for child in self._fans_holder.winfo_children():
            child.destroy()
        card = _card(self._fans_holder)
        card.grid(row=0, column=0, columnspan=2, sticky="nsew", padx=8, pady=8)
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Fan Key Probe",
            font=T.FONT_HEADING,
            text_color=T.FG_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=20, pady=(18, 4))

        ctk.CTkLabel(
            card,
            text="Connected to the SMC, but standard fan detection returned zero. "
                 "These are the raw fan keys the app read.",
            font=T.FONT_SMALL,
            text_color=T.FG_MUTED,
            wraplength=640,
            justify="left",
            anchor="w",
        ).grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 12))

        lines = []
        for row in self._probe_report:
            lines.append(
                f"{row['key']:>4}  {row['type']:<4}  raw={row['raw']:<8}  value={row['value']}"
            )
        text = "\n".join(lines) if lines else "No probe data."
        ctk.CTkLabel(
            card,
            text=text,
            font=("Consolas", 11),
            text_color=T.FG_SECONDARY,
            justify="left",
            anchor="w",
        ).grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 18))

    def _on_connect_failed(self, msg: str) -> None:
        self._set_status(False, "Disconnected")
        self._set_global_enabled(False)
        # Replace fans area with a helpful error card.
        for child in self._fans_holder.winfo_children():
            child.destroy()
        err_card = _card(self._fans_holder)
        err_card.grid(row=0, column=0, columnspan=2, sticky="nsew", padx=8, pady=8)
        err_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            err_card, text="Couldn't connect to AppleSMC",
            font=T.FONT_HEADING, text_color=T.ACCENT_HOT, anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=20, pady=(20, 6))

        ctk.CTkLabel(
            err_card, text=msg, wraplength=440, justify="left",
            text_color=T.FG_SECONDARY, font=T.FONT_LABEL, anchor="w",
        ).grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 6))

        ctk.CTkLabel(
            err_card,
            text=(
                "Checklist:\n"
                "  •  You're running on Boot Camp Windows on a Mac.\n"
                "  •  This app is launched as Administrator.\n"
                "  •  A working SMC driver is installed. On newer/T2 Macs, "
                "legacy raw ports may be blocked, so a signed AppleSMC-style "
                "kernel driver is required."
            ),
            wraplength=440, justify="left",
            text_color=T.FG_MUTED, font=T.FONT_SMALL, anchor="w",
        ).grid(row=2, column=0, sticky="ew", padx=20, pady=(8, 20))

    def _apply_snapshot(self, fans: list[dict]) -> None:
        backend = self._smc.backend if self._smc else "SMC"
        self._set_status(True, f"Connected: {backend}")
        for i, info in enumerate(fans):
            if i < len(self._fan_cards):
                self._fan_cards[i].update_data(info)

    def _apply_temps(self, temps: dict[str, float | None]) -> None:
        for key, row in self._temp_rows.items():
            row.set_temp(temps.get(key))

    # ----- shutdown ----------------------------------------------------

    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._stop.set()
        if self._settings_window and self._settings_window.winfo_exists():
            try:
                self._settings_window.destroy()
            except Exception:
                pass

        smc = self._smc
        self._smc = None

        def cleanup() -> None:
            try:
                if smc:
                    smc.close()
            except Exception:
                pass

        threading.Thread(target=cleanup, daemon=True).start()
        timer = threading.Timer(1.5, lambda: os._exit(0))
        timer.daemon = True
        timer.start()
        self.quit()
        self.destroy()


def main() -> None:
    app = FanControlApp()
    app.mainloop()
