from __future__ import annotations

import colorsys
import re
from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from .platform_services import platform_font_families


def _light_ink(hue: float, saturation: float) -> str:
    """Keep the seed hue, including yellow and green, legible on tinted paper."""
    # Aim for a rich midtone, lowering only its lightness as needed. Leave
    # room for the darkest photograph at 15% opacity and for pressed controls.
    low, high = 0.0, 0.43
    for _ in range(8):
        lightness = (low + high) / 2
        rgb = colorsys.hls_to_rgb(hue, lightness, saturation)
        luminance = sum(
            weight * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
            for weight, c in zip((0.2126, 0.7152, 0.0722), rgb, strict=True)
        )
        if luminance > 0.068:
            high = lightness
        else:
            low = lightness
    return "#" + "".join(
        f"{round(c * 255):02x}" for c in colorsys.hls_to_rgb(hue, low, saturation)
    )


def _matte_palette(seed: str, *, light: bool = False) -> dict[str, str]:
    """Monochrome materials with a separate, restrained foreground palette."""
    rgb = tuple(int(seed[i : i + 2], 16) / 255 for i in (1, 3, 5))
    hue, _light, saturation = colorsys.rgb_to_hls(*rgb)
    saturation = min(0.55, saturation * 1.25)

    def tone(light: float, chroma: float = 1.0) -> str:
        channels = colorsys.hls_to_rgb(hue, light, saturation * chroma)
        return "#" + "".join(f"{round(c * 255):02x}" for c in channels)

    # The transport always sits on darkened video, even on a light page.
    media = {"media_track": tone(0.26, 0.35), "media_accent": tone(0.785, 1.45)}
    if light:
        ink = _light_ink(hue, saturation * 1.52)
        return {
            **media,
            # Cards and controls are near-white on a deeper page, so each one
            # reads as a separate surface without relying on its outline.
            "bg": tone(0.905, 0.50),
            "panel": tone(0.950, 0.45),
            "surface": tone(0.993, 0.34),
            "surface_2": tone(0.982, 0.40),
            "focus_surface": tone(0.978, 0.7),
            "text": tone(0.135, 0.45),
            "wordmark": tone(0.135, 0.45),
            "muted": tone(0.262, 0.31),
            "subtle": tone(0.38, 0.32),
            "accent": ink,
            "control_tint": tone(0.545, 0.80),
            "accent_dark": tone(0.86, 0.84),
            "accent_surface": tone(0.865, 0.85),
            "action": ink,
            "icon": ink,
            "primary_text": "#ffffff",
            "selection": "#5936a1",
            "progress": "#5936a1",
            "success": "#0c5238",
            "warning": "#733800",
            "danger": "#941a33",
            "border": tone(0.68, 0.36),
            "focus": tone(0.38, 0.72),
            "on_accent": tone(0.13, 0.48),
        }

    return {
        **media,
        "bg": tone(0.085, 0.32),
        "panel": tone(0.115, 0.30),
        "surface": tone(0.14, 0.27),
        "surface_2": tone(0.185, 0.26),
        "focus_surface": tone(0.11, 0.40),
        "text": tone(0.96, 0.32),
        "wordmark": "#ffffff",
        "muted": tone(0.745, 0.25),
        "subtle": tone(0.59, 0.26),
        "accent": tone(0.785, 1.45),
        "control_tint": tone(0.785, 1.45),
        "accent_dark": tone(0.22, 0.50),
        "accent_surface": tone(0.235, 0.54),
        "action": tone(0.785, 1.45),
        "icon": tone(0.785, 1.45),
        "primary_text": tone(0.085, 0.53),
        "selection": "#bda0ff",
        "progress": "#bda0ff",
        "success": "#93d9b2",
        "warning": "#f2c078",
        "danger": "#ffadb7",
        "border": tone(0.26, 0.35),
        "focus": tone(0.84, 1.2),
        "on_accent": tone(0.98, 0.30),
    }


_THEME_SEEDS = {
    "Violet": "#a895c9",
    "Cobalt": "#8ca8ca",
    "Jade": "#94b7a3",
    "Ember": "#c2a38b",
    "Rose": "#c49bab",
}

MATERIAL_ROLES: Final = (
    "bg",
    "panel",
    "surface",
    "surface_2",
    "focus_surface",
    "accent",
    "control_tint",
    "accent_dark",
    "accent_surface",
    "border",
)

FOREGROUND_ROLES: Final = (
    "action",
    "icon",
    "selection",
    "progress",
    "success",
    "warning",
    "danger",
)

THEME_PRESETS: Final = MappingProxyType(
    {name: _matte_palette(seed) for name, seed in _THEME_SEEDS.items()}
)

