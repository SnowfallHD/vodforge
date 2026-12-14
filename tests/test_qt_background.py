"""Local appearance choices never own, publish or modify a source image."""

from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image
from PySide6.QtCore import QObject, QUrl

from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_transcript import until
from yt_downloader.product_theme import DEFAULT_THEME_NAME, apply_theme_selection
from yt_downloader.qt_quick.artwork import ArtworkSettings
from yt_downloader.settings_store import load_settings, settings_file_path


@pytest.fixture(autouse=True)
def restore_palette():
    yield
    apply_theme_selection(DEFAULT_THEME_NAME)


def test_background_choice_is_independent_and_local_copy_survives_restart(
    tmp_path, monkeypatch
):
    original = tmp_path / "My personal file.jpg"
    exif = Image.Exif()
    exif[274] = 6
    exif[315] = "Private artist"
    Image.new("RGB", (2400, 1200), "red").save(original, exif=exif)
    source_bytes = original.read_bytes()
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        artwork = bridge.artworkSettings
        cover = window.findChild(QObject, "fullCoverArtwork")
        assert artwork.choice == "theme"
        assert artwork.select("solid")
        assert bridge.setAppearance("Custom accent", "#321AcF")
        assert cover.property("source").isEmpty()
        assert not artwork.select("../../Library")
        for choice in ("blossoms", "smoke", "splatter"):
            assert artwork.select(choice)
            assert choice in cover.property("source").toString()
        assert bridge.setAppearance("Jade", "#321acf")
        assert "splatter" in cover.property("source").toString()
        assert artwork.chooseImage(QUrl.fromLocalFile(str(original)))
        assert not artwork.chooseImage(QUrl.fromLocalFile(str(original)))
        until(lambda: not artwork.busy)
        assert artwork.choice == "custom" and not artwork.error
        until(lambda: cover.property("progress") == 1 and cover.property("photo"))
        copy = Path(artwork.image.toLocalFile())
        assert copy.parent == settings_file_path().parent
        assert original.read_bytes() == source_bytes
        with Image.open(copy) as photo:
            assert photo.size == (600, 1200)
            assert not photo.getexif() and not photo.info
        assert b"Private artist" not in copy.read_bytes()
        until(
            lambda: (
                load_settings(settings_file_path()).get("appearance_artwork")
                == "custom"
            )
        )
        assert "My personal file" not in settings_file_path().read_text()
        original.rename(tmp_path / "Renamed original.jpg")
    finally:
        _close(bridge, engine, window)

    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        artwork = bridge.artworkSettings
        assert bridge.appearanceTheme == "Jade" and artwork.choice == "custom"
        assert bridge.customAccent == "#321acf"
        view = window.findChild(QObject, "fullCoverArtwork")
        until(lambda: view.property("sourceSize").height() == 1200)
        assert view.property("source") == artwork.image
        old = artwork.image
        replacement = tmp_path / "Another.png"
        Image.new("RGBA", (500, 333), (255, 0, 0, 120)).save(replacement)
        assert artwork.chooseImage(QUrl.fromLocalFile(str(replacement)))
        until(lambda: not artwork.busy)
        assert artwork.image != old
        until(lambda: view.property("sourceSize").height() == 333)
        with Image.open(copy) as replaced:
            assert replaced.getpixel((0, 0)) == (255, 0, 0, 120)
        assert artwork.removeImage()
        assert artwork.choice == "solid" and not copy.exists()
        assert not artwork.select("custom")
        assert replacement.exists()
        assert (tmp_path / "Renamed original.jpg").read_bytes() == source_bytes
        until(
            lambda: (
                load_settings(settings_file_path()).get("appearance_artwork") == "solid"
            )
        )
    finally:
        _close(bridge, engine, window)


def test_invalid_or_unwritable_background_keeps_prior_image(tmp_path, monkeypatch):
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        artwork = bridge.artworkSettings
        src = tmp_path / "sample.webp"
        Image.new("RGB", (90, 100), "red").save(src)
        url = QUrl.fromLocalFile(str(src))
        assert artwork.chooseImage(url)
        until(lambda: not artwork.busy)
        assert not artwork.error
        copy = Path(artwork.image.toLocalFile())
        saved = copy.read_bytes()
        for bad in (
            "https://invalid.example/file.jpg",
            "file://invalid.example/file.png",
            "file:relative",
            "",
        ):
            assert not artwork.chooseImage(QUrl(bad))
            assert artwork.error and artwork.choice == "custom"
        with patch(
            "yt_downloader.qt_quick.artwork.write_private_bytes", side_effect=OSError
        ):
            assert artwork.chooseImage(url)
            until(lambda: not artwork.busy)
            assert "save" in artwork.error and copy.read_bytes() == saved
        monkeypatch.setattr(
            "yt_downloader.local_audio_video.MAX_LOCAL_IMAGE_PIXELS", 40
        )
        assert artwork.chooseImage(url)
        until(lambda: not artwork.busy)
        assert artwork.error and copy.read_bytes() == saved
        src.write_bytes(b"not a picture")
        assert artwork.chooseImage(url)
        until(lambda: not artwork.busy)
        assert (
            artwork.error and copy.read_bytes() == saved and artwork.choice == "custom"
        )
        assert artwork.select("smoke")
        assert artwork.removeImage() and artwork.choice == "smoke"
    finally:
        _close(bridge, engine, window)


def test_missing_background_and_unwritable_preferences_do_not_import(tmp_path):
    settings = ArtworkSettings(tmp_path, "custom", writable=True)
    assert settings.choice == "solid" and settings.error
    assert not settings.select("custom")
    unavailable = ArtworkSettings(tmp_path, "bad", writable=False)
    assert unavailable.choice == "theme" and unavailable.error
    assert not unavailable.select("solid")
    assert not unavailable.chooseImage(QUrl.fromLocalFile(str(tmp_path / "file.png")))
