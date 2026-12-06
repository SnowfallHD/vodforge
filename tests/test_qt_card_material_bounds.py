"""Artwork-card materials keep the same bounded raster contract as fields."""

import pytest
from PySide6.QtCore import QSize

from tests.test_qt_scene_port import qt_app
from yt_downloader.qt_quick.main import Materials


@pytest.mark.parametrize("height", [535, 2048])
def test_tall_artwork_card_material_is_rendered(height):
    qt_app()
    provider = Materials()
    size = QSize()
    image = provider.requestImage(f"button/742/{height}/normal/0/r0", size, QSize())
    assert not image.isNull()
    assert (image.width(), image.height()) == (742, height)
    assert size == QSize(742, height)


@pytest.mark.parametrize("width,height", [(0, 535), (4097, 535), (742, 0), (742, 2049)])
def test_card_material_remains_bounded(width, height):
    qt_app()
    with pytest.raises(ValueError, match="button image dimensions out of bounds"):
        Materials().requestImage(
            f"button/{width}/{height}/normal/0/r0", QSize(), QSize()
        )


@pytest.mark.parametrize("state", ["normal", "hover", "pressed"])
def test_shared_border_slice_preserves_original_card_pixels(state):
    from PIL import Image

    from yt_downloader.visual_chrome import action_button_image

    kwargs = {"accent": False, "outlined": True, "state": state}
    small = action_button_image(65, 65, **kwargs)
    width, height = 284, 198
    expected = action_button_image(width, height, **kwargs)
    rendered = Image.new("RGBA", (width, height))

    def bands(length):
        return (
            (0, 32, 0, 32),
            (32, 33, 32, length - 32),
            (33, 65, length - 32, length),
        )

    for left, right, x, x_end in bands(width):
        for top, bottom, y, y_end in bands(height):
            segment = small.crop((left, top, right, bottom))
            rendered.paste(
                segment.resize((x_end - x, y_end - y), Image.Resampling.NEAREST), (x, y)
            )
    assert rendered.tobytes() == expected.tobytes()
