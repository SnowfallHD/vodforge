"""Shared action-button metrics; rendering adapters keep native input ownership."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ButtonSize = Literal["default", "compact", "inline"]


@dataclass(frozen=True)
class ButtonMetrics:
    height: int
    font_pixels: int
    horizontal_padding: int = 16
    icon_pixels: int = 18


BUTTON_METRICS: dict[ButtonSize, ButtonMetrics] = {
    "default": ButtonMetrics(height=44, font_pixels=15),
    "compact": ButtonMetrics(height=40, font_pixels=14),
    "inline": ButtonMetrics(height=32, font_pixels=14),
}
