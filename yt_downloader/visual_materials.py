"""Shared static matte artwork sized once for the display, then moved on resize."""

from __future__ import annotations

import io
import stat
import sys
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageOps

from .safe_output import is_symlink_or_reparse


def has_background_copy(path: Path) -> bool:
    """Only use VODForge's bounded local copy, never a link or device."""
    try:
        info = path.lstat()
    except OSError:
        return False
    return (
        stat.S_ISREG(info.st_mode)
        and not is_symlink_or_reparse(info)
        and 0 < info.st_size <= 10 * 1024 * 1024
    )


def background_copy(path: Path) -> bytes:
    """Decode off the UI thread. Retain pixels, not a path or photo metadata."""
    from .local_audio_video import load_local_still_image

    if not path.is_file():
        raise ValueError("Choose an image file.")
    with load_local_still_image(
        path, formats=("JPEG", "PNG", "WEBP"), preserve_alpha=True
    ) as image:
        image.thumbnail((1920, 1200), Image.Resampling.LANCZOS)
        image.info.clear()
        with io.BytesIO() as output:
            image.save(output, format="PNG", compress_level=2)
            return output.getvalue()


def material_asset(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / "assets" / "materials" / (name + "-v2" + ".png")


@lru_cache(maxsize=8)
def backdrop_pixels(
    motif: str,
    background: str,
    tint: str,
    size: tuple[int, int] = (1200, 800),
) -> Image.Image:
    """Cache one full composition, with readable quiet zones and soft edges."""
    with Image.open(material_asset(motif)) as source:
        mask = ImageOps.fit(source.convert("L"), size, Image.Resampling.LANCZOS)
    # Full-height composition rather than a decorative heading strip. The
    # source's quiet left zone protects content hierarchy; edge fades eliminate
    # hard bitmap boundaries. Raster work occurs on first use, theme changes,
    # or when a window actually outgrows the display-sized shared image.
    fade = Image.new("L", (1, mask.height))
    fade.putdata(
        [
            round(255 * min(1, y / 90, (mask.height - 1 - y) / 90))
            for y in range(mask.height)
        ]
    )
    mask = ImageChops.multiply(mask, fade.resize(mask.size)).point(
        lambda n: round(n * 0.15)
    )
    return Image.composite(
        Image.new("RGB", mask.size, tint), Image.new("RGB", mask.size, background), mask
    )
