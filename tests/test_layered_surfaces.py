"""Layered chrome is shared, palette-aware and safe before native mapping."""

from yt_downloader.product_theme import THEME
from yt_downloader.visual_chrome import (
    action_button_image,
    field_border_image,
    layered_surface_image,
)


def test_surface_has_tonal_depth_and_transparent_corners():
    image = layered_surface_image(
        240, 140, fill=THEME["surface"], edge=THEME["border"], illumination=0.22
    )
    assert image.mode == "RGBA"
    assert image.getpixel((120, 10)) != image.getpixel((120, 130))
    assert image.getpixel((0, 0))[3] < 100
    assert image.getpixel((120, 70))[3] == 255


def test_controls_handle_unmapped_sizes_and_share_the_active_palette(monkeypatch):
    assert field_border_image(1, 1).size == (1, 1)
    assert action_button_image(1, 1, accent=True).size == (1, 1)
    # An inset field, a secondary face and a primary action use different
    # palette entries. Each must be recomputed when its own color changes.
    for token, render in (
        ("surface", lambda: field_border_image(80, 32)),
        ("surface_2", lambda: action_button_image(80, 32, accent=True)),
        ("accent", lambda: action_button_image(80, 32, accent=True, primary=True)),
    ):
        before = render().getpixel((40, 16))
        with monkeypatch.context() as palette:
            palette.setitem(THEME, token, "#22bb99")
            assert render().getpixel((40, 16)) != before
        assert render().getpixel((40, 16)) == before
