"""Extract approved raster artwork and export icons. Never redraw the logo."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from PIL import (
    Image,
    ImageChops,
    ImageDraw,
    ImageFilter,
    ImageFont,
    ImageOps,
)

ROOT = Path(__file__).resolve().parents[1]
APPROVED_SHA = "4ea899554339f84c07366c2aa511b03fc96a077aab199a66c4779f50cd595c7f"
TAGLINE = "Your media. Your way."


def name_alpha(image: Image.Image) -> Image.Image:
    return image.convert("L").point(
        lambda n: 0 if n <= 118 else 255 if n >= 175 else round((n - 118) * 255 / 57)
    )


# The area around the seam between the V and F, in the 468x410 mark crop.
SEAM = ((270, 95), (330, 95), (330, 150), (230, 395), (140, 395), (200, 255))
DETAIL = 8


def mark_signal(image: Image.Image) -> Image.Image:
    """Violet tint relative to brightness, so dark shadow counts as the mark.

    Absolute color strength fades to nothing in the shadow. That once left it
    partly transparent, and light pages showed through as specks and rough edges.
    """
    pixels = image.filter(ImageFilter.GaussianBlur(0.5)).tobytes()
    signal = bytearray()
    for index in range(0, len(pixels), 3):
        red, green, blue = pixels[index : index + 3]
        high = max(red, green, blue)
        tint = round(561 * (blue - green) / (high + 6))
        signal.append(max(0, min(255, max(tint, (high - 60) * 5))))
    return Image.frombytes("L", image.size, bytes(signal))


def _smooth(mask: Image.Image, radius: float) -> Image.Image:
    return mask.filter(ImageFilter.GaussianBlur(DETAIL * radius)).point(
        lambda n: 255 if n > 127 else 0
    )


def _spread(mask: Image.Image, steps: int, *, grow: bool) -> Image.Image:
    """Grow or shrink with a nearly round brush, one pixel per step."""
    pick = ImageChops.lighter if grow else ImageChops.darker
    square = ImageFilter.MaxFilter(3) if grow else ImageFilter.MinFilter(3)
    for step in range(steps):
        if step % 10 < 4:
            mask = mask.filter(square)
        else:
            across = pick(ImageChops.offset(mask, 1, 0), ImageChops.offset(mask, -1, 0))
            down = pick(ImageChops.offset(mask, 0, 1), ImageChops.offset(mask, 0, -1))
            mask = pick(mask, pick(across, down))
    return mask


def mark_alpha(
    source: Image.Image,
    box: tuple[int, int, int, int],
    scale: float = 1.0,
    origin: tuple[float, float] = (0, 0),
) -> Image.Image:
    """Trace the mark at high resolution and return smooth edges at native size.

    Only transparency is computed here. Visible pixels stay as approved.
    """
    pad = 12
    region = source.crop((box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad))
    signal = mark_signal(region)
    size = (signal.width * DETAIL, signal.height * DETAIL)
    traced = signal.resize(size, Image.Resampling.BICUBIC).filter(
        ImageFilter.GaussianBlur(DETAIL * 0.7)
    )
    traced = _smooth(traced.point(lambda n: 255 if n > 122 else 0), 1.5 * scale)
    # Fill only the narrow seam, where the letters nearly touch.
    steps = round(DETAIL * 2.3 * scale)
    closed = _spread(_spread(traced, steps, grow=True), steps, grow=False)
    seam = Image.new("L", size)
    ImageDraw.Draw(seam).polygon(
        [
            (
                (pad + origin[0] + x * scale) * DETAIL,
                (pad + origin[1] + y * scale) * DETAIL,
            )
            for x, y in SEAM
        ],
        fill=255,
    )
    traced = ImageChops.lighter(traced, ImageChops.multiply(closed, seam))
    alpha = _smooth(traced, 1.5 * scale).resize(signal.size, Image.Resampling.BOX)
    return alpha.crop((pad, pad, signal.width - pad, signal.height - pad))


def light_page_mark(mark: Image.Image) -> Image.Image:
    """The approved mark with a thin dark edge for light pages.

    Its pale faces nearly match a light page, so the edge defines them. The
    shape and face colors stay as approved.
    """
    # Pad first, so the faces that touch the crop also receive an edge.
    pad = 20
    inside = Image.new("L", (mark.width + 2 * pad, mark.height + 2 * pad))
    inside.paste(
        mark.getchannel("A").point(lambda n: 255 if n > 110 else 0), (pad, pad)
    )
    for _ in range(7):
        inside = inside.filter(ImageFilter.MinFilter(3))
    inside = inside.filter(ImageFilter.GaussianBlur(1.5)).crop(
        (pad, pad, pad + mark.width, pad + mark.height)
    )
    edge = Image.new("RGB", mark.size, (44, 32, 78))
    result = Image.composite(mark.convert("RGB"), edge, inside)
    result.putalpha(mark.getchannel("A"))
    return result


def export(site: Path | None, font_path: Path) -> dict:
    source = ROOT / "assets/brand-sources/original/approved-vf-matte-logo.png"
    assert hashlib.sha256(source.read_bytes()).hexdigest() == APPROVED_SHA, (
        "Unapproved source artwork"
    )
    brand = ROOT / "assets/brand"
    brand.mkdir(exist_ok=True)
    with Image.open(source) as original:
        image = original.convert("RGB")
    tile = image.crop((100, 176, 688, 764)).convert("RGBA")
    mask = Image.new("L", (2352, 2352))
    ImageDraw.Draw(mask).rounded_rectangle((8, 4, 2336, 2336), radius=472, fill=255)
    tile.putalpha(mask.resize(tile.size, Image.Resampling.LANCZOS))
    tile.save(brand / "approved-app-tile-source.png")
    mark = image.crop((165, 297, 633, 707)).convert("RGBA")
    mark.putalpha(mark_alpha(image, (165, 297, 633, 707)))
    mark.save(brand / "vf-mark.png")
    light_page_mark(mark).save(brand / "vf-mark-light.png")
    name = image.crop((987, 415, 1476, 523)).convert("RGBA")
    name.putalpha(name_alpha(name))
    name.save(brand / "vf-name.png")
    wordmark = image.crop((758, 375, 1480, 580)).convert("RGBA")
    alpha = Image.new("L", wordmark.size)
    # The lockup holds the same mark at 214/455 size, 7px from its corner.
    lockup = 214 / 455
    inset = 7 - 5 * lockup
    alpha.paste(mark_alpha(image, (758, 375, 990, 580), lockup, (inset, inset)), (0, 0))
    alpha.paste(name_alpha(wordmark.crop((232, 0, 722, 205))), (232, 0))
    wordmark.putalpha(alpha)
    wordmark.save(brand / "vf-wordmark.png")
    # Platform padding is outside the extracted tile. No geometry/material edit.
    icon = Image.new("RGBA", (1024, 1024))
    icon.alpha_composite(tile.resize((872, 872), Image.Resampling.LANCZOS), (76, 76))
    icon.save(ROOT / "assets" / "VODForge.png")
    icon.save(
        ROOT / "assets/VODForge.ico",
        sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)],
    )
    icon.save(ROOT / "assets/VODForge.icns")
    for n in (32, 180, 192, 512):
        icon.resize((n, n), Image.Resampling.LANCZOS).save(brand / f"icon-{n}.png")
    # New statement; exact approved wordmark pixels above it.
    social = Image.new("RGBA", (1200, 630), "#090909")
    # Use the larger 468x410 approved mark, never enlarge the 214px lockup mark.
    # Keep the name at source resolution and soften only subpixel alpha edges.
    social_mark = ImageOps.grayscale(mark).convert("RGBA")
    social_mark.putalpha(mark.getchannel("A").filter(ImageFilter.GaussianBlur(0.3)))
    social_mark = social_mark.resize((225, 197), Image.Resampling.LANCZOS)
    social_name = ImageOps.grayscale(name).convert("RGBA")
    social_name.putalpha(name.getchannel("A").filter(ImageFilter.GaussianBlur(0.3)))
    social.alpha_composite(social_mark, (223, 146))
    social.alpha_composite(social_name, (488, 184))
    font = ImageFont.truetype(str(font_path), 40)
    ImageDraw.Draw(social).text(
        (600, 454), TAGLINE, font=font, fill="#c4c4c4", anchor="mm"
    )
    social.convert("RGB").save(brand / "social-preview.png")
    outputs = [
        ROOT / "assets" / n for n in ["VODForge.png", "VODForge.ico", "VODForge.icns"]
    ]
    outputs += sorted(brand.glob("*.png"))
    manifest = {
        "source": str(source.relative_to(ROOT)),
        "source_sha256": APPROVED_SHA,
        "method": "Original RGB crops; background alpha traced from relative tint; proportional Lanczos resizing",
        "tile_crop": [100, 176, 688, 764],
        "mark_crop": [165, 297, 633, 707],
        "wordmark_crop": [758, 375, 1480, 580],
        "tagline": TAGLINE,
        "social_preview": "Grayscale from large mark crop and native-resolution name; 0.3px alpha edge smoothing; no upscaling",
        "source_resolution": list(image.size),
        "tile_source_resolution": list(tile.size),
        "font_sha256": hashlib.sha256(font_path.read_bytes()).hexdigest(),
        "exports": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in outputs
        },
    }
    (brand / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    if site:
        dest = site / "public/brand"
        dest.mkdir(exist_ok=True)
        for name in [
            "vf-mark.png",
            "vf-name.png",
            "vf-wordmark.png",
            "icon-32.png",
            "icon-180.png",
            "icon-192.png",
            "icon-512.png",
        ]:
            shutil.copy2(brand / name, dest / name)
        for src, target in [
            (ROOT / "assets/VODForge.ico", site / "public/favicon.ico"),
            (brand / "vf-mark.png", site / "public/email-vodforge-icon.png"),
            (brand / "social-preview.png", site / "public/social-preview.png"),
            (brand / "icon-180.png", site / "public/apple-touch-icon.png"),
            (
                ROOT / "assets/VODForge.png",
                site / "src/assets/product/vodforge-icon.png",
            ),
        ]:
            shutil.copy2(src, target)
        shutil.copy2(brand / "manifest.json", dest / "manifest.json")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--site", type=Path)
    parser.add_argument("--font", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.site, args.font), indent=2))
