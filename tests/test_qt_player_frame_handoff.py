"""Terminal video frames and late native visibility retain one presentation owner."""

import pytest
from PySide6.QtCore import QObject
from PySide6.QtGui import QColor, QImage
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtQuick import QQuickWindow

from tests.test_qt_floating_player_chrome import (
    player_scene as presentation_fixture,  # noqa: F401
)
from tests.test_qt_player_hover_aspect import flush
from tests.test_qt_scene_port import saved


@pytest.fixture
def player_scene(presentation_fixture):  # noqa: F811
    app, window, scene, floating = presentation_fixture
    scene.property("appBridge")._window = window
    return app, window, scene, floating


def test_retiring_player_cannot_mask_the_live_sink(player_scene):
    from PySide6.QtMultimedia import QMediaPlayer, QVideoSink

    app, window, scene, _ = player_scene
    bridge = scene.property("appBridge")
    bridge._playback_record = saved(
        bridge._runtime.history_path.parent, "Returning", "MP4"
    )
    bridge.playerSceneChanged.emit()
    flush(app)
    first = window.property("mediaPlayer")
    surface = window.findChild(QObject, "watchVideoSurface")
    sink = surface.property("videoSink")
    owner = scene.property("displayedOwner")
    # Recreate the window between a title change and Qt's deferred deletion.
    first.setVideoSink(QVideoSink(first))
    next_player = QMediaPlayer(window)
    next_player.setObjectName("watchMediaPlayer")
    bridge._playback_generation += 1
    next_player.setProperty("generation", bridge._playback_generation)
    next_player.setVideoSink(sink)
    assert bridge._owned_playback_sink(surface, owner) is sink
    next_player.setProperty("generation", bridge._playback_generation - 1)
    assert bridge._owned_playback_sink(surface, owner) is None


@pytest.mark.parametrize("mode", ["floating", "fullscreen"])
def test_terminal_frame_reaches_new_sink_without_playback_restart(player_scene, mode):
    app, window, scene, _ = player_scene
    bridge = scene.property("appBridge")
    bridge._window = window
    bridge._playback_record = saved(
        bridge._runtime.history_path.parent, "Terminal", "MP4"
    )
    bridge.playerSceneChanged.emit()
    flush(app)
    source = window.findChild(QObject, "watchVideoSurface").property("videoSink")
    image = QImage(160, 90, QImage.Format_RGBA8888)
    image.fill(QColor("#227799"))
    source.setVideoFrame(QVideoFrame(image))
    flush(app)
    assert source.videoFrame().isValid()
    assert bridge._playback_retained_frame.isValid(), (
        scene.property("displayedOwner"),
        bridge._playback_frame_owner,
    )
    scene.setProperty("presentationMode", mode)
    flush(app)
    target = window.findChild(QObject, "watchPresentationVideoSurface").property(
        "videoSink"
    )
    assert target.videoFrame().isValid()
    assert target.videoFrame().toImage().pixelColor(80, 45) == image.pixelColor(80, 45)


def test_late_native_show_is_retired_after_embedded_return(player_scene):
    app, window, scene, floating = player_scene
    bridge = scene.property("appBridge")
    bridge._playback_record = saved(
        bridge._runtime.history_path.parent, "Terminal", "MP4"
    )
    bridge.playerSceneChanged.emit()
    scene.setProperty("presentationMode", "fullscreen")
    flush(app)
    scene.setProperty("presentationMode", "embedded")
    flush(app)
    assert not floating.isVisible()
    # Cocoa's fullscreen transition may finish after the first hide receipt.
    floating.setVisibility(QQuickWindow.Windowed)
    flush(app)
    assert scene.property("presentationMode") == "embedded"
    assert not floating.isVisible()
    assert window.property("playerSurfaceBound")


def test_pending_retirement_cannot_hide_new_floating_owner(player_scene):
    app, _, scene, floating = player_scene
    bridge = scene.property("appBridge")
    bridge._playback_record = saved(
        bridge._runtime.history_path.parent, "Terminal", "MP4"
    )
    bridge.playerSceneChanged.emit()
    scene.setProperty("presentationMode", "fullscreen")
    flush(app)
    scene.setProperty("presentationMode", "embedded")
    floating.setVisibility(QQuickWindow.Windowed)
    scene.setProperty("presentationMode", "floating")
    flush(app)
    assert floating.isVisible()
    assert scene.property("presentationMode") == "floating"


