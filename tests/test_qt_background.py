"""Local appearance choices never own, publish or modify a source image."""

from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image
from PySide6.QtCore import QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QAccessible, QColor
from PySide6.QtTest import QTest

from tests.qt_waits import until_settled
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_popup_toggle_order import click
from tests.test_qt_scene_port import select_settings_section, visual_item
from tests.test_qt_transcript import until
from yt_downloader.product_theme import (
    DEFAULT_THEME_NAME,
    THEME,
    apply_theme_selection,
    preview_palette,
)
from yt_downloader.qt_quick.artwork import ArtworkSettings
from yt_downloader.settings_store import load_settings, settings_file_path


@pytest.fixture(autouse=True)
def restore_palette():
    yield
    apply_theme_selection(DEFAULT_THEME_NAME)


def test_mode_switch_click_drag_keys_and_live_preview(tmp_path, monkeypatch):
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:

        def obj(name):
            return window.findChild(QObject, name)

        window.resize(window.minimumWidth(), window.minimumHeight())
        window.requestActivate()
        panel = obj("downloadSettingsPopup")
        panel.open()
        switch = obj("colorModeSwitch")
        assert not switch.isVisible()
        select_settings_section(window, "appearance")
        until(lambda: panel.property("opened") and switch.isVisible())
        until_settled(window)
        assert not bridge.lightMode and switch.property("checked")
        interface = QAccessible.queryAccessibleInterface(switch)
        assert interface.role() == QAccessible.Role.CheckBox
        assert interface.text(QAccessible.Text.Name) == "Dark mode"
        assert interface.state().checkable and interface.state().checked
        assert obj("settingsSubtitle").property("lineCount") <= 2
        assert switch.width() >= switch.implicitWidth()

        def point(right_inset):
            return switch.mapToScene(
                QPointF(switch.width() - right_inset, switch.height() / 2)
            ).toPoint()

        assert bridge.setAppearance("Custom accent", "#ffff00")
        assert bridge.artworkSettings.select("blossoms")
        before = bridge.themeRevision
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point(58))
        until(lambda: bridge.lightMode and not interface.state().checked)
        assert bridge.themeRevision == before + 1
        assert obj("brandForgeText").property("color") == QColor(THEME["text"])
        assert obj("accentPreview").property("color") == QColor(THEME["bg"])
        assert "blossoms" in obj("fullCoverArtwork").property("source").toString()
        assert THEME == preview_palette("Custom accent", "#ffff00", light=True)
        bridge.setLightMode(True)
        assert bridge.themeRevision == before + 1
        until(lambda: obj("colorModeThumb").x() == 4)
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, point(58))
        for inset in (43, 30, 18):
            QTest.mouseMove(window, point(inset))
        assert switch.property("position") > 0.5
        assert bridge.themeRevision == before + 1
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, point(18))
        until(lambda: not bridge.lightMode and interface.state().checked)
        assert bridge.themeRevision == before + 2
        assert bridge.artworkSettings.choice == "blossoms"
        assert bridge.customAccent == "#ffff00"

        switch.forceActiveFocus(Qt.TabFocusReason)
        for key, light in (
            (Qt.Key_Left, True),
            (Qt.Key_Right, False),
            (Qt.Key_Space, True),
            (Qt.Key_Return, False),
            (Qt.Key_Enter, True),
        ):
            QTest.keyClick(window, key)
            assert bridge.lightMode is light and switch.hasActiveFocus()
        assert bridge.artworkSettings.select("solid")
        assert bridge.setAppearance("Rose", bridge.customAccent)
        assert THEME == preview_palette("Rose", "#ffff00", light=True)
        assert obj("fullCoverArtwork").property("source").isEmpty()
        click(window, obj("settingsAccentButton"))
        until(lambda: obj("accentInput").hasActiveFocus())
        assert obj("accentPreview").property("color") == QColor(
            preview_palette("Custom accent", "#ffff00", light=True)["bg"]
        )
        QTest.keyClick(window, Qt.Key_Escape)
        until(lambda: obj("settingsAccentButton").hasActiveFocus())
        assert bridge.lightMode and bridge.appearanceTheme == "Rose"
        select_settings_section(window, "downloads")
        assert not switch.isVisible()
        select_settings_section(window, "appearance")
        assert not switch.property("checked") and bridge.lightMode
        click(window, obj("settingsDoneButton"))
        until(lambda: not panel.property("visible"))
    finally:
        _close(bridge, engine, window)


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
        original_copy = copy.read_bytes()
        bridge.setLightMode(True)
        assert cover.property("source") == artwork.image
        assert copy.read_bytes() == original_copy
        until(
            lambda: (
                load_settings(settings_file_path()).get("appearance_artwork")
                == "custom"
                and load_settings(settings_file_path()).get("appearance_mode")
                == "light"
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
        assert bridge.lightMode and THEME == preview_palette(
            "Jade", "#321acf", light=True
        )
        assert copy.read_bytes() == original_copy
        bridge.setLightMode(False)
        assert artwork.choice == "custom" and copy.read_bytes() == original_copy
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


def test_appearance_drafts_keyboard_and_ownership(tmp_path, monkeypatch):
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:

        def obj(name):
            return window.findChild(QObject, name)

        def choose(button, menu, key):
            click(window, obj(button))
            root = obj(menu).property("contentItem")
            click(window, visual_item(root, key))

        def enter(text):
            field.forceActiveFocus()
            field.selectAll()
            for letter in text:
                QTest.keyClick(window, getattr(Qt, "Key_" + letter.upper()))

        window.resize(window.minimumWidth(), window.minimumHeight())
        window.requestActivate()
        panel = obj("downloadSettingsPopup")
        panel.open()
        select_settings_section(window, "appearance")
        field = obj("accentInput")
        editor = obj("accentColorDialog")
        apply_button = obj("accentApply")
        before = bridge.appearanceTheme, bridge.customAccent
        choose(
            "settingsArtworkButton", "appearanceArtworkMenu", "settingsArtwork_solid"
        )
        assert bridge.artworkSettings.choice == "solid"
        assert obj("fullCoverArtwork").property("source").isEmpty()

        # Escape must reach the editor after the theme dropdown finishes
        # returning its focus, including at the minimum window size.
        choose(
            "settingsAppearanceThemeButton",
            "appearanceThemeMenu",
            "settingsTheme_Custom accent",
        )
        until(lambda: editor.property("opened") and field.hasActiveFocus())
        until_settled(window)
        assert not panel.property("enabled")
        enter("xx11")
        assert not apply_button.isEnabled()
        QTest.keyClick(window, Qt.Key_Return)
        assert editor.property("opened") and field.hasActiveFocus()
        enter("ff0000")
        assert apply_button.isEnabled()
        assert editor.property("hue") == pytest.approx(0)
        assert editor.property("saturation") == pytest.approx(1)
        enter("00ff00")
        assert editor.property("hue") == pytest.approx(1 / 3, abs=0.002)
        assert (bridge.appearanceTheme, bridge.customAccent) == before
        QTest.keyClick(window, Qt.Key_Escape)
        until(lambda: obj("settingsAppearanceThemeButton").hasActiveFocus())
        assert not editor.property("visible") and panel.property("visible")
        assert (bridge.appearanceTheme, bridge.customAccent) == before

        click(window, obj("settingsAccentButton"))
        until(field.hasActiveFocus)
        assert field.property("text").lower() == before[1]
        click(window, obj("accentHue"))
        assert editor.property("hue") == pytest.approx(0.5, abs=0.02)
        spectrum = obj("accentSpectrum")
        click(window, spectrum)
        assert spectrum.hasActiveFocus()
        assert editor.property("brightness") == pytest.approx(0.5, abs=0.02)
        current = field.property("text")
        QTest.keyClick(window, Qt.Key_Right)
        assert field.property("text") != current
        click(window, obj("accentReset"))
        assert field.property("text").lower() == bridge.defaultAccent
        enter("0011ee")
        QTest.keyClick(window, Qt.Key_Return)
        until(lambda: obj("settingsAccentButton").hasActiveFocus())
        assert (bridge.appearanceTheme, bridge.customAccent) == (
            "Custom accent",
            "#0011ee",
        )
        assert bridge.artworkSettings.choice == "solid"
        click(window, obj("settingsAccentButton"))
        until(field.hasActiveFocus)
        click(window, obj("accentReset"))
        click(window, obj("accentCancel"))
        until(lambda: obj("settingsAccentButton").hasActiveFocus())
        assert bridge.customAccent == "#0011ee"
        choose(
            "settingsArtworkButton", "appearanceArtworkMenu", "settingsArtwork_blossoms"
        )
        click(window, obj("settingsDoneButton"))
        until(lambda: not panel.property("visible"))
        bridge._save_preferences()
        saved = load_settings(bridge._settings_path)
        assert saved["custom_accent"] == "#0011ee"
        assert saved["appearance_theme"] == "Custom accent"
        assert saved["appearance_artwork"] == "blossoms"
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
