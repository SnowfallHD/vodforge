"""Rendered artwork fit and channel mask contract shared by Library and Watch."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PIL import Image


def render_probe(
    source: Path, replacement: Path, avatar: Path, component: Path, output: Path
) -> None:
    """Keep QQuickView teardown outside the repository's long pytest process."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QColor, QGuiApplication
    from PySide6.QtQuick import QQuickView
    from PySide6.QtTest import QTest

    # Run as a script, so the repository root is not on the import path yet.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tests.qt_waits import until

    app = QGuiApplication([])
    view = QQuickView()
    view.setColor(QColor("#222222"))
    view.setSource(QUrl.fromLocalFile(str(component)))
    if view.errors():
        raise RuntimeError("Artwork component failed to load")
    artwork = view.rootObject()
    picture = next(
        child
        for child in artwork.childItems()
        if child.property("presentationPaintedReady") is not None
    )
    artwork.setWidth(120)
    artwork.setHeight(120)
    view.setWidth(120)
    view.setHeight(120)
    view.show()
    assert QTest.qWaitForWindowExposed(view, 3000)
    for circular, height, name, path in (
        (False, 120, "square.png", source),
        (True, 120, "circle.png", avatar),
        (False, 72, "wide.png", source),
        (False, 72, "replacement.png", replacement),
    ):
        artwork.setProperty("circular", circular)
        artwork.setHeight(height)
        view.setHeight(height)
        artwork.setProperty("source", QUrl.fromLocalFile(str(path)))
        until(
            lambda: (
                not picture.property("sourceSize").isEmpty()
                and not artwork.property("waitingForPaint")
                and picture.property("presentationPaintedReady")
            ),
            f"{name} to finish painting",
        )
        if not view.grabWindow().save(str(output / name)):
            raise RuntimeError("Artwork render capture failed")
    view.close()
    app.quit()


def test_artwork_fits_with_even_margins_and_channel_is_circular(tmp_path):
    from yt_downloader.qt_quick.artwork import circular_avatar_asset

    source = tmp_path / "artwork.png"
    replacement = tmp_path / "replacement.png"
    Image.new("RGB", (320, 180), "#4488cc").save(source)
    Image.new("RGB", (320, 180), "#cc8844").save(replacement)
    avatar = circular_avatar_asset(source, tmp_path / "avatars", (120, 120))
    assert avatar is not None
    with Image.open(avatar) as prepared:
        assert prepared.size == (120, 120)
        assert prepared.getpixel((0, 0))[3] == 0
        opaque = prepared.getchannel("A").point(
            lambda alpha: 255 if alpha == 255 else 0
        )
        bounds = opaque.getbbox()
        assert bounds is not None
        assert abs((bounds[2] - bounds[0]) / (bounds[3] - bounds[1]) - 16 / 9) < 0.04
    component = (
        Path(__file__).resolve().parents[1] / "yt_downloader/qt_quick/ArtworkImage.qml"
    )
    result = subprocess.run(
        [
            sys.executable,
            __file__,
            "--probe",
            str(source),
            str(replacement),
            str(avatar),
            str(component),
            str(tmp_path),
        ],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    with Image.open(tmp_path / "square.png") as image:
        assert image.getpixel((60, 60))[:3] == (68, 136, 204)
        assert image.getpixel((60, 4))[:3] == (34, 34, 34)
        assert image.getpixel((60, 115))[:3] == (34, 34, 34)
        assert image.getpixel((4, 29))[:3] == (34, 34, 34)
        assert image.getpixel((60, 29))[:3] == (68, 136, 204)
        assert image.getpixel((115, 29))[:3] == (34, 34, 34)
    with Image.open(tmp_path / "wide.png") as image:
        assert image.getpixel((60, 3))[:3] == (34, 34, 34)
        assert image.getpixel((60, 8))[:3] == (68, 136, 204)
        assert image.getpixel((3, 36))[:3] == (34, 34, 34)
        assert image.getpixel((8, 36))[:3] == (68, 136, 204)
        assert image.getpixel((116, 36))[:3] == (34, 34, 34)
        assert image.getpixel((111, 36))[:3] == (68, 136, 204)
        assert image.getpixel((4, 4))[:3] == (34, 34, 34)
    with Image.open(tmp_path / "replacement.png") as image:
        assert image.getpixel((60, 36))[:3] == (204, 136, 68)
        assert image.getpixel((4, 4))[:3] == (34, 34, 34)
    with Image.open(tmp_path / "circle.png") as image:
        assert image.getpixel((60, 60))[:3] == (68, 136, 204)
        assert image.getpixel((10, 10))[:3] == (34, 34, 34)
        # A direct rectangular thumbnail would paint outside the circular
        # avatar. The prepared asset must retain its original aspect ratio.
        assert image.getpixel((5, 30))[:3] == (34, 34, 34)


def test_channel_backdrop_keeps_local_color_and_a_smooth_outer_edge(tmp_path):
    from yt_downloader.qt_quick.artwork import (
        circular_avatar_asset,
        existing_circular_avatar_asset,
    )

    source = tmp_path / "landscape.png"
    landscape = Image.new("RGB", (320, 180), "#2060e0")
    landscape.paste("#e06020", (0, 90, 320, 180))
    landscape.save(source)
    cache = tmp_path / "avatars"
    avatar = circular_avatar_asset(source, cache, (192, 192))
    assert avatar and avatar == existing_circular_avatar_asset(
        source, cache, (192, 192)
    )
    with Image.open(avatar) as image:
        sky = image.getpixel((96, 15))
        ground = image.getpixel((96, 176))
        assert sky[2] > sky[0] + 80
        assert ground[0] > ground[2] + 80
        assert sky[3] == ground[3] == 220
        assert image.getpixel((96, 65)) == (32, 96, 224, 255)
        assert image.getpixel((96, 125)) == (224, 96, 32, 255)
        assert image.getpixel((0, 0))[3] == 0
        assert any(image.getchannel("A").histogram()[1:220])


if __name__ == "__main__":
    render_probe(
        Path(sys.argv[2]),
        Path(sys.argv[3]),
        Path(sys.argv[4]),
        Path(sys.argv[5]),
        Path(sys.argv[6]),
    )