_BASE_THEME: Final[dict[str, str]] = dict(THEME_PRESETS["Violet"])

THEME_MOTIFS: Final = MappingProxyType(
    {
        "Violet": "smoke",
        "Cobalt": "splatter",
        "Jade": "blossoms",
        "Ember": "splatter",
        "Rose": "blossoms",
        "Custom accent": "smoke",
    }
)

ARTWORK_CHOICES: Final = MappingProxyType(
    {
        "theme": "Match theme",
        "solid": "Solid color",
        "smoke": "Smoke",
        "splatter": "Splatter",
        "blossoms": "Blossoms",
        "custom": "My image",
    }
)

DEFAULT_CUSTOM_ACCENT: Final = "#7170ff"

_active_theme_name = "Violet"


def light_palette_active() -> bool:
    """Light pages need firmer edges and shadows than dark ones."""
    return int(THEME["bg"][1:3], 16) > 127


def theme_motif() -> str:
    return THEME_MOTIFS[_active_theme_name]


CUSTOM_THEME_NAME: Final = "Custom accent"

THEME_NAMES: Final[tuple[str, ...]] = (*THEME_PRESETS, CUSTOM_THEME_NAME)

DEFAULT_THEME_NAME: Final = "Violet"


@dataclass(frozen=True, slots=True)
class ThemeSelection:
    name: str
    custom_accent: str
    light: bool = False


ThemePaletteSnapshot = tuple[tuple[str, str], ...]


def theme_palette_snapshot() -> ThemePaletteSnapshot:
    """Return the shared palette as an immutable render-comparison value."""

    return tuple(sorted((*THEME.items(), ("@motif", theme_motif()))))


class ThemeRenderOwner:
    """Own live theme change detection and the single render decision."""

    def __init__(
        self,
        render: Callable[[ThemePaletteSnapshot, ThemePaletteSnapshot], None],
    ) -> None:
        self._render = render
        self._committed = theme_palette_snapshot()

    def request(
        self, name: object, custom_accent: object, *, light: bool = False
    ) -> bool:
        """Apply and render a changed palette; make repeated requests a no-op."""

        if str(name or "").strip() == CUSTOM_THEME_NAME and not re.fullmatch(
            r"#[0-9a-fA-F]{6}", str(custom_accent or "").strip()
        ):
            return False
        apply_theme_selection(name, custom_accent, light=light)
        incoming = theme_palette_snapshot()
        if incoming == self._committed:
            return False
        previous = self._committed
        self._committed = incoming
        self._render(previous, incoming)
        return True


def normalize_hex_color(value: object, fallback: str = "#796aff") -> str:
    text = str(value or "").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        return fallback
    return text.lower()


def preview_palette(name: str, accent: str, *, light: bool = False) -> dict[str, str]:
    """Preview the same readable tones as a live theme without changing it."""
    if name == CUSTOM_THEME_NAME:
        return _matte_palette(normalize_hex_color(accent), light=light)
    if light:
        return _matte_palette(
            _THEME_SEEDS.get(name, _THEME_SEEDS[DEFAULT_THEME_NAME]), light=True
        )
    return dict(THEME_PRESETS.get(name, _BASE_THEME))


def apply_theme_selection(
    name: object, custom_accent: object = "#796aff", *, light: bool = False
) -> ThemeSelection:
    """Apply one validated startup palette to the shared widget color contract."""

    global _active_theme_name
    selected = str(name or DEFAULT_THEME_NAME).strip()
    if selected not in THEME_NAMES:
        selected = DEFAULT_THEME_NAME
    accent = normalize_hex_color(custom_accent)
    palette = preview_palette(selected, accent, light=light)
    _active_theme_name = selected
    THEME.clear()
    THEME.update(palette)
    return ThemeSelection(selected, accent, light)


THEME: Final[dict[str, str]] = dict(_BASE_THEME)

FONT_UI_FAMILY, FONT_MONO_FAMILY = platform_font_families()

FONT_UI = (FONT_UI_FAMILY, 11)

FONT_UI_SMALL = (FONT_UI_FAMILY, 10)

FONT_UI_EMPHASIS_FAMILY = (
    "Helvetica Neue Medium"
    if FONT_UI_FAMILY == "Helvetica Neue"
    else "Segoe UI Semibold"
    if FONT_UI_FAMILY == "Segoe UI"
    else FONT_UI_FAMILY
)

FONT_UI_MEDIUM = (FONT_UI_EMPHASIS_FAMILY, 11, "normal")

FONT_UI_SMALL_MEDIUM = (FONT_UI_EMPHASIS_FAMILY, 10, "normal")

FONT_TITLE = (FONT_UI_FAMILY, 22, "bold")

FONT_MONO = (FONT_MONO_FAMILY, 9)
