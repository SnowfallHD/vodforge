"""Floating controls and client geometry follow hover and displayed video."""

import pytest
from PySide6.QtCore import QObject, QPoint, Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest

from tests.qt_waits import until as wait_for
from tests.qt_waits import until_settled, watch
from tests.test_qt_floating_player_chrome import player_scene  # noqa: F401


def flush(app):
    for _ in range(12):
        app.processEvents()


def test_fullscreen_fades_only_during_idle_playback(tmp_path, monkeypatch):
    from tests.test_qt_interaction_invariants import _close, _launch
    from tests.test_qt_scene_port import visual_item, wait_for_scene_frame
    from tests.test_qt_transcript import (
        click,
        local_record,
        until,
    )

    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [local_record(tmp_path)]
    )
    presentation = window.findChild(QObject, "watchPresentationWindow")
    try:
        assert bridge.openLibraryItem(0)
        player = window.property("mediaPlayer")
        inline = window.findChild(QObject, "embeddedPlayerOverlay")
        controls = presentation.findChild(QObject, "presentationPlayerOverlay")
        scene = window.findChild(QObject, "watchPlayerScene")
        window.requestActivate()
        wait_for_scene_frame(window)
        until(
            lambda: (
                player.playbackState() == QMediaPlayer.PlayingState
                and inline.property("shortcutsActive")
            )
        )
        QTest.keyClick(window, Qt.Key_Space)
        until(lambda: player.playbackState() == QMediaPlayer.PausedState)
        position = player.position()
        QTest.keyClick(window, Qt.Key_Right)
        until(lambda: abs(player.position() - position - 10000) < 200)
        QTest.keyClick(window, Qt.Key_Left)
        until(lambda: abs(player.position() - position) < 200)
        QTest.keyClick(window, Qt.Key_F)
        until(presentation.isVisible)
        presentation.requestActivate()
        wait_for_scene_frame(window)
        until(lambda: controls.property("shortcutsActive"))
        QTest.mouseMove(presentation, QPoint(82, 72))
        timer = controls.findChild(QObject, "playerIdleTimer")
        timer.setProperty("interval", 140)
        watch(300, "the controls to stay up while paused")
        assert controls.isVisible() and not timer.property("running")
        QTest.keyClick(presentation, Qt.Key_Space)
        until(lambda: player.playbackState() == QMediaPlayer.PlayingState)
        until(lambda: not controls.isVisible())
        assert controls.property("idle")
        QTest.mouseMove(presentation, QPoint(160, 160))
        until(controls.isVisible)
        button = controls.findChild(QObject, "playerOverlayOptions")
        QTest.mouseMove(
            presentation, button.mapToScene(button.boundingRect().center()).toPoint()
        )
        until(lambda: not controls.property("canRest"))
        watch(300, "the controls to stay up under the pointer")
        assert controls.isVisible()
        click(presentation, button)
        popup = window.findChild(QObject, "playerOptionsMenu")
        until(lambda: popup.property("opened"))
        until_settled(presentation)
        QTest.mouseMove(presentation, QPoint(120, 82))
        watch(300, "the controls to stay up while the menu is open")
        assert controls.isVisible() and not controls.property("shortcutsActive")
        QTest.keyClick(presentation, Qt.Key_Escape)
        until(lambda: not popup.property("visible"))
        assert scene.property("presentationMode") == "fullscreen"
        seek = controls.findChild(QObject, "playerOverlaySeek")
        seek.forceActiveFocus()
        watch(300, "the controls to stay up while the seek bar has focus")
        assert controls.isVisible() and not controls.property("shortcutsActive")
        QTest.keyClick(presentation, Qt.Key_Escape)
        until(lambda: not presentation.isVisible())
        window.requestActivate()
        until(window.isActive)
        click(window, visual_item(window.contentItem(), "playerOpenTranscript"))
        query = window.findChild(QObject, "transcriptQuery")
        until(query.hasActiveFocus)
        QTest.keyClick(window, Qt.Key_F)
        QTest.keyClick(window, Qt.Key_Space)
        QTest.keyClick(window, Qt.Key_M)
        assert query.property("text").lower() == "f m"
        assert scene.property("presentationMode") == "embedded"
        assert player.playbackState() == QMediaPlayer.PlayingState
    finally:
        presentation.close()
        _close(bridge, engine, window)


def test_immediate_hover_and_menu_retention(player_scene):  # noqa: F811
    app, _, scene, floating = player_scene
    scene.setProperty("presentationMode", "floating")
    flush(app)
    overlay = floating.findChild(QObject, "presentationPlayerOverlay")
    QTest.mouseMove(floating, QPoint(100, 100))
    flush(app)
    assert overlay.isVisible()
    # Crossing the window boundary hides immediately; no three-second timer.
    QTest.mouseMove(floating, QPoint(-20, -20))
    flush(app)
    assert not overlay.isVisible()
    overlay.setProperty("menuOpen", True)
    flush(app)
    assert overlay.isVisible()
    overlay.setProperty("menuOpen", False)
    flush(app)
    assert not overlay.isVisible()
    # A menu opened over the video can be dismissed beyond its edge. If
    # hover never returns, the controls must still be able to hide.
    QTest.mouseMove(floating, QPoint(130, 100))
    flush(app)
    assert overlay.property("surfaceHovered")
    overlay.setProperty("menuOpen", True)
    QTest.mouseMove(floating, QPoint(-20, -20))
    flush(app)
    assert not overlay.property("surfaceHovered")
    overlay.setProperty("menuOpen", False)
    wait_for(lambda: not overlay.isVisible(), "the controls to hide")
    assert not overlay.isVisible()
    seek = overlay.findChild(QObject, "playerOverlaySeek")
    seek.forceActiveFocus()
    flush(app)
    assert overlay.isVisible()


