"""Open pictures with only the decoders VODForge needs."""

from __future__ import annotations

from pathlib import Path
from typing import IO

from PIL import Image

# Pillow 13.0.0 and earlier bundle OpenJPEG 2.5.4, which can write past its memory
# on a crafted JPEG 2000 picture (GHSA-78g4-xqwv-q3g8). Thumbnails come from the
# internet, so formats that no source or file picker offers are never decoded.
_WANTED = ("JPEG", "MPO", "PNG", "WEBP", "GIF", "BMP", "AVIF")


def open_image(
    source: Path | IO[bytes], formats: tuple[str, ...] = _WANTED
) -> Image.Image:
    """`Image.open` for pictures that came from the internet or the user."""
    Image.init()
    return Image.open(source, formats=[name for name in formats if name in Image.OPEN])
