"""Opt-in macOS proof that retiring presentation removes its fullscreen Space."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import time

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, Qt
from PySide6.QtGui import QWindow
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QSignalSpy, QTest

from tests import qt_waits
from tests.test_qt_scene_port import qt_app, saved
from yt_downloader.playback_backend import PlaybackSnapshot
from yt_downloader.playback_progress import PlaybackProgressOwner
from yt_downloader.qt_quick import main as qt_main

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("VODFORGE_NATIVE_UI_TESTS") != "1",
    reason="requires an isolated native macOS Qt run",
)


@pytest.fixture(scope="module")
def source_window_control_library(tmp_path_factory):
    """Native source tests explicitly build their helper, outside app startup."""
    from pathlib import Path

    from scripts.build_macos_fullscreen import build

    root = Path(__file__).resolve().parents[1]
    receipt = build(
        root / "yt_downloader/platforms/macos/fullscreen_lifecycle.m",
        tmp_path_factory.mktemp("source-window-controls") / "helper",
        [platform.machine()],
    )
    assert receipt["qualified"]
    return Path(receipt["library"])


@pytest.fixture(autouse=True)
def bind_source_window_control_library(source_window_control_library, monkeypatch):
    from yt_downloader.platforms.macos import window_controls
    from yt_downloader.qt_quick import mac_toolbar_header

    window_controls._library.cache_clear()
    mac_toolbar_header._library.cache_clear()
    monkeypatch.setattr(window_controls, "_LIBRARY", source_window_control_library)
    monkeypatch.setattr(mac_toolbar_header, "_LIBRARY", source_window_control_library)
    yield
    window_controls._library.cache_clear()
    mac_toolbar_header._library.cache_clear()


def _reached(predicate, seconds=10.0):
    """Run the event loop until ``predicate()`` holds; False if it never does."""
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= deadline:
            return False
        qt_waits.pump(20)
    return True


def _in_fullscreen_space(window):
    import objc
    from AppKit import NSWindowStyleMaskFullScreen

    native = objc.objc_object(c_void_p=int(window.winId())).window()
    return bool(native.styleMask() & NSWindowStyleMaskFullScreen)


def _wait_until_out_of_fullscreen(window):
    """Cleanup step: let AppKit finish leaving the Space before closing."""
    _reached(
        lambda: (
            not _in_fullscreen_space(window)
            and window.visibility() != QWindow.Visibility.FullScreen
            and not window.property("pendingSpaceExit")
        )
    )


def _post_escape(native):
    from AppKit import NSApp, NSEvent, NSEventTypeKeyDown, NSEventTypeKeyUp

    # Deliver a held key to this application's real native queue. QTest.keyClick
    # alone bypasses AppKit's filtering while switching Spaces.
    key_event = NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_
    for kind, repeat in (
        (NSEventTypeKeyDown, False),
        (NSEventTypeKeyDown, True),
        (NSEventTypeKeyUp, False),
    ):
        event = key_event(
            kind,
            (0, 0),
            0,
            time.monotonic(),
            native.windowNumber(),
            None,
            "\x1b",
            "\x1b",
            repeat,
            53,
        )
        NSApp.postEvent_atStart_(event, False)


def test_main_header_covers_native_frame_across_fullscreen_and_escape(
    tmp_path, monkeypatch
):
    """Observe Cocoa geometry, not just the retained QWindow flag values.

    Separate packaged screenshots still own visible release acceptance.
    """
    import objc
    from AppKit import NSWindowStyleMaskFullScreen, NSWindowStyleMaskFullSizeContentView
    from PySide6.QtGui import QGuiApplication

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    assert app.platformName() == "cocoa"
    bridge = qt_main.Bridge(None)
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    key_trace = []

    class OwnedKeyTrace(QObject):
        def eventFilter(self, watched, event):
            if event.type() in (
                QEvent.Type.ShortcutOverride,
                QEvent.Type.Shortcut,
                QEvent.Type.KeyPress,
                QEvent.Type.KeyRelease,
            ):
                key_trace.append(
                    {
                        "type": event.type().name,
                        "target": watched.metaObject().className(),
                        "object_name": watched.objectName(),
                        "accepted_before_dispatch": event.isAccepted(),
                        "key": event.key() if hasattr(event, "key") else None,
                        "spontaneous": event.spontaneous(),
                    }
                )
            return False

    trace = OwnedKeyTrace(window)
    app.installEventFilter(trace)

    def until(predicate):
        return _reached(predicate)

    def assert_header(native):
        assert native.styleMask() & NSWindowStyleMaskFullSizeContentView
        assert native.titlebarAppearsTransparent()
        view = objc.objc_object(c_void_p=int(window.winId()))
        view_rect = native.convertRectToScreen_(
            view.convertRect_toView_(view.bounds(), None)
        )
        frame = native.frame()
        assert view_rect.origin.x == pytest.approx(frame.origin.x, abs=1)
        assert view_rect.origin.y == pytest.approx(frame.origin.y, abs=1)
        assert view_rect.size.width == pytest.approx(frame.size.width, abs=1)
        assert view_rect.size.height == pytest.approx(frame.size.height, abs=1)

    try:
        assert qt_main.integrate_qt_main_window(window)
        native = objc.objc_object(c_void_p=int(window.winId())).window()
        bridge.selectHome("Library")
        window.resize(820, 584)
        window.requestActivate()
        # Before the first exposed frame, AppKit still lists the wide
        # toolbar items and moves the rightmost controls into overflow.
        assert QTest.qWaitForWindowExposed(window, 5000)
        assert_header(native)
        utilities = {
            item.view().accessibilityLabel(): item.view()
            for item in native.toolbar().visibleItems()
            if item.view() and hasattr(item.view(), "face")
        }
        assert {"Forge", "Library", "Watch", "Activity", "VODForge on X"} <= set(
            utilities
        )
        assert any(
            item.itemIdentifier().endswith(".search")
            for item in native.toolbar().visibleItems()
        )
        gear = utilities["Settings"]
        face = gear.face()
        assert face.size.width == face.size.height == 40
        for x in (face.origin.x + 1, face.origin.x + 39):
            pt = gear.convertPoint_toView_((x, 20), gear.superview())
            assert gear.hitTest_(pt) == gear
        window.showFullScreen()
        assert until(
            lambda: (
                bool(native.styleMask() & NSWindowStyleMaskFullScreen)
                and window.visibility() == QWindow.Visibility.FullScreen
            )
        )
        assert_header(native)
        assert window.property("menuNavigationAllowed")
        window.requestActivate()
        assert until(
            lambda: QGuiApplication.focusWindow() is window and window.isActive()
        )
        shortcut = window.findChild(QObject, "mainFullscreenEscape")
        assert shortcut is not None and shortcut.property("enabled")
        activated = QSignalSpy(shortcut.activated)
        ambiguous = QSignalSpy(shortcut.activatedAmbiguously)
        inventory = [
            {
                "object_name": item.objectName(),
                "type": item.metaObject().className(),
                "enabled": item.property("enabled"),
                "context": str(item.property("context")),
                "sequence": str(item.property("sequence")),
                "parent_type": item.parent().metaObject().className()
                if item.parent()
                else None,
            }
            for item in window.findChildren(QObject)
            if "Shortcut" in item.metaObject().className()
        ]
        print("Owned shortcut inventory:", inventory, flush=True)
        visible_popups = [
            {"object_name": item.objectName(), "type": item.metaObject().className()}
            for item in window.findChildren(QObject)
            if "Popup" in item.metaObject().className() and item.property("visible")
        ]
        print("Owned visible popup inventory:", visible_popups, flush=True)
        print(
            "Native Escape prerequisites:",
            window.visibility(),
            window.isActive(),
            shortcut.property("enabled"),
            flush=True,
        )
        QTest.keyClick(window, Qt.Key.Key_Escape)
        exited = until(
            lambda: (
                not native.styleMask() & NSWindowStyleMaskFullScreen
                and window.visibility() == QWindow.Visibility.Windowed
            )
        )
        print(
            "Native Escape result:", window.visibility(), native.styleMask(), flush=True
        )
        print(
            "Native Escape activation counts:",
            activated.count(),
            ambiguous.count(),
            flush=True,
        )
        print("Owned Qt key trace:", key_trace, flush=True)
        assert exited
        header = window._native_window_controls
        assert until(lambda: not header.chromeState()["transition"])
        qt_waits.until_settled(window)
        assert_header(native)
        original = window.geometry()
        routed = QSignalSpy(header.fullscreenShortcut)
        window.toggleApplicationFullscreen()
        assert until(lambda: window.visibility() == QWindow.Visibility.FullScreen)
        assert native.isKeyWindow()
        _post_escape(native)
        assert until(
            lambda: (
                window.visibility() == QWindow.Visibility.Windowed
                and not header.chromeState()["transition"]
            )
        )
        assert routed.count() == 1 and routed.at(0) == [False, True]
        assert window.geometry() == original
        assert_header(native)
    finally:
        app.removeEventFilter(trace)
        window.showNormal()
        _wait_until_out_of_fullscreen(window)
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def _check_settings_in_front_of_floating_video(window, presentation, player):
    import objc
    import Quartz

    from tests.test_qt_transcript import until

    main = objc.objc_object(c_void_p=int(window.winId())).window()
    video = objc.objc_object(c_void_p=int(presentation.winId())).window()
    main_id, video_id = main.windowNumber(), video.windowNumber()

    def front_window():
        # A capture of just the Qt scene can look correct while a second
        # window obscures the entire dialog. Inspect actual compositor order.
        windows = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly, 0
        )
        ours = [
            item["kCGWindowNumber"]
            for item in windows
            if item["kCGWindowNumber"] in (main_id, video_id)
        ]
        return ours[0] if len(ours) == 2 else None

    settings = window.findChild(QObject, "downloadSettingsPopup")
    presentation.setGeometry(window.x() + 60, window.y() + 110, 640, 360)
    presentation.requestActivate()
    until(lambda: video.isKeyWindow() and front_window() == video_id)
    geometry = presentation.geometry()
    position = player.property("position")
    settings.open()
    until(lambda: main.isKeyWindow() and front_window() == main_id)
    assert settings.property("opened")
    _post_escape(main)
    until(lambda: not settings.property("visible") and front_window() == video_id)
    assert presentation.geometry() == geometry
    assert player.property("position") == position
    assert player.videoSink().videoFrame().isValid()


@pytest.mark.parametrize("destination", ["embedded", "floating"])
@pytest.mark.parametrize("playing", [True, False])
def test_retiring_fullscreen_exits_native_space(
    tmp_path, monkeypatch, destination, playing
):
    import objc
    from AppKit import (
        NSNotificationCenter,
        NSWindowDidExitFullScreenNotification,
        NSWindowStyleMaskFullScreen,
    )

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "cocoa")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    assert app.platformName() == "cocoa"
    bridge = qt_main.Bridge(None)
    record = saved(tmp_path, "Fullscreen fixture", "MP4")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("real native playback requires ffmpeg")
    subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=15",
            "-t",
            "20",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            record["vodforge_output_path"],
        ],
        check=True,
        timeout=30,
    )
    bridge._runtime.history = [record]
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        assert bridge.openLibraryItem(0)
        player = window.property("mediaPlayer")
        qt_waits.until(
            lambda: player.property("playbackState") == QMediaPlayer.PlayingState,
            "playback to start",
        )
        assert player.property("playbackState") == QMediaPlayer.PlayingState
        if not playing:
            player.pause()
            app.processEvents()
        scene = window.findChild(QObject, "watchPlayerScene")
        presentation = window.findChild(QObject, "watchPresentationWindow")
        scene.setPresentation("fullscreen")
        native = objc.objc_object(c_void_p=int(presentation.winId())).window()
        inline = window.findChild(QObject, "watchVideoSurface")
        elsewhere = window.findChild(QObject, "inlinePlaybackElsewhere")
        qt_waits.until(
            lambda: (
                native.styleMask() & NSWindowStyleMaskFullScreen
                and native.alphaValue() == 1
                and not presentation.property("pendingSpaceEntry")
                and scene.property("activeSurfaceName")
                == "watchPresentationVideoSurface"
                and inline.property("videoSink").videoFrame().isValid()
            ),
            "the player to finish entering its fullscreen Space",
        )
        assert native.styleMask() & NSWindowStyleMaskFullScreen
        assert native.alphaValue() == 1
        # The main window is revealed before the return frame arrives. It
        # must still show the picture, not the "playing elsewhere" overlay.
        assert inline.isVisible() and not elsewhere.isVisible()
        assert inline.property("videoSink").videoFrame().isValid()
        assert scene.property("activeSurfaceName") == "watchPresentationVideoSurface"
        center = NSNotificationCenter.defaultCenter()
        at_exit = []
        observer = center.addObserverForName_object_queue_usingBlock_(
            NSWindowDidExitFullScreenNotification,
            native,
            None,
            lambda note: at_exit.append(note.object().alphaValue()),
        )
        try:
            if destination == "embedded":
                # This is the actual Back route, including its mode retirement.
                scene.closeRequested.emit()
            else:
                scene.setPresentation("floating")
            qt_waits.until(
                lambda: (
                    at_exit
                    and not native.styleMask() & NSWindowStyleMaskFullScreen
                    and not presentation.property("pendingSpaceExit")
                    and scene.property("presentationMode") == destination
                    and presentation.isVisible() is (destination == "floating")
                    and (destination == "floating" or bridge.selection == "Library")
                ),
                f"the player to leave its Space and become {destination}",
            )
            qt_waits.until_settled()
        finally:
            center.removeObserver_(observer)
        # AppKit can show the old window again before the next Qt event.
        # Eventual invisibility alone would miss a dark flash over Watch.
        assert at_exit == [0 if destination == "embedded" else 1]
        assert not native.styleMask() & NSWindowStyleMaskFullScreen
        assert presentation.isVisible() is (destination == "floating")
        assert scene.property("presentationMode") == destination
        if destination == "embedded":
            assert bridge.selection == "Library"
            assert window.property("miniPlayerActive") is playing
        if playing:
            position = player.property("position")
            qt_waits.until(
                lambda: player.property("position") > position,
                "playback to keep advancing",
            )
            assert player.property("position") > position
        else:
            assert bridge.playbackUrl.isEmpty() is (destination == "embedded")
            if destination == "floating":
                _check_settings_in_front_of_floating_video(window, presentation, player)
    finally:
        presentation.showNormal()
        _wait_until_out_of_fullscreen(presentation)
        presentation.close()
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_early_exit_and_native_popout_round_trip(tmp_path, monkeypatch):
    import objc
    from AppKit import (
        NSNotificationCenter,
        NSWindowDidEnterFullScreenNotification,
        NSWindowDidExitFullScreenNotification,
        NSWindowStyleMaskFullScreen,
        NSWindowZoomButton,
    )

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    assert qt_app().platformName() == "cocoa"
    bridge = qt_main.Bridge(None)
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    bridge._playback_record = saved(tmp_path, "Returning video", "MP4")
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    scene = window.findChild(QObject, "watchPlayerScene")
    external = window.findChild(QObject, "watchPresentationWindow")
    native = objc.objc_object(c_void_p=int(external.winId())).window()

    def wait_for(predicate):
        qt_waits.until(
            predicate, "the native player to settle at the requested destination"
        )

    def in_space():
        return bool(native.styleMask() & NSWindowStyleMaskFullScreen)

    entries, exits = [], []
    center = NSNotificationCenter.defaultCenter()
    entry_observer = center.addObserverForName_object_queue_usingBlock_(
        NSWindowDidEnterFullScreenNotification,
        native,
        None,
        lambda _: entries.append(True),
    )
    observer = center.addObserverForName_object_queue_usingBlock_(
        NSWindowDidExitFullScreenNotification,
        native,
        None,
        lambda _: exits.append(True),
    )
    try:
        scene.setPresentation("fullscreen")
        wait_for(in_space)
        # Dismiss while AppKit is entering, before waiting for entry completion.
        QTest.keyClick(external, Qt.Key_Escape)
        wait_for(lambda: len(exits) == 1 and not in_space() and not native.isVisible())
        assert scene.property("presentationMode") == "embedded"
        assert not external.isVisible()
        assert not external.property("pendingSpaceExit")
        assert native.alphaValue() == 0
        scene.setPresentation("floating")
        wait_for(
            lambda: (
                external.isVisible()
                and native.isOnActiveSpace()
                and native.alphaValue() == 1
            )
        )
        external.setGeometry(130, 160, 620, 360)
        qt_waits.until_settled(external)
        original = external.geometry()
        # Exercise the system button path, independently of the Qt command.
        native.standardWindowButton_(NSWindowZoomButton).performClick_(None)
        wait_for(
            lambda: in_space() and scene.property("presentationMode") == "fullscreen"
        )
        assert scene.property("fullscreenReturnMode") == "floating"
        native.toggleFullScreen_(None)
        wait_for(
            lambda: not in_space() and scene.property("presentationMode") == "floating"
        )
        assert external.isVisible() and external.geometry() == original
        assert native.alphaValue() == 1
        scene.setPresentation("fullscreen")
        wait_for(in_space)
        scene.exitPresentation()
        wait_for(
            lambda: (
                len(exits) == 3 and not in_space() and external.geometry() == original
            )
        )
        assert scene.property("presentationMode") == "floating"
        assert not external.property("pendingSpaceExit")
        for origin in ("floating", "embedded"):
            scene.setPresentation(origin)
            wait_for(
                lambda origin=origin: (
                    scene.property("presentationMode") == origin
                    and external.isVisible() is (origin == "floating")
                    and not external.property("pendingSpaceExit")
                    and not external.property("pendingSpaceEntry")
                )
            )
            start = len(entries)
            scene.setPresentation("fullscreen")
            wait_for(lambda start=start: len(entries) == start + 1)
            scene.exitPresentation()
            # Request another entry while AppKit is still restoring the window.
            scene.setPresentation("fullscreen")
            wait_for(lambda start=start: len(entries) == start + 2)
            assert in_space() and not external.property("pendingSpaceEntry")
            assert scene.property("presentationMode") == "fullscreen"
            assert scene.property("fullscreenReturnMode") == origin
            # A subsequent system exit must still be respected.
            native.toggleFullScreen_(None)
            wait_for(lambda origin=origin: scene.property("presentationMode") == origin)
            if origin == "floating":
                assert external.geometry() == original
            else:
                wait_for(lambda: not native.isVisible())
    finally:
        center.removeObserver_(entry_observer)
        center.removeObserver_(observer)
        if in_space():
            external.showNormal()
        _wait_until_out_of_fullscreen(external)
        external.close()
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("close_route", ["mini", "paused_back"])
def test_native_replay_back_keeps_watch_hero_progress_current(
    tmp_path, monkeypatch, close_route
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "cocoa")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("real native playback requires ffmpeg")
    record = saved(tmp_path, "Replay fixture", "MP4")
    record["duration"] = 8
    subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=15",
            "-t",
            "8",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            record["vodforge_output_path"],
        ],
        check=True,
        timeout=30,
    )
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [record]
    progress = bridge._playback_progress
    session = progress.begin(record)
    assert progress.observe(session, PlaybackSnapshot(None, "Paused", 4, 8))
    assert progress.retire(session)
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    bridge.selectHome("Watch")
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    presentation = window.findChild(QObject, "watchPresentationWindow")

    def until(predicate):
        # The fixture plays for several seconds before it ends.
        return _reached(predicate, 20)

    try:
        watch = window.findChild(QObject, "watchBrowseScene")
        label = window.findChild(QObject, "watchHeroProgressLabel")
        projection = watch.property("projection")
        assert label.property("text") == "0:04 / 0:08"
        bridge.playWatchHero(projection["hero"]["owner"])
        player = window.property("mediaPlayer")
        scene = window.findChild(QObject, "watchPlayerScene")
        assert until(lambda: player.property("position") >= 4000)
        scene.setPresentation("fullscreen")
        assert until(lambda: bridge._playback_status == "Ended")
        assert label.property("text") == ""
        # Play at EndOfMedia is the actual replay command, not a synthetic seek.
        scene.togglePlayback()
        assert until(lambda: 1000 <= player.property("position") < 4000)
        scene.setPresentation("floating")
        if close_route == "paused_back":
            player.pause()
            app.processEvents()
        scene.closeRequested.emit()
        if close_route == "mini":
            assert until(
                lambda: window.property("miniPlayerActive") and watch.isVisible()
            )
            player.pause()
        app.processEvents()
        observed = progress.for_record(record)
        assert observed and 1 <= observed.position < 4 and not observed.completed
        assert label.property("text") == "0:0" + str(int(observed.position)) + " / 0:08"
        if close_route == "mini":
            assert watch.property("projection") == projection
            window.findChild(QObject, "miniPlayerClose").activated.emit()
        assert until(lambda: bridge.playbackUrl.isEmpty())
        reopened = PlaybackProgressOwner(progress.path)
        reopened.load()
        assert reopened.for_record(record).position == observed.position
        assert not reopened.for_record(record).completed
    finally:
        presentation.showNormal()
        _wait_until_out_of_fullscreen(presentation)
        presentation.close()
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("surface", ["embedded", "mini", "floating"])
def test_qt_ended_video_retains_frame_and_replays(tmp_path, monkeypatch, surface):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "cocoa")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    media = saved(tmp_path, "Last frame", "MP4")
    media["duration"] = 2
    subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x3399ff:size=320x180:rate=15",
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            media["vodforge_output_path"],
        ],
        check=True,
        timeout=30,
    )
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [media]
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    presentation = window.findChild(QObject, "watchPresentationWindow")

    def until(predicate):
        return _reached(predicate)

    try:
        bridge.selectHome("Library")
        assert bridge.openLibraryItem(0)
        player = window.property("mediaPlayer")
        scene = window.findChild(QObject, "watchPlayerScene")
        assert until(lambda: player.property("position") >= 200)
        if surface == "mini":
            scene.closeRequested.emit()
            output = window.findChild(QObject, "miniVideoSurface")
            assert window.property("miniPlayerActive")
        elif surface == "floating":
            scene.setPresentation("floating")
            output = window.findChild(QObject, "watchPresentationVideoSurface")
        else:
            output = window.findChild(QObject, "watchVideoSurface")
        target = presentation if surface == "floating" else window

        def blue_frame():
            image = target.grabWindow()
            if image.isNull():
                return False
            point = output.mapToScene(QPointF(output.width() / 2, output.height() / 2))
            ratio = image.devicePixelRatio()
            color = image.pixelColor(round(point.x() * ratio), round(point.y() * ratio))
            return color.blue() > 180 and color.red() < 80

        assert until(blue_frame), "fixture must render before EndOfMedia"
        assert until(lambda: player.property("mediaStatus") == QMediaPlayer.EndOfMedia)
        qt_waits.watch(150, "the last frame stays on screen after playback ends")
        assert blue_frame(), (
            "ended playback must retain its frame instead of a blank surface"
        )
        assert bridge._playback_progress.for_record(media).completed
        if surface == "mini":
            window.findChild(QObject, "miniPlayerPause").activated.emit()
        else:
            scene.togglePlayback()
        assert until(lambda: 100 <= player.property("position") < 1000)
        assert until(blue_frame)
        assert not bridge._playback_progress.for_record(media).completed
    finally:
        presentation.close()
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()