def test_same_owner_new_generation_cannot_restore_old_frame(player_scene):
    app, window, scene, _ = player_scene
    bridge = scene.property("appBridge")
    bridge._playback_record = saved(
        bridge._runtime.history_path.parent, "Terminal", "MP4"
    )
    bridge.playerSceneChanged.emit()
    flush(app)
    source = window.findChild(QObject, "watchVideoSurface").property("videoSink")
    image = QImage(160, 90, QImage.Format_RGBA8888)
    image.fill(QColor("#227799"))
    source.setVideoFrame(QVideoFrame(image))
    flush(app)
    assert bridge._playback_retained_frame.isValid()
    bridge._playback_generation += 1
    scene.setProperty("presentationMode", "floating")
    flush(app)
    target = window.findChild(QObject, "watchPresentationVideoSurface").property(
        "videoSink"
    )
    assert not target.videoFrame().isValid()


def test_unknown_sink_changed_source_and_close_reject_frame_reuse(player_scene):
    from PySide6.QtCore import QUrl

    app, window, scene, _ = player_scene
    bridge = scene.property("appBridge")
    bridge._playback_record = saved(
        bridge._runtime.history_path.parent, "Terminal", "MP4"
    )
    bridge.playerSceneChanged.emit()
    flush(app)
    source_item = window.findChild(QObject, "watchVideoSurface")
    source = source_item.property("videoSink")
    image = QImage(160, 90, QImage.Format_RGBA8888)
    image.fill(QColor("#227799"))
    source.setVideoFrame(QVideoFrame(image))
    flush(app)
    unknown = QObject()
    unknown.setObjectName("watchVideoSurface")
    assert (
        bridge._owned_playback_sink(unknown, scene.property("displayedOwner")) is None
    )
    bridge._playback_url = QUrl.fromLocalFile("/tmp/fictional-other-owner.mp4")
    assert (
        bridge._owned_playback_sink(source_item, scene.property("displayedOwner"))
        is None
    )
    bridge.closePlayback(True)
    assert not bridge._playback_retained_frame.isValid()
    assert bridge._playback_frame_generation == -1
    assert bridge._playback_record is None


def test_muted_volume_follows_one_player_across_windows(player_scene):
    app, window, scene, floating = player_scene
    window.setProperty("playerVolume", 0.16)
    inline = window.findChild(QObject, "embeddedPlayerOverlay")
    inline.findChild(QObject, "playerOverlayMute").activated.emit()
    assert window.property("playerVolume") == 0
    scene.setProperty("presentationMode", "floating")
    flush(app)
    mute = floating.findChild(QObject, "playerOverlayMute")
    mute.activated.emit()
    assert window.property("playerVolume") == pytest.approx(0.16)
    window.setProperty("playerVolume", 0.32)
    mute.activated.emit()
    scene.setProperty("presentationMode", "embedded")
    inline.findChild(QObject, "playerOverlayMute").activated.emit()
    assert window.property("playerVolume") == pytest.approx(0.32)


@pytest.mark.parametrize("paused", [True, False])
def test_floating_player_keeps_its_surface_while_browsing(
    tmp_path, monkeypatch, paused
):
    from tests.test_qt_interaction_invariants import _close, _launch
    from tests.test_qt_transcript import local_record, until

    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [local_record(tmp_path)]
    )
    floating = window.findChild(QObject, "watchPresentationWindow")
    try:
        assert bridge.openLibraryItem(0)
        player = window.property("mediaPlayer")
        scene = window.findChild(QObject, "watchPlayerScene")
        mini = window.findChild(QObject, "miniPlayer")
        mini_sink = window.findChild(QObject, "miniVideoSurface").property("videoSink")
        external = floating.findChild(QObject, "watchPresentationVideoSurface")
        scene.setPresentation("floating")
        until(
            lambda: (
                player.position() > 400 and player.videoSink().videoFrame().isValid()
            )
        )
        if paused:
            player.pause()
        position = player.position()
        for home in ("Library", "Watch", "Activity"):
            window.activateHome(home)
            assert bridge.selection == home
            assert (
                floating.isVisible() and not mini.isVisible() and not scene.isVisible()
            )
            assert player.videoSink() == external.property("videoSink")
        if not paused:
            until(lambda: player.position() > position + 300)
        player.pause()
        position = player.position()
        # Dock into the current page, including a paused last frame.
        floating.findChild(QObject, "playerOverlayFloating").activated.emit()
        until(lambda: mini.isVisible() and not floating.isVisible())
        assert bridge.selection == "Activity"
        assert player.videoSink() == mini_sink
        until(lambda: mini_sink.videoFrame().isValid())
        window.expandMiniPlayer()
        until(lambda: scene.isVisible() and not mini.isVisible())
        assert window.property("mediaPlayer") == player
        assert window.property("playerSurfaceBound")
        assert abs(player.position() - position) < 100
        player.play()
        until(player.isPlaying)
        assert bridge.openWatchDetails(scene.property("displayedOwner"))
        until(mini.isVisible)
        assert player.videoSink() == mini_sink
        bridge.backLibrary()
        until(lambda: scene.isVisible() and not mini.isVisible())
        assert window.property("playerSurfaceBound")
    finally:
        floating.close()
        _close(bridge, engine, window)


