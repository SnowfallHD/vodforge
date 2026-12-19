"""The shared QML button must expose its actual action to assistive input."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, QUrl
from PySide6.QtGui import QAccessible, QAccessibleActionInterface, QGuiApplication
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QSignalSpy, QTest

from tests.qt_waits import pump, until, until_settled
from tests.test_run_identity import make_job
from yt_downloader.qt_quick.main import SHOWCASE_ID, Bridge, create_engine


def accessible_descendants(root):
    for index in range(root.childCount()):
        child = root.child(index)
        if child is None:
            continue
        yield child
        yield from accessible_descendants(child)


def test_missing_media_explains_the_preset_change_before_redownloading(
    tmp_path, monkeypatch
) -> None:
    from tests.test_library_media_recovery import _job, _missing_record
    from tests.test_qt_scene_port import qt_app
    from yt_downloader.history import load_history, save_history
    from yt_downloader.models import ExportMode, OutputType

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    application = qt_app()
    bridge = Bridge(None)
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = SHOWCASE_ID
    job = _job(tmp_path)
    job.output_type = OutputType.MP4
    job.export_mode = ExportMode.STRICT_COMPLIANCE
    row = _missing_record(job)
    row["vodforge_output_path"] = str(job.output_dir / "Missing video.mp4")
    save_history(bridge._runtime.history_path, [row])
    bridge._runtime.history = load_history(bridge._runtime.history_path)
    engine = create_engine(bridge)
    try:
        assert not bridge.openLibraryItem(0)
        application.processEvents()
        message = bridge.missingMedia["message"]
        assert (
            "using Everyday" in message and "saved preset has been retired" in message
        )
        window = QAccessible.queryAccessibleInterface(engine.rootObjects()[0])
        visible = [c for c in accessible_descendants(window) if not c.state().invisible]
        action = next(
            c
            for c in visible
            if c.role() == QAccessible.Button
            and c.text(QAccessible.Name) == "Redownload"
        )
        assert action.text(QAccessible.Description) == message
        assert any(
            c.role() == QAccessible.StaticText and c.text(QAccessible.Name) == message
            for c in visible
        )
        assert bridge._runtime.active_job is None
        assert load_history(bridge._runtime.history_path) == bridge._runtime.history
    finally:
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        application.processEvents()
        bridge.close()


def hover_embedded_video(window_object) -> None:
    """Use real offscreen hit geometry to reveal the intentionally hover-only AX controls."""
    until_settled(window_object)
    surface = window_object.findChild(QObject, "watchVideoSurface")
    assert surface is not None
    until(
        lambda: surface.isVisible() and surface.width() > 0 and surface.height() > 0,
        "the video surface to be laid out",
    )
    assert surface.isVisible() and surface.width() > 0 and surface.height() > 0
    point = surface.mapToScene(QPointF(surface.width() / 2, surface.height() / 2))
    assert 0 <= point.x() < window_object.width()
    assert 0 <= point.y() < window_object.height()
    overlay = window_object.findChild(QObject, "embeddedPlayerOverlay")
    # Each new window must receive an actual leave/enter transition even when
    # a previous test left the process-wide pointer at the same hit position.
    # Wait for the observed hover state instead of assuming an 80 ms schedule.
    QTest.mouseMove(window_object, QPoint(-20, -20))
    until(
        lambda: not overlay.property("controlsShown"),
        "the player controls to hide once the pointer leaves",
    )
    assert not overlay.property("controlsShown")
    QTest.mouseMove(window_object, QPoint(round(point.x()), round(point.y())))
    # Polled by hand so a timeout reports the hover details below.
    deadline = time.monotonic() + 10
    while not overlay.property("controlsShown") and time.monotonic() < deadline:
        pump(10)
    assert overlay.property("controlsShown"), {
        "surface_scene_center": (point.x(), point.y()),
        "surface_size": (surface.width(), surface.height()),
        "surface_visible": surface.isVisible(),
        "presentation_available": overlay.property("presentationAvailable"),
        "surface_hovered": overlay.property("surfaceHovered"),
        "window_visible": window_object.isVisible(),
        "window_exposed": window_object.isExposed(),
    }


def test_stone_buttons_expose_named_press_actions_and_hide_other_views(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    application = QGuiApplication.instance() or QGuiApplication([])
    if QQuickStyle.name() != "Basic":
        QQuickStyle.setStyle("Basic")
    bridge = Bridge(None)
    # These tests exercise normal navigation/player AX, after orientation.
    # The real 700 ms editorial timer otherwise opens a modal on slower hosts.
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = SHOWCASE_ID
    bridge.checkEditorial(True)
    assert not bridge.editorialSlides
    engine = create_engine(bridge)
    try:
        assert engine.rootObjects()
        application.processEvents()
        root = engine.rootObjects()[0]
        window = QAccessible.queryAccessibleInterface(root)
        assert window is not None
        # Basic controls may expose nested accessible wrappers. Find the real
        # named buttons recursively; prefer a visible instance over a hidden alias.
        buttons = {}
        for child in accessible_descendants(window):
            if child.role() != QAccessible.Button:
                continue
            name = child.text(QAccessible.Name)
            if name not in buttons or buttons[name].state().invisible:
                buttons[name] = child
        for label in (
            "Forge",
            "Library",
            "Watch",
            "Activity",
            "Settings",
            "Paste link",
        ):
            assert label in buttons
            assert not buttons[label].state().invisible
            actions = buttons[label].actionInterface()
            assert actions is not None
            assert QAccessibleActionInterface.pressAction() in actions.actionNames()
        assert "Play" not in buttons or buttons["Play"].state().invisible
        assert not buttons["Paste link"].state().disabled
        # The paste action becomes Download only after a usable link is present.
        field = root.findChild(QObject, "forgeUrlInput")
        field.setProperty("text", "https://www.youtube.com/watch?v=abcdefghijk")
        application.processEvents()
        download = next(
            child
            for child in accessible_descendants(window)
            if child.role() == QAccessible.Button
            and child.text(QAccessible.Name) == "Download"
            and not child.state().invisible
        )
        assert not download.state().disabled
        assert (
            QAccessibleActionInterface.pressAction()
            in download.actionInterface().actionNames()
        )
        field.setProperty("text", "")
        application.processEvents()
        buttons["Settings"].actionInterface().doAction(
            QAccessibleActionInterface.pressAction()
        )
        application.processEvents()
        pro = next(
            child
            for child in accessible_descendants(window)
            if child.role() == QAccessible.Button
            and child.text(QAccessible.Name) == "VODForge PRO"
            and not child.state().invisible
        )
        assert pro.actionInterface() is not None
        assert pro.rect().intersects(window.rect())
        help_button = next(
            child
            for child in accessible_descendants(window)
            if child.role() == QAccessible.Button
            and child.text(QAccessible.Name) == "Help"
            and not child.state().invisible
        )
        assert help_button.actionInterface() is not None
        done = next(
            child
            for child in accessible_descendants(window)
            if child.role() == QAccessible.Button
            and child.text(QAccessible.Name) == "Done"
            and not child.state().invisible
        )
        done.actionInterface().doAction(QAccessibleActionInterface.pressAction())
        application.processEvents()
        buttons["Library"].actionInterface().doAction(
            QAccessibleActionInterface.pressAction()
        )
        assert bridge.selection == "Library"
        application.processEvents()
        library_nav = next(
            child
            for child in accessible_descendants(window)
            if child.role() == QAccessible.Button
            and child.text(QAccessible.Name).startswith("All Media, ")
        )
        assert not library_nav.state().invisible
        buttons["Watch"].actionInterface().doAction(
            QAccessibleActionInterface.pressAction()
        )
        application.processEvents()
        assert bridge.selection == "Watch"
        assert "Play" not in buttons or buttons["Play"].state().invisible
        # Browsing precedes playback in the port. Expose transport sliders only
        # when a media source has opened, while retaining their AX names.
        bridge._playback_url = QUrl.fromLocalFile(str(tmp_path / "fixture.mp4"))
        bridge.playbackUrlChanged.emit()
        application.processEvents()
        hover_embedded_video(engine.rootObjects()[0])
        transport = [
            child
            for child in accessible_descendants(window)
            if child.role() == QAccessible.Button
            and child.text(QAccessible.Name) == "Play"
        ]
        assert any(not child.state().invisible for child in transport)
        sliders = {
            child.text(QAccessible.Name)
            for child in accessible_descendants(window)
            if child.role() == QAccessible.Slider and not child.state().invisible
        }
        assert {"Playback position", "Volume"} <= sliders
    finally:
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        application.processEvents()
        bridge.close()


def test_compact_header_and_player_transport_stay_inside_minimum_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    application = QGuiApplication.instance() or QGuiApplication([])
    if QQuickStyle.name() != "Basic":
        QQuickStyle.setStyle("Basic")
    bridge = Bridge(None)
    # These tests exercise normal navigation/player AX, after orientation.
    # The real 700 ms editorial timer otherwise opens a modal on slower hosts.
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = SHOWCASE_ID
    bridge.checkEditorial(True)
    assert not bridge.editorialSlides
    engine = create_engine(bridge)
    try:
        window_object = engine.rootObjects()[0]
        window_object.resize(820, 560)
        for _ in range(5):
            application.processEvents()
        window = QAccessible.queryAccessibleInterface(window_object)
        assert window is not None

        def visible_button(name: str):
            return next(
                child
                for child in accessible_descendants(window)
                if child.role() == QAccessible.Button
                and child.text(QAccessible.Name) == name
                and not child.state().invisible
            )

        def inside(button) -> bool:
            bounds = button.rect()
            frame = window.rect()
            return (
                bounds.left() >= frame.left()
                and bounds.top() >= frame.top()
                and bounds.right() <= frame.right()
                and bounds.bottom() <= frame.bottom()
            )

        for name in ("Forge", "Library", "Watch", "Activity", "Settings"):
            assert inside(visible_button(name)), name
        for name in ("focusHeader", "forgeScene", "forgeCommandRow", "forgeLocalRow"):
            item = window_object.findChild(QObject, name)
            assert item is not None, name
            origin = item.mapToScene(QPointF(0, 0))
            assert (
                origin.x() >= 0 and origin.x() + item.width() <= window_object.width()
            ), name
        for name in (
            "forgeUrlField",
            "forgeOptionsButton",
            "forgeDownloadButton",
            "forgeLoadListButton",
            "forgeDestinationField",
            "forgeCreateVideoButton",
        ):
            item = window_object.findChild(QObject, name)
            assert item is not None, name
            origin = item.mapToScene(QPointF(0, 0))
            assert (
                origin.x() >= 0 and origin.x() + item.width() <= window_object.width()
            ), name
        for name in ("Forge", "Library", "Watch", "Activity"):
            bounds = visible_button(name).rect()
            assert bounds.height() == 44, name
            assert bounds.width() >= 86, name
        bridge.select("Library")
        bridge.navigateLibrary("folders")
        for _ in range(5):
            application.processEvents()
        for name in (
            "My Files",
            "All media",
            "Issues & Recovery",
            "Parent folder",
            "← Library",
        ):
            assert inside(visible_button(name)), name
        bridge.navigateLibrary("home")
        bridge.select("Forge")
        media = tmp_path / "fixture.mp4"
        media.write_bytes(b"fixture")
        bridge._runtime.history = [
            {
                "id": "fixture",
                "title": "Fixture",
                "channel": "Channel",
                "vodforge_output_dir": str(tmp_path),
                "vodforge_output_path": str(media),
                "vodforge_output_type": "MP4",
            }
        ]
        bridge.historyChanged.emit()
        bridge._runtime.active_job = make_job(tmp_path)
        bridge.runDeckChanged.emit()
        for _ in range(5):
            application.processEvents()
        assert inside(visible_button("All 2 items"))
        bridge._runtime.active_job = None
        bridge.runDeckChanged.emit()
        assert bridge.openLibraryItem(0)

        def refused_player():
            player = window_object.property("mediaPlayer")
            if player and player.mediaStatus() == QMediaPlayer.InvalidMedia:
                return player
            return None

        player = until(refused_player, "the player to refuse the fixture file")
        assert player.mediaStatus() == QMediaPlayer.InvalidMedia
        for _ in range(5):
            application.processEvents()
        assert inside(visible_button("← Back"))
        hover_embedded_video(window_object)
        retry = visible_button("Retry playback")
        assert inside(retry)
        requests = QSignalSpy(bridge.playbackRequested)
        retry.actionInterface().doAction(QAccessibleActionInterface.pressAction())
        assert requests.count() == 1
        assert Path(bridge.playbackUrl.toLocalFile()) == media
    finally:
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        application.processEvents()
        bridge.close()