@pytest.mark.parametrize("width", [440, 450, 659, 660, 900])
def test_minimum_size_keeps_control_hit_rows_disjoint(player_scene, width):  # noqa: F811
    app, _, scene, floating = player_scene
    scene.setProperty("presentationMode", "floating")
    floating.resize(width, 300)
    flush(app)
    overlay = floating.findChild(QObject, "presentationPlayerOverlay")
    left = overlay.findChild(QObject, "playerOverlayLeftActions")
    right = overlay.findChild(QObject, "playerOverlayRightActions")
    assert floating.width() >= overlay.property("minimumControlsWidth")
    assert left.x() + left.width() + 12 <= right.x()
    assert floating.height() >= overlay.height()


def test_player_clock_preserves_hours_and_floating_geometry(player_scene):  # noqa: F811
    from PySide6.QtCore import Property, Signal

    class Timeline(QObject):
        moved = Signal()
        milliseconds = 0
        duration = Property(int, lambda self: 96305000, constant=True)
        position = Property(int, lambda self: self.milliseconds, notify=moved)
        playbackState = Property(int, lambda self: 2, constant=True)

    app, _, scene, floating = player_scene
    scene.setProperty("presentationMode", "floating")
    flush(app)
    overlay = floating.findChild(QObject, "presentationPlayerOverlay")
    timeline = Timeline()
    overlay.setProperty("player", timeline)
    overlay.setProperty("surfaceHovered", True)
    left = overlay.findChild(QObject, "playerOverlayLeftActions")
    right = overlay.findChild(QObject, "playerOverlayRightActions")
    clock = overlay.findChild(QObject, "playerOverlayTime")
    for width in (502, 660, 850):
        floating.resize(width, 345)
        flush(app)
        start = (floating.width(), floating.minimumWidth(), left.x(), right.x())
        for seconds, stamp in [(0, "0:00"), (3671, "1:01:11"), (96303, "26:45:03")]:
            timeline.milliseconds = seconds * 1000
            timeline.moved.emit()
            overlay.setProperty("hoverSeconds", seconds)
            flush(app)
            assert start == (
                floating.width(),
                floating.minimumWidth(),
                left.x(),
                right.x(),
            )
            assert left.x() + left.width() + 12 <= right.x() + 0.01
            assert clock.property("text") == stamp + (
                " / 26:45:05" if width >= 660 else ""
            )
            assert not clock.property("truncated")
            assert clock.property("contentWidth") <= clock.width() + 1
            hint = overlay.findChild(QObject, "playerHoverTime")
            assert hint.property("text") == stamp


def test_chapter_segments_titles_and_continuous_seek(player_scene):  # noqa: F811
    from PySide6.QtCore import Property, Qt
    from PySide6.QtTest import QSignalSpy

    class Timeline(QObject):
        duration = Property(int, lambda self: 120000, constant=True)
        position = Property(int, lambda self: 45000, constant=True)
        playbackState = Property(int, lambda self: 2, constant=True)

    app, _, scene, floating = player_scene
    scene.setProperty("presentationMode", "floating")
    flush(app)
    overlay = floating.findChild(QObject, "presentationPlayerOverlay")
    timeline = Timeline()
    overlay.setProperty("player", timeline)
    overlay.setProperty("surfaceHovered", True)
    overlay.setProperty(
        "chapters",
        [
            {"start_time": 0, "end_time": 30, "title": "Opening"},
            {"start_time": 30, "end_time": 90, "title": "Middle"},
            {"start_time": 90, "end_time": 90.001, "title": "Tiny"},
            {"start_time": 100, "end_time": 120, "title": "Closing"},
        ],
    )
    flush(app)
    track = overlay.findChild(QObject, "playerChapterTrack")
    assert track.property("currentChapter") == "Middle"
    assert track.chapterAt(90.0005) == "Tiny"
    assert track.chapterAt(95) == ""
    overlay.setProperty("hoverSeconds", 105)
    flush(app)
    assert (
        overlay.findChild(QObject, "playerHoverChapterTitle").property("text")
        == "Closing"
    )
    segments = [
        item
        for item in track.childItems()
        if item.objectName() == "playerChapterSegment"
    ]
    assert len(segments) == 4
    assert all(segment.width() > 0 for segment in segments)
    assert segments[0].x() + segments[0].width() < segments[1].x()
    overlay.setProperty(
        "chapters", [{"start_time": 0, "end_time": 120, "title": "LongTitle" * 40}]
    )
    flush(app)
    tooltip = overlay.findChild(QObject, "playerChapterTitleTooltip")
    assert tooltip.property("text") == "LongTitle" * 40
    assert tooltip.property("width") <= 360
    seek = overlay.findChild(QObject, "playerOverlaySeek")
    spy = QSignalSpy(overlay.seekRequested)
    seek.forceActiveFocus()
    QTest.keyClick(floating, Qt.Key_Right)
    flush(app)
    assert spy.count() == 1
    assert spy.at(0)[0] == pytest.approx(seek.property("value") / 1000)
    # No chapter snapping: the selected value is not a chapter boundary.
    assert spy.at(0)[0] not in {0, 30, 90, 100, 120}
    overlay.setProperty("player", None)
    flush(app)
    assert track.property("segments").toVariant() == []
