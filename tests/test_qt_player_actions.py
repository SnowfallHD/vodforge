"""Exercise the rendered player with real media and an isolated progress ledger."""

from pathlib import Path

import pytest
from PySide6.QtCore import QObject, QPoint, QPointF, Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest

from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import saved, visual_item
from tests.test_qt_transcript import click, local_record, until
from yt_downloader.playback_backend import PlaybackSnapshot


@pytest.fixture
def videos(tmp_path, monkeypatch):
    first = local_record(tmp_path)
    second = saved(tmp_path, "A second route", "MP4")
    second_path = Path(second["vodforge_output_path"])
    second_path.write_bytes(Path(first["vodforge_output_path"]).read_bytes())
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [first, second])
    try:
        window.resize(1280, 780)
        ledger = bridge._playback_progress
        token = ledger.begin(second)
        ledger.observe(token, PlaybackSnapshot(second_path, "Playing", 40.92, 41))
        ledger.retire(token)
        assert bridge.openLibraryItem(0)
        until(
            lambda: (
                bridge._playback_status == "Playing" and bridge._playback_position > 0
            )
        )
        yield bridge, window, first, second
    finally:
        _close(bridge, engine, window)


def test_related_card_and_details_are_disjoint_and_reopen_at_start(videos):
    bridge, window, first, second = videos
    card = visual_item(window.contentItem(), "playerRelatedCard_0")
    assert card.property("accessibilityLabel") == "Play " + second["title"]
    generation = bridge._playback_generation
    # Clicking the picture must play exactly once.
    point = card.mapToScene(QPointF(36, card.height() / 2)).toPoint()
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
    until(
        lambda: (
            bridge._playback_generation == generation + 1
            and bridge._playback_position > 0
        )
    )
    assert bridge.playerScene["title"] == second["title"]
    assert bridge._playback_position < 5 and bridge._playback_status == "Playing"
    # Enter on the same row uses the same single action.
    card = visual_item(window.contentItem(), "playerRelatedCard_0")
    card.forceActiveFocus(Qt.TabFocusReason)
    QTest.keyClick(window, Qt.Key_Return)
    until(lambda: bridge.playerScene["title"] == first["title"])
    assert bridge._playback_generation == generation + 2
    info = visual_item(window.contentItem(), "playerRelatedDetails_0")
    assert info.property("accessibilityLabel") == "Details for " + second["title"]
    click(window, info)
    until(lambda: bridge.selection == "Library")
    assert bridge.libraryDetail["title"] == second["title"]
    assert bridge._playback_generation == generation + 2


def test_jump_back_after_end_presents_the_requested_frame(videos):
    _, window, _, _ = videos
    player = window.property("mediaPlayer")
    surface = window.findChild(QObject, "watchVideoSurface")
    sink = surface.property("videoSink")
    bar = window.findChild(QObject, "embeddedPlayerOverlay")
    cue = window.findChild(QObject, "playerCenterCue")
    player.setPosition(player.duration() - 500)
    until(lambda: player.mediaStatus() == QMediaPlayer.EndOfMedia)
    QTest.mouseMove(window, surface.mapToScene(QPointF(45, 55)).toPoint())
    until(bar.isVisible)
    click(window, bar.findChild(QObject, "playerOverlayBack10"))
    target = player.duration() - 10_000
    until(lambda: abs(player.position() - target) < 400)
    until(lambda: player.playbackState() == QMediaPlayer.PausedState)
    until(lambda: sink.videoFrame().isValid())
    assert abs(sink.videoFrame().startTime() / 1000 - target) < 500
    QTest.mouseMove(window, QPoint(5, 5))
    until(lambda: not bar.isVisible() and cue.isVisible())
    assert bar.findChild(QObject, "playerOverlayPlay").property("sceneIcon") == "play"
    click(window, surface)
    until(lambda: player.playbackState() == QMediaPlayer.PlayingState)
    until(lambda: target < player.position() < target + 2000)


def test_center_cue_tracks_transport_and_ended_frame_follows_player(videos):
    bridge, window, _, _ = videos
    surface = window.findChild(QObject, "playerStageViewport")
    cue = window.findChild(QObject, "playerCenterCue")
    bar = window.findChild(QObject, "embeddedPlayerOverlay")
    play = bar.findChild(QObject, "playerOverlayPlay")
    center = surface.mapToScene(
        QPointF(surface.width() / 2, surface.height() / 2)
    ).toPoint()
    player = window.property("mediaPlayer")
    # The preceding scene can leave Qt's test pointer at this exact center.
    # Start outside the video so the move exercises an actual hover entry.
    QTest.mouseMove(window, QPoint(5, 5))
    until(lambda: not bar.property("surfaceHovered"))
    QTest.mouseMove(window, center)
    until(lambda: cue.isVisible() and play.property("sceneIcon") == "pause")
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center)
    QTest.mouseMove(window, QPoint(5, 5))
    until(lambda: not bar.isVisible())
    assert cue.isVisible() and play.property("sceneIcon") == "play"
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center)
    until(lambda: player.playbackState() == QMediaPlayer.PlayingState)
    QTest.mouseMove(window, QPoint(5, 5))
    until(lambda: not cue.isVisible())
    player.setPosition(player.duration() - 700)
    until(lambda: player.mediaStatus() == QMediaPlayer.EndOfMedia)
    until(lambda: cue.isVisible() and play.property("sceneIcon") == "replay")
    assert bridge._playback_retained_frame.isValid()
    bridge.select("Library")
    mini = window.findChild(QObject, "miniVideoSurface").property("videoSink")
    until(lambda: mini.videoFrame().isValid())
    assert window.property("mediaPlayer") == player
    assert player.mediaStatus() == QMediaPlayer.EndOfMedia
    bridge.select("Watch")
    until(lambda: cue.isVisible())
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center)
    until(lambda: 0 < player.position() < 4000)
    assert player.playbackState() == QMediaPlayer.PlayingState