def test_mini_player_covers_library_hover_and_title_hint(tmp_path, monkeypatch):
    from PySide6.QtCore import QPoint, QUrl
    from PySide6.QtTest import QTest

    from tests.qt_waits import until
    from tests.test_qt_interaction_invariants import _close, _launch
    from tests.test_qt_scene_port import visual_item, wait_for_scene_frame

    record = saved(tmp_path, "A very long title behind a floating player", "MP4")
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        bridge.selectHome("Library")
        wait_for_scene_frame(window)
        card = visual_item(
            window.contentItem(), "libraryMediaArtworkImage"
        ).parentItem()
        hint = visual_item(card, "cardCaptionHint")
        title = hint.parentItem()
        assert title.property("text") == record["title"]
        action = visual_item(card, "libraryMediaMore")
        center = title.mapToScene(title.boundingRect().center()).toPoint()
        QTest.mouseMove(window, center)
        assert title.property("wantsHint") and not hint.property("active")
        until(
            lambda: hint.property("active") and card.property("hovered"),
            "the title hint to appear after the pointer rests",
        )
        assert hint.property("active") and card.property("hovered")

        # The video area covers both the caption and the More button.
        bridge._playback_url = QUrl.fromLocalFile(str(tmp_path / "Playing.mp4"))
        bridge.playbackUrlChanged.emit()
        mini = window.findChild(QObject, "miniPlayer")
        wait_for_scene_frame(window)
        assert mini.isVisible()
        mini.setX(center.x() - mini.width() / 2)
        mini.setY(center.y() - 30)
        wait_for_scene_frame(window)
        video = visual_item(mini, "miniVideoSurface")
        for point in (
            center + QPoint(1, 0),
            action.mapToScene(action.boundingRect().center()).toPoint(),
        ):
            assert video.contains(video.mapFromScene(point))
            QTest.mouseMove(window, point)
            assert not title.property("wantsHint")
            assert not hint.property("active")
            assert not card.property("hovered")
            assert not action.property("hovered")

        mini.snap(False)
        wait_for_scene_frame(window)
        QTest.mouseMove(window, center)
        assert title.property("wantsHint")
        until(
            lambda: hint.property("active") and card.property("hovered"),
            "the title hint to appear once the player has moved away",
        )
        assert hint.property("active") and card.property("hovered")
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("reduced", [False, True])
def test_mini_player_snap_modal_and_keyboard(tmp_path, monkeypatch, reduced):
    from PySide6.QtCore import QPoint, Qt, QUrl
    from PySide6.QtTest import QTest

    from tests.qt_waits import until_settled
    from tests.test_qt_interaction_invariants import _close, _launch
    from tests.test_qt_scene_port import wait_for_scene_frame
    from tests.test_qt_transcript import until
    from yt_downloader.qt_quick import main as qt_main

    monkeypatch.setattr(qt_main, "_system_reduced_motion", lambda: reduced)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    mini = window.findChild(QObject, "miniPlayer")
    settle = mini.findChild(QObject, "miniPlayerSettle")

    def center(item):
        return item.mapToScene(item.boundingRect().center()).toPoint()

    def drag(point):
        start = center(mini)
        QTest.mousePress(window, Qt.LeftButton, pos=start)
        for step in range(1, 11):
            QTest.mouseMove(window, start + (point - start) * step / 10)
        QTest.mouseRelease(window, Qt.LeftButton, pos=point)
        assert settle.property("running") is not reduced

    try:
        window.resize(900, 620)
        window.requestActivate()
        wait_for_scene_frame(window)
        bridge.select("Library")
        bridge._playback_url = QUrl.fromLocalFile(str(tmp_path / "Playing.mp4"))
        bridge.playbackUrlChanged.emit()
        until(mini.isVisible)
        assert mini.x() == window.width() - mini.width() - 16
        assert mini.y() == window.height() - mini.height() - 16
        pause, expand, close = (
            mini.findChild(QObject, "miniPlayer" + name)
            for name in ("Pause", "Expand", "Close")
        )
        surface = mini.findChild(QObject, "miniVideoSurface")
        for button in (pause, expand, close):
            assert button.isVisible() and button.activeFocusOnTab()
            assert button.property("accessibilityLabel")
            assert button.mapToItem(mini, 0, 0).y() >= surface.y() + surface.height()
        drag(QPoint(320, 230))
        assert mini.property("corner") == 0
        until(lambda: not settle.property("running"))
        top = max(62, window.property("integratedHeaderHeight") + 10)
        assert (mini.x(), mini.y()) == (16, top)
        drag(QPoint(660, 265))
        window.resize(820, 584)
        wait_for_scene_frame(window)
        assert not settle.property("running")
        assert (mini.x(), mini.y()) == (window.width() - mini.width() - 16, top)
        settings = window.findChild(QObject, "downloadSettingsPopup")
        settings.open()
        until(lambda: settings.property("opened"))
        until_settled(window)
        QTest.mouseClick(window, Qt.LeftButton, pos=center(close))
        assert mini.isVisible() and not bridge.playbackUrl.isEmpty()
        settings.close()
        until(lambda: not settings.property("visible"))
        pause.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Tab)
        assert expand.hasActiveFocus()
        QTest.keyClick(window, Qt.Key_Space)
        until(lambda: not mini.isVisible() and bridge.selection == "Watch")
    finally:
        _close(bridge, engine, window)


