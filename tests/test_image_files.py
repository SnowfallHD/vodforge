"""Pictures from the internet never reach a decoder VODForge does not need."""

import io
import re
from pathlib import Path

import PIL
import pytest
from PIL import Image, UnidentifiedImageError, features

from yt_downloader.download_service import decode_bounded_thumbnail
from yt_downloader.image_files import open_image

SOURCE = Path(__file__).resolve().parents[1] / "yt_downloader"


def picture(name, **options):
    data = io.BytesIO()
    Image.new("RGB", (32, 18), (120, 40, 200)).save(data, name, **options)
    return data.getvalue()


@pytest.mark.parametrize("name", ["JPEG", "PNG", "WEBP", "GIF", "BMP"])
def test_ordinary_thumbnails_still_open(name):
    assert decode_bounded_thumbnail(picture(name)).size == (32, 18)


@pytest.mark.skipif(not features.check("jpg_2000"), reason="no JPEG 2000 encoder")
@pytest.mark.parametrize("options", [{}, {"no_jp2": True}])
def test_jpeg_2000_is_refused_whatever_it_is_called(tmp_path, options):
    data = picture("JPEG2000", **options)
    assert Image.open(io.BytesIO(data)).size == (32, 18)
    with pytest.raises(UnidentifiedImageError):
        open_image(io.BytesIO(data))
    disguised = tmp_path / "cover.jpg"
    disguised.write_bytes(data)
    with pytest.raises(UnidentifiedImageError):
        open_image(disguised)
    with pytest.raises(RuntimeError, match="invalid or unsafe"):
        decode_bounded_thumbnail(data)


def test_outside_pictures_are_only_opened_through_the_limited_reader():
    direct = {
        path.relative_to(SOURCE).as_posix()
        for path in SOURCE.rglob("*.py")
        if re.search(r"\bImage\.open\(", path.read_text(encoding="utf-8"))
    }
    # The other two open bundled artwork.
    assert direct == {
        "image_files.py",
        "qt_quick/main.py",
        "visual_materials.py",
    }


def test_the_accepted_pillow_advisory_does_not_apply_and_is_still_unfixed():
    # static_analysis.PIP_AUDIT_ARGUMENTS skips CVE-2026-137940 (ImageMath).
    for path in SOURCE.rglob("*.py"):
        assert "ImageMath" not in path.read_text(encoding="utf-8"), path
    version = tuple(int(part) for part in PIL.__version__.split(".")[:3])
    assert version <= (13, 0, 0), (
        "A newer Pillow is installed. Remove --ignore-vuln CVE-2026-137940 from "
        "PIP_AUDIT_ARGUMENTS if the audit passes without it, then this check."
    )
