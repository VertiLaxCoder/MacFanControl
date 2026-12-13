"""Visual constants and selectable palettes for the Fan Control UI."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    name: str
    label: str
    bg_window: str
    bg_card: str
    bg_card_hi: str
    bg_track: str
    fg_primary: str
    fg_secondary: str
    fg_muted: str
    accent: str
    accent_hot: str
    accent_warn: str
    accent_good: str
    accent_cool: str
    ring_bg: str
    gradient: tuple[str, str, str]


THEMES: dict[str, Palette] = {
    "midnight": Palette(
        name="midnight",
        label="Midnight",
        bg_window="#0E0F13",
        bg_card="#171922",
        bg_card_hi="#1F2230",
        bg_track="#262A38",
        fg_primary="#F2F4FA",
        fg_secondary="#8C92A8",
        fg_muted="#5A607A",
        accent="#5EA0FF",
        accent_hot="#FF6B6B",
        accent_warn="#FFB454",
        accent_good="#5CD9A8",
        accent_cool="#7FD8FF",
        ring_bg="#23263a",
        gradient=("#5EA0FF", "#7FD8FF", "#5CD9A8"),
    ),
    "aurora": Palette(
        name="aurora",
        label="Pink Purple Blue",
        bg_window="#100D18",
        bg_card="#191426",
        bg_card_hi="#241B36",
        bg_track="#302545",
        fg_primary="#FFF6FF",
        fg_secondary="#BCA8D9",
        fg_muted="#735F92",
        accent="#A78BFA",
        accent_hot="#FF5DAE",
        accent_warn="#FF9ACD",
        accent_good="#67E8F9",
        accent_cool="#60A5FA",
        ring_bg="#30264A",
        gradient=("#FF4FD8", "#8B5CF6", "#38BDF8"),
    ),
    "inferno": Palette(
        name="inferno",
        label="Performance",
        bg_window="#120D0B",
        bg_card="#1C1411",
        bg_card_hi="#2A1B15",
        bg_track="#38251B",
        fg_primary="#FFF6EE",
        fg_secondary="#D0A58F",
        fg_muted="#7E5E4B",
        accent="#FF7A3D",
        accent_hot="#FF4D4D",
        accent_warn="#FFB23F",
        accent_good="#7DFF9A",
        accent_cool="#FFD166",
        ring_bg="#3B2A24",
        gradient=("#FF3D66", "#FF7A3D", "#FFD166"),
    ),
}

_active = THEMES["midnight"]


def set_theme(name: str) -> Palette:
    """Activate a named palette and refresh legacy module constants."""
    global _active
    _active = THEMES.get(name, THEMES["midnight"])
    _sync_constants()
    return _active


def active_theme() -> Palette:
    return _active


def theme_labels() -> list[str]:
    return [theme.label for theme in THEMES.values()]


def theme_name_for_label(label: str) -> str:
    for name, theme in THEMES.items():
        if theme.label == label:
            return name
    return "midnight"


def _sync_constants() -> None:
    globals().update(
        BG_WINDOW=_active.bg_window,
        BG_CARD=_active.bg_card,
        BG_CARD_HI=_active.bg_card_hi,
        BG_TRACK=_active.bg_track,
        FG_PRIMARY=_active.fg_primary,
        FG_SECONDARY=_active.fg_secondary,
        FG_MUTED=_active.fg_muted,
        ACCENT=_active.accent,
        ACCENT_HOT=_active.accent_hot,
        ACCENT_WARN=_active.accent_warn,
        ACCENT_GOOD=_active.accent_good,
        ACCENT_COOL=_active.accent_cool,
        RING_BG=_active.ring_bg,
    )

_sync_constants()

# Fonts
FONT_FAMILY     = "Segoe UI"
FONT_FAMILY_NUM = "Segoe UI Variable Display"  # falls back to Segoe UI if absent

FONT_TITLE   = (FONT_FAMILY, 22, "bold")
FONT_HEADING = (FONT_FAMILY, 14, "bold")
FONT_LABEL   = (FONT_FAMILY, 11)
FONT_SMALL   = (FONT_FAMILY, 10)
FONT_BIG_NUM = (FONT_FAMILY_NUM, 32, "bold")
FONT_MED_NUM = (FONT_FAMILY_NUM, 20, "bold")

# Sizes
CARD_RADIUS = 16
PAD         = 14


def temp_color(c: float) -> str:
    """Map a temperature in °C to a status color."""
    if c < 50:
        return ACCENT_GOOD
    if c < 70:
        return ACCENT_COOL
    if c < 85:
        return ACCENT_WARN
    return ACCENT_HOT


def rpm_color(rpm: float, mx: float) -> str:
    """Map an RPM ratio to a status color."""
    if mx <= 0:
        return ACCENT
    r = rpm / mx
    if r < 0.4:
        return ACCENT_GOOD
    if r < 0.7:
        return ACCENT_COOL
    if r < 0.9:
        return ACCENT_WARN
    return ACCENT_HOT