def test_mini_latest_frame_is_retained_for_return_not_pre_mini_frame(player_scene):
    app, window, scene, _ = player_scene
    bridge = scene.property("appBridge")
    bridge._playback_record = saved(
        bridge._runtime.history_path.parent, "Terminal", "MP4"
    )
    bridge.playerSceneChanged.emit()
    flush(app)
    first = QImage(160, 90, QImage.Format_RGBA8888)
    first.fill(QColor("blue"))
    inline = window.findChild(QObject, "watchVideoSurface").property("videoSink")
    inline.setVideoFrame(QVideoFrame(first))
    flush(app)
    assert window.setProperty("browseWhilePlaying", True)
    flush(app)
    latest = QImage(160, 90, QImage.Format_RGBA8888)
    latest.fill(QColor("red"))
    mini = window.findChild(QObject, "miniVideoSurface").property("videoSink")
    mini.setVideoFrame(QVideoFrame(latest))
    flush(app)
    assert bridge._playback_retained_frame.toImage().pixelColor(80, 45) == QColor("red")
    inline.setVideoFrame(QVideoFrame())
    assert window.setProperty("browseWhilePlaying", False)
    flush(app)
    assert inline.videoFrame().toImage().pixelColor(80, 45) == QColor("red")


@pytest.mark.parametrize("next_mode", ["embedded", "floating", "fullscreen"])
def test_native_exit_reconciles_hidden_qt_window_without_hiding_latest_intent(
    player_scene, monkeypatch, next_mode
):
    from yt_downloader.qt_quick import main as qt_main

    app, window, scene, floating = player_scene
    bridge = scene.property("appBridge")
    hooks = []

    class NativeRetirement:
        def __init__(self, target, allowed):
            assert target is floating
            self.allowed = allowed
            self.native_visible = False
            self.closed = False
            hooks.append(self)

        def retire(self):
            if not self.closed and self.allowed():
                self.native_visible = False

        def close(self):
            self.closed = True

    monkeypatch.setattr(qt_main, "watch_presentation_retirement", NativeRetirement)
    bridge._playback_record = saved(
        bridge._runtime.history_path.parent, "Terminal", "MP4"
    )
    bridge.playerSceneChanged.emit()
    scene.setProperty("presentationMode", "fullscreen")
    flush(app)
    assert len(hooks) == 1
    scene.setProperty("presentationMode", "embedded")
    flush(app)
    assert not floating.isVisible()
    # AppKit completes exit after Qt's hide; there is NO Qt visibility signal.
    hooks[0].native_visible = True
    if next_mode != "embedded":
        scene.setProperty("presentationMode", next_mode)
        flush(app)
    hooks[0].retire()
    assert hooks[0].native_visible == (next_mode != "embedded")
    assert scene.property("presentationMode") == next_mode
    assert window.property("playerSurfaceBound")
    bridge.close()
    assert hooks[0].closed
    hooks[0].native_visible = True
    hooks[0].retire()
    assert hooks[0].native_visible


def test_native_retirement_rejects_foreign_windows_and_scene(player_scene, monkeypatch):
    from yt_downloader.qt_quick import main as qt_main

    _, _, scene, floating = player_scene
    bridge = scene.property("appBridge")
    calls = []
    monkeypatch.setattr(
        qt_main, "watch_presentation_retirement", lambda *args: calls.append(args)
    )
    foreign = QObject()
    foreign.setObjectName("watchPresentationWindow")
    assert not bridge.syncPresentationWindow(foreign, scene)
    assert not bridge.syncPresentationWindow(floating, foreign)
    assert calls == []
    # Without a native observer the actual Qt state is authoritative. A
    # missing observer must not turn a later user exit into another entry.
    floating.showFullScreen()
    assert bridge.syncPresentationWindow(floating, scene)
    floating.showNormal()
    assert not bridge.syncPresentationWindow(floating, scene)
