"""Cross-owner Qt scene projections used by Library, Watch and the Run Deck."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QEventLoop,
    QObject,
    QPoint,
    QPointF,
    QSize,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QGuiApplication,
    QInputDevice,
    QPointingDevice,
    QWheelEvent,
)
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtQml import QQmlComponent
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QSignalSpy, QTest

from tests import qt_waits
from tests.test_library_media_recovery import _job, _missing_record
from tests.test_quality_e2e import _isolated_launch
from tests.test_run_identity import make_job
from yt_downloader.download_service import cached_thumbnail_path
from yt_downloader.export_planning import EXPORT_MODES
from yt_downloader.history import history_archive_owner
from yt_downloader.library_annotations import LibraryAnnotation, LibraryAnnotationsError
from yt_downloader.library_artwork_source import ArtworkAsset
from yt_downloader.models import ExportMode, OutputType
from yt_downloader.playback_backend import PlaybackSnapshot
from yt_downloader.playback_progress import PlaybackProgressOwner, WatchedProgress
from yt_downloader.playback_progress_binding import PlaybackProgressBinding
from yt_downloader.product_theme import THEME
from yt_downloader.qt_quick import main as qt_main
from yt_downloader.qt_quick.artwork import QtArtwork, thumbnail_path
from yt_downloader.qt_quick.scene_projection import library_scene, watch_scene
from yt_downloader.run_state import RunStateError
from yt_downloader.support_diagnostics import FailureContext
from yt_downloader.whats_new import NativePreview

_QT_TEST_APP: QGuiApplication | None = None


def qt_app() -> QGuiApplication:
    """Keep Qt's application wrapper alive across scene tests and worker teardown."""
    global _QT_TEST_APP
    if _QT_TEST_APP is None:
        from PySide6.QtQuickControls2 import QQuickStyle

        QQuickStyle.setStyle("Basic")
        _QT_TEST_APP = QGuiApplication.instance() or QGuiApplication([])
    return _QT_TEST_APP


def visual_item(root, name: str):
    """Find a Repeater delegate through its visual parent hierarchy."""
    if root.objectName() == name:
        return root
    for child in root.childItems():
        if found := visual_item(child, name):
            return found
    return None


def select_settings_section(window, section):
    """Visit a page before exercising its controls, including in hidden layout tests."""
    popup = window.findChild(QObject, "downloadSettingsPopup")
    assert popup.property("visible")
    polish_scene(popup.property("contentItem"))
    tab = visual_item(popup.property("contentItem"), "settingsSection_" + section)
    assert tab and tab.isVisible() and tab.isEnabled()
    if popup.property("section") != section:
        tab.activated.emit()
    QCoreApplication.processEvents()
    polish_scene(popup.property("contentItem"))
    qt_waits.until(
        lambda: popup.property("section") == section and tab.property("selected"),
        "the settings section to be selected",
    )
    polish_scene(popup.property("contentItem"))
    assert popup.property("section") == section and tab.property("selected")
    return tab


def _after(step, condition):
    """Run ``step`` before each check, for owners that only move when polled."""

    def check():
        step()
        return condition()

    return check


def _settle_scene(window):
    """Deliver queued work and finish layout, also for a scene that is not shown."""
    QCoreApplication.processEvents()
    polish_scene(window.contentItem())
    qt_waits.until_settled(window)


def _wait_for_analytics_prompt(window):
    popup = window.findChild(QObject, "analyticsConsentPopup")
    qt_waits.until(lambda: popup.property("opened"), "the analytics prompt to open")
    _settle_scene(window)


def _wait_for_startup_restoration(bridge, window, paused_job):
    """The scene restores a paused run into the composer after it is built."""
    if paused_job is not None:
        qt_waits.until(
            lambda: bridge._composer_resume_run_id == paused_job.run_id,
            "the paused run to return to the composer",
        )
    _settle_scene(window)


def polish_scene(item):
    """Complete scheduled nested positioners before measuring their geometry.

    Polishing one child can relayout its parent and delete a sibling that is
    still in this list (a Repeater or Loader rebuilding). Skip items deleted
    since the list was read: PySide then returns a dead wrapper, which on
    Windows CI surfaced as "QMetaObject has no attribute childItems".
    """
    from PySide6.QtQuick import QQuickItem
    from shiboken6 import isValid

    for child in item.childItems():
        if isValid(child) and isinstance(child, QQuickItem):
            polish_scene(child)
    if isValid(item):
        item.ensurePolished()


def settle_popups(window):
    """Let closing popups finish their exit motion before asserting state.

    Shared popups animate out (f9b0b7f), so ``visible`` stays true briefly
    after close(). Imported lazily: that module imports this one.
    """
    from tests.test_qt_popup_toggle_order import settle_liquid

    settle_liquid(window)


def wait_for_scene_frame(window):
    """Wait for the shown or resized scene to present before sending input."""
    assert QTest.qWaitForWindowExposed(window, 3000), "Window was never exposed"
    # Keep queued model updates and QML timers on the ordinary Qt event loop.
    frame = QSignalSpy(window.frameSwapped)
    loop = QEventLoop()
    deadline = QTimer(loop)
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    connection = window.frameSwapped.connect(loop.quit, Qt.QueuedConnection)
    try:
        deadline.start(3000)
        window.update()
        if not frame.count():
            loop.exec()
        assert frame.count(), "Window did not present a frame"
    finally:
        QObject.disconnect(connection)


def hover_pointer(window, point):
    """Move the real cursor as well as delivering the move event.

    Hover admission checks QCursor.pos(). The offscreen platform does not move
    the cursor for QTest.mouseMove, so tests must position it explicitly.
    """
    QCursor.setPos(window.mapToGlobal(point))
    QTest.mouseMove(window, point)


def saved(path: Path, name: str, kind: str, *, category: str = "") -> dict:
    return {
        "id": name,
        "title": name,
        "channel": "One channel",
        "playlist_id": "one-playlist",
        "playlist_title": "One playlist",
        "vodforge_output_dir": str(path),
        "vodforge_output_path": str(path / f"{name}.{kind.lower()}"),
        "vodforge_output_type": kind,
        "vodforge_user_category": category,
    }


def test_qt_library_group_card_counts_saved_variants_like_tk(tmp_path):
    records = [saved(tmp_path, "One", "MP4"), saved(tmp_path, "One", "MP3")]
    groups = library_scene(records, "home")["groups"]
    assert len(groups) == 1
    group = groups[0]
    assert group["count"] == 2
    assert group["videoCount"] == group["audioCount"] == 1
    assert group["summary"] == "2 items · 1 video · 1 audio"
    assert len(set(group["owners"])) == 2
    assert watch_scene(records, "home")["playlists"][0]["count"] == 1


def test_unfiled_video_stays_in_videos_without_becoming_a_playlist(tmp_path):
    named = saved(tmp_path, "Named", "MP4")
    unfiled = {
        **saved(tmp_path, "Star Wars export", "MP4"),
        "playlist_id": None,
        "playlist_title": None,
    }
    records = [named, unfiled]
    playlists = library_scene(records, "playlists")
    videos = library_scene(records, "videos")
    watch = watch_scene(records, "videos")
    assert playlists["counts"]["playlists"] == 1
    assert [group["title"] for group in playlists["groups"]] == ["One playlist"]
    assert {item["title"] for item in videos["media"]} == {"Named", "Star Wars export"}
    assert {item["title"] for item in watch["videos"]} == {"Named", "Star Wars export"}


def test_qt_navigation_returns_to_previous_route_and_top_tabs_open_home(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    bridge = qt_main.Bridge(None)
    try:
        bridge._runtime.history = [saved(tmp_path, "One", "MP4")]
        bridge.selectHome("Library")
        bridge.navigateLibrary("channels")
        channel = bridge.libraryScene["groups"][0]
        bridge.navigateLibraryGroup(channel["kind"], channel["key"])
        bridge.backLibrary()
        assert bridge.libraryScene["route"] == "channels"
        bridge.backLibrary()
        assert bridge.libraryScene["route"] == "home"
        bridge.navigateLibrary("folders")
        bridge.selectHome("Library")
        assert bridge.libraryScene["route"] == "home"
        bridge.selectHome("Watch")
        bridge.navigateWatch("playlists")
        playlist = bridge.watchScene["playlists"][0]
        bridge.navigateWatchGroup(playlist["kind"], playlist["key"])
        bridge.backWatch()
        assert bridge.watchScene["route"] == "playlists"
        assert bridge.openWatchDetails(playlist["owner"])
        bridge.backLibrary()
        assert bridge.selection == "Watch"
        assert bridge.watchScene["route"] == "playlists"
        bridge.selectHome("Watch")
        assert bridge.watchScene["route"] == "home"
    finally:
        bridge.close()


def test_qt_watch_home_rails_show_groups_across_full_width_and_load_on_scroll(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    # A new profile's welcome opens after about a second and would cover the rows.
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    bridge._runtime.history = []
    for index in range(14):
        item = saved(tmp_path, f"Video {index}", "MP4")
        item["playlist_id"] = f"playlist-{index}"
        item["playlist_title"] = f"Playlist {index}"
        bridge._runtime.history.append(item)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.selectHome("Watch")
        for _ in range(5):
            app.processEvents()

        def descendants(item):
            for child in item.childItems():
                yield child
                yield from descendants(child)

        rail = next(
            item
            for item in descendants(window.contentItem())
            if item.objectName() == "watchHomeRail_playlists"
        )
        repeater = next(
            item
            for item in descendants(rail)
            if item.objectName() == "watchHomeGroupRepeater"
        )
        assert rail.isVisible()
        assert rail.width() > window.width() * 0.7
        expected_window = min(
            14, math.ceil(rail.width() / rail.property("cardStride")) + 3
        )
        assert repeater.property("count") == expected_window
        flickable = rail.property("contentItem")
        assert flickable.setProperty("contentX", 600)
        for _ in range(5):
            app.processEvents()
        assert 0 < repeater.property("count") <= expected_window
        assert rail.property("firstCard") > 0
        viewport = window.findChild(QObject, "watchViewport")
        # The recent row now comes first. Bring the playlist rail into view
        # before testing the vertical and horizontal gestures over its cards.
        page = viewport.property("contentItem")
        page.setProperty(
            "contentY",
            min(
                page.property("contentHeight") - page.height() - 200,
                max(0, rail.mapToItem(page, 0, 0).y() - 130),
            ),
        )
        app.processEvents()
        before = page.property("contentY")
        point = rail.mapToScene(QPointF(120, 80))
        assert 0 < point.y() < window.height()
        wheel = QWheelEvent(
            point,
            point,
            QPoint(),
            QPoint(0, -120),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.ScrollUpdate,
            False,
        )
        QGuiApplication.sendEvent(window, wheel)
        for _ in range(5):
            app.processEvents()
        assert viewport.property("contentItem").property("contentY") > before
        rail_before = flickable.property("contentX")
        for phase, delta in ((Qt.ScrollUpdate, -53), (Qt.ScrollMomentum, -61)):
            swipe = QWheelEvent(
                point,
                point,
                QPoint(delta, 0),
                QPoint(),
                Qt.NoButton,
                Qt.NoModifier,
                phase,
                False,
            )
            QGuiApplication.sendEvent(window, swipe)
            app.processEvents()
        assert abs(flickable.property("contentX") - rail_before - 114) <= 1
        assert viewport.property("contentItem").property("contentY") > before
        page_before = viewport.property("contentItem").property("contentY")
        rail_before = flickable.property("contentX")
        touchpad = QPointingDevice(
            "Regression trackpad",
            47,
            QInputDevice.DeviceType.TouchPad,
            QPointingDevice.PointerType.Finger,
            QInputDevice.Capability.Position,
            1,
            0,
        )
        for phase, dx, dy in (
            (Qt.ScrollBegin, -15, -90),
            (Qt.ScrollMomentum, -45, -12),
        ):
            swipe = QWheelEvent(
                point,
                point,
                QPoint(dx, dy),
                QPoint(),
                Qt.NoButton,
                Qt.NoModifier,
                phase,
                False,
                Qt.MouseEventNotSynthesized,
                touchpad,
            )
            QGuiApplication.sendEvent(window, swipe)
            app.processEvents()
        assert viewport.property("contentItem").property("contentY") > page_before
        assert abs(flickable.property("contentX") - rail_before) <= 1
        loaded_before_tab_change = repeater.property("count")
        bridge.select("Activity")
        app.processEvents()
        bridge.select("Watch")
        app.processEvents()
        assert repeater.property("count") == loaded_before_tab_change
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_activity_opens_at_latest_and_tracks_new_lines(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._activity_log_text = "\n".join(f"event {i}" for i in range(200))
    bridge.activityChanged.emit()
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.selectHome("Activity")
        for _ in range(10):
            app.processEvents()
        viewport = window.findChild(QObject, "activityLogViewport")
        log = window.findChild(QObject, "activityLogText")
        flickable = viewport.property("contentItem")
        assert log.property("text").endswith("event 199")
        assert log.property("cursorPosition") == len(log.property("text"))
        assert (
            abs(
                flickable.property("contentY")
                - (flickable.property("contentHeight") - viewport.height())
            )
            <= 2
        )
        bridge._append_activity_line("event 200")
        for _ in range(10):
            app.processEvents()
        assert log.property("text").endswith("event 200")
        assert log.property("cursorPosition") == len(log.property("text"))
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_library_group_menu_selects_every_saved_variant(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [
        saved(tmp_path, "One", "MP4"),
        saved(tmp_path, "One", "MP3"),
    ]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        app.processEvents()
        scene = window.findChild(QObject, "libraryBrowseScene")
        flow = window.findChild(QObject, "libraryGroupFlow")
        card = next(
            item
            for item in flow.childItems()
            if str(item.property("accessibilityLabel") or "").startswith(
                "One playlist, "
            )
        )
        more = next(
            item
            for item in card.childItems()
            if item.objectName() == "libraryGroupMore"
        )
        more.activated.emit()
        app.processEvents()
        menu = window.findChild(QObject, "libraryGroupMenu")
        assert menu.property("visible")
        window.findChild(QObject, "libraryGroupSelectButton").activated.emit()
        app.processEvents()
        settle_popups(window)
        assert not menu.property("visible")
        assert scene.property("selectionMode")
        targets = scene.property("selectedGroups").toVariant()
        assert len(targets) == 1
        assert scene.property("selectedEntityCount") == 1
        assert set(bridge.resolveLibrarySelection(targets)) == set(
            bridge.libraryScene["groups"][0]["owners"]
        )
        assert bridge.resolveLibrarySelection(targets + targets) == []
        bridge.navigateLibrary("all")
        assert bridge.resolveLibrarySelection(targets) == []
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_library_group_cards_remain_visible_across_home_and_group_routes(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, "One", "MP4")]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        flow = window.findChild(QObject, "libraryGroupFlow")
        home_slot = window.findChild(QObject, "libraryHomeGroupsSlot")
        route_slot = window.findChild(QObject, "libraryRouteGroupsSlot")
        for route in ("home", "channels", "playlists", "home"):
            bridge.navigateLibrary(route)
            for _ in range(3):
                app.processEvents()
            slot = home_slot if route == "home" else route_slot
            assert slot.isVisible(), route
            assert slot.height() >= 178, route
            assert flow.isVisible(), route
            assert any(
                child.isVisible()
                and child.height() == 178
                and child.property("accessibilityLabel")
                for child in flow.childItems()
            ), route
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_settings_extra_tags_reach_existing_download_job(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    try:
        assert bridge.setExtraTags("  one, two ,, three ")
        assert bridge.extraTags == "  one, two ,, three "
        assert not bridge.setExtraTags("x" * 81)
        assert bridge.extraTags == "  one, two ,, three "
        observed = []

        def intercept_start(*args, **kwargs):
            observed.append(kwargs)
            raise ValueError("intercepted before network work")

        monkeypatch.setattr(bridge._runtime, "start", intercept_start)
        bridge.submit("https://example.com/watch?v=abcdefghijk", "MP4")
        assert observed[0]["tags"] == ["one", "two", "three"]
        job = bridge._runtime.prepare_job(
            "https://example.com/watch?v=abcdefghijk",
            tmp_path,
            "MP4",
            "Everyday",
            tags=observed[0]["tags"],
        )
        assert job.tags == ["one", "two", "three"]
    finally:
        bridge.close()


@pytest.mark.parametrize("cause", ["missing_retry_url", "write_failed"])
def test_qt_unsaved_source_shows_shared_guidance_without_clearing_entry(
    tmp_path, monkeypatch, cause
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    accepted = []
    bridge.sourceAccepted.connect(lambda: accepted.append(True))
    try:

        def refuse(*_args, **_kwargs):
            raise RunStateError(
                "PRIVATE journal path and technical write details",
                cause=cause,
                stage="journal_write",
            )

        monkeypatch.setattr(bridge._runtime, "start", refuse)
        assert not bridge.submit("https://www.youtube.com/watch?v=qtRetry01A", "MP4")
        assert "PRIVATE" not in bridge.status
        assert "No download was started." in bridge.status
        assert ("Paste a valid web link" in bridge.status) == (
            cause == "missing_retry_url"
        )
        assert accepted == []
    finally:
        bridge.close()


def test_qt_appearance_refreshes_shared_material_and_saved_palette(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        original = window.property("glassSurfaceColor")
        before = bridge._theme_materials.requestImage(
            "button/120/40/normal/0/r0", QSize(), QSize()
        )
        before_icon = bridge._theme_materials.requestImage(
            "icon/settings.png/r0", QSize(), QSize()
        )
        before_accent = qt_main.THEME["accent"]
        assert bridge.setAppearance("Cobalt", bridge.customAccent)
        for _ in range(5):
            app.processEvents()
        assert bridge.themeRevision == 1
        assert window.property("glassSurfaceColor") != original
        after = bridge._theme_materials.requestImage(
            "button/120/40/normal/0/r1", QSize(), QSize()
        )
        after_icon = bridge._theme_materials.requestImage(
            "icon/settings.png/r1", QSize(), QSize()
        )
        assert before != after
        assert before_accent != qt_main.THEME["accent"]
        assert before_icon != after_icon
        for image, expected in (
            (before_icon, before_accent),
            (after_icon, qt_main.THEME["accent"]),
        ):
            pixels = (
                image.pixelColor(x, y)
                for y in range(image.height())
                for x in range(image.width())
            )
            assert (
                next(pixel.name() for pixel in pixels if pixel.alpha() == 255)
                == expected
            )
        assert not bridge.setAppearance("Custom accent", "unsafe")
        assert bridge.appearanceTheme == "Cobalt"
        bridge._save_preferences()
    finally:
        bridge.close()
        del engine
    reopened = qt_main.Bridge(None)
    try:
        assert reopened.appearanceTheme == "Cobalt"
    finally:
        reopened.close()


def test_qt_player_related_uses_saved_variant_owner_and_replaces_selected_media(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    first = saved(tmp_path, "First", "MP4")
    second = saved(tmp_path, "Second", "MP4")
    (tmp_path / "First.mp4").write_bytes(b"fixture one")
    (tmp_path / "Second.mp4").write_bytes(b"fixture two")
    bridge = qt_main.Bridge(None)
    try:
        bridge._runtime.history = [first, second]
        assert bridge.openLibraryItem(0)
        scene = bridge.playerScene
        assert scene["title"] == "First"
        assert [item["title"] for item in scene["upNext"]] == ["Second"]
        assert scene["source"] and scene["output"]
        bridge._runtime.history = [second, first]
        bridge.historyChanged.emit()
        assert bridge.playerScene["title"] == "First"
        assert bridge.playPlayerRelated(scene["upNext"][0]["owner"])
        assert bridge.playerScene["title"] == "Second"
        assert Path(bridge.playbackUrl.toLocalFile()) == tmp_path / "Second.mp4"
        assert not bridge.playPlayerRelated("unknown-saved-owner")
    finally:
        bridge.close()


def test_qt_library_description_uses_current_detail_owner_and_shared_annotations(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    first = saved(tmp_path, "First", "MP4")
    second = saved(tmp_path, "Second", "MP4")
    first["webpage_url"] = "https://example.com/media/first"
    bridge = qt_main.Bridge(None)
    try:
        bridge._runtime.history = [first, second]
        owners = [item["owner"] for item in bridge.collectionCandidates]
        assert bridge.openLibraryDetails(owners[0])
        assert bridge.copyLibraryFact(owners[0], "source", "Channel")
        assert QGuiApplication.clipboard().text() == "One channel"
        assert not bridge.copyLibraryFact(owners[1], "source", "Channel")
        assert not bridge.copyLibraryFact(owners[0], "source", "Unknown")
        opened = []
        monkeypatch.setattr(
            qt_main,
            "QDesktopServices",
            SimpleNamespace(openUrl=lambda url: opened.append(url.toString()) or True),
        )
        assert bridge.openLibrarySource(owners[0])
        assert opened == ["https://example.com/media/first"]
        assert bridge.libraryDetail["userDescription"] is False
        assert not bridge.saveLibraryDescription(owners[1], "Wrong subject")
        assert bridge.saveLibraryDescription(owners[0], "A private description")
        assert bridge.libraryDetail["description"] == "A private description"
        assert bridge.libraryDetail["userDescription"] is True
        assert not bridge.saveLibraryDescription(owners[0], "x" * 10_001)
        assert bridge.editLibraryTag(owners[0], " Travel ", False)
        assert bridge.editLibraryTag(owners[0], "travel", False)
        assert bridge.libraryDetail["tags"] == ["Travel"]
        assert not bridge.editLibraryTag(owners[1], "Wrong subject", False)
        assert not bridge.editLibraryTag(owners[0], "x" * 81, False)
        assert bridge.editLibraryTag(owners[0], "TRAVEL", True)
        assert bridge.libraryDetail["tags"] == []
        assert bridge.saveLibraryNote(owners[0], "A private note")
        assert bridge.libraryDetail["note"] == "A private note"
        assert not bridge.saveLibraryNote(owners[1], "Wrong subject")
        bridge.returnLibraryDetails()
        assert not bridge.saveLibraryDescription(owners[0], "Closed detail")
        assert not bridge.editLibraryTag(owners[0], "Closed detail", False)
        assert not bridge.saveLibraryNote(owners[0], "Closed detail")
    finally:
        bridge.close()


def test_qt_folder_browser_uses_shared_model_and_preserves_version_context(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    video = saved(tmp_path, "Same source", "MP4")
    audio = saved(tmp_path, "Same source", "MP3")
    Path(video["vodforge_output_path"]).write_bytes(b"video")
    Path(audio["vodforge_output_path"]).write_bytes(b"audio")
    video["webpage_url"] = audio["webpage_url"] = "https://example.com/same"
    bridge = qt_main.Bridge(None)
    try:
        bridge._runtime.history = [video, audio]
        bridge.navigateLibrary("folders")
        qt_waits.until(
            _after(bridge._pump, lambda: not bridge.libraryFolders["checkingFolder"]),
            "the folder check to finish",
        )
        root = bridge.libraryFolders
        assert root["mode"] == "folders"
        assert len(root["locations"]) == 1
        assert root["path"] == root["locations"][0]["key"]
        folder = bridge.libraryFolders
        assert folder["path"]
        media = next(item for item in folder["components"] if item["kind"] == "media")
        assert media["count"] == 2
        assert bridge.selectLibraryFolderComponent(media["key"])
        assert bridge.libraryFolders["selectedKey"] == media["key"]
        inspector = bridge.libraryFolderInspector
        assert inspector["title"] == "Same source"
        assert len(inspector["versions"]) == 2
        assert bridge.chooseLibraryFolderInspectorVersion(
            inspector["versions"][1]["owner"]
        )
        assert bridge.libraryFolderInspector["type"] == "MP3"
        assert not bridge.chooseLibraryFolderInspectorVersion("stale-owner")
        assert bridge.openSelectedLibraryFolderDetail()
        detail = bridge.libraryDetail
        assert detail["fromFolders"] is True
        assert detail["type"] == "MP3"
        assert len(detail["versions"]) == 2
        assert bridge.chooseLibraryVersion(detail["versions"][1]["owner"])
        assert bridge.libraryDetail["type"] == "MP3"
        assert not bridge.chooseLibraryVersion("stale-owner")
        bridge.returnLibraryDetails()
        assert bridge.libraryScene["route"] == "folders"
        assert bridge.libraryFolders["path"] == folder["path"]
        bridge.upLibraryFolder()
        assert bridge.libraryFolders["path"] == folder["path"]
        bridge.navigateLibraryFolders("all")
        assert bridge.libraryFolders["mode"] == "all"
        assert bridge.libraryFolders["path"] == ""
        assert all(
            row["kind"] == "media" for row in bridge.libraryFolders["components"]
        )
    finally:
        bridge.close()


def test_my_files_breadcrumbs_only_navigate_saved_ancestors(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [
        saved(tmp_path / "channel-a", "One", "MP4"),
        saved(tmp_path / "channel-b", "Two", "MP4"),
    ]
    for row in bridge._runtime.history:
        Path(row["vodforge_output_path"]).parent.mkdir(parents=True)
        Path(row["vodforge_output_path"]).write_bytes(b"video")
    try:
        bridge.select("Library")
        bridge.navigateLibrary("folders")
        qt_waits.until(
            _after(bridge._pump, lambda: not bridge.libraryFolders["checkingFolder"]),
            "the folder check to finish",
        )
        root = bridge.libraryFolders
        assert root["path"] == str(tmp_path)
        assert [crumb["label"] for crumb in root["breadcrumbs"]] == [tmp_path.name]
        folder = next(
            item for item in root["components"] if item["title"] == "channel-a"
        )
        assert bridge.openLibraryFolderComponent(folder["key"])
        assert [crumb["label"] for crumb in bridge.libraryFolders["breadcrumbs"]] == [
            tmp_path.name,
            "channel-a",
        ]
        assert not bridge.openLibraryBreadcrumb(str(tmp_path.parent))
        assert bridge.openLibraryBreadcrumb(str(tmp_path))
        assert bridge.libraryFolders["path"] == str(tmp_path)
    finally:
        bridge.close()


def test_folder_issues_are_distinct_from_full_forge_run_deck(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, "Completed", "MP4")]
    (tmp_path / "Completed.mp4").write_bytes(b"saved")
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        bridge.select("Library")
        bridge.navigateLibrary("folders")
        bridge.navigateLibraryFolders("issues")
        for _ in range(5):
            app.processEvents()
        assert bridge.runDeck["count"] == 1
        assert bridge.libraryFolders["count"] == 0
        assert (
            window.findChild(QObject, "libraryFolderLocationHeading").property("text")
            == "Issues & Recovery"
        )
        assert "Missing saved files" in window.findChild(
            QObject, "libraryFolderActivityExplanation"
        ).property("text")
        assert (
            window.findChild(QObject, "libraryFolderEmptyLabel").property("text")
            == "Nothing needs recovery."
        )
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_missing_saved_media_scans_on_entry_and_refreshes_one_item(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    original = _job(tmp_path)
    original.output_dir.mkdir()
    first = _missing_record(original)
    second = {
        **first,
        "id": "second",
        "title": "Second missing",
        "vodforge_output_path": str(original.output_dir / "Second missing.mp3"),
    }
    bridge._runtime.history = [first, second]
    try:
        bridge.select("Library")
        bridge.navigateLibraryFolders("issues")
        qt_waits.until(
            _after(
                bridge._pump,
                lambda: not bridge.libraryFolders["checkingAvailability"],
            ),
            "the availability check to finish",
        )
        issues = bridge.libraryFolders
        assert not issues["checkingAvailability"]
        assert {row["title"] for row in issues["components"]} == {
            "Missing media",
            "Second missing",
        }
        assert all(row["kind"] == "missing" for row in issues["components"])
        first_issue = next(
            row for row in issues["components"] if row["title"] == "Missing media"
        )
        assert bridge.selectLibraryFolderComponent(first_issue["key"])
        assert bridge.libraryFolderInspector["canRedownload"]
        assert bridge.libraryFolderInspector["settings"]["source"] == original.url
        Path(first["vodforge_output_path"]).write_bytes(b"restored")
        bridge._queue_availability_scan([dict(first)], full=False)
        qt_waits.until(
            _after(bridge._pump, lambda: bridge.libraryFolders["count"] == 1),
            "the restored file to leave the issues list",
        )
        assert [row["title"] for row in bridge.libraryFolders["components"]] == [
            "Second missing"
        ]
        assert bridge.libraryFolderInspector.get("missing") is not True
    finally:
        bridge.close()


def test_missing_file_retry_stays_in_issues_until_saved_file_is_present(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    original = _job(tmp_path)
    original.output_dir.mkdir()
    row = _missing_record(original)
    bridge._runtime.history = [row]
    bridge._runtime._make_worker = lambda job: setattr(
        bridge._runtime, "active_job", job
    )
    try:
        bridge.select("Library")
        bridge.navigateLibraryFolders("issues")
        qt_waits.until(
            _after(
                bridge._pump,
                lambda: not bridge.libraryFolders["checkingAvailability"],
            ),
            "the availability check to finish",
        )
        issue = bridge.libraryFolders["components"][0]
        assert bridge.selectLibraryFolderComponent(issue["key"])
        assert bridge.downloadSelectedIssue()
        active = bridge._runtime.active_job
        assert active is not None and active.run_id != original.run_id
        assert active.recovery_reason == "missing_media"
        assert bridge.selection == "Library"
        assert bridge.libraryFolderInspector["status"] == "Preparing"
        bridge._runtime.events.put(("status", "Downloading media — 2.3 MB/s"))
        bridge._pump()
        assert bridge.libraryFolderInspector["status"] == "Downloading"
        assert bridge.libraryFolders["count"] == 1
        assert (
            sum(
                path is not None
                for path in bridge._folder_browser._all_directories.values()
            )
            == 1
        )
        bridge._runtime.events.put(("error", "Test failure"))
        bridge._pump()
        assert bridge.libraryFolders["count"] == 1
        assert bridge.libraryFolderInspector["status"] == "Failed"
        assert bridge.downloadSelectedIssue()
        Path(row["vodforge_output_path"]).write_bytes(b"recovered")
        bridge._runtime.events.put(("done", "Complete"))
        bridge._pump()
        qt_waits.until(
            _after(bridge._pump, lambda: bridge.libraryFolders["count"] == 0),
            "the recovered file to leave the issues list",
        )
        assert bridge.libraryFolders["count"] == 0
        assert bridge.selection == "Library"
    finally:
        bridge.close()


def test_missing_legacy_file_can_choose_settings_in_issues(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    original = _job(tmp_path)
    original.output_dir.mkdir()
    row = _missing_record(original)
    row.pop("vodforge_retry_job")
    bridge._runtime.history = [row]
    bridge._runtime._make_worker = lambda job: setattr(
        bridge._runtime, "active_job", job
    )
    try:
        bridge.select("Library")
        bridge.navigateLibraryFolders("issues")
        qt_waits.until(
            _after(
                bridge._pump,
                lambda: not bridge.libraryFolders["checkingAvailability"],
            ),
            "the availability check to finish",
        )
        issue = bridge.libraryFolders["components"][0]
        assert bridge.selectLibraryFolderComponent(issue["key"])
        settings = bridge.libraryFolderInspector["settings"]
        assert settings["source_editable"]
        assert not bridge.downloadSelectedIssue()
        bridge.chooseIssueOutputUrl(QUrl.fromLocalFile(str(original.output_dir)))
        bridge.setIssueRetrySetting("export_mode", ExportMode.EVERYDAY.value)
        bridge.setIssueRetrySetting("quality", "1080p Full HD")
        assert bridge.downloadSelectedIssue()
        assert bridge._runtime.active_job.recovery_reason == "missing_media"
        assert bridge._runtime.active_job.single_video_only
        assert bridge.selection == "Library"
        assert bridge.libraryFolders["count"] == 1
    finally:
        bridge.close()


def test_unavailable_saved_location_is_not_reported_as_a_missing_file(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    monkeypatch.setattr(qt_main, "history_media_file_state", lambda _row: "unavailable")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, "Offline", "MP4")]
    try:
        bridge.select("Library")
        bridge.navigateLibraryFolders("issues")
        qt_waits.until(
            _after(
                bridge._pump,
                lambda: not bridge.libraryFolders["checkingAvailability"],
            ),
            "the availability check to finish",
        )
        assert bridge.libraryFolders["count"] == 0
        assert not bridge.libraryFolders["availabilityError"]
    finally:
        bridge.close()


def test_issue_inspector_retries_with_selected_settings_and_stays_until_success(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    stopped = make_job(tmp_path)
    stopped.terminal_status = "Stopped"
    stopped.preview_info = {"title": "Interrupted sample"}
    bridge._runtime.recovery.terminal_attempt(stopped, "Stopped", "Canceled")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    bridge._runtime._make_worker = lambda job: setattr(
        bridge._runtime, "active_job", job
    )
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        bridge.select("Library")
        bridge.navigateLibraryFolders("issues")
        issue = bridge.libraryFolders["components"][0]
        assert issue["kind"] == "activity"
        assert bridge.selectLibraryFolderComponent(issue["key"])
        assert bridge.selection == "Library"
        assert bridge.libraryFolderInspector["settings"]["output_dir"] == str(tmp_path)
        for name in (
            "libraryIssueInspector",
            "libraryIssueOutputFolder",
            "libraryIssueFormat",
            "libraryIssueMode",
            "libraryIssueQuality",
            "libraryIssueOptions",
            "libraryIssueDownload",
        ):
            assert window.findChild(QObject, name) is not None
        window.findChild(QObject, "libraryIssueRetrySettingsHeading").activated.emit()
        app.processEvents()
        destination = window.findChild(QObject, "libraryIssueOutputFolder")
        assert destination.property("path") == str(tmp_path)
        assert destination.property("interactive")
        assert destination.findChild(QObject, "outputPathText") is not None
        mode_selector = window.findChild(QObject, "libraryIssueModeSelector")
        mode_button = window.findChild(QObject, "libraryIssueMode")
        closed_height = mode_selector.property("height")
        saved_mode = bridge.libraryFolderInspector["settings"]["export_mode"]
        mode_button.activated.emit()
        app.processEvents()
        assert mode_selector.property("expanded")
        qt_waits.until(
            lambda: mode_selector.property("reveal") >= 1,
            "the mode selector to finish opening",
        )
        assert mode_selector.property("reveal") == 1
        qt_waits.until(
            lambda: mode_selector.property("height") > closed_height,
            "the open mode selector to grow",
        )
        assert mode_selector.property("height") > closed_height
        assert bridge.libraryFolderInspector["settings"]["export_mode"] == saved_mode
        mode_option = visual_item(
            mode_selector, "libraryIssueModeSelector_option_Manual Override"
        )
        assert mode_option is not None
        mode_option.activated.emit()
        app.processEvents()
        issue_panel = window.findChild(QObject, "libraryIssueInspector")
        scroll_content = issue_panel.property("contentItem")
        deadline = time.monotonic() + qt_waits.TIMEOUT_SECONDS
        while scroll_content.property("contentY") <= 0 and time.monotonic() < deadline:
            qt_waits.pump(20)
        assert bridge.libraryFolderInspector["settings"]["export_mode"] == (
            "Manual Override"
        )
        assert mode_selector.property("expanded")
        manual_controls = window.findChild(QObject, "libraryIssueManualMp4")
        quality_selector = window.findChild(QObject, "libraryIssueQualitySelector")
        assert manual_controls is not None and manual_controls.property("visible")
        assert quality_selector is not None
        qt_waits.until(
            lambda: (
                manual_controls.mapToItem(issue_panel, QPointF(0, 0)).y()
                < issue_panel.height() * 0.55
            ),
            "the manual settings to scroll into view",
        )
        manual_top = manual_controls.mapToItem(issue_panel, QPointF(0, 0)).y()
        assert manual_top < issue_panel.height() * 0.55, (
            issue_panel.property("contentItem").property("contentY"),
            issue_panel.property("contentItem").property("contentHeight"),
            manual_controls.y(),
        )
        assert (
            mode_option.mapToItem(issue_panel, QPointF(0, mode_option.height())).y()
            <= manual_controls.mapToItem(issue_panel, QPointF(0, 0)).y()
            < quality_selector.mapToItem(issue_panel, QPointF(0, 0)).y()
        )
        quality_button = window.findChild(QObject, "libraryIssueQuality")
        options_button = window.findChild(QObject, "libraryIssueOptions")
        quality_button.activated.emit()
        options_button.activated.emit()
        # Measure the final layout, after both sections finish expanding.
        qt_waits.until(
            lambda: quality_selector.property("reveal") >= 1,
            "the quality selector to finish opening",
        )
        qt_waits.until_settled(window)
        app.processEvents()
        download_button = window.findChild(QObject, "libraryIssueDownload")
        polish_scene(issue_panel)
        max_scroll = scroll_content.property("contentHeight") - scroll_content.height()
        assert max_scroll > 0
        scroll_content.setProperty("contentY", max_scroll)
        app.processEvents()
        download_top = download_button.mapToItem(issue_panel, QPointF(0, 0)).y()
        download_bottom = download_button.mapToItem(
            issue_panel, QPointF(0, download_button.height())
        ).y()
        # Submit stays pinned beneath the settings viewport at either scroll extreme.
        assert issue_panel.height() <= download_top < download_bottom
        assert (
            download_button.mapToScene(QPointF(0, download_button.height())).y()
            <= window.height()
        )
        scroll_content.setProperty("contentY", 0)
        app.processEvents()
        assert download_button.mapToItem(issue_panel, QPointF(0, 0)).y() == download_top
        options_button.activated.emit()
        quality_button.activated.emit()
        scroll_content.setProperty("contentY", 0)
        app.processEvents()
        before_scroll = mode_selector.mapToItem(issue_panel, QPointF(0, 0)).y()
        scroll_content.setProperty("contentY", 180)
        app.processEvents()
        assert mode_selector.property("expanded")
        assert mode_selector.mapToItem(issue_panel, QPointF(0, 0)).y() < before_scroll
        assert issue_panel.property("clip") is True
        scroll_content.setProperty("contentY", 0)
        mode_button.activated.emit()
        app.processEvents()
        assert not mode_selector.property("expanded")
        bridge.setIssueRetrySetting("quality", "720p HD")
        app.processEvents()
        assert manual_controls is not None and manual_controls.property("visible")
        original_forge_manual = bridge.manualValues
        preset_selector = manual_controls.findChild(QObject, "manualPresetSelector")
        preset_button = manual_controls.findChild(QObject, "manualPresetButton")
        old_preset = bridge.libraryFolderInspector["settings"]["manual"][
            "manual_preset"
        ]
        preset_button.activated.emit()
        app.processEvents()
        assert preset_selector.property("expanded")
        assert (
            bridge.libraryFolderInspector["settings"]["manual"]["manual_preset"]
            == old_preset
        )
        preset_option = visual_item(preset_selector, "manualPresetSelector_option_slow")
        assert preset_option is not None
        preset_option.activated.emit()
        app.processEvents()
        assert (
            bridge.libraryFolderInspector["settings"]["manual"]["manual_preset"]
            == "slow"
        )
        assert preset_selector.property("expanded")
        preset_button.activated.emit()
        app.processEvents()
        assert not preset_selector.property("expanded")
        bridge.setIssueManualValue("manual_rate_control", "Quality")
        bridge.setIssueManualValue("manual_crf", "99")
        assert not bridge.downloadSelectedIssue()
        assert bridge._runtime.active_job is None
        assert bridge.libraryFolders["count"] == 1
        bridge.setIssueManualValue("manual_crf", "19")
        assert bridge.manualValues == original_forge_manual
        assert bridge.downloadSelectedIssue()
        first = bridge._runtime.active_job
        assert first is not None
        assert first.quality_label == "720p HD"
        assert first.export_mode.value == "Manual Override"
        assert first.manual_settings.video_crf == 19
        assert first.preview_info["vodforge_issue_retry"] is True
        assert bridge.selection == "Library"
        assert bridge.libraryFolders["count"] == 1
        assert bridge.libraryFolderInspector["status"] == "Preparing"
        bridge._runtime.events.put(("status", "Downloading media — 2.3 MB/s"))
        bridge._pump()
        app.processEvents()
        assert bridge.libraryFolderInspector["status"] == "Downloading"
        assert bridge.libraryFolders["components"][0]["detail"] == "Downloading"
        bridge._runtime.events.put(("status", "Video 1 of 1 — transcoding"))
        bridge._pump()
        app.processEvents()
        assert bridge.libraryFolderInspector["status"] == "Transcoding"
        fresh_metadata = {"id": "abc123", "title": "Refreshed metadata"}
        bridge._runtime.recovery.metadata_observed(first, fresh_metadata)
        bridge._runtime.events.put(
            ("job_metadata", {"job": first, "info": fresh_metadata})
        )
        bridge._runtime.poll()
        assert first.preview_info["vodforge_issue_retry"] is True
        persisted = bridge._runtime.recovery.store.load()
        assert persisted is not None
        assert persisted["job"]["preview_info"]["vodforge_issue_retry"] is True
        assert bridge.libraryFolders["count"] == 1
        assert not bridge.downloadSelectedIssue()
        bridge._runtime._finish("error", "Test failure")
        bridge.historyChanged.emit()
        assert bridge.libraryFolders["count"] == 1
        assert bridge.libraryFolderInspector["status"] == "Failed"
        assert bridge.downloadSelectedIssue()
        completed = bridge._runtime.active_job
        assert completed is not None and completed.run_id != first.run_id
        bridge._runtime._finish("done", "Done")
        bridge._runtime.history = [
            {
                **saved(tmp_path, "Interrupted sample", "MP4"),
                "vodforge_run_id": completed.run_id,
            }
        ]
        bridge.historyChanged.emit()
        assert bridge.libraryFolders["count"] == 0
        assert bridge.selection == "Library"
        normal = make_job(tmp_path)
        bridge._runtime.active_job = normal
        bridge.historyChanged.emit()
        assert bridge.libraryFolders["count"] == 0
        app.processEvents()
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_issue_without_saved_source_requires_new_source_in_same_retry_path(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    stopped = make_job(tmp_path)
    stopped.url = ""
    stopped.urls = []
    stopped.terminal_status = "Stopped"
    stopped.preview_info = {"title": "Missing source"}
    bridge._runtime.recovery.terminal_attempt(stopped, "Stopped", "Canceled")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    bridge._runtime._make_worker = lambda job: setattr(
        bridge._runtime, "active_job", job
    )
    try:
        bridge.select("Library")
        bridge.navigateLibraryFolders("issues")
        issue = bridge.libraryFolders["components"][0]
        assert bridge.selectLibraryFolderComponent(issue["key"])
        assert bridge.libraryFolderInspector["settings"]["source_editable"]
        assert not bridge.downloadSelectedIssue()
        assert bridge.libraryFolders["count"] == 1
        bridge.setIssueRetrySource("https://www.youtube.com/watch?v=abc123")
        assert bridge.downloadSelectedIssue()
        assert bridge._runtime.active_job.url == (
            "https://www.youtube.com/watch?v=abc123"
        )
        assert bridge.selection == "Library"
        assert bridge.libraryFolders["count"] == 1
    finally:
        bridge.close()


def test_removing_queued_issue_retry_removes_it_from_issues(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    stopped = make_job(tmp_path)
    stopped.terminal_status = "Stopped"
    stopped.preview_info = {"title": "Retry later"}
    bridge._runtime.recovery.terminal_attempt(stopped, "Stopped", "Canceled")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    active = make_job(tmp_path)
    active.url = "https://www.youtube.com/watch?v=another"
    active.urls = [active.url]
    bridge._runtime.recovery.begin(active)
    bridge._runtime.active_job = active
    try:
        bridge.select("Library")
        bridge.navigateLibraryFolders("issues")
        assert bridge.selectLibraryFolderComponent(
            bridge.libraryFolders["components"][0]["key"]
        )
        assert bridge.downloadSelectedIssue()
        queued = bridge._runtime.queued[0]
        assert bridge.libraryFolderInspector["status"] == "Queued"
        bridge._status = "Downloading active media"
        feedback = []
        bridge.operationFeedback.connect(feedback.append)
        assert bridge.removeQueued(queued.run_id)
        assert bridge.status == "Downloading active media"
        assert feedback == ["Queued run removed."]
        assert bridge.libraryFolders["count"] == 0
        assert bridge._runtime.recovered == []
        assert bridge._runtime.recovery.store.load_queued_jobs() == []
    finally:
        bridge.close()


def test_qt_folder_inspector_follows_tk_selection_and_compact_detail(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    record = saved(tmp_path, "Selected", "MP4")
    record["description"] = "Visible description for the selected saved item."
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [record]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.resize(1100, 740)
        bridge.select("Library")
        bridge.navigateLibraryFolders("all")
        media = next(
            row for row in bridge.libraryFolders["components"] if row["kind"] == "media"
        )
        app.processEvents()
        assert not window.grabWindow().isNull()
        assert window.findChild(QObject, "libraryFolderBrowser").property(
            "showInspector"
        )
        assert not window.findChild(QObject, "libraryFolderDetailsPanel").property(
            "visible"
        )
        listing = window.findChild(QObject, "libraryFolderList")
        button = next(
            item
            for item in listing.childItems()
            if item.objectName() == "libraryFolderComponent_" + media["key"]
        )
        button.activated.emit()
        app.processEvents()
        inspector = window.findChild(QObject, "libraryFolderInspector")
        assert inspector.property("visible")
        assert window.findChild(QObject, "libraryFolderDetailsPanel").property(
            "visible"
        )
        assert round(inspector.property("width")) == 380
        assert bridge.libraryFolders["selectedKey"] == media["key"]
        panel = window.findChild(QObject, "libraryFolderDetailsPanel")
        open_details = window.findChild(QObject, "libraryFolderOpenDetails")
        assert 130 <= panel.height() <= 240
        footer = window.findChild(QObject, "libraryInspectorActionFooter")
        footer_top = footer.mapToItem(None, 0, 0).y()
        assert panel.mapToItem(None, 0, panel.height()).y() < footer_top
        assert open_details.parentItem() is footer
        assert open_details.isVisible()
        assert abs(open_details.mapToItem(None, 0, 0).y() - footer_top) <= 1
        footer_bottom = footer.mapToItem(None, 0, footer.height()).y()
        description_tab = window.findChild(QObject, "libraryFolderDescriptionTab")
        tab_top = description_tab.mapToItem(None, 0, 0).y()
        description_tab.activated.emit()
        app.processEvents()
        assert abs(description_tab.mapToItem(None, 0, 0).y() - tab_top) < 1
        assert abs(footer.mapToItem(None, 0, footer.height()).y() - footer_bottom) <= 1
        assert (
            0
            <= footer.mapToItem(None, 0, 0).y()
            - panel.mapToItem(None, 0, panel.height()).y()
            <= 10
        )
        assert (
            window.findChild(QObject, "libraryFolderDescriptionScroll").height() >= 120
        )
        assert (
            window.findChild(QObject, "libraryFolderDescriptionText").property("text")
            == record["description"]
        )
        assert window.findChild(QObject, "libraryFolderDescriptionHeading").property(
            "visible"
        )

        window.resize(820, 560)
        app.processEvents()
        assert not inspector.property("visible")
        compact = window.findChild(QObject, "libraryFolderCompactDetails")
        assert compact.property("visible")
        selected_owner = bridge.libraryFolderInspector["owner"]
        compact.activated.emit()
        assert bridge.libraryScene["route"] == "detail"
        assert bridge.libraryDetail["owner"] == selected_owner
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_folder_description_attests_real_rendered_visibility(tmp_path, monkeypatch):
    environment, *_ = _isolated_launch(tmp_path)
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    title = "A selected archive title with enough words to occupy more than two lines in the inspector rail"
    record = saved(tmp_path / ("very-long-folder-name-" * 5), title, "MP4")
    record["description"] = "Visible description. " * 80
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [record]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        window.resize(1100, 740)
        bridge.select("Library")
        bridge.navigateLibraryFolders("all")
        media = next(
            row for row in bridge.libraryFolders["components"] if row["kind"] == "media"
        )
        app.processEvents()
        listing = window.findChild(QObject, "libraryFolderList")
        button = next(
            item
            for item in listing.childItems()
            if item.objectName() == "libraryFolderComponent_" + media["key"]
        )
        button.activated.emit()
        app.processEvents()
        window.findChild(QObject, "libraryFolderDescriptionTab").activated.emit()
        for _ in range(5):
            app.processEvents()
        receipts = list(Path(environment["TMPDIR"]).glob("*library*visibility*.json"))
        assert len(receipts) == 1
        payload = json.loads(receipts[0].read_text(encoding="utf-8"))
        assert payload["verified"], payload
        assert payload["renderer"] == "qt"
        assert payload["layout_contract"] == "qt_reader_with_pinned_footer"
        assert payload["footer_mapped_and_viewable"]
        assert payload["footer_action_mapped_and_viewable"]
        assert payload["location_mapped_and_viewable"]
        assert abs(payload["footer_table_bottom_delta_px"]) <= 2
        assert abs(payload["reader_footer_gap_delta_px"]) <= 2
        assert payload["description_viewport_bounds"]["height"] >= 120
        assert payload["path_ellipsized"]
        assert title not in receipts[0].read_text(encoding="utf-8")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_player_presentation_rebinds_one_media_player_to_each_surface(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        scene = window.findChild(QObject, "watchPlayerScene")
        assert window.findChild(QObject, "watchMediaPlayer") is not None
        assert scene.property("activeSurfaceName") == "watchVideoSurface"
        assert window.property("playerSurfaceBound")
        presentation = window.findChild(QObject, "watchPresentationWindow")
        assert presentation.property("visible") is False
        assert presentation.close() is True
        assert scene.setProperty("presentationMode", "floating")
        app.processEvents()
        assert presentation.close() is True
        app.processEvents()
        assert scene.property("presentationMode") == "embedded"
        assert scene.property("activeSurfaceName") == "watchVideoSurface"
        assert window.property("playerSurfaceBound")
        assert scene.setProperty("presentationMode", "floating")
        for _ in range(5):
            app.processEvents()
        assert scene.property("activeSurfaceName") == "watchPresentationVideoSurface"
        assert window.property("playerSurfaceBound")
        assert scene.setProperty("presentationMode", "fullscreen")
        for _ in range(5):
            app.processEvents()
        assert scene.property("activeSurfaceName") == "watchPresentationVideoSurface"
        assert window.property("playerSurfaceBound")
        assert scene.setProperty("presentationMode", "embedded")
        for _ in range(5):
            app.processEvents()
        assert scene.property("activeSurfaceName") == "watchVideoSurface"
        assert window.property("playerSurfaceBound")
        assert presentation.property("visible") is False
        assert presentation.close() is True
    finally:
        window.close()
        app.processEvents()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        bridge.close()


def test_qt_player_controls_share_video_surface_at_wide_and_compact_sizes(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    media = saved(tmp_path, "Overlay", "MP4")
    (tmp_path / "Overlay.mp4").write_bytes(b"geometry fixture")
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [media]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        assert bridge.openLibraryItem(0)
        stage = window.findChild(QObject, "playerMediaStage")
        overlay = window.findChild(QObject, "embeddedPlayerOverlay")
        assert overlay.parentItem() is stage
        assert window.findChild(QObject, "playerTransportRow") is None
        for name in (
            "playerOverlayPlay",
            "playerOverlayBack10",
            "playerOverlayForward10",
            "playerOverlayMute",
            "playerOverlayVolume",
            "playerOverlaySeek",
            "playerCaptionsButton",
            "playerOverlayOptions",
            "playerOverlayFloating",
            "playerOverlayFullscreen",
        ):
            assert window.findChild(QObject, name) is not None, name
        for width, height in ((1280, 800), (820, 560)):
            window.resize(width, height)
            for _ in range(5):
                app.processEvents()
            assert stage.width() <= stage.parentItem().width()
            assert abs(stage.width() / stage.height() - 16 / 9) < 0.02
            assert 0 <= overlay.y() < stage.height()
            assert overlay.y() + overlay.height() <= stage.height() + 1
            assert overlay.width() == stage.width()
        # Moving over the video must restore controls after their playback
        # timeout; the hidden overlay cannot own that pointer event itself.
        from PySide6.QtTest import QTest

        overlay.setProperty("controlsShown", False)
        app.processEvents()
        assert overlay.property("visible") is False
        stage_center = stage.mapToItem(window.contentItem(), QPointF(60, 60))
        QTest.mouseMove(
            window, QPoint(round(stage_center.x()), round(stage_center.y()))
        )
        app.processEvents()
        assert overlay.property("visible") is True
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.skipif(
    sys.platform != "darwin" or shutil.which("ffmpeg") is None,
    reason="macOS Qt multimedia fixture requires ffmpeg",
)
def test_qt_library_player_video_click_and_escape_change_real_playback(
    tmp_path, monkeypatch
):
    from PySide6.QtTest import QTest

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    media = saved(tmp_path, "Clickable", "MP4")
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
            "testsrc2=size=320x180:rate=15",
            "-t",
            "15",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            str(tmp_path / "Clickable.mp4"),
        ],
        check=True,
        timeout=30,
    )
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [media]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    window.resize(1280, 800)
    window.show()

    def until(predicate, timeout=10.0):
        return qt_waits.until(predicate, "the player state this step needs", timeout)

    try:
        bridge.selectHome("Library")
        assert bridge.openLibraryItem(0)
        player = lambda: window.property("mediaPlayer")
        assert until(
            lambda: player().property("playbackState") == QMediaPlayer.PlayingState
        )
        stage = window.findChild(QObject, "playerMediaStage")
        point = stage.mapToItem(window.contentItem(), QPointF(stage.width() / 2, 80))
        click = QPoint(round(point.x()), round(point.y()))
        QTest.mouseClick(window, Qt.LeftButton, pos=click)
        assert until(
            lambda: player().property("playbackState") == QMediaPlayer.PausedState
        )
        QTest.mouseClick(window, Qt.LeftButton, pos=click)
        assert until(
            lambda: player().property("playbackState") == QMediaPlayer.PlayingState
        )

        scene = window.findChild(QObject, "watchPlayerScene")
        scene.setProperty("presentationMode", "fullscreen")
        presentation = window.findChild(QObject, "watchPresentationWindow")
        assert until(lambda: presentation.property("visible"))
        QTest.keyClick(presentation, Qt.Key_Escape)
        assert until(lambda: scene.property("presentationMode") == "embedded")
        assert until(lambda: player().property("position") >= 800)
        library_button = next(
            (
                child
                for child in window.findChild(QObject, "navigationRow").childItems()
                if child.objectName() == "navigationButton_Library"
            ),
            None,
        )
        assert library_button is not None
        library_button.activated.emit()
        mini = window.findChild(QObject, "miniPlayer")
        assert until(lambda: mini.property("visible") and bridge.selection == "Library")
        playing_position = player().property("position")
        assert until(lambda: player().property("position") > playing_position + 200)
        drag_from = mini.mapToScene(QPointF(135, 90)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, pos=drag_from)
        for step in range(1, 11):
            QTest.mouseMove(
                window,
                QPoint(
                    round(drag_from.x() + (110 - drag_from.x()) * step / 10),
                    round(drag_from.y() + (110 - drag_from.y()) * step / 10),
                ),
            )
            app.processEvents()
        QTest.mouseRelease(window, Qt.LeftButton, pos=QPoint(110, 110))
        app.processEvents()
        assert mini.property("corner") == 0, (
            mini.x(),
            mini.y(),
            mini.property("visible"),
        )
        top = max(62, window.property("integratedHeaderHeight") + 10)
        assert until(lambda: abs(mini.x() - 16) < 1 and abs(mini.y() - top) < 1)
        QTest.mouseMove(window, mini.mapToScene(QPointF(30, 24)).toPoint())
        assert until(
            lambda: window.findChild(QObject, "miniPlayerPause").property("visible")
        )
        assert (
            window.findChild(QObject, "miniPlayerPause").property("sceneIcon")
            == "pause"
        )
        assert window.findChild(QObject, "miniPlayerPause").property("label") == ""
        window.findChild(QObject, "miniPlayerPause").activated.emit()
        assert until(
            lambda: player().property("playbackState") == QMediaPlayer.PausedState
        )
        assert (
            window.findChild(QObject, "miniPlayerPause").property("sceneIcon") == "play"
        )
        saved_position = player().property("position")
        QTest.mouseClick(
            window, Qt.LeftButton, pos=mini.mapToScene(QPointF(130, 95)).toPoint()
        )
        assert until(lambda: not mini.property("visible") and scene.property("visible"))
        assert abs(player().property("position") - saved_position) < 600
        library_button.activated.emit()
        assert until(lambda: bridge.playbackUrl.isEmpty())
        assert bridge.selection == "Library"
        assert bridge.openLibraryItem(0)
        assert until(
            lambda: (
                window.property("mediaPlayer").property("position")
                >= saved_position - 600
            )
        )
        assert until(
            lambda: player().property("playbackState") == QMediaPlayer.PlayingState
        )
        scene.closeRequested.emit()
        assert until(
            lambda: (
                mini.property("visible")
                and bridge.selection == "Library"
                and bridge.libraryScene["route"] == "home"
            )
        )
        window.findChild(QObject, "miniPlayerClose").activated.emit()
        assert until(
            lambda: bridge.playbackUrl.isEmpty() and not mini.property("visible")
        )
        assert bridge.selection == "Library"
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_closing_mini_player_refreshes_visible_watch_home_projection(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    first = saved(tmp_path, "A First", "MP4")
    playing = saved(tmp_path, "Z Played", "MP4")
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [first, playing]
    progress = bridge._playback_progress
    session = progress.begin(playing)
    assert progress.observe(session, PlaybackSnapshot(None, "Playing", 2, 255))
    assert progress.retire(session)
    bridge.selectHome("Watch")
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        scene = window.findChild(QObject, "watchBrowseScene")
        for _ in range(5):
            app.processEvents()
        assert scene.property("projection")["hero"]["title"] == "Z Played"

        # Playback can advance after Watch's home projection was painted.
        # Retain the painted hero during playback, then refresh on close
        # without resetting the page the viewer is looking at.
        bridge._playback_url = QUrl.fromLocalFile(str(tmp_path / "Z Played.mp4"))
        bridge.playbackUrlChanged.emit()
        assert window.setProperty("browseWhilePlaying", True)
        for _ in range(5):
            app.processEvents()
        assert window.findChild(QObject, "miniPlayer").property("visible")
        session = progress.begin(playing)
        assert progress.observe(session, PlaybackSnapshot(None, "Ended", 255, 255))
        assert progress.retire(session)
        assert bridge.watchScene["hero"]["title"] == "A First"
        assert scene.property("projection")["hero"]["title"] == "Z Played"
        bridge._playback_binding = qt_main.PlaybackProgressBinding(
            progress,
            playing,
            snapshot=bridge._playback_snapshot(),
            seek=bridge._request_playback_seek,
        )

        window.findChild(QObject, "miniPlayerClose").activated.emit()
        for _ in range(5):
            app.processEvents()
        assert bridge.playbackUrl.isEmpty()
        assert bridge.selection == "Watch"
        assert scene.property("route") == "home"
        assert scene.property("projection")["hero"]["title"] == "A First"
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_player_related_side_and_recent_artwork_rail_follow_later_design(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, str(index), "MP4") for index in range(3)]
    for index in range(3):
        (tmp_path / f"{index}.mp4").write_bytes(b"fixture")
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        assert bridge.openLibraryItem(0)
        side = window.findChild(QObject, "playerRelatedSide")
        compact = window.findChild(QObject, "playerRelatedCompact")
        recent = window.findChild(QObject, "playerRecentRail")
        assert [
            child.property("text")
            for child in side.childItems()
            if child.property("text") is not None
        ] == ["MORE TO WATCH"]
        assert [
            child.property("text")
            for child in recent.childItems()
            if child.property("text") is not None
        ] == ["RECENTLY ADDED"]
        assert recent.findChild(QObject, "playerRecentRepeater").property("count") == 2
        stage = window.findChild(QObject, "playerMediaStage")
        stage_column = window.findChild(QObject, "playerStageColumn")
        assert window.findChild(QObject, "watchMoments") is None
        # Keep the side rail beside the left-aligned frame at every size.
        for width, height, side_visible in (
            (1280, 800, True),
            (1920, 800, True),
            (1920, 1080, True),
            (820, 560, True),
        ):
            window.resize(width, height)
            for _ in range(5):
                app.processEvents()
            assert side.property("visible") is side_visible
            assert compact is None
            assert recent.property("visible") is True
            assert len(bridge.playerScene["recent"]) == 3
            assert len(bridge.playerScene["upNext"]) == 2
            if side_visible:
                # The recommendation column stays next to the bounded video
                # instead of inheriting unused width from the viewport.
                gap = side.x() - (stage_column.x() + stage.x() + stage.width())
                assert 15 <= gap <= 40
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_player_caption_track_uses_shared_controls_and_safe_fit(
    tmp_path, monkeypatch
):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is needed for an actual subtitle track")
    subtitles = tmp_path / "captions.srt"
    subtitles.write_text("1\n00:00:00,000 --> 00:00:02,000\nCaption proof\n")
    media = tmp_path / "captions.mp4"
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
            "color=c=blue:s=320x180:r=10:d=3",
            "-i",
            str(subtitles),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:s",
            "mov_text",
            "-metadata:s:s:0",
            "language=eng",
            "-metadata:s:s:0",
            "handler_name=Original captions (manual)",
            "-shortest",
            str(media),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        player = window.findChild(QMediaPlayer, "watchMediaPlayer")
        scene = window.findChild(QObject, "watchPlayerScene")
        player.setSource(QUrl.fromLocalFile(str(media)))
        qt_waits.until(
            lambda: len(player.subtitleTracks()) >= 1, "the subtitle track to load"
        )
        assert len(player.subtitleTracks()) == 1
        bridge._playback_url = QUrl.fromLocalFile(str(media))
        bridge.playbackUrlChanged.emit()
        bridge.select("Watch")
        app.processEvents()
        bridge._subtitles.load(media)
        qt_waits.until(
            lambda: not bridge._subtitles.loading, "the subtitles to finish loading"
        )
        assert bridge._subtitles.state["originalAvailable"]
        scene.setProperty("videoFill", True)
        window.findChild(QObject, "playerCaptionsButton").activated.emit()
        app.processEvents()
        assert not window.findChild(QObject, "playerCaptionsMenu").property("visible")
        assert player.activeSubtitleTrack() == -1
        assert not scene.property("videoFill")
        player.play()
        caption = window.findChild(QObject, "embeddedCaptionText")
        qt_waits.until(
            lambda: caption.property("text") == "Caption proof",
            "the embedded caption to show",
        )
        assert caption.property("text") == "Caption proof"
        player.pause()
        window.findChild(QObject, "playerFillButton").activated.emit()
        assert not scene.property("videoFill")
        window.findChild(QObject, "playerCaptionsButton").activated.emit()
        app.processEvents()
        assert player.activeSubtitleTrack() == -1
        assert scene.property("videoFill")
        scene.setProperty("presentationMode", "floating")
        app.processEvents()
        window.findChild(QObject, "presentationCaptionsButton").activated.emit()
        app.processEvents()
        assert not window.findChild(QObject, "presentationCaptionsMenu").property(
            "visible"
        )
        player.setPosition(0)
        player.play()
        presentation_caption = window.findChild(QObject, "presentationCaptionText")
        qt_waits.until(
            lambda: presentation_caption.property("text") == "Caption proof",
            "the presentation caption to show",
        )
        assert presentation_caption.property("text") == "Caption proof"
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_bridge_close_stops_polling_and_commits_pending_preferences(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge.setQuality("720p HD")
    assert bridge._timer.isActive() and bridge._save_timer.isActive()
    bridge.close()
    assert not bridge._timer.isActive() and not bridge._save_timer.isActive()
    assert qt_main.load_settings(bridge._settings_path)["quality"] == "720p HD"
    monkeypatch.setattr(bridge._runtime, "poll", lambda: 1 / 0)
    app.processEvents()
    bridge._pump()
    bridge.close()


def test_qt_routes_keep_tk_channel_playlist_collection_and_media_membership(tmp_path):
    records = [
        saved(tmp_path, "Video A", "MP4", category="Travel"),
        saved(tmp_path, "Audio B", "MP3"),
    ]
    homepage = library_scene(records, "home")
    assert homepage["counts"] == {
        "all": 2,
        "channels": 1,
        "playlists": 1,
        "videos": 1,
        "audio": 1,
    }
    assert [row["title"] for row in library_scene(records, "videos")["media"]] == [
        "Video A"
    ]
    assert [row["title"] for row in library_scene(records, "audio")["media"]] == [
        "Audio B"
    ]
    assert [
        row["title"]
        for row in library_scene(records, "all", query="video travel")["media"]
    ] == ["Video A"]
    assert [
        row["title"]
        for row in library_scene(records, "all", category="Travel")["media"]
    ] == ["Video A"]
    assert [
        row["title"] for row in library_scene(records, "all", sort="title")["media"]
    ] == ["Audio B", "Video A"]
    collection = library_scene(records, "collections")["groups"][0]
    assert library_scene(records, "collections", query="travel")["groups"] == [
        collection
    ]
    assert library_scene(records, "collections", query="unknown")["groups"] == []
    selected = library_scene(records, "group", collection["key"], "collection")
    assert selected["groupTitle"] == "Travel"
    assert [row["title"] for row in selected["media"]] == ["Video A"]
    watch = watch_scene(records, "home")
    assert watch["hero"]["title"] == "Video A"
    assert len(watch["channels"]) == len(watch["playlists"]) == 1
    assert watch["collections"][0]["title"] == "Travel"
    group = watch_scene(
        records,
        "group",
        group_key=watch["collections"][0]["key"],
        group_kind="collection",
    )
    assert group["groupTitle"] == "Travel"
    assert [row["title"] for row in group["videos"]] == ["Video A"]
    assert watch_scene(records, "group", group_key="missing")["videos"] == []
    results = watch_scene(records, "home", query="video a")
    assert results["route"] == "videos"
    assert [row["title"] for row in results["videos"]] == ["Video A"]


def test_qt_watch_group_header_uses_tk_media_summary_and_creator(tmp_path, monkeypatch):
    records = [saved(tmp_path, "Video A", "MP4"), saved(tmp_path, "Audio B", "MP3")]
    home = watch_scene(records, "home")
    playlist = watch_scene(
        records,
        "group",
        group_key=home["playlists"][0]["key"],
        group_kind="playlist",
    )
    channel = watch_scene(
        records,
        "group",
        group_key=home["channels"][0]["key"],
        group_kind="channel",
    )
    assert playlist["groupSubtitle"] == "One channel  ·  2 items saved"
    assert channel["groupCountLabel"] == "2 items  ·  1 playlist"
    profile_channel = watch_scene(
        records,
        "group",
        group_key=home["channels"][0]["key"],
        group_kind="channel",
        channel_profile=lambda _record: {"description": "Saved channel profile"},
    )
    assert profile_channel["groupDescription"] == "Saved channel profile"
    for record in records:
        record["channel_description"] = "Direct description"
    direct_channel = watch_scene(
        records,
        "group",
        group_key=home["channels"][0]["key"],
        group_kind="channel",
        channel_profile=lambda _record: {"description": "Saved channel profile"},
    )
    assert direct_channel["groupDescription"] == "Direct description"
    for record in records:
        record.pop("channel_description")

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = records
    monkeypatch.setattr(
        bridge._artwork,
        "channel_profile",
        lambda _record: {"description": "Saved channel profile"},
    )
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Watch")
        bridge.navigateWatchGroup("playlist", home["playlists"][0]["key"])
        app.processEvents()
        assert (
            window.findChild(QObject, "watchGroupDescription").property("text")
            == playlist["groupSubtitle"]
        )
        bridge.navigateWatchGroup("channel", home["channels"][0]["key"])
        app.processEvents()
        assert (
            window.findChild(QObject, "watchGroupCountLabel").property("text")
            == channel["groupCountLabel"]
        )
        assert (
            window.findChild(QObject, "watchGroupDescription").property("text")
            == "Saved channel profile"
        )
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_watch_uses_shared_variant_identity_and_playback_preference(tmp_path):
    mp3 = saved(tmp_path, "One source", "MP3")
    mp4 = saved(tmp_path, "One source", "MP4")
    mp3["id"] = mp4["id"] = "same-source"
    scene = watch_scene([mp3, mp4], "home")
    assert len(scene["videos"]) == 1
    assert scene["hero"]["type"] == "MP4"


def test_watch_hero_does_not_offer_to_resume_the_last_frames(tmp_path):
    records = [saved(tmp_path, "First", "MP4"), saved(tmp_path, "Second", "MP4")]
    hero = watch_scene(
        records,
        "home",
        progress_for=lambda record: (
            WatchedProgress(25.92, 26, 2)
            if record["title"] == "Second"
            else WatchedProgress(3, 10, 1)
        ),
    )["hero"]
    assert hero["title"] == "First" and hero["resume"]
    finished = watch_scene(
        records, "home", progress_for=lambda _: WatchedProgress(25.92, 26, 2)
    )["hero"]
    assert finished["resume"] is False and finished["progressLabel"] == ""


def test_qt_watch_hero_uses_saved_progress_and_role_specific_artwork(tmp_path):
    records = [saved(tmp_path, "First", "MP4"), saved(tmp_path, "Second", "MP4")]
    artwork_calls = []

    def artwork(record, size, role):
        artwork_calls.append((record["title"], size, role))
        return f"{record['title']}-{role}"

    scene = watch_scene(
        records,
        "home",
        artwork=artwork,
        progress_for=lambda record: (
            WatchedProgress(3, 10, 1) if record["title"] == "Second" else None
        ),
    )
    assert scene["hero"]["title"] == "Second"
    assert scene["hero"]["resume"] is True
    assert scene["hero"]["progress"] == 0.3
    assert scene["hero"]["backdrop"] == "Second-media"
    assert ("Second", (320, 180), "media") in artwork_calls
    assert ("Second", (1100, 400), "media") not in artwork_calls
    assert ("First", (160, 160), "avatar") in artwork_calls
    group = watch_scene(
        records, "group", artwork, scene["channels"][0]["key"], "channel"
    )
    assert group["groupAvatar"] == "First-avatar"
    assert group["groupBanner"] == "First-banner"


@pytest.mark.parametrize("direction", ["backward", "forward"])
def test_transport_arrow_and_arc_have_one_connected_silhouette(
    tmp_path, monkeypatch, direction
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    # This pixel contract belongs to the icon, not the application's caption.
    # Windows' integrated caption intentionally paints above main-window items.
    probe_window = QQuickWindow()
    probe_window.resize(96, 96)
    probe_window.setColor(QColor("black"))
    component = QQmlComponent(engine)
    component.setData(
        b'import QtQuick\nRectangle { width: 96; height: 96; color: "black"; '
        b'SceneIcon { objectName: "transportIcon"; anchors.fill: parent; tone: "white" } }',
        QUrl.fromLocalFile(str(Path(qt_main.__file__).with_name("TransportProbe.qml"))),
    )
    probe = component.create()
    try:
        assert probe is not None, component.errorString()
        probe.setParentItem(probe_window.contentItem())
        probe_window.show()
        icon = probe.findChild(QObject, "transportIcon")
        painted = QSignalSpy(icon.painted)
        icon.setProperty("name", direction)
        # Canvas paint and scene composition are asynchronous. A fixed delay
        # can capture the blank surface in the longer scene-suite process.
        deadline = time.monotonic() + qt_waits.TIMEOUT_SECONDS
        pixels = set()
        while time.monotonic() < deadline and not pixels:
            qt_waits.pump(10)
            if not painted.count():
                continue
            frame = probe_window.grabWindow()
            scale = frame.devicePixelRatio()
            side = round(96 * scale)
            # Ignore the readable central numeral. Every remaining stroke must
            # belong to the same arrow/arc silhouette, not a detached corner.
            pixels = {
                (x, y)
                for x in range(side)
                for y in range(side)
                if frame.pixelColor(x, y).lightness() > 180
                # Linux's fallback font extends the numeral beyond the Mac
                # glyph bounds. Keep the whole numeral out of this arc test;
                # the outer arc and both old detached heads stay unmasked.
                and not (0.22 * side < x < 0.8 * side and 0.38 * side < y < 0.77 * side)
            }
        assert painted.count() and pixels, "Transport icon did not paint and compose"
        components = []
        while pixels:
            pending = [pixels.pop()]
            connected = set(pending)
            while pending:
                x, y = pending.pop()
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        neighbour = (x + dx, y + dy)
                        if neighbour in pixels:
                            pixels.remove(neighbour)
                            connected.add(neighbour)
                            pending.append(neighbour)
            components.append(connected)
        assert len(components) == 1, [len(part) for part in components]
        shape = components[0]
        assert max(x for x, _y in shape) - min(x for x, _y in shape) > side * 0.65
        assert max(y for _x, y in shape) - min(y for _x, y in shape) > side * 0.8
    finally:
        if probe is not None:
            probe.deleteLater()
        probe_window.close()
        probe_window.deleteLater()
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("track_count", [0, 1, 8])
def test_caption_menu_fits_content_and_preserves_bounded_scroll(
    tmp_path, monkeypatch, track_count
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    tracks = ",".join(
        f'{{index: {index}, label: "English"}}' for index in range(track_count)
    )
    component = QQmlComponent(engine)
    component.setData(
        (
            "import QtQuick\nCaptionTracks { selectedIndex: -1; "
            "tracks: [" + tracks + "] }"
        ).encode(),
        QUrl.fromLocalFile(str(Path(qt_main.__file__).with_name("CaptionProbe.qml"))),
    )
    menu = component.create()
    try:
        assert menu is not None, component.errorString()
        menu.setProperty("parent", window.contentItem())
        menu.open()
        app.processEvents()
        # One 40px off action, either the 24px empty explanation or 40px
        # track actions, 2px gaps, and the shared 4px menu inset.
        inset = qt_main.MENU_METRICS["padding"]
        expected = (
            66 + 2 * inset
            if not track_count
            else min(250, 40 + 2 * inset + 42 * track_count)
        )
        assert menu.property("height") == expected
        assert menu.property("availableHeight") == expected - 2 * inset
        assert menu.property("width") == 245
    finally:
        if menu is not None:
            menu.close()
            menu.deleteLater()
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("hidden", [False, True])
def test_retained_watch_hero_tracks_observed_replay_without_rebuilding_rails(
    tmp_path, monkeypatch, hidden
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    first = saved(tmp_path, "A First", "MP4")
    record = saved(tmp_path, "Z Played", "MP4")
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [first, record]
    progress = bridge._playback_progress
    session = progress.begin(record)
    assert progress.observe(session, PlaybackSnapshot(None, "Paused", 246, 255))
    assert progress.retire(session)
    bridge.selectHome("Watch")
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        scene = window.findChild(QObject, "watchBrowseScene")
        app.processEvents()
        projection = scene.property("projection")
        assert projection["hero"]["title"] == "Z Played"
        rail = window.findChild(QObject, "watchHomeRail_playlists")
        label = window.findChild(QObject, "watchHeroProgressLabel")
        assert label is not None
        assert label.property("text") == "4:06 / 4:15"
        bridge._playback_path = tmp_path / "Z Played.mp4"
        bridge._playback_record = record
        bridge._playback_generation = 7
        bridge._playback_binding = PlaybackProgressBinding(
            progress,
            record,
            snapshot=bridge._playback_snapshot(),
            seek=bridge._request_playback_seek,
        )
        if hidden:
            scene.setProperty("visible", False)
        # A provider-confirmed resume, natural end and deliberate replay must
        # update the retained hero, without choosing a different item/rail.
        bridge.observePlayback(0, 255, "Playing", bridge._playback_generation)
        bridge.observePlayback(246, 255, "Playing", bridge._playback_generation)
        bridge.observePlayback(255, 255, "Ended", bridge._playback_generation)
        app.processEvents()
        assert not scene.property("heroProgress")["resume"]
        assert label.property("text") == ""
        # Completion changes the ranking of a fresh projection, but the
        # retained hero's Play must still target the title visible to the user.
        owner = projection["hero"]["owner"]
        assert bridge.watchScene["hero"]["owner"] != owner
        admitted = []
        with monkeypatch.context() as playback_patch:
            playback_patch.setattr(
                bridge, "openLibraryItem", lambda index: admitted.append(index)
            )
            bridge.playWatchHero(owner)
        assert admitted == [1]
        bridge.manualPlaybackSeek(0)
        bridge.observePlayback(0, 255, "Playing", bridge._playback_generation)
        assert label.property("text") == ""
        bridge.observePlayback(14, 255, "Playing", bridge._playback_generation)
        bridge.observePlayback(14, 255, "Paused", bridge._playback_generation)
        if hidden:
            scene.setProperty("visible", True)
        app.processEvents()
        assert label.property("text") == "0:14 / 4:15"
        assert scene.property("projection") == projection
        assert window.findChild(QObject, "watchHomeRail_playlists") is rail
        # Retired generations cannot overwrite a later replay position.
        bridge.observePlayback(246, 255, "Playing", bridge._playback_generation - 1)
        app.processEvents()
        assert label.property("text") == "0:14 / 4:15"
        bridge.closePlayback(True)
        reopened = PlaybackProgressOwner(progress.path)
        reopened.load()
        assert reopened.for_record(record).position == 14
        assert not reopened.for_record(record).completed
        # Close refreshes the persisted hero progress while retaining its owner.
        refreshed = scene.property("projection")
        assert refreshed["hero"]["owner"] == owner
        assert refreshed["hero"]["progress"] == pytest.approx(14 / 255)
        assert refreshed["route"] == projection["route"]
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_artwork_reuses_shared_owner_and_publishes_only_completed_local_asset(
    tmp_path, monkeypatch
):
    from PIL import Image

    output = tmp_path / "media.mp4"
    output.write_bytes(b"media fixture")
    image = tmp_path / "thumb.jpg"
    Image.new("RGB", (320, 180), "#7197b8").save(image)
    calls = []

    def resolve(record, size, role, cancelled):
        calls.append((record["title"], size, role, cancelled.is_set()))
        return ArtworkAsset(image, "thumbnail")

    owner = QtArtwork(tmp_path / "cache")
    monkeypatch.setattr(owner._source, "resolve_asset", resolve)
    record = saved(tmp_path, "Media", "MP4")
    record["vodforge_output_path"] = str(output)
    try:
        assert owner.request(record) == ""
        qt_waits.until(owner.poll, "the artwork worker to deliver the thumbnail")
        assert owner.request(record).startswith("file:")
        assert calls == [("Media", (320, 180), "media", False)]
        assert owner.request(record) == owner.request(record)
        assert owner.request(record, (160, 160), "avatar") == ""
        qt_waits.until(owner.poll, "the artwork worker to deliver the avatar")
        assert owner.request(record, (160, 160), "avatar").startswith("file:")
        assert calls[-1] == ("Media", (160, 160), "avatar", False)
    finally:
        owner.close()


def test_qt_artwork_close_retires_blocked_file_io_without_process_shutdown_wait(
    tmp_path, monkeypatch
):
    started = threading.Event()
    release = threading.Event()
    called = []
    owner = QtArtwork(tmp_path / "cache")

    def resolve(record, _size, _role, _cancelled):
        called.append(record["title"])
        started.set()
        release.wait(timeout=2)

    monkeypatch.setattr(owner._source, "resolve_asset", resolve)
    try:
        assert owner._owner._thread.daemon
        owner.request(saved(tmp_path, "First", "MP4"))
        assert started.wait(timeout=1)
        owner.request(saved(tmp_path, "Second", "MP4"))
        begun = time.monotonic()
        owner.close()
        assert time.monotonic() - begun < 0.2
        assert owner.poll() is False
        assert owner.request(saved(tmp_path, "Third", "MP4")) == ""
    finally:
        release.set()
    assert called == ["First"]


def test_qt_private_cached_art_survives_blocked_artwork_lane(tmp_path, monkeypatch):
    from PIL import Image

    blocked = threading.Event()
    release = threading.Event()
    owner = QtArtwork(tmp_path / "artwork")
    first = saved(tmp_path, "Uncached media", "MP4")
    second = saved(tmp_path, "Cached media", "MP4")
    path = cached_thumbnail_path(second, data_dir=tmp_path)
    assert path is not None
    path.parent.mkdir(parents=True)
    Image.new("RGB", (640, 360), "#7197b8").save(path)
    from yt_downloader.qt_quick.artwork import circular_avatar_asset

    assert circular_avatar_asset(path, owner._source.cache_dir / "avatars", (160, 160))

    def resolve(record, _size, _role, _cancelled):
        if record["id"] == first["id"]:
            blocked.set()
            release.wait(timeout=2)

    monkeypatch.setattr(owner._source, "resolve_asset", resolve)
    try:
        assert owner.request(first) == ""
        assert blocked.wait(timeout=1)
        for role, size in (
            ("media", (320, 180)),
            ("playlist", (480, 200)),
            ("avatar", (160, 160)),
        ):
            url = owner.request(second, size, role)
            rendered = Path(QUrl(url).toLocalFile())
            if role == "avatar":
                assert rendered != path
                with Image.open(rendered) as avatar:
                    assert avatar.getpixel((0, 0))[3] == 0
                    assert avatar.getpixel((80, 80))[3] > 0
            else:
                assert rendered == path
        assert owner.poll() is False
    finally:
        owner.close()
        release.set()


def test_qt_first_avatar_transform_runs_in_artwork_worker(tmp_path, monkeypatch):
    from PIL import Image

    owner = QtArtwork(tmp_path / "artwork")
    record = saved(tmp_path, "New channel", "MP4")
    image = tmp_path / "thumbnail.jpg"
    Image.new("RGB", (640, 360), "#7197b8").save(image)
    record["preview_thumbnail_path"] = str(image)
    started = threading.Event()
    release = threading.Event()
    ui_thread = threading.get_ident()

    def avatar(_source, _cache_dir, _size):
        assert threading.get_ident() != ui_thread
        started.set()
        release.wait(timeout=2)

    monkeypatch.setattr(
        owner._source, "resolve_asset", lambda *_args: ArtworkAsset(image, "thumbnail")
    )
    monkeypatch.setattr("yt_downloader.qt_quick.artwork.circular_avatar_asset", avatar)
    try:
        assert owner.request(record, (160, 160), "avatar") == ""
        assert started.wait(timeout=1)
        assert (
            owner.state(history_archive_owner(record), (160, 160), "avatar")
            == "pending"
        )
        release.set()
        qt_waits.until(
            _after(owner.poll, lambda: not owner._pending),
            "the failed avatar request to be retired",
        )
        assert (
            owner.state(history_archive_owner(record), (160, 160), "avatar")
            == "unavailable"
        )
    finally:
        release.set()
        owner.close()


def test_qt_recent_media_artwork_overtakes_queued_group_artwork(tmp_path, monkeypatch):
    owner = QtArtwork(tmp_path / "artwork")
    started = threading.Event()
    release = threading.Event()
    resolved = []

    def resolve(record, _size, role, _cancelled):
        resolved.append((record["title"], role))
        if record["title"] == "First avatar":
            started.set()
            release.wait(timeout=2)

    monkeypatch.setattr(owner._source, "resolve_asset", resolve)
    try:
        owner.request(saved(tmp_path, "First avatar", "MP4"), (160, 160), "avatar")
        assert started.wait(timeout=1)
        for index in range(1, 12):
            owner.request(
                saved(tmp_path, f"Avatar {index}", "MP4"), (160, 160), "avatar"
            )
        for index in range(4):
            owner.request(saved(tmp_path, f"Recent {index}", "MP4"))
        assert len(owner._pending) == 16
        release.set()
        qt_waits.until(
            _after(owner.poll, lambda: not owner._pending),
            "every artwork request to finish",
        )
        assert not owner._pending
        assert [role for _, role in resolved[:5]] == [
            "avatar",
            "media",
            "media",
            "media",
            "media",
        ]
    finally:
        release.set()
        owner.close()


def test_qt_artwork_completion_does_not_rebuild_watch_media_projection(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, "Saved", "MP4")]
    bridge.select("Watch")
    seen = []
    bridge.historyChanged.connect(lambda: seen.append("history"))
    bridge.watchSceneChanged.connect(lambda: seen.append("watch"))
    bridge.artworkChanged.connect(lambda: seen.append("artwork"))
    monkeypatch.setattr(bridge._artwork, "poll", lambda: True)
    try:
        bridge._pump()
        assert seen == ["artwork"]
        assert bridge.artworkRevision == 1
    finally:
        bridge.close()


def test_qt_artwork_spinner_waits_for_a_slow_request(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    component = QQmlComponent(
        engine,
        QUrl.fromLocalFile(str(Path(qt_main.__file__).with_name("ArtworkImage.qml"))),
    )
    artwork = component.create()
    try:
        assert artwork is not None, component.errorString()
        artwork.setParentItem(window.contentItem())
        artwork.setWidth(160)
        artwork.setHeight(90)
        spinner = artwork.findChild(QObject, "delayedArtworkSpinner")
        assert spinner is not None
        artwork.setProperty("pending", True)
        app.processEvents()
        assert not spinner.isVisible()
        qt_waits.until(spinner.isVisible, "the delayed artwork spinner to show")
        assert spinner.isVisible()
        artwork.setProperty("pending", False)
        app.processEvents()
        assert not spinner.isVisible()
    finally:
        if artwork is not None:
            artwork.deleteLater()
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_inactive_tabs_skip_scene_projection_on_history_refresh(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, "Saved", "MP4")]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    calls = {"library": 0, "watch": 0}
    original_library = qt_main.library_scene
    original_watch = qt_main.watch_scene

    def library(*args, **kwargs):
        calls["library"] += 1
        return original_library(*args, **kwargs)

    def watch(*args, **kwargs):
        calls["watch"] += 1
        return original_watch(*args, **kwargs)

    monkeypatch.setattr(qt_main, "library_scene", library)
    monkeypatch.setattr(qt_main, "watch_scene", watch)
    try:
        bridge.select("Library")
        app.processEvents()
        calls["library"] = calls["watch"] = 0
        bridge.historyChanged.emit()
        app.processEvents()
        assert calls["library"] > 0
        assert calls["watch"] == 0

        bridge.select("Watch")
        app.processEvents()
        calls["library"] = calls["watch"] = 0
        bridge.historyChanged.emit()
        app.processEvents()
        assert calls["watch"] > 0
        assert calls["library"] == 0
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_artwork_owner_lookup_reuses_snapshot_until_history_changes(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    records = [saved(tmp_path, f"Video {index}", "MP4") for index in range(200)]
    bridge._runtime.history = records
    original = qt_main.history_archive_owner
    owners = [original(record) for record in records[:40]]
    owner_calls = []

    def counted(record):
        owner_calls.append(record)
        return original(record)

    monkeypatch.setattr(qt_main, "history_archive_owner", counted)
    monkeypatch.setattr(bridge._artwork, "request", lambda *_args: "")
    try:
        for owner in owners:
            bridge.mediaArtwork(owner)
        assert len(owner_calls) == 200
        records[0] = saved(tmp_path, "Replacement", "MP4")
        bridge.historyChanged.emit()
        assert bridge.mediaArtwork(owners[0]) == ""
        assert len(owner_calls) == 400
    finally:
        bridge.close()


def test_qt_artwork_reads_existing_shared_thumbnail_cache(tmp_path, monkeypatch):
    image = tmp_path / "cached.jpeg"
    image.write_bytes(b"cached image")
    monkeypatch.setattr(
        "yt_downloader.qt_quick.artwork.existing_cached_thumbnail_path",
        lambda _record, *, data_dir=None: image,
    )
    assert thumbnail_path({"title": "Cached media"}) == image


def test_qt_selected_hero_uses_bounded_shared_thumbnail_fetch(tmp_path, monkeypatch):
    from io import BytesIO

    from PIL import Image

    payload = BytesIO()
    Image.new("RGB", (320, 180), "#7197b8").save(payload, format="JPEG")
    record = {
        "id": "abcdefghijk",
        "title": "Remote media",
        "vodforge_output_type": "MP4",
        "webpage_url": "https://www.youtube.com/watch?v=abcdefghijk",
        "thumbnail": "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg",
    }
    calls = []

    def download(url, *, source_url, timeout_seconds):
        calls.append((url, source_url, timeout_seconds))
        return payload.getvalue()

    monkeypatch.setattr(
        "yt_downloader.qt_quick.artwork.download_bounded_url_bytes", download
    )
    owner = QtArtwork(tmp_path / "artwork")
    monkeypatch.setattr(owner._source, "resolve_asset", lambda *_args: None)
    try:
        assert owner.request(record, role="media") == ""
        qt_waits.until(
            _after(owner.poll, lambda: not owner._pending),
            "the media artwork request to finish",
        )
        assert calls == []
        assert owner.request(record, (304, 171), "hero") == ""
        qt_waits.until(owner.poll, "the hero artwork to be downloaded")
        cached = Path(QUrl(owner.request(record, (304, 171), "hero")).toLocalFile())
        assert cached.is_file()
        assert cached.parent == tmp_path / "thumbnail-cache"
        assert calls == [(record["thumbnail"], record["webpage_url"], 15)]
    finally:
        owner.close()


def test_qt_import_uses_shared_inspection_and_commits_before_reporting_success(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    source = tmp_path / "my-media.mp4"
    source.write_bytes(b"fixture")
    inspected = []

    def inspect(path, cancelled):
        inspected.append((path, cancelled.is_set()))
        return {
            "id": "local-test",
            "title": "My media",
            "channel": "Local media",
            "vodforge_output_path": str(path),
            "vodforge_output_type": "MP4",
        }

    monkeypatch.setattr(qt_main, "inspect_local_media", inspect)
    bridge = qt_main.Bridge(None)
    try:
        assert bridge.importMedia([QUrl.fromLocalFile(str(source))])
        assert bridge.importBusy
        qt_waits.until(
            _after(bridge._pump, lambda: not bridge.importBusy),
            "the import to finish",
        )
        assert not bridge.importBusy
        assert inspected == [(source, False)]
        assert bridge._runtime.history[0]["title"] == "My media"
        assert bridge._runtime.history[0]["vodforge_output_dir"] == str(tmp_path)
        assert bridge.status == "Added 1 media file to Library."
    finally:
        bridge.close()


def test_qt_saved_collection_is_visible_through_shared_projection(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    try:
        record = saved(tmp_path, "Saved video", "MP4")
        bridge._runtime.history = [record]
        owner = bridge.collectionCandidates[0]["owner"]
        assert bridge.createCollection("Travel", [owner])
        assert bridge.libraryScene["groups"][0]["title"] == "Travel"
        assert bridge.watchScene["collections"][0]["title"] == "Travel"
        assert bridge.libraryScene["media"][0]["category"] == "Travel"
        bridge.setLibrarySearch("Saved")
        assert bridge.libraryScene["route"] == "all"
        assert bridge.openLibraryDetails(owner)
        assert bridge.libraryScene["route"] == "detail"
        assert bridge.libraryDetail["title"] == "Saved video"
        assert bridge.libraryDetail["category"] == "Travel"
        assert bridge.libraryDetail["source"][0]["label"] == "Channel"
        assert bridge.libraryDetail["output"][0]["label"] == "Saved Filename"
        bridge.returnLibraryDetails()
        assert bridge.libraryScene["route"] == "all"
    finally:
        bridge.close()


def test_qt_inline_note_records_only_durable_changed_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    try:
        bridge._runtime.history = [saved(tmp_path, "First", "MP4")]
        owner = bridge.collectionCandidates[0]["owner"]
        events = []
        monkeypatch.setattr(
            bridge,
            "_record_update_feature",
            lambda feature, action: events.append((feature, action)),
        )
        assert bridge.openLibraryDetails(owner)
        events.clear()
        assert bridge.saveLibraryNote(owner, "VF_PRIVATE_QA_SENTINEL")
        assert bridge.libraryDetail["note"] == "VF_PRIVATE_QA_SENTINEL"
        assert events == [("organization", "notes_saved")]
        events.clear()
        assert bridge.saveLibraryNote(owner, "VF_PRIVATE_QA_SENTINEL")
        assert not bridge.saveLibraryNote("wrong-owner", "Changed")
        assert not bridge.saveLibraryNote(owner, "x" * 10_001)
        assert events == []
        monkeypatch.setattr(
            bridge._annotations,
            "replace",
            lambda *_: (_ for _ in ()).throw(LibraryAnnotationsError("disk failed")),
        )
        assert not bridge.saveLibraryNote(owner, "Changed")
        assert bridge.libraryDetail["note"] == "VF_PRIVATE_QA_SENTINEL"
        assert events == []
        bridge.returnLibraryDetails()
        assert not bridge.saveLibraryNote(owner, "Closed detail")
        assert events == []
    finally:
        bridge.close()


def test_qt_organization_records_only_durable_changed_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    try:
        bridge._runtime.history = [saved(tmp_path, "First", "MP4")]
        owner = bridge.collectionCandidates[0]["owner"]
        events = []
        monkeypatch.setattr(
            bridge,
            "_record_update_feature",
            lambda feature, action: events.append((feature, action)),
        )
        assert bridge.openAnnotationOwner(owner)
        assert bridge.saveAnnotation("Private note", "private-tag", "Private category")
        assert events == [
            ("organization", "notes_saved"),
            ("organization", "tags_saved"),
            ("organization", "category_saved"),
        ]
        events.clear()
        assert bridge.saveAnnotation("Private note", "private-tag", "Private category")
        assert events == []
        assert not bridge.createCollection("x" * 121, [owner])
        assert events == []
        original = bridge._annotations.replace
        monkeypatch.setattr(
            bridge._annotations,
            "replace",
            lambda *_, **_kwargs: (_ for _ in ()).throw(
                LibraryAnnotationsError("disk failed")
            ),
        )
        assert not bridge.saveAnnotation("Changed", "private-tag", "Private category")
        assert events == []
        monkeypatch.setattr(bridge._annotations, "replace", original)
        assert bridge.createCollection("Travel", [owner])
        assert events == [("organization", "category_saved")]
    finally:
        bridge.close()


@pytest.mark.parametrize("action", ["cancel", "skip_item", "skip_source"])
@pytest.mark.parametrize(
    "transition", ["same", "successor", "finished", "equal_copy", "stale_at_open"]
)
def test_qt_run_menu_cannot_control_successor_execution(
    tmp_path, monkeypatch, action, transition
):
    from dataclasses import replace

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    try:
        original = make_job(tmp_path)
        bridge._runtime.active_job = original
        record = bridge.runDeck["records"][0]
        calls = []
        observations = []
        monkeypatch.setattr(
            qt_main,
            "operation",
            lambda _owner, feature, outcome, _key, dimensions: observations.append(
                (feature, outcome, dimensions)
            ),
        )
        for method in ("cancel", "skip_item", "skip_source"):
            monkeypatch.setattr(
                bridge._runtime,
                method,
                lambda method=method: calls.append(method),
            )
        if transition == "stale_at_open":
            bridge._runtime.active_job = replace(original)
        admitted = bridge.admitRunMenu(record["runId"], record["executionToken"])
        assert admitted is (transition != "stale_at_open")
        if transition == "successor":
            bridge._runtime.active_job = replace(original, run_id="successor")
        elif transition == "finished":
            bridge._runtime.active_job = None
        elif transition == "equal_copy":
            bridge._runtime.active_job = replace(original)
        assert bridge.controlRun(record["runId"], action) is (transition == "same")
        assert calls == ([action] if transition == "same" else [])
        assert observations == [
            (
                "run_control_operation",
                "admitted" if transition == "same" else "rejected",
                {
                    "run_control_action": action,
                    "run_control_origin": "run_menu",
                    "run_control_owner": "current"
                    if transition == "same"
                    else "retired",
                },
            )
        ]
        assert not bridge.controlRun(record["runId"], action)
        assert calls == ([action] if transition == "same" else [])
    finally:
        bridge.close()


def test_qt_rendered_run_menu_uses_admitted_execution(tmp_path, monkeypatch):
    from dataclasses import replace

    from PySide6.QtQuickControls2 import QQuickStyle

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    QQuickStyle.setStyle("Basic")
    bridge = qt_main.Bridge(None)
    original = make_job(tmp_path)
    bridge._runtime.active_job = original
    engine = qt_main.create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        app.processEvents()
        deck = window.findChild(QObject, "forgeRunDeck")
        popup = window.findChild(QObject, "runActionsPopup")
        assert deck is not None and popup is not None
        calls = []
        monkeypatch.setattr(bridge._runtime, "cancel", lambda: calls.append("cancel"))
        deck.openActiveActions()
        app.processEvents()
        assert popup.property("visible") is True
        action = visual_item(deck, "runDeckAction_0")
        assert action is not None
        for option in popup.findChildren(QObject):
            if option.property("label") and option.property("visible"):
                assert option.width() == pytest.approx(popup.property("availableWidth"))
        for progress in (10, 22, 35):
            bridge._progress = progress
            bridge._status = f"Downloading media — {progress}%"
            bridge.runDeckChanged.emit()
            app.processEvents()
            assert popup.property("visible") is True
            assert visual_item(deck, "runDeckAction_0") == action
        cancel = next(
            item
            for item in popup.findChildren(QObject)
            if item.property("label") == "Cancel download"
        )
        bridge._runtime.active_job = replace(original)
        cancel.activated.emit()
        app.processEvents()
        assert calls == []
        bridge._runtime.active_job = original
        bridge.runDeckChanged.emit()
        deck.openActiveActions()
        app.processEvents()
        assert popup.property("visible") is True
        cancel.activated.emit()
        app.processEvents()
        assert calls == ["cancel"]
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_saved_owner_actions_remain_in_library_after_work_deck_filter(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    first = saved(tmp_path, "First", "MP4")
    second = saved(tmp_path, "Second", "MP4")
    first["webpage_url"] = "https://www.youtube.com/watch?v=abcdefghijk"
    second["webpage_url"] = "https://www.youtube.com/watch?v=lmnopqrstuv"
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [first, second]
    try:
        owners = [row["owner"] for row in bridge.runDeck["records"]]
        assert len(owners) == 2
        assert bridge.openLibraryDetails(owners[0])
        assert bridge.libraryDetail["owner"] == owners[0]
        bridge._playback_record = first
        assert bridge.copyPlayerSourceUrl(owners[0])
        assert QGuiApplication.clipboard().text() == first["webpage_url"]
        assert not bridge.copyPlayerSourceUrl(owners[1])
        assert bridge.prepareLibraryRemoval(owners[0])
        assert bridge._pending_library_removal[0] == owners[0]
        bridge.cancelLibraryRemoval()
        bridge._runtime.history = [second]
        assert not bridge.openLibraryDetails(owners[0])
        assert owners[1] == history_archive_owner(second)
    finally:
        bridge.close()


def test_run_deck_keeps_interrupted_run_visible_ahead_of_completed_exports(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [
        saved(tmp_path, f"Completed {index}", "MP4") for index in range(5)
    ]
    stopped = make_job(tmp_path)
    stopped.terminal_status = "Stopped"
    stopped.preview_info = {"title": "Canceled retry"}
    bridge._runtime.recovered = [stopped]
    try:
        bridge._runtime.active_job = stopped

        def finish_cancellation():
            bridge._runtime.active_job = None
            return [("stopped", "Stopped")]

        monkeypatch.setattr(bridge._runtime, "poll", finish_cancellation)
        bridge._pump()
        visible = bridge.runDeck["visible"]
        assert visible[0]["kind"] == "terminal"
        assert visible[0]["status"] == "Stopped"
        assert visible[0]["title"] == "Canceled retry"
    finally:
        bridge.close()


def test_run_deck_requests_artwork_for_each_visible_card_after_sorting(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [
        saved(tmp_path, f"Completed {index}", "MP4") for index in range(5)
    ]
    requests = []

    def artwork(record, *args, **kwargs):
        requests.append(record["title"])
        return "file:///visible-artwork.png"

    monkeypatch.setattr(bridge._artwork, "request", artwork)
    try:
        records = bridge.runDeck["records"]
        assert len(records) == 5
        assert len(requests) == 4
        assert all(record["artwork"] for record in records[:4])
        assert records[4]["artwork"] == ""
    finally:
        bridge.close()


def test_run_deck_visible_artwork_paints_from_a_saved_thumbnail(tmp_path, monkeypatch):
    from PIL import Image

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    thumbnail = tmp_path / "thumbnail.png"
    Image.new("RGB", (160, 90), "#40b0dc").save(thumbnail)
    record = saved(tmp_path, "Saved thumbnail", "MP4")
    record["preview_thumbnail_path"] = str(thumbnail)
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [record]
    monkeypatch.setattr(
        bridge._artwork,
        "request",
        lambda *_args, **_kwargs: QUrl.fromLocalFile(str(thumbnail)).toString(),
    )
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        deck = window.findChild(QObject, "forgeRunDeck")
        assert deck is not None
        artwork = qt_waits.until(
            lambda: visual_item(deck, "runDeckArtwork_0"),
            "the run deck artwork to be created",
        )
        assert artwork is not None
        qt_waits.until(
            lambda: (
                artwork.property("hasArtwork")
                and not artwork.property("waitingForPaint")
            ),
            "the run deck artwork to paint",
        )
        assert artwork.property("hasArtwork")
        assert not artwork.property("waitingForPaint")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_forge_simple_activity_shows_saved_steps_after_completion(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    completed = saved(tmp_path, "Completed video", "MP4")
    completed["vodforge_run_activity"] = [
        "Video 1 of 1: selected format 231+251",
        "Video 1 of 1: downloading",
        "Video 1 of 1: FFmpeg command started (1/1) using CPU libx264",
        "Video 1 of 1: validated output.mp4 before atomic commit",
    ]
    bridge._runtime.history = [completed]
    try:
        friendly = bridge.forgeActivity["friendly"]
        assert "Getting video information" in friendly
        assert "Downloading media" in friendly
        assert "Converting media" in friendly
        assert "Checking the output" in friendly
        assert "Download complete" in friendly
        assert "selected format" not in friendly
        assert "Finishing the download" in friendly
        engine = qt_main.create_engine(bridge)
        try:
            window = engine.rootObjects()[0]
            activity = qt_waits.until(
                lambda: window.findChild(QObject, "forgeActivityLines"),
                "the Forge activity lines to be created",
            )
            activity = window.findChild(QObject, "forgeActivityLines")
            assert activity is not None
            assert not activity.isVisible()
            toggle = window.findChild(QObject, "forgeActivityDetails")
            toggle.activated.emit()
            qt_waits.until(
                lambda: activity.isVisible() and activity.property("technical"),
                "the technical log to show",
            )
            assert activity.isVisible() and activity.property("technical")
            assert (
                activity.property("activityText") == bridge.forgeActivity["technical"]
            )
            assert len(activity.property("lines").toVariant()) == 4
            toggle.activated.emit()
            assert not activity.isVisible()
        finally:
            window.close()
            engine.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    finally:
        bridge.close()


def test_qt_run_selection_drives_forge_snapshot_and_retires_missing_record(
    tmp_path, monkeypatch
):
    from dataclasses import replace

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    active = make_job(tmp_path)
    active.preview_info = {"title": "Active source", "uploader": "Creator"}
    queued = replace(active, run_id="queued-run")
    queued.preview_info = {"title": "Queued source", "uploader": "Second creator"}
    bridge._runtime.active_job = active
    bridge._runtime.queued = [queued]
    engine = qt_main.create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        app.processEvents()
        title = window.findChild(QObject, "forgeSelectedTitle")
        status = window.findChild(QObject, "forgeSelectedStatus")
        assert title.property("text") == "Active source"
        queued_key = next(
            record["selectionKey"]
            for record in bridge.runDeck["records"]
            if record["runId"] == queued.run_id
        )
        assert bridge.selectRunRecord(queued_key)
        app.processEvents()
        assert title.property("text") == "Queued source"
        assert "Queued" in status.property("text")
        assert bridge.forgeActivity["friendly"] == bridge.forgeSelection["status"]
        facts = {
            row["label"]: row["value"] for row in bridge.forgeSelectedFacts["rows"]
        }
        assert facts["Save to"] == str(queued.output_dir)
        assert facts["Status"] == "Queued"
        assert not bridge.selectRunRecord("missing")
        bridge._runtime.queued = []
        bridge.runDeckChanged.emit()
        bridge.activityChanged.emit()
        app.processEvents()
        assert title.property("text") == "Active source"
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        bridge.close()


def test_qt_forge_and_run_deck_use_shared_terminal_progress_tones(
    tmp_path, monkeypatch
):
    from dataclasses import replace

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    jobs = []
    for status in ("Failed", "Stopped", "Skipped"):
        job = replace(make_job(tmp_path), run_id=f"{status.lower()}-run")
        job.terminal_status = status
        job.preview_info = {"title": f"{status} source"}
        jobs.append(job)
    bridge._runtime.recovered = jobs
    bridge.runDeckChanged.emit()
    engine = qt_main.create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        app.processEvents()
        label = window.findChild(QObject, "forgeSelectedProgressLabel")
        status_label = window.findChild(QObject, "forgeSelectedStatus")
        track = window.findChild(QObject, "forgeSelectedProgress")
        fill = track.findChild(QObject, "runProgressFill")
        # Avoid a 100 percent bar on failed or interrupted work.
        assert not track.isVisible()
        for job in jobs:
            assert bridge.selectRunRecord(f"terminal:{job.run_id}")
            app.processEvents()
            color = QColor(
                THEME["danger" if job.terminal_status == "Failed" else "warning"]
            )
            assert label.property("text") == job.terminal_status
            assert label.property("color") == color
            assert not label.isVisible() and not track.isVisible()
            assert status_label.isVisible()
            assert status_label.property("color") == color
            assert fill.property("color") == color
        deck = window.findChild(QObject, "forgeRunDeck")

        def _visual_items(item):
            yield item
            for child in item.childItems():
                yield from _visual_items(child)

        deck_statuses = [
            item for item in _visual_items(deck) if item.objectName() == "runDeckStatus"
        ]
        assert {
            item.property("text"): item.property("color").name()
            for item in deck_statuses
        } == {
            "Failed": QColor(THEME["danger"]).name(),
            "Stopped": QColor(THEME["warning"]).name(),
            "Skipped": QColor(THEME["warning"]).name(),
        }
        bridge._metadata_preview_record = {
            "runId": "failed-preview",
            "phase": "failed",
            "title": "Preview failed",
            "status": "Could not load this source.",
            "type": "MP4",
        }
        bridge.forgePreviewChanged.emit()
        bridge.runDeckChanged.emit()
        assert bridge.selectRunRecord("preview:failed-preview")
        app.processEvents()
        assert label.property("text") == "Failed"
        assert label.property("color") == QColor(THEME["danger"])
        preview_statuses = [
            item for item in _visual_items(deck) if item.objectName() == "runDeckStatus"
        ]
        # Run Deck excludes metadata previews; visual child order is not a
        # stable identity after terminal records are sorted newest-first.
        assert len(preview_statuses) == 3
        assert {
            item.property("text"): item.property("color").name()
            for item in preview_statuses
        } == {
            "Failed": QColor(THEME["danger"]).name(),
            "Stopped": QColor(THEME["warning"]).name(),
            "Skipped": QColor(THEME["warning"]).name(),
        }
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        bridge.close()


def test_qt_library_detail_keeps_full_long_description_scrollable(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    record = saved(tmp_path, "Long description", "MP4")
    description = "\n".join(
        f"Chapter {index}: preserve this full description in the detail view."
        for index in range(24)
    )
    record["description"] = description
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [record]
    engine = qt_main.create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        owner = history_archive_owner(record)
        assert bridge.openLibraryDetails(owner)
        bridge.select("Library")
        for _ in range(5):
            app.processEvents()
        body = window.findChild(QObject, "libraryDescriptionText")
        scroll = window.findChild(QObject, "libraryDescriptionScroll")
        heading = window.findChild(QObject, "libraryDescriptionHeading")
        panel = window.findChild(QObject, "libraryDescriptionPanel")
        assert all(item is not None for item in (body, scroll, heading, panel))
        assert body.property("text") == description
        assert body.property("lineCount") > 4
        assert scroll.property("contentHeight") > scroll.property("height")
        assert heading.property("visible") is True
        assert panel.property("height") >= 180
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        bridge.close()


def test_qt_popup_and_navigation_materials_use_shared_renderer():
    qml_root = Path(qt_main.__file__).parent
    qml_sources = [path.read_text(encoding="utf-8") for path in qml_root.glob("*.qml")]
    assert qml_sources

    def assert_shared_surfaces(filename, source):
        # Approved flat theme surfaces: bounded text tooltips, and the quiet
        # hover and selection highlight behind each playlist video row.
        allowed = []
        approved = {
            "OutputPathField.qml": (r"\bToolTip\s*\{", "tooltip"),
            "PlayerOverlay.qml": (r"\bToolTip\s*\{", "tooltip"),
            "PlaylistPicker.qml": (r"\bStoneCheckBox\s*\{", "row"),
        }
        if filename in approved:
            pattern, kind = approved[filename]
            for match in re.finditer(pattern, source):
                depth = 1
                end = match.end()
                while depth and end < len(source):
                    depth += (source[end] == "{") - (source[end] == "}")
                    end += 1
                body = source[match.start() : end]
                if kind == "tooltip":
                    matches = "width: Math.min(" in body and "Text.WrapAnywhere" in body
                else:
                    matches = 'objectName: "playlistChoice" +' in body
                if matches:
                    allowed.append((match.start(), end))
        for match in re.finditer(r"background:\s*Rectangle\s*\{", source):
            assert any(start <= match.start() < end for start, end in allowed), filename

    for path in qml_root.glob("*.qml"):
        assert_shared_surfaces(path.name, path.read_text(encoding="utf-8"))
    picker = (qml_root / "PlaylistPicker.qml").read_text(encoding="utf-8")
    # The row exception covers neither another checkbox nor another file.
    with pytest.raises(AssertionError):
        assert_shared_surfaces(
            "PlaylistPicker.qml",
            picker + "\nStoneCheckBox { background: Rectangle {} }",
        )
    with pytest.raises(AssertionError):
        assert_shared_surfaces("Main.qml", picker)
    for filename in ("OutputPathField.qml", "PlayerOverlay.qml", "PlaylistPicker.qml"):
        source = (qml_root / filename).read_text(encoding="utf-8")
        with pytest.raises(AssertionError):
            assert_shared_surfaces(
                filename, source + "\nRectangle { background: Rectangle {} }"
            )
        with pytest.raises(AssertionError):
            assert_shared_surfaces(
                filename,
                source.replace(
                    "LiquidToolTip {", "LiquidToolTip { background: Rectangle {}", 1
                ),
            )

    assert all(
        not re.search(r"(?<!Stone)\b(?:ToolButton|RoundButton|Button)\s*\{", source)
        for source in qml_sources
    )
    for path in qml_root.glob("*.qml"):
        if path.name != "StonePopup.qml":
            assert not re.search(r"(?<!\w)Popup\s*\{", path.read_text(encoding="utf-8"))
    image = qt_main.Materials().requestImage("field/600/600/normal", QSize(), QSize())
    assert (image.width(), image.height()) == (600, 600)


def test_qt_activity_log_uses_existing_private_persistence(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    try:
        bridge._append_activity_line("Current run changed")
        assert "Current run changed" in bridge.activityLog
        assert "Current run changed" in bridge._activity_log_path.read_text(
            encoding="utf-8"
        )
        assert bridge._activity_log_path.is_relative_to(tmp_path)
    finally:
        bridge.close()


def test_qt_watch_queue_advances_only_from_current_playback_generation(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    try:
        records = [saved(tmp_path, "First", "MP4"), saved(tmp_path, "Second", "MP4")]
        for record in records:
            Path(record["vodforge_output_path"]).write_bytes(b"media fixture")
        bridge._runtime.history = records
        bridge.setWatchSearch("First")
        assert bridge.watchScene["route"] == "videos"
        assert [row["title"] for row in bridge.watchScene["videos"]] == ["First"]
        bridge.navigateWatch("playlists")
        assert bridge.watchScene["query"] == ""
        bridge.backWatch()
        assert bridge.watchScene["query"] == "First"
        bridge.navigateWatch("home")
        group = bridge.watchScene["playlists"][0]
        bridge.navigateWatchGroup("playlist", group["key"])
        keys = bridge.watchScene["queueKeys"]
        assert len(keys) == 2
        assert bridge.startWatchQueue(keys, "playlist", False)
        first_generation = bridge._playback_generation
        assert bridge.playbackUrl.toLocalFile().endswith("First.mp4")
        bridge.observePlayback(1, 5, "Playing", first_generation)
        bridge.observePlayback(5, 5, "Ended", first_generation)
        app.processEvents()
        assert bridge.playbackUrl.toLocalFile().endswith("Second.mp4")
        assert bridge._watch_queue.token is not None
        bridge.observePlayback(5, 5, "Ended", first_generation)
        assert bridge._watch_queue.token is not None
        second_generation = bridge._playback_generation
        bridge.observePlayback(1, 5, "Playing", second_generation)
        bridge.observePlayback(5, 5, "Ended", second_generation)
        app.processEvents()
        assert bridge._watch_queue.token is None
    finally:
        bridge.close()


def test_qt_stopping_watch_cancels_queue_and_rejects_late_completion(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    try:
        records = [saved(tmp_path, title, "MP4") for title in ("First", "Second")]
        for row in records:
            Path(row["vodforge_output_path"]).write_bytes(b"media fixture")
        bridge._runtime.history = records
        bridge.navigateWatch("playlists")
        group = bridge.watchScene["playlists"][0]
        bridge.navigateWatchGroup("playlist", group["key"])
        keys = bridge.watchScene["queueKeys"]
        assert len(keys) == 2
        assert bridge.startWatchQueue(keys, "playlist", False)
        retired = bridge._playback_generation
        bridge.closePlayback()
        assert bridge._watch_queue.token is None
        bridge.observePlayback(5, 5, "Ended", retired)
        app.processEvents()
        assert bridge.playbackUrl.isEmpty()
        assert bridge.startWatchQueue(keys, "playlist", False)
        active = bridge._watch_queue.token
        assert active is not None and bridge._playback_generation != retired
        bridge.observePlayback(5, 5, "Ended", retired)
        app.processEvents()
        assert bridge._watch_queue.token == active
        assert Path(bridge.playbackUrl.toLocalFile()) == Path(
            records[0]["vodforge_output_path"]
        )
    finally:
        bridge.close()


def test_qt_watch_navigation_telemetry_uses_only_closed_dimensions(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)

    class Observer:
        def __init__(self):
            self.events = []

        def record_feature(self, feature, action, *, dimensions=None):
            self.events.append((feature, action, dimensions))

    observer = Observer()
    bridge._analytics.telemetry = observer
    try:
        bridge._runtime.history = [saved(tmp_path, "Private title", "MP4")]
        bridge.select("Watch")
        scene = bridge.watchScene
        group = scene["channels"][0]
        bridge.navigateWatchGroup("channel", group["key"])
        bridge.setWatchSearch("Private title")
        assert ("watch", "opened", None) in observer.events
        assert ("watch", "hero_shown", {"watch_mode": "playlists"}) in observer.events
        assert (
            "watch",
            "channel_opened",
            {"watch_mode": "channels"},
        ) in observer.events
        assert ("watch", "searched", None) in observer.events
        assert "Private title" not in repr(observer.events)
    finally:
        bridge._analytics.telemetry = None
        bridge.close()


def test_qt_library_navigation_telemetry_matches_saved_actions_without_user_text(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)

    class Observer:
        def __init__(self):
            self.events = []

        def record_feature(self, feature, action, *, dimensions=None):
            self.events.append((feature, action, dimensions))

    observer = Observer()
    bridge._analytics.telemetry = observer
    try:
        record = saved(tmp_path, "Private title", "MP4", category="News")
        bridge._runtime.history = [record]
        owner = history_archive_owner(record)
        bridge._annotations.replace(owner, LibraryAnnotation(category="News"))
        bridge.select("Library")
        bridge.select("Library")
        bridge.setLibrarySearch("Private title")
        bridge.setLibrarySearch("")
        bridge.setLibraryType("MP4")
        bridge.setLibraryCategory("News")
        assert bridge.openLibraryDetails(owner)
        assert observer.events == [
            ("library", "opened", None),
            ("library", "searched", None),
            ("library", "filtered", None),
            ("library", "filtered", None),
            ("library", "selected", None),
            ("archive", "inspector_opened", None),
        ]
        assert "Private title" not in repr(observer.events)
    finally:
        bridge._analytics.telemetry = None
        bridge.close()


def test_qt_missing_media_offer_and_durable_library_removal_are_observed(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)

    class Observer:
        def __init__(self):
            self.events = []

        def record_feature(self, feature, action, *, dimensions=None):
            self.events.append((feature, action, dimensions))

    observer = Observer()
    bridge._analytics.telemetry = observer
    try:
        record = saved(tmp_path, "Private title", "MP4")
        qt_main.save_history(bridge._runtime.history_path, [record])
        bridge._runtime.history = [record]
        assert not bridge.openLibraryItem(0)
        assert observer.events == [
            ("missing_media", "offered", {"input_kind": "single"})
        ]
        owner = history_archive_owner(record)
        assert bridge.prepareLibraryRemoval(owner)
        assert bridge.confirmLibraryRemoval()
        assert not bridge._runtime.history
        assert observer.events[-1] == ("library", "removed", None)
        assert "Private title" not in repr(observer.events)
    finally:
        bridge._analytics.telemetry = None
        bridge.close()


def test_qt_player_replaces_provider_and_tags_each_open(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        assert window.property("mediaPlayer") is not None
        players = []
        for index in range(2):
            record = saved(tmp_path, f"Item {index}", "MP3")
            media_path = tmp_path / f"Item {index}.wav"
            record["vodforge_output_path"] = str(media_path)
            with wave.open(str(media_path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(8000)
                audio.writeframes(b"\0\0" * 16_000)
            bridge._runtime.history.append(record)
            assert bridge.openLibraryItem(index)
            app.processEvents()
            player = window.property("mediaPlayer")
            assert player.property("generation") == bridge._playback_generation
            players.append(player)
        assert players[0] is not players[1]
        bridge.observePlayback(5, 5, "Ended", players[0].property("generation"))
        assert bridge._playback_generation == players[1].property("generation")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_help_form_exposes_only_explicit_recent_failure_context(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    try:
        bridge._latest_failure = FailureContext(
            "Bounded recent failure", "https://www.youtube.com/watch?v=8mv2Gonsdog"
        )
        assert bridge.openSupport("feedback")
        assert bridge.supportContext["diagnostics"] == "Bounded recent failure"
        assert bridge.supportContext["videoUrl"].startswith("https://")
        assert not bridge.submitSupport({"reason": "Other", "message": ""})
        assert bridge.supportStatus == "Please enter a message."
        assert bridge.closeSupport()
        assert bridge.openSupport("review")
        assert bridge.supportContext == {
            "diagnostics": "",
            "videoUrl": "",
            "outputFolder": "",
        }
    finally:
        bridge.close()


def test_qt_all_runs_hover_shows_work_above_button_and_click_opens_library(
    tmp_path, monkeypatch
):
    from PySide6.QtQuickControls2 import QQuickStyle

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    QQuickStyle.setStyle("Basic")
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, "One", "MP4")]
    bridge._runtime.active_job = make_job(tmp_path)
    engine = qt_main.create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        # main() binds the window that hover admission listens to; the
        # engine alone does not (pointer motion is filtered on that window).
        bridge._window = window
        window.show()
        app.processEvents()
        button = window.findChild(QObject, "allRunsButton")
        popup = window.findChild(QObject, "allRunsPopup")
        popup_hover = window.findChild(QObject, "allRunsPopupHover")
        assert button.isVisible()
        assert button.property("label") == "All 2 items"
        deck_records = (
            window.findChild(QObject, "forgeRunDeck")
            .property("workRecords")
            .toVariant()
        )
        assert len(deck_records) == 2
        assert deck_records[0]["kind"] == "active"
        assert deck_records[1]["kind"] == "completed"
        assert not popup.property("visible")
        button_top = button.mapToScene(QPointF(0, 0)).y()
        center = button.mapToScene(
            QPointF(button.property("width") / 2, button.property("height") / 2)
        )
        hover_pointer(window, QPoint(2, 2))
        hover_pointer(window, QPoint(round(center.x()), round(center.y())))
        app.processEvents()
        assert popup.property("visible")
        content_item = popup.property("contentItem")
        popup_bottom = content_item.mapToScene(
            QPointF(0, content_item.property("height") + popup.property("padding"))
        ).y()
        assert abs(popup_bottom - button_top) <= 0.01
        popup_right = content_item.mapToScene(
            QPointF(content_item.property("width") + popup.property("padding"), 0)
        ).x()
        button_right = button.mapToScene(QPointF(button.property("width"), 0)).x()
        assert abs(popup_right - button_right) <= 1
        popup_point = content_item.mapToScene(
            QPointF(
                content_item.property("width") / 2, content_item.property("height") - 2
            )
        )
        hover_pointer(window, QPoint(round(popup_point.x()), round(popup_point.y())))
        qt_waits.until(
            lambda: popup_hover.property("hovered"),
            "the hover menu to take the pointer",
        )
        assert popup_hover.property("hovered")
        assert popup.property("visible")
        hover_pointer(window, QPoint(2, 2))
        qt_waits.until(
            lambda: not popup.property("visible"),
            "the hover menu to close after the pointer leaves",
        )
        assert not button.property("hovered")
        assert not popup_hover.property("hovered")
        assert not popup.property("visible")
        button.activated.emit()
        app.processEvents()
        assert bridge.selection == "Library"
        assert not popup.property("visible")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_selected_run_beyond_visible_deck_renders_its_hero_artwork(
    tmp_path, monkeypatch
):
    from PIL import Image
    from PySide6.QtQuickControls2 import QQuickStyle

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    QQuickStyle.setStyle("Basic")
    from dataclasses import replace

    long_title = "Media 4 " + "Very long title " * 8
    image = tmp_path / "selected-thumbnail.jpg"
    Image.new("RGB", (320, 180), "#7197b8").save(image)
    jobs = []
    for index in range(10):
        job = replace(make_job(tmp_path), run_id=f"interrupted-{index}")
        job.terminal_status = "Failed"
        job.preview_info = {
            "id": f"media-{index}",
            # The deck lists newest first; the oldest run is beyond its four
            # visible cards, which is the case this test is about.
            "title": long_title if index == 0 else f"Media {index}",
            "preview_thumbnail_path": str(image),
            "duration": 124,
        }
        jobs.append(job)
    bridge = qt_main.Bridge(None)
    bridge._runtime.recovered = jobs
    engine = qt_main.create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        selection = next(
            row for row in bridge.runDeck["records"] if row["title"] == long_title
        )
        assert selection not in bridge.runDeck["visible"]
        popup = window.findChild(QObject, "allRunsPopup")
        popup.open()
        app.processEvents()
        deck = window.findChild(QObject, "forgeRunDeck")
        popup_top = deck.parentItem().mapToScene(QPointF(0, popup.property("y"))).y()
        trigger_top = (
            window.findChild(QObject, "allRunsButton").mapToScene(QPointF(0, 0)).y()
        )
        assert popup_top >= 0
        assert popup_top + popup.property("height") <= window.height()
        assert popup_top + popup.property("height") <= trigger_top + 12
        scroll = window.findChild(QObject, "allRunsScrollView")
        assert scroll.property("contentHeight") > scroll.property("height")
        assert scroll.setProperty(
            "contentY", scroll.property("contentHeight") - scroll.property("height")
        )
        app.processEvents()
        assert scroll.property("contentY") > 0

        def visual_children(item):
            for child in item.childItems():
                yield child
                yield from visual_children(child)

        choices = [
            item
            for item in visual_children(window.contentItem())
            if isinstance(item.property("displayedRecord"), dict)
            and item.property("displayedRecord").get("selectionKey")
            == selection["selectionKey"]
        ]
        assert len(choices) == 1
        caption = choices[0].findChild(QObject, "runDeckCardTitle")
        assert caption is not None
        assert caption.property("width") <= choices[0].property("width")
        assert caption.property("truncated") is True
        assert (
            choices[0].findChild(QObject, "runDeckStatus").property("text") == "Failed"
        )
        artwork = choices[0].findChild(QObject, "allRunsArtwork")

        def run_list_artwork():
            if not artwork.property("source").toString():
                bridge._artwork.poll()
                bridge.runDeckChanged.emit()
            return artwork.property("source").toString()

        qt_waits.until(run_list_artwork, "the run list artwork to resolve")
        assert artwork.property("source").toString()
        assert popup.property("visible")
        assert scroll.property("contentY") > 0
        choices[0].chosen.emit()
        app.processEvents()
        assert bridge.forgeSelection["selectionKey"] == selection["selectionKey"]
        title = window.findChild(QObject, "forgeSelectedTitle")
        title_right = title.mapToScene(QPointF(title.property("width"), 0)).x()
        assert title.property("width") >= 200
        assert title_right <= window.width() - 60
        assert title.property("truncated") is True
        qt_waits.until(
            _after(bridge._artwork.poll, lambda: bridge.forgeSelection["artwork"]),
            "the selected run artwork to resolve",
        )
        bridge.runDeckChanged.emit()
        app.processEvents()
        assert bridge.forgeSelection["artwork"].startswith("file:")
        hero = window.findChild(QObject, "forgeHeroArtwork")
        media = window.findChild(QObject, "forgeHeroMediaImage")
        assert hero.property("width") >= 150
        assert media.property("visible") is True
        assert bridge.forgeSelection["duration"] == "2:04"
        badge = window.findChild(QObject, "forgeHeroDurationBadge")
        assert badge.property("visible") is True
        assert Path(media.property("source").toLocalFile()).resolve() == image.resolve()
        _settle_scene(window)
        window.findChild(QObject, "forgeDetailsButton").activated.emit()
        facts_viewport = qt_waits.until(
            lambda: window.findChild(QObject, "forgeOutputDetailsScroll"),
            "the output details to be created",
        )
        qt_waits.until(
            lambda: facts_viewport.property("contentHeight") > 0,
            "the output details to lay out",
        )
        assert facts_viewport.property("clip") is True
        assert facts_viewport.property("contentHeight") > 0
        details = next(
            item
            for item in window.findChildren(QObject, "forgeSourceDetails")
            if item.isVisible()
        )
        rows = [
            item
            for item in details.childItems()
            if isinstance(item.property("modelData"), dict)
        ]
        assert len(rows) >= 2
        for row in rows:
            label, value = [
                item for item in row.childItems() if item.property("text") is not None
            ][:2]
            assert label.property("x") + label.property("width") <= value.property("x")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_editorial_projects_all_shared_feature_previews_and_acknowledges(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    qml = Path(qt_main.__file__).parent
    previews = (qml / "FeaturePreview.qml").read_text(encoding="utf-8")
    showcase = (qml / "ReleaseShowcase.qml").read_text(encoding="utf-8")
    recorded = {
        slide.preview
        for slide in (*qt_main.HIGHLIGHTS, *qt_main.WELCOME_SLIDES)
        if slide.recording and slide.poster
    }
    # Recorded slides use a shared video surface. Every other preview needs a native renderer.
    assert all(
        f'"{preview.value}"' in previews
        or f'panel.slide.preview === "{preview.value}"' in showcase
        for preview in set(NativePreview) - recorded - {qt_main.WELCOME_INTRO.preview}
    )
    bridge = qt_main.Bridge(None)
    try:
        assert bridge.openWelcomeTour()
        assert bridge.editorialHeading == "Welcome tour"
        assert bridge.editorialFinishLabel == "Done"
        assert len(bridge.editorialSlides) == 6
        assert (
            bridge.editorialSlides[0]["preview"] == NativePreview.FIRST_DOWNLOAD.value
        )
        assert all(slide["recording"] for slide in bridge.editorialSlides)
        bridge.dismissEditorial(False)
        assert bridge.editorialSlides == []

        class Settled:
            welcome_pending = False
            rating_pending = False

        bridge._engagement = Settled()
        bridge._settings["whats_new_seen"] = ""
        monkeypatch.setattr(qt_main, "SHOWCASE_MODE", "did-you-know")
        bridge.checkEditorial(True)
        assert bridge.editorialHeading == "Did you know?"
        assert bridge.editorialFinishLabel == "Try it"
        assert (
            bridge.editorialSlides[0]["preview"]
            == NativePreview.YOUTUBE_ACCESS_EXPANDED.value
        )
        bridge.dismissEditorial(True)
        assert bridge._settings["whats_new_seen"] == qt_main.SHOWCASE_ID
    finally:
        bridge.close()


def test_qt_editorial_original_audio_menu_and_activity_demo_use_live_controls(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        # Exercise the optional native templates independently of the recorded
        # welcome tour. No live template should be running behind a recording.
        bridge._engagement.presented_welcome()
        bridge._settings["whats_new_seen"] = ""
        monkeypatch.setattr(qt_main, "SHOWCASE_MODE", "did-you-know")
        monkeypatch.setattr(
            qt_main,
            "DID_YOU_KNOW_HIGHLIGHTS",
            tuple(
                qt_main.FeatureHighlight(kind.value, "Tip", "Try this control.", kind)
                for kind in (
                    NativePreview.ACTIVITY,
                    NativePreview.ORIGINAL_AUDIO,
                    NativePreview.ACTIVITY_MODE,
                    NativePreview.LIBRARY,
                )
            ),
        )
        bridge.checkEditorial(True)
        popup = window.findChild(QObject, "editorialPopup")
        wait_for_scene_frame(window)
        settle_popups(window)
        assert popup.property("visible")
        navigation = window.findChild(QObject, "showcaseFooter")
        popup.setProperty("index", 1)
        app.processEvents()
        exhibit = window.findChild(QObject, "showcaseArt")
        title = window.findChild(QObject, "releaseSlideTitle")
        description = window.findChild(QObject, "releaseSlideDescription")
        assert exhibit.y() + exhibit.height() <= title.y()
        assert title.y() + title.height() <= description.y()
        preview = window.findChild(QObject, "featurePreview")
        assert preview.property("previewKey") == "original-audio"
        options = next(
            item
            for item in preview.findChildren(QObject)
            if item.metaObject().className().startswith("QQuickRepeater")
            and item.property("model") == ["MP4", "MP3", "Original audio"]
        )
        choices = {item.objectName(): item for item in options.parent().childItems()}
        assert all(
            f"featurePreviewFormatOption_{name}" in choices
            for name in ("MP4", "MP3", "Original_audio")
        )
        choices["featurePreviewFormatOption_MP3"].activated.emit()
        app.processEvents()
        assert preview.property("demoFormat") == "MP3"
        assert (
            window.findChild(QObject, "featurePreviewFormatField").property("label")
            == "MP3  ▾"
        )
        popup.setProperty("index", 0)
        app.processEvents()
        activity = preview.findChild(QObject, "featurePreviewActivityLines")
        assert "[success] Download complete" in activity.property("activityText")
        preview.setProperty("activityStep", 11)
        app.processEvents()

        def visual_descendants(item):
            for child in item.childItems():
                yield child
                yield from visual_descendants(child)

        captions = [
            item
            for item in visual_descendants(activity)
            if item.objectName() == "activityLineCaption"
        ]
        assert captions
        assert (
            max(
                caption.mapToScene(QPointF(0, caption.property("height"))).y()
                for caption in captions
                if caption.property("visible")
            )
            < navigation.mapToScene(QPointF()).y()
        )
        rows = activity.childItems()
        emblems = [
            child
            for row in rows
            for group in row.childItems()
            for child in group.childItems()
            if child.objectName() == "activityLineEmblem"
        ]
        assert any(
            "activity-icon/check" in str(icon.property("source")) for icon in emblems
        )
        for row in activity.childItems():
            nested = [
                child for group in row.childItems() for child in group.childItems()
            ]
            divider = next(
                (item for item in nested if item.objectName() == "activityLineDivider"),
                None,
            )
            emblem = next(
                (item for item in nested if item.objectName() == "activityLineEmblem"),
                None,
            )
            caption = next(
                (
                    item
                    for item in row.childItems()
                    if item.objectName() == "activityLineCaption"
                ),
                None,
            )
            if divider is None:
                continue
            assert divider.property("width") == 1
            assert divider.mapToScene(QPointF()).x() < emblem.mapToScene(QPointF()).x()
            assert emblem.mapToScene(QPointF()).x() < caption.mapToScene(QPointF()).x()
        popup.setProperty("index", 2)
        preview.setProperty("activityStep", 6)
        preview.setProperty("technical", True)
        app.processEvents()
        assert preview.property("previewKey") == "activity-mode"
        assert "selected format 270+251" in activity.property("activityText")
        toggles = preview.findChildren(QObject, "activityDetailsToggle")
        assert len(toggles) == 1 and toggles[0].property("technical") is True
        toggles[0].activated.emit()
        app.processEvents()
        assert preview.property("technical") is False
        popup.setProperty("index", 3)
        app.processEvents()
        library_fields = preview.findChild(QObject, "featurePreviewLibraryFields")
        category = preview.findChild(QObject, "featurePreviewCategory")
        tags = preview.findChild(QObject, "featurePreviewTags")
        notes = preview.findChild(QObject, "featurePreviewNotes")
        assert library_fields.isVisible()
        assert category.property("label") == "Travel  ▾"
        assert tags.property("text") == "mountains, quiet, inspiration"
        assert notes.property("text").startswith("A short film")
        assert (
            category.property("height")
            == tags.property("height")
            == notes.property("height")
            == 38
        )
        assert category.mapToScene(QPointF()).y() < tags.mapToScene(QPointF()).y()
        assert tags.mapToScene(QPointF()).y() < notes.mapToScene(QPointF()).y()
        for field in (tags, notes):
            assert (
                field.property("background")
                .metaObject()
                .className()
                .startswith("StoneField")
            )
        category.activated.emit()
        app.processEvents()
        category_menu = preview.findChild(QObject, "featurePreviewCategoryMenu")
        assert category_menu.property("visible") is True
        category_menu.setProperty("visible", False)
        preview.setProperty("previewKey", "local-video")
        app.processEvents()
        assert preview.findChild(QObject, "featurePreviewLocalVideoFields").isVisible()
        assert (
            preview.findChild(QObject, "featurePreviewLocalAudio").property("text")
            == "Choose an MP3 file"
        )
        assert (
            preview.findChild(QObject, "featurePreviewLocalImage").property("text")
            == "Choose a still image"
        )
        assert (
            preview.findChild(QObject, "featurePreviewLocalProfile")
            .property("label")
            .endswith("▾")
        )
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_forge_activity_and_output_details_are_disclosed_and_bounded(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    job = make_job(tmp_path)
    bridge._runtime.active_job = job
    bridge._forge_run_id = job.run_id
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        app.processEvents()
        activity = window.findChild(QObject, "forgeActivityLines")
        assert activity.isVisible() and not activity.property("technical")
        assert any(
            child.objectName() == "activityLineDivider"
            for row in activity.childItems()
            for group in row.childItems()
            for child in group.childItems()
        )
        toggle = window.findChild(QObject, "forgeActivityDetails")
        assert toggle.isVisible() and toggle.property("label") == "Show log"
        toggle.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Space)
        app.processEvents()
        assert toggle.property("label") == "Hide log"
        assert activity.property("technical") is True
        bridge._forge_technical = "\n".join(
            ["https://example.invalid/watch?token=" + "a" * 500]
            + [f"technical step {index}" for index in range(50)]
        )
        bridge.activityChanged.emit()
        qt_waits.until(
            lambda: "technical step 49" in activity.property("activityText"),
            "the technical log to show its newest line",
        )
        viewport = window.findChild(QObject, "forgeActivityViewport")
        qt_waits.until(
            lambda: viewport.property("contentHeight") > viewport.property("height"),
            "the technical log to lay out its lines",
        )
        assert "technical step 49" in activity.property("activityText")
        viewport = window.findChild(QObject, "forgeActivityViewport")
        assert viewport.property("contentHeight") > viewport.property("height")
        assert (
            viewport.property("contentWidth") <= viewport.property("availableWidth") + 1
        )
        assert viewport.property("contentItem").property("contentX") == 0
        assert window.findChild(QObject, "forgeSelectedProgress").isVisible()
        QTest.keyClick(window, Qt.Key_Return)
        assert not activity.property("technical")
        action = window.findChild(QObject, "forgeDetailsButton")
        popup = window.findChild(QObject, "forgeOutputDetailsPopup")
        details = window.findChild(QObject, "forgeSourceDetails")
        scroll = window.findChild(QObject, "forgeOutputDetailsScroll")
        assert action.property("label") == "Output details"
        for width in (1600, 820):
            window.setWidth(width)
            app.processEvents()
            assert action.isVisible() and not details.isVisible()
            action.activated.emit()
            qt_waits.until(
                lambda: popup.property("opened") and details.isVisible(),
                "the output details to open",
            )
            assert popup.property("visible") and details.isVisible()
            assert details.property("appBridge") is not None
            assert not details.property("preview")
            assert any(
                "Save to" == row.property("modelData").get("label")
                for row in details.childItems()
                if isinstance(row.property("modelData"), dict)
            )
            details.setProperty(
                "selectedFacts",
                {
                    "heading": "",
                    "rows": [
                        {
                            "label": "Save to",
                            "value": "/very-long-output-directory" * 30,
                        }
                    ],
                },
            )
            _settle_scene(window)
            assert (
                scroll.property("contentWidth") <= scroll.property("availableWidth") + 1
            )
            assert scroll.property("contentItem").property("contentX") == 0
            save_row = next(
                row
                for row in details.childItems()
                if isinstance(row.property("modelData"), dict)
                and row.property("modelData").get("label") == "Save to"
            )
            assert save_row.property("width") <= details.property("width") + 1
            QTest.keyClick(window, Qt.Key_Escape)
            qt_waits.until(
                lambda: not popup.property("visible"), "the output details to close"
            )
            assert not popup.property("visible")
    finally:
        bridge._runtime.active_job = None
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_output_mode_menu_uses_tk_shared_display_contract(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        popup = window.findChild(QObject, "optionsMenu")
        popup.open()
        app.processEvents()
        labels = [option["label"] for option in bridge.exportModeOptions]
        assert labels == EXPORT_MODES
        assert "Strict Compliance" not in labels
        options = next(
            item
            for item in popup.findChildren(QObject)
            if item.metaObject().className().startswith("QQuickRepeater")
            and item.property("model") == bridge.exportModeOptions
        )
        controls = {
            item.property("label"): item
            for item in options.parent().childItems()
            if item.property("label") is not None
        }
        assert list(controls) == labels
        controls["CTV"].activated.emit()
        app.processEvents()
        assert bridge.exportMode == "Auto CBR"
        assert bridge.exportModeLabel == "CTV"
        bridge.setExportMode("Manual Override")
        assert bridge.exportModeLabel == "Custom"
        assert bridge.describeExportMode("Custom")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_manual_mp4_fields_stay_in_adaptive_settings_columns(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.setOutputFormat("MP4")
        bridge.setExportMode("Manual Override")
        popup = window.findChild(QObject, "downloadSettingsPopup")
        popup.open()
        app.processEvents()
        select_settings_section(window, "output")
        page = window.findChild(QObject, "settingsOutputPage")
        manual = window.findChild(QObject, "settingsManualMp4")
        assert manual.property("gridColumns") == 2
        assert manual.property("visible")
        preset = manual.findChild(QObject, "manualPresetSelector")
        preset_button = manual.findChild(QObject, "manualPresetButton")
        initial_height = preset.property("height")
        preset_button.activated.emit()
        app.processEvents()
        assert preset.property("expanded")
        qt_waits.until(
            lambda: preset.property("reveal") >= 1,
            "the preset selector to finish opening",
        )
        assert preset.property("reveal") == 1
        qt_waits.until(
            lambda: preset.property("height") > initial_height,
            "the open preset selector to grow",
        )
        assert preset.property("height") > initial_height
        assert bridge.manualValues["manual_preset"] == "medium"
        slow = visual_item(preset, "manualPresetSelector_option_slow")
        assert slow is not None
        slow.activated.emit()
        app.processEvents()
        assert bridge.manualValues["manual_preset"] == "slow"
        assert preset.property("expanded")
        preset_button.activated.emit()
        app.processEvents()
        assert not preset.property("expanded")
        window.setWidth(820)
        qt_waits.until(
            lambda: page.width() <= 570, "the output page to narrow with the window"
        )
        assert window.width() == 820
        assert page.width() <= popup.property("availableWidth") - 180
        assert manual.width() <= page.width()
        left = manual.findChild(QObject, "manualSampleRateButton")
        right = manual.findChild(QObject, "manualChannelsButton")
        assert left.mapToScene(QPointF()).y() == right.mapToScene(QPointF()).y()
        assert left.width() >= 200 and right.width() >= 200
        assert (
            left.mapToScene(QPointF(left.width(), 0)).x()
            < right.mapToScene(QPointF()).x()
        )
        assert manual.property("visible")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_settings_fit_minimum_window_and_access_returns_to_settings(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    # The testing PC may have a real NVIDIA card; this checks the page without one.
    monkeypatch.setattr(qt_main.Bridge, "_start_nvenc_probe", lambda _self: None)
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.setOutputFormat("MP4")
        bridge.setExportMode("Manual Override")
        settings = window.findChild(QObject, "downloadSettingsPopup")
        settings.open()
        app.processEvents()
        tab = select_settings_section(window, "downloads")
        title = window.findChild(QObject, "settingsPageTitle")
        assert (
            tab.mapToScene(QPointF(tab.width(), 0)).x()
            < title.mapToScene(QPointF()).x()
        )
        assert bridge.nvencAvailable is False
        bridge.setDownloadOption("use_nvenc", True)
        assert bridge.downloadOptions["use_nvenc"] is False
        for width, height in ((820, 560), (1190, 920), (880, 640), (820, 584)):
            window.resize(width, height)
            app.processEvents()
            assert settings.property("x") >= 20
            assert (
                abs(
                    2 * settings.property("x")
                    + settings.property("width")
                    - window.width()
                )
                <= 1
            )
            assert (
                settings.property("y") >= window.property("integratedHeaderHeight") + 8
            )
            assert settings.property("y") == max(
                settings.property("topMargin"),
                (height - settings.property("height")) / 2,
            )
            assert (
                settings.property("y") + settings.property("height")
                <= window.height() - 12
            )
        access_button = window.findChild(QObject, "settingsYouTubeAccessButton")
        assert access_button.property("accessibilityLabel").startswith(
            "YouTube access:"
        )
        access_button.activated.emit()
        for _ in range(3):
            app.processEvents()
        access = window.findChild(QObject, "youtubeAccessPopup")
        assert access.property("visible")
        assert not settings.property("visible")
        bridge.setCookieSource("Browser")
        browser_name = bridge.cookieBrowserOptions[0]
        bridge.setCookieBrowser(browser_name)
        assert bridge.cookieSource == "Browser"
        assert bridge.cookieBrowser == browser_name
        done = next(
            item
            for item in access.findChildren(QObject)
            if item.property("label") == "Done"
        )
        done.activated.emit()
        for _ in range(4):
            app.processEvents()
        assert settings.property("visible")
        options = window.findChild(QObject, "optionsMenu")
        assert options.property("modal")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_library_compact_browse_controls_keep_import_with_other_actions(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, "Example", "MP4")]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.setWidth(820)
        bridge.select("Library")
        bridge.navigateLibrary("videos")
        for _ in range(3):
            app.processEvents()
        toolbar = window.findChild(QObject, "libraryBrowseControls")
        search = window.findChild(QObject, "headerSearchInput")
        buttons = {
            item.property("label"): item
            for item in toolbar.childItems()
            if item.property("label") is not None
        }
        assert toolbar.isVisible() and search.property("visible")
        assert window.findChild(QObject, "libraryBrowseSearchField") is None
        assert buttons["Import media"].y() == buttons["Select"].y()
        assert buttons["Import media"].y() == buttons["Filter"].y()
        assert (
            search.mapToItem(None, 0, 0).y()
            < buttons["Import media"].mapToItem(None, 0, 0).y()
        )
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_header_search_follows_library_and_watch_without_secondary_fields(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, "Ocean one", "MP4")]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        search = window.findChild(QObject, "headerSearchInput")
        assert window.findChild(QObject, "watchSavedSearch") is None
        assert window.findChild(QObject, "libraryBrowseSearchField") is None
        bridge.selectHome("Library")
        search.forceActiveFocus()
        for index, key in enumerate((Qt.Key_O, Qt.Key_C, Qt.Key_E, Qt.Key_A, Qt.Key_N)):
            QTest.keyClick(window, key)
            if index == 1:
                # The delayed welcome prompt must not take an editor's focus.
                qt_waits.watch(800, "the welcome prompt to stay closed while typing")
                assert window.property("editingText")
                assert not window.findChild(QObject, "editorialPopup").property(
                    "visible"
                )
        app.processEvents()
        assert search.property("text") == "ocean"
        assert bridge.librarySearch == "ocean"
        assert bridge.libraryScene["route"] == "all"
        bridge.select("Watch")
        app.processEvents()
        assert search.property("text") == ""
        search.forceActiveFocus()
        for key in (Qt.Key_O, Qt.Key_C, Qt.Key_E, Qt.Key_A, Qt.Key_N):
            QTest.keyClick(window, key)
        app.processEvents()
        assert search.property("text") == "ocean"
        assert bridge.watchScene["query"] == "ocean"
        bridge.select("Library")
        app.processEvents()
        assert search.property("text") == "ocean"
        assert bridge.librarySearch == "ocean"
        bridge.selectHome("Library")
        app.processEvents()
        assert search.property("text") == ""
        assert bridge.libraryScene["route"] == "home"
        bridge.navigateLibrary("folders")
        bridge.setActiveSearch("ocean")
        assert bridge.libraryScene["route"] == "all"
        bridge.backLibrary()
        assert bridge.libraryScene["route"] == "folders"
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_library_multi_select_presets_collection_from_visible_owners(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [
        dict(saved(tmp_path, "First", "MP4"), vodforge_run_id="first-run"),
        dict(saved(tmp_path, "Second", "MP3"), vodforge_run_id="second-run"),
    ]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        bridge.navigateLibrary("all")
        app.processEvents()
        scene = window.findChild(QObject, "libraryBrowseScene")
        window.findChild(QObject, "librarySelectButton").activated.emit()
        assert scene.property("selectionMode") is True
        owners = [item["owner"] for item in bridge.libraryScene["media"]]
        for owner in owners:
            scene.toggleSelection(owner)
        assert scene.property("selectedOwners").toVariant() == owners
        window.findChild(QObject, "librarySelectionActionsButton").activated.emit()
        app.processEvents()
        popup = window.findChild(QObject, "librarySelectionActionsPopup")
        assert popup.property("visible") is True
        options = next(
            item
            for item in popup.findChildren(QObject)
            if item.metaObject().className().startswith("QQuickRepeater")
        )
        collection = next(
            item
            for item in options.parent().childItems()
            if item.property("label") == "Add to Collection…"
        )
        collection.activated.emit()
        app.processEvents()
        picker = window.findChild(QObject, "libraryCollectionTargetPopup")
        assert picker.property("visible") is True
        annotation_owners = ["run:first-run", "run:second-run"]
        assert picker.property("selectedOwners") == annotation_owners
        editor = window.findChild(QObject, "libraryCollectionPopup")
        assert editor.property("visible") is False
        assert bridge.createCollection("Travel", annotation_owners)
        assert all(
            bridge._annotations.annotation_for(owner).category == "Travel"
            for owner in annotation_owners
        )
        bridge.navigateLibrary("videos")
        assert scene.property("selectedOwners").toVariant() == []
        assert scene.property("selectionMode") is False
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_multi_file_action_requires_all_current_owners_and_no_active_playback(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    records = [saved(tmp_path, "First", "MP4"), saved(tmp_path, "Second", "MP3")]
    owners = [history_archive_owner(row) for row in records]
    bridge._runtime.history = records
    destination = tmp_path / "destination"
    destination.mkdir()
    target = QUrl.fromLocalFile(str(destination))
    try:
        assert not bridge.startFileActions("move", [owners[0], "stale-owner"], target)
        assert bridge._files.phase == "idle"
        bridge._playback_path = tmp_path / "First.mp4"
        assert not bridge.startFileActions("move", owners, target)
        assert bridge._files.phase == "idle"
        bridge._playback_path = None
        assert bridge.startFileActions("move", owners, target)
        assert bridge._files.phase == "checking"
    finally:
        bridge.close()


def test_qt_library_home_shows_all_recent_downloads_without_phantom_rows(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [
        saved(tmp_path, f"Item {index}", "MP4") for index in range(9)
    ]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        for _ in range(3):
            app.processEvents()
        repeater = window.findChild(QObject, "libraryMediaRepeater")
        viewport = window.findChild(QObject, "libraryViewport").property("contentItem")
        flow = window.findChild(QObject, "libraryMediaFlow")
        owners = {row["owner"] for row in bridge.libraryScene["media"]}
        assert len(owners) == 9
        show_all = window.findChild(QObject, "librarySeeAllMedia")
        assert show_all.isVisible() and show_all.property("label") == "See all 9"
        assert flow.property("totalRows") == 1
        assert repeater.property("count") == flow.property("columns")
        show_all.activated.emit()
        app.processEvents()
        assert bridge.libraryScene["route"] == "all"
        for width in (window.width(), 820, 1400):
            window.setWidth(width)
            seen = set()
            for fraction in (0, 0.5, 1):
                for _ in range(3):
                    app.processEvents()
                maximum = max(0, viewport.property("contentHeight") - viewport.height())
                viewport.setProperty("contentY", maximum * fraction)
                for _ in range(3):
                    app.processEvents()
                for child in flow.childItems():
                    row = child.property("modelData")
                    if row is not None:
                        seen.add(
                            row.toVariant()["owner"]
                            if hasattr(row, "toVariant")
                            else row["owner"]
                        )
                assert repeater.property("count") <= len(owners)
            assert seen == owners
        assert flow.property("totalRows") == 2
        assert abs(flow.height() - (2 * flow.property("rowStride") - 14)) < 1
        bridge.navigateLibrary("all")
        for _ in range(3):
            app.processEvents()
        assert repeater.property("count") == 9
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_library_sidebar_and_canvas_follow_tk_parent_bounds(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [
        saved(tmp_path, f"Media {index}", "MP4") for index in range(31)
    ]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        for width in (820, 1100, 1180):
            window.setWidth(width)
            app.processEvents()
            shell_margin = 12 if width < 960 else 20
            scene = window.findChild(QObject, "libraryBrowseScene")
            sidebar = window.findChild(QObject, "librarySidebar")
            divider = window.findChild(QObject, "librarySidebarDivider")
            viewport = window.findChild(QObject, "libraryViewport")
            buttons = [
                next(
                    item
                    for item in sidebar.childItems()
                    if item.objectName() == "librarySidebarButton_" + route
                )
                for route in ("all", "channels", "playlists", "videos", "audio")
            ]
            assert round(scene.property("x")) == 0
            assert round(scene.property("width")) == width - 2 * shell_margin
            assert round(sidebar.property("x")) == 0
            assert round(sidebar.property("width")) == 226
            assert round(divider.property("x")) == 226
            assert round(viewport.property("x")) == 247
            assert round(viewport.property("width")) == width - 2 * shell_margin - 247
            assert [
                (round(button.property("x")), round(button.property("y")))
                for button in buttons
            ] == [(8, 54 + index * 49) for index in range(5)]
            assert all(round(button.property("width")) == 203 for button in buttons)
            for route, button in zip(
                ("all", "channels", "playlists", "videos", "audio"), buttons
            ):
                icon = next(
                    item
                    for item in button.childItems()
                    if item.objectName() == "librarySidebarIcon_" + route
                )
                assert round(icon.property("x")) == 14
                assert round(icon.property("y")) == 12
                expected_count = {
                    "all": "31",
                    "channels": "1",
                    "playlists": "1",
                    "videos": "31",
                    "audio": "0",
                }[route]
                badge = next(
                    item
                    for item in button.childItems()
                    if item.property("label") == expected_count
                )
                caption = badge.findChild(QObject, "stoneButtonCaption")
                assert (
                    caption.property("width") >= caption.property("implicitWidth") - 1
                )
                assert caption.property("truncated") is False
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_library_shows_one_empty_state_with_working_actions(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        app.processEvents()
        scene = window.findChild(QObject, "libraryBrowseScene")
        collections = window.findChild(QObject, "libraryHomeGroupsSlot")
        group_empty = window.findChild(QObject, "libraryGroupEmptyPanel")
        media = window.findChild(QObject, "libraryMediaEmptyPanel")
        see_all = window.findChild(QObject, "libraryCollectionsSeeAll")
        assert not collections.isVisible()
        assert media.property("visible")
        assert not see_all.property("visible")
        assert not window.findChild(QObject, "librarySelectButton").isVisible()
        assert not media.property("filtered")
        assert not window.findChild(
            QObject, "libraryCollectionsSelectButton"
        ).isVisible()
        assert media.findChild(QObject, "libraryEmptyImportMedia").isVisible()
        assert media.findChild(QObject, "libraryEmptyGoForge").isVisible()

        imports = []
        scene.importRequested.connect(lambda: imports.append(True))
        media.findChild(QObject, "libraryEmptyImportMedia").activated.emit()
        assert imports == [True]
        media.findChild(QObject, "libraryEmptyGoForge").activated.emit()
        assert bridge.selection == "Forge"

        bridge.select("Library")
        bridge.navigateLibrary("channels")
        app.processEvents()
        assert not collections.property("visible")
        assert group_empty.property("visible")
        assert not media.property("visible")
        assert group_empty.findChild(QObject, "libraryEmptyImportMedia").isVisible()
        toolbar = window.findChild(QObject, "libraryBrowseControls")
        assert (
            group_empty.mapToItem(scene, 0, 0).y() > toolbar.mapToItem(scene, 0, 0).y()
        )
        assert window.findChild(QObject, "libraryGroupFlow").height() == 0
        bridge.navigateLibrary("playlists")
        app.processEvents()
        assert group_empty.property("visible")
        assert (
            group_empty.mapToItem(scene, 0, 0).y() > toolbar.mapToItem(scene, 0, 0).y()
        )

        bridge._runtime.history = [saved(tmp_path, "One", "MP4", category="News")]
        bridge.historyChanged.emit()
        bridge.navigateLibrary("home")
        app.processEvents()
        assert see_all.property("visible")
        bridge.setLibraryCategory("News")
        bridge.setLibrarySearch("absent")
        bridge.navigateLibrary("all")
        app.processEvents()
        assert not collections.property("visible")
        assert media.property("visible")
        assert media.property("filtered")
        assert media.findChild(QObject, "libraryEmptyClearFilters").isVisible()
        media.findChild(QObject, "libraryEmptyClearFilters").activated.emit()
        app.processEvents()
        assert bridge.librarySearch == ""
        assert bridge.libraryCategory == "All categories"
        assert bridge.libraryScene["route"] == "all"
        assert bridge.libraryScene["media"]
        assert not media.property("visible")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_watch_empty_home_import_and_forge_actions(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Watch")
        app.processEvents()
        scene = window.findChild(QObject, "watchBrowseScene")
        empty = window.findChild(QObject, "watchEmptyScene")
        assert scene.property("emptyHome")
        assert empty.property("visible")
        viewport = window.findChild(QObject, "watchViewport")
        assert round(empty.property("width")) == round(
            viewport.property("availableWidth")
        )
        assert empty.height() == pytest.approx(viewport.height())
        assert empty.findChild(QObject, "watchEmptyTitle").property("text") == (
            "Watch and listen offline"
        )
        image_size = QSize()
        emblem = qt_main.Materials().requestImage("watch-welcome", image_size, QSize())
        assert (image_size.width(), image_size.height()) == (256, 218)
        assert not emblem.isNull()
        assert not window.grabWindow().isNull()
        trigger = empty.findChild(QObject, "watchEmptyImportMedia")
        assert trigger.isVisible() and trigger.isEnabled()
        # Keep the native file chooser closed during this scene test.
        assert trigger.property("label") == "Import media"
        assert bridge.selection == "Watch"
        empty.findChild(QObject, "watchEmptyGoForge").activated.emit()
        assert bridge.selection == "Forge"

        bridge._runtime.history = [saved(tmp_path, "One", "MP4")]
        bridge.historyChanged.emit()
        bridge.select("Watch")
        app.processEvents()
        assert not scene.property("emptyHome")
        assert not empty.property("visible")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_watch_renders_shelves_only_when_their_content_arrives(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:

        def descendants(parent):
            for child in parent.childItems():
                yield child
                yield from descendants(child)

        def visual(name):
            return next(
                item
                for item in descendants(window.contentItem())
                if item.objectName() == name
            )

        def placeholder_count(item):
            return sum(
                child.objectName() == "watchPlaceholderCard"
                for child in descendants(item)
            )

        bridge.select("Watch")
        app.processEvents()
        fresh = window.findChild(QObject, "watchEmptyScene")
        assert placeholder_count(fresh) == 0

        unfiled = saved(tmp_path, "Unfiled", "MP4")
        unfiled.update(channel="", playlist_id=None, playlist_title=None)
        bridge._runtime.history = [unfiled]
        bridge.historyChanged.emit()
        app.processEvents()
        assert not fresh.property("visible")
        assert len(bridge.watchScene["videos"]) == 1
        assert not bridge.watchScene["playlists"]
        rail = visual("watchHomeRail_playlists")
        button = visual("watchHomeSeeAll_playlists")
        assert not rail.isVisible()
        assert placeholder_count(rail) == 0
        assert not button.property("enabled")
        assert bridge.watchScene["channels"]
        assert visual("watchHomeSeeAll_channels").property("enabled")
        assert visual("watchHomeSeeAll_videos").property("enabled")
        for name in ("watchHomeSeeAll_channels", "watchHomeSeeAll_videos"):
            link = visual(name)
            assert link.property("label") == "See all"
            assert link.property("accessibilityLabel").endswith(name.split("_")[-1])
            # Give repeated actions a visible face and a distinct spoken name.
            assert link.x() < link.parentItem().width() / 2
            assert not link.property("flat") and not link.property("quiet")
            assert visual_item(link, "stoneButtonCaption").isVisible()

        filed = saved(tmp_path, "Filed", "MP4")
        bridge._runtime.history.append(filed)
        bridge.historyChanged.emit()
        # The Python snapshot can change a frame before the QML shelf updates.
        qt_waits.until(
            lambda: (
                visual("watchHomeSeeAll_playlists").property("enabled")
                and visual("watchHomeRail_playlists").isVisible()
            ),
            "the first saved playlist and its See all button to appear",
        )
        assert bridge.watchScene["playlists"]
        assert placeholder_count(visual("watchHomeRail_playlists")) == 0
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_shared_header_keeps_navigation_next_to_brand_on_every_tab(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    caption_height = 32 if sys.platform == "win32" else 0
    try:
        if caption_height:
            caption = visual_item(window.contentItem(), "windowMinimize")
            assert caption.isVisible() and caption.height() == caption_height
        bridge.select("Library")
        for width, height, margin in (
            (820, 560, 12),
            (1025, 700, 20),
            (1100, 740, 20),
            (1180, 790, 20),
        ):
            window.resize(width, height)
            for _ in range(3):
                app.processEvents()
            header = window.findChild(QObject, "focusHeader")
            nav = window.findChild(QObject, "navigationRow")
            brand = window.findChild(QObject, "brandRow")
            search = window.findChild(QObject, "globalSearchField")
            drag_area = window.findChild(QObject, "headerDragArea")
            scene = window.findChild(QObject, "libraryBrowseScene")
            assert (
                round(header.mapToItem(None, 0, 0).x()),
                round(header.mapToItem(None, 0, 0).y()),
            ) == (margin, 5 + caption_height)
            assert round(header.height()) == 44
            assert drag_area.property("width") == pytest.approx(window.width())
            assert drag_area.mapToItem(None, 0, 0).x() == pytest.approx(0)
            assert drag_area.property("height") == pytest.approx(header.height() + 2)
            native_title_inset = 82 if sys.platform == "darwin" else 0
            assert round(brand.mapToItem(None, 0, 0).x()) == margin + native_title_inset
            assert (
                abs(
                    brand.mapToItem(None, 0, brand.height() / 2).y()
                    - header.mapToItem(None, 0, 22).y()
                )
                <= 0.5
            )
            if width >= 960:
                mark = window.findChild(QObject, "brandMark")
                vod = window.findChild(QObject, "brandVodText")
                forge = window.findChild(QObject, "brandForgeText")
                assert mark.width() / mark.height() == pytest.approx(468 / 410)
                # Match the approved lockup's painted gap/height, including
                # the standalone mark export's transparent right-edge pixels.
                painted_right = (
                    mark.mapToItem(None, mark.width(), 0).x() - 8 * mark.height() / 410
                )
                name_left = vod.mapToItem(None, 0, 0).x()
                painted_height = mark.height() * 400 / 410
                assert (name_left - painted_right) / painted_height == pytest.approx(
                    13 / 191
                )
                assert vod.property("text") == "VOD"
                assert forge.property("text") == "Forge"
                assert vod.property("color").name() == qt_main.THEME["accent"]
                assert forge.property("color").name() == "#ffffff"
                assert (
                    abs(
                        vod.mapToItem(None, 0, vod.height() / 2).y()
                        - header.mapToItem(None, 0, 22).y()
                    )
                    <= 1
                )
            expected_nav_x = (
                margin
                + native_title_inset
                + (46 if width < 960 else 150)
                + (4 if width < 960 else 3)
            )
            for tab in ("Forge", "Library", "Watch", "Activity"):
                bridge.selectHome(tab)
                app.processEvents()
                assert abs(nav.mapToItem(None, 0, 0).x() - expected_nav_x) < 0.5
                assert round(nav.mapToItem(None, 0, 0).y()) == 5 + caption_height
            bridge.selectHome("Library")
            app.processEvents()
            assert round(nav.mapToItem(None, 0, 0).y()) == 5 + caption_height
            assert (
                search.mapToScene(QPointF(0, 0)).x()
                >= nav.mapToScene(QPointF(nav.width(), 0)).x() + 8
            )
            assert round(scene.mapToItem(None, 0, 0).y()) == 54 + caption_height
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_header_settings_uses_centered_shared_icon(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        for width in (820, 1180):
            window.resize(width, 740)
            for _ in range(3):
                app.processEvents()
            button = window.findChild(QObject, "headerSettingsButton")
            icon = button.findChild(QObject, "stoneButtonIcon")
            caption = button.findChild(QObject, "stoneButtonCaption")
            assert button.property("accessibilityLabel") == "Settings"
            assert not button.property("label")
            assert not caption.property("visible")
            assert "icon/settings.png" in str(icon.property("source"))
            assert (
                abs(
                    icon.mapToItem(button, icon.width() / 2, icon.height() / 2).x()
                    - button.width() / 2
                )
                <= 0.5
            )
            assert (
                abs(
                    icon.mapToItem(button, icon.width() / 2, icon.height() / 2).y()
                    - button.height() / 2
                )
                <= 0.5
            )
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_library_folders_columns_clear_the_header_divider(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    record = saved(tmp_path, "Root item", "MP4")
    Path(record["vodforge_output_path"]).write_bytes(b"video")
    (tmp_path / "child").mkdir()
    bridge._runtime.history = [record]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        bridge.navigateLibrary("folders")
        for width, height in ((1100, 740), (820, 560)):
            window.resize(width, height)
            for _ in range(3):
                app.processEvents()
            browser = window.findChild(QObject, "libraryFolderBrowser")
            columns = window.findChild(QObject, "libraryFolderColumns")
            browse = window.findChild(QObject, "libraryFolderBrowseHeading")
            top = window.findChild(QObject, "libraryFolderTopRow")
            inspector = window.findChild(QObject, "libraryFolderInspectorHeading")
            browser_y = browser.mapToItem(None, 0, 0).y()
            assert abs(columns.mapToItem(None, 0, 0).y() - browser_y - 12) <= 1
            assert browse.mapToItem(None, 0, 0).y() >= browser_y + 12
            assert top.mapToItem(None, 0, 0).y() >= browser_y + 12
            assert browser.property("showInspector") == (width >= 920 and height >= 740)
            assert inspector.property("visible") == (width >= 920 and height >= 740)
        back = window.findChild(QObject, "libraryFolderBackButton")
        assert back.property("visible") is True
        assert back.width() == 36
        assert back.property("label") == "←"
        assert back.property("accessibilityLabel") == "Parent folder"
        assert not back.property("enabled")
        back.activated.emit()
        assert bridge.libraryScene["route"] == "folders"
        qt_waits.until(
            _after(bridge._pump, lambda: not bridge.libraryFolders["checkingFolder"]),
            "the folder check to finish",
        )
        child = next(
            item
            for item in bridge.libraryFolders["components"]
            if item["kind"] == "folder" and item["title"] == "child"
        )
        assert bridge.openLibraryFolderComponent(child["key"])
        app.processEvents()
        assert back.property("enabled")
        back.activated.emit()
        app.processEvents()
        assert bridge.libraryFolders["path"] == str(tmp_path)
        assert bridge.libraryScene["route"] == "folders"
        assert not back.property("enabled")
        library = window.findChild(QObject, "libraryFolderLibraryButton")
        assert library.property("visible")
        assert library.property("label") == "← Library"
        library.activated.emit()
        assert bridge.libraryScene["route"] == "home"
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_my_files_starts_at_saved_path_without_recent_export_cards(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    record = saved(tmp_path, "Recent export", "MP4")
    Path(record["vodforge_output_path"]).write_bytes(b"video")
    bridge._runtime.history = [record]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.resize(1100, 740)
        bridge.select("Library")
        bridge.navigateLibrary("folders")
        qt_waits.until(
            _after(bridge._pump, lambda: not bridge.libraryFolders["checkingFolder"]),
            "the folder check to finish",
        )
        for _ in range(3):
            app.processEvents()
        assert not window.grabWindow().isNull()
        folders = bridge.libraryFolders
        assert folders["path"] == str(tmp_path)
        assert sum(item["kind"] == "media" for item in folders["components"]) == 1
        listing = window.findChild(QObject, "libraryFolderList")
        pending = list(listing.childItems())
        while pending:
            item = pending.pop()
            assert not item.objectName().startswith("libraryRecentExportCard_")
            pending.extend(item.childItems())
        assert window.findChild(QObject, "libraryFolderOpenLocationButton").property(
            "visible"
        )
        inspector = window.findChild(QObject, "libraryFolderInspector")
        assert inspector.property("visible")
        open_button = window.findChild(QObject, "libraryFolderOpenLocationButton")
        assert (
            open_button.mapToItem(None, 0, 0).x() >= inspector.mapToItem(None, 0, 0).x()
        )
        fallback = window.findChild(QObject, "libraryFolderOverviewFallbackIcon")
        assert fallback.property("visible")
        assert fallback.property("name") == "folder-solid"
        assert fallback.property("width") >= 100
        assert not window.findChild(QObject, "libraryFolderArtworkFrame").property(
            "visible"
        )
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_my_files_empty_saved_location_links_to_existing_recovery(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "home"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    output = tmp_path / "Downloads" / "Artist"
    output.mkdir(parents=True)
    record = saved(output, "Missing song", "MP4")
    record["webpage_url"] = "https://www.youtube.com/watch?v=abcdefghijk"
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [record]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.resize(1100, 740)
        bridge.select("Library")
        bridge.navigateLibraryFolders("folders")
        qt_waits.until(
            _after(bridge._pump, lambda: not bridge.libraryFolders["checkingFolder"]),
            "the folder check to finish",
        )
        app.processEvents()
        assert bridge.libraryFolders["count"] == 0
        assert bridge.libraryFolders["unavailableCount"] == 1
        assert bridge.libraryFolderInspector["unavailableCount"] == 1
        button = window.findChild(QObject, "libraryFolderReviewMissingButton")
        button = button or qt_waits.until(
            lambda: window.findChild(QObject, "libraryFolderReviewMissingButton"),
            "the review missing button to be created",
        )
        assert button is not None
        assert button.property("visible")
        button.activated.emit()
        assert bridge.libraryFolders["mode"] == "issues"
        qt_waits.until(
            _after(
                bridge._pump,
                lambda: not bridge.libraryFolders["checkingAvailability"],
            ),
            "the availability check to finish",
        )
        assert any(
            item["kind"] == "missing" for item in bridge.libraryFolders["components"]
        )
        assert bridge.libraryFolderInspector["issue"]
        assert bridge.libraryFolderInspector["missing"]
        assert bridge.libraryFolderInspector["title"] == "Missing song"
        assert window.findChild(QObject, "libraryIssueFindMovedFile").property(
            "visible"
        )
        assert bridge.copyIssueSource()
        assert QGuiApplication.clipboard().text() == qt_main.canonical_youtube_url(
            record
        )
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_my_files_selects_video_thumbnail_and_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "home"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    output = tmp_path / "Downloads" / "Artist"
    output.mkdir(parents=True)
    record = saved(output, "Song", "MP4")
    Path(record["vodforge_output_path"]).write_bytes(b"video")
    (output / "thumbnail.jpg").write_bytes(b"image")
    (output / "metadata.json").write_text("{}", encoding="utf-8")
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [record]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.resize(1100, 740)
        bridge.select("Library")
        bridge.navigateLibraryFolders("folders")
        qt_waits.until(
            _after(bridge._pump, lambda: not bridge.libraryFolders["checkingFolder"]),
            "the folder check to finish",
        )
        components = bridge.libraryFolders["components"]
        assert not bridge.libraryFolders["checkingFolder"]
        assert {row["title"] for row in components} >= {
            "Song",
            "thumbnail.jpg",
            "metadata.json",
        }
        assert not any(row["title"] == "Song.mp4" for row in components)

        video = next(row for row in components if row["kind"] == "media")
        assert bridge.selectLibraryFolderComponent(video["key"])
        assert bridge.libraryFolderInspector["owner"]
        assert window.findChild(QObject, "libraryFolderOpenDetails").property("visible")
        assert window.findChild(QObject, "libraryFolderOpenLocationButton").property(
            "visible"
        )

        thumbnail = next(row for row in components if row["title"] == "thumbnail.jpg")
        assert bridge.selectLibraryFolderComponent(thumbnail["key"])
        assert bridge.libraryFolderInspector["file"]
        assert bridge.libraryFolderInspector["artwork"].startswith("file:")
        fallback = window.findChild(QObject, "libraryFolderOverviewFallbackIcon")
        assert not fallback.property("visible")
        assert window.findChild(QObject, "libraryFolderFileOpenLocation").property(
            "visible"
        )

        metadata = next(row for row in components if row["title"] == "metadata.json")
        assert bridge.selectLibraryFolderComponent(metadata["key"])
        inspector = bridge.libraryFolderInspector
        assert inspector["isMetadata"]
        assert fallback.property("visible")
        assert fallback.property("name") == "file"
        assert bridge.saveSelectedFolderMetadata(
            inspector["associatedOwner"], "Edited description", "sea, music"
        )
        assert bridge.libraryFolderInspector["description"] == "Edited description"
        assert bridge.libraryFolderInspector["tags"] == ["sea", "music"]
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_forge_composer_keeps_bounds_with_download_before_options(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._engagement.presented_welcome()
    try:
        for width, height, command_x, field_width in (
            (820, 584, 32, 485),
            (1100, 740, 62, 705),
            (1180, 790, 62, 785),
        ):
            window.resize(width, max(height, window.minimumHeight()))
            qt_waits.until(
                lambda width=width: window.width() == width,
                "the window to take its new width",
            )
            _settle_scene(window)

            def bounds(name):
                item = window.findChild(QObject, name)
                point = item.mapToItem(None, 0, 0)
                return tuple(
                    round(value)
                    for value in (point.x(), point.y(), item.width(), item.height())
                )

            command_y = bounds("forgeCommandRow")[1]
            local_y = command_y + 48 + (6 if window.property("compactHeight") else 8)
            intro = bounds("forgeIntroduction")
            assert 0 < intro[1] < intro[1] + intro[3] <= command_y
            assert bounds("forgeCommandRow") == (
                command_x,
                command_y,
                width - 2 * command_x,
                48,
            )
            assert bounds("forgeUrlField") == (command_x, command_y, field_width, 48)
            assert bounds("forgeOptionsButton") == (
                command_x + field_width + 165,
                command_y + 1,
                106,
                46,
            )
            assert bounds("forgeDownloadButton") == (
                command_x + field_width + 12,
                command_y + 2,
                145,
                44,
            )
            assert bounds("forgeLocalRow") == (
                command_x,
                local_y,
                width - 2 * command_x,
                44,
            )
            load = bounds("forgeLoadListButton")
            folder = bounds("forgeDestinationField")
            output = bounds("forgeOutputSummary")
            assert command_x <= output[0] < output[0] + output[2] <= folder[0]
            assert (
                folder[0] + folder[2]
                <= load[0]
                < load[0] + load[2]
                <= width - command_x
            )
            assert (folder[1], folder[3]) == (local_y + 5, 34)
            assert folder[2] >= 110
            assert load[1] == local_y + 2
            for name in ("forgeImportButton", "forgeStartCreateVideo"):
                x, y, w, h = bounds(name)
                assert command_x <= x < x + w <= width - command_x
                assert local_y + 44 < y < y + h <= window.height()
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_library_surfaces_real_media_first_at_each_window_size(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, f"Item {i}", "MP4") for i in range(12)]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        for width, height in ((820, 560), (1100, 740), (1180, 790), (1500, 900)):
            window.resize(width, height)
            for _ in range(3):
                app.processEvents()
            flow = window.findChild(QObject, "libraryMediaFlow")
            viewport = window.findChild(QObject, "libraryViewport")
            groups = window.findChild(QObject, "libraryHomeGroupsSlot")
            assert flow.y() + flow.height() <= viewport.height()
            assert flow.y() + flow.height() < groups.y()
            assert window.findChild(QObject, "libraryCategoryFlow") is None
            assert flow.property("totalRows") == 1
            assert window.findChild(QObject, "libraryMediaRepeater").property(
                "count"
            ) == flow.property("columns")
            assert window.findChild(QObject, "librarySeeAllMedia").isVisible()
            for route in ("channels", "playlists", "videos", "audio"):
                assert visual_item(
                    window.contentItem(), "librarySidebarButton_" + route
                ).isVisible()
        assert not window.grabWindow().isNull()
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_library_all_media_windows_rows_and_artwork_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [
        saved(tmp_path, f"Item {index:03d}", "MP4") for index in range(200)
    ]
    requested = []
    monkeypatch.setattr(
        bridge._artwork,
        "request",
        lambda record, _size=(320, 180), _role="media": (
            requested.append(record["title"]) or ""
        ),
    )
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        bridge.navigateLibrary("all")
        app.processEvents()
        flow = window.findChild(QObject, "libraryMediaFlow")
        repeater = window.findChild(QObject, "libraryMediaRepeater")
        viewport = window.findChild(QObject, "libraryViewport")
        assert len(bridge.libraryScene["media"]) == 200
        assert repeater.property("count") < 40
        assert len(set(requested)) < 40
        start_requests = set(requested)
        flickable = viewport.property("contentItem")
        # Keep the scroll within the real content range; an out-of-range
        # programmatic offset is clamped when the detail route reflows.
        scroll_target = min(
            50 * flow.property("rowStride"),
            flickable.property("contentHeight") - viewport.height() - 1,
        )
        assert flickable.setProperty("contentY", scroll_target)
        app.processEvents()
        assert flow.property("firstRow") >= 45
        assert repeater.property("count") < 40
        assert len(set(requested) - start_requests) < 40
        assert set(requested) - start_requests
        scroll_before_detail = flickable.property("contentY")
        owner = bridge.libraryScene["media"][150]["owner"]
        assert bridge.openLibraryDetails(owner)
        app.processEvents()
        bridge.returnLibraryDetails()
        app.processEvents()
        assert abs(flickable.property("contentY") - scroll_before_detail) < 1
        assert flow.property("firstRow") >= 45
        assert flickable.setProperty("contentY", 20 * flow.property("rowStride"))
        bridge.setLibrarySort("title")
        app.processEvents()
        assert flickable.property("contentY") == 0
        bridge.navigateLibrary("channels")
        app.processEvents()
        assert flickable.property("contentY") == 0
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_watch_media_windows_cards_and_restores_back_scroll(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [
        saved(tmp_path, f"Video {index:03d}", "MP4") for index in range(200)
    ]
    requested = []
    monkeypatch.setattr(
        bridge._artwork,
        "request",
        lambda record, _size=(320, 180), _role="media": (
            requested.append((record["title"], _size, _role)) or ""
        ),
    )
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Watch")
        bridge.navigateWatch("videos")
        app.processEvents()
        scene = window.findChild(QObject, "watchBrowseScene")
        flow = window.findChild(QObject, "watchMediaFlow")
        repeater = window.findChild(QObject, "watchMediaRepeater")
        viewport = window.findChild(QObject, "watchViewport")
        assert len(bridge.watchScene["videos"]) == 200
        assert repeater.property("count") < 40
        media_requests = {
            title
            for title, size, role in requested
            if size == (320, 180) and role == "media"
        }
        assert len(media_requests) < 40
        flickable = viewport.property("contentItem")
        assert flickable.setProperty("contentY", 40 * flow.property("rowStride"))
        app.processEvents()
        assert flow.property("firstRow") >= 35
        assert repeater.property("count") < 40
        before = flickable.property("contentY")
        group = bridge.watchScene["playlists"][0]
        bridge.navigateWatchGroup("playlist", group["key"])
        app.processEvents()
        scene.back()
        for _ in range(3):
            app.processEvents()
        assert abs(flickable.property("contentY") - before) < 1
        bridge.navigateWatch("home")
        for _ in range(3):
            app.processEvents()
        assert flickable.property("contentY") == 0
        assert repeater.property("count") <= flow.property("columns")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize(
    "route,role", [("channels", "avatar"), ("playlists", "playlist")]
)
def test_qt_watch_group_routes_window_cards_and_artwork(
    tmp_path, monkeypatch, route, role
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    records = []
    for index in range(200):
        record = saved(tmp_path, f"Channel video {index:03d}", "MP4")
        record["channel"] = f"Channel {index:03d}"
        record["playlist_id"] = f"playlist-{index:03d}"
        record["playlist_title"] = f"Playlist {index:03d}"
        records.append(record)
    bridge._runtime.history = records
    requested = []
    monkeypatch.setattr(
        bridge._artwork,
        "request",
        lambda record, size=(320, 180), role="media": (
            requested.append((record["title"], size, role)) or ""
        ),
    )
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Watch")
        bridge.navigateWatch(route)
        for _ in range(3):
            app.processEvents()
        routes = window.findChild(QObject, "watchGroupRoutesRepeater")
        columns = [
            item
            for item in routes.parent().childItems()
            if item is not routes and item.isVisible()
        ]
        assert len(columns) == 1
        flow = next(
            item
            for item in columns[0].childItems()
            if item.objectName() == "watchGroupFlow"
        )
        repeater = next(
            item
            for item in flow.childItems()
            if item.objectName() == "watchGroupRepeater"
        )
        viewport = window.findChild(QObject, "watchViewport")
        assert len(bridge.watchScene[route]) == 200
        # The Tk-matched 20 px shell gutter admits four columns here;
        # overscanned visible rows therefore reach exactly 40 cards.
        assert repeater.property("count") <= 40
        group_requests = {
            title for title, _size, request_role in requested if request_role == role
        }
        assert len(group_requests) <= 40
        flickable = viewport.property("contentItem")
        assert flickable.setProperty("contentY", 30 * flow.property("rowStride"))
        for _ in range(3):
            app.processEvents()
        frame = window.grabWindow()
        assert not frame.isNull()
        assert flow.property("firstRow") >= 25
        assert 0 < repeater.property("count") <= 40
        assert any(
            card.mapToItem(viewport, 0, 0).y() < viewport.height()
            and card.mapToItem(viewport, 0, 0).y() + card.height() > 0
            for card in flow.childItems()
            if card.width() == flow.property("cardWidth")
            and card.height() == flow.property("cardHeight")
        )
        group_requests = {
            title for title, _size, request_role in requested if request_role == role
        }
        assert len(group_requests) <= 80
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        bridge.close()


@pytest.mark.parametrize(
    ("surface", "mode", "image_name", "channel"),
    [
        ("Watch", "groups", "watchGroupArtworkImage", False),
        ("Library", "groups", "libraryGroupArtworkImage", False),
        ("Watch", "groups", "watchGroupArtworkImage", True),
        ("Library", "groups", "libraryGroupArtworkImage", True),
        ("Watch", "media", "watchMediaArtworkImage", False),
        ("Library", "media", "libraryMediaArtworkImage", False),
    ],
)
def test_qt_visible_cards_show_resolved_local_artwork(
    tmp_path, monkeypatch, surface, mode, image_name, channel
):
    from PIL import Image

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    image_path = tmp_path / "saved-thumb.jpg"
    Image.new("RGB", (640, 360), "#7197b8").save(image_path)
    record = saved(tmp_path, "Saved group artwork", "MP4")
    record["preview_thumbnail_path"] = str(image_path)
    record["channel"] = "Saved channel" if channel else ""
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = [record]
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select(surface)
        if surface == "Watch":
            bridge.navigateWatch(
                "channels" if channel else "playlists" if mode == "groups" else "videos"
            )
        elif channel:
            bridge.navigateLibrary("channels")
        elif mode == "media":
            bridge.navigateLibrary("all")
        for _ in range(3):
            app.processEvents()
        assert not window.grabWindow().isNull()

        def visual_children(item):
            for child in item.childItems():
                yield child
                yield from visual_children(child)

        images = [
            item
            for item in visual_children(window.contentItem())
            if item.objectName() == image_name
        ]
        assert images
        for image in images:
            assert image.property("inset") == 0
            if not channel:
                # Watch cards and Library playlist previews preserve the full frame.
                assert bool(image.property("cover")) == (
                    surface == "Library" and mode == "media"
                )
            if not channel:
                inset = image.parentItem().property("artworkFaceInset") or 0
                assert image.x() == inset
                assert image.y() == inset
                assert image.width() == image.parentItem().width() - 2 * inset
        deadline = time.monotonic() + qt_waits.TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            bridge._pump()
            app.processEvents()
            if any(image.property("source").toLocalFile() for image in images):
                break
            qt_waits.pump(5)
        resolved = [
            Path(image.property("source").toLocalFile()).resolve()
            for image in images
            if image.property("source").toLocalFile()
        ]
        assert resolved, (
            surface,
            mode,
            len(bridge._artwork._pending),
            len(bridge._artwork._ready),
            len(bridge._artwork._unavailable),
            [image.property("source").toString() for image in images],
        )
        painted = False
        deadline = time.monotonic() + qt_waits.TIMEOUT_SECONDS
        while time.monotonic() < deadline and not painted:
            app.processEvents()
            capture = window.grabWindow()
            for image in images:
                if not image.isVisible() or not image.property("source").toLocalFile():
                    continue
                point = image.mapToItem(
                    window.contentItem(), image.width() / 2, image.height() / 2
                )
                x, y = round(point.x()), round(point.y())
                if not (0 <= x < capture.width() and 0 <= y < capture.height()):
                    continue
                pixel = capture.pixelColor(x, y)
                painted = all(
                    abs(actual - expected) < 30
                    for actual, expected in zip(
                        (pixel.red(), pixel.green(), pixel.blue()),
                        (113, 151, 184),
                        strict=True,
                    )
                )
                if painted:
                    break
            if not painted:
                qt_waits.pump(10)
        assert painted, (surface, mode, image_name, channel)
        if channel:
            assert any(path.name.startswith("avatar-") for path in resolved)
            with Image.open(
                next(path for path in resolved if path.name.startswith("avatar-"))
            ) as avatar:
                assert avatar.getpixel((0, 0))[3] == 0
                center = avatar.getpixel((avatar.width // 2, avatar.height // 2))[:3]
                assert all(
                    abs(actual - expected) <= 2
                    for actual, expected in zip(center, (113, 151, 184))
                )
        else:
            assert image_path in resolved
        assert any(image.property("circular") is channel for image in images)
        shown_sources = [image.property("source").toString() for image in images]
        bridge.select("Activity")
        app.processEvents()
        assert [
            image.property("source").toString() for image in images
        ] == shown_sources
        bridge.select(surface)
        app.processEvents()
        assert [
            image.property("source").toString() for image in images
        ] == shown_sources
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        bridge.close()


@pytest.mark.parametrize(
    "route,role", [("channels", "avatar"), ("playlists", "playlist")]
)
def test_qt_library_group_routes_window_cards_and_artwork(
    tmp_path, monkeypatch, route, role
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    records = []
    for index in range(200):
        record = saved(tmp_path, f"Library video {index:03d}", "MP4")
        record["channel"] = f"Channel {index:03d}"
        record["playlist_id"] = f"playlist-{index:03d}"
        record["playlist_title"] = f"Playlist {index:03d}"
        records.append(record)
    bridge._runtime.history = records
    requested = []
    monkeypatch.setattr(
        bridge._artwork,
        "request",
        lambda record, size=(320, 180), request_role="media": (
            requested.append((record["title"], size, request_role)) or ""
        ),
    )
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.select("Library")
        bridge.navigateLibrary(route)
        for _ in range(3):
            app.processEvents()
        flow = window.findChild(QObject, "libraryGroupFlow")
        repeater = window.findChild(QObject, "libraryGroupRepeater")
        viewport = window.findChild(QObject, "libraryViewport")
        assert len(bridge.libraryScene["groups"]) == 200
        assert repeater.property("count") < 40
        group_requests = {
            title for title, _size, owner_role in requested if owner_role == role
        }
        assert len(group_requests) < 40
        flickable = viewport.property("contentItem")
        assert flickable.setProperty("contentY", 30 * flow.property("rowStride"))
        for _ in range(3):
            app.processEvents()
        frame = window.grabWindow()
        assert not frame.isNull()
        assert flow.property("firstRow") >= 25
        assert 0 < repeater.property("count") < 40
        card_positions = [
            card.mapToItem(viewport, 0, 0).y()
            for card in flow.childItems()
            if card.width() == flow.property("cardWidth") and card.height() == 178
        ]
        assert any(y < viewport.height() and y + 178 > 0 for y in card_positions), (
            f"route={route} contentY={flickable.property('contentY')} "
            f"flowY={flow.y()} firstRow={flow.property('firstRow')} "
            f"viewportH={viewport.height()} positions={card_positions[:30]}"
        )
        group_requests = {
            title for title, _size, owner_role in requested if owner_role == role
        }
        assert len(group_requests) < 80
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        bridge.close()


def test_qt_mp3_cover_selection_validates_and_clears_like_tk(tmp_path, monkeypatch):
    from PIL import Image

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    try:
        bridge.setMp3Value("mp3_cover_art_mode", "Custom art")
        assert bridge.mp3Values["mp3_cover_art_mode"] == "No Art"
        invalid = tmp_path / "cover.png"
        invalid.write_text("not an image")
        assert not bridge.setMp3CoverUrl(QUrl.fromLocalFile(str(invalid)))
        assert not bridge.mp3CoverAvailable
        assert bridge.mp3Values["mp3_cover_art_mode"] == "No Art"

        Image.new("RGB", (32, 32), "#665588").save(invalid)
        assert bridge.setMp3CoverUrl(QUrl.fromLocalFile(str(invalid)))
        assert bridge.mp3CoverAvailable
        assert bridge.mp3Values["mp3_cover_art_mode"] == "Custom art"
        bridge.setMp3Value("mp3_cover_art_mode", "YouTube art")
        assert bridge.mp3CoverAvailable
        bridge.setMp3Value("mp3_cover_art_mode", "Custom art")
        assert bridge.mp3Values["mp3_cover_art_mode"] == "Custom art"
        bridge.clearMp3Cover()
        assert bridge.mp3Values["mp3_cover_art_mode"] == "No Art"
        assert not bridge.mp3CoverAvailable
        assert invalid.is_file()
    finally:
        bridge.close()


def test_qt_mp3_cover_clear_uses_shared_controls_in_both_settings_surfaces(
    tmp_path, monkeypatch
):
    from PIL import Image

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge.setOutputFormat("MP3")
    cover = tmp_path / "cover.png"
    Image.new("RGB", (32, 32), "#665588").save(cover)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        for popup_name in ("optionsMenu", "downloadSettingsPopup"):
            assert bridge.setMp3CoverUrl(QUrl.fromLocalFile(str(cover)))
            popup = window.findChild(QObject, popup_name)
            assert popup is not None
            app.processEvents()
            if popup_name == "optionsMenu":
                name = window.findChild(QObject, "composerMp3CoverName")
                assert name is not None and name.property("text") == bridge.mp3CoverName
            controls = [
                item
                for item in popup.findChildren(QObject)
                if item.property("label") == "Clear"
            ]
            assert len(controls) == 1
            controls[0].activated.emit()
            app.processEvents()
            assert bridge.mp3Values["mp3_cover_art_mode"] == "No Art"
            assert not bridge.mp3CoverAvailable
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        bridge.close()


@pytest.mark.parametrize("width", [1100, 860, 820])
def test_qt_consent_keeps_four_icon_summaries_and_actions_inside_surface(
    tmp_path, monkeypatch, width
):
    from yt_downloader.analytics_consent import ANALYTICS_BENEFITS

    qt_app()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    window.setWidth(width)
    window.show()
    bridge.analyticsPromptRequested.emit()
    try:
        _wait_for_analytics_prompt(window)
        popup = window.findChild(QObject, "analyticsConsentPopup")
        content = popup.property("contentItem")
        grid = visual_item(content, "analyticsBenefits")
        assert grid is not None
        assert grid.property("columns") == (2 if width == 820 else 4)
        grid_position = grid.mapToItem(content, QPointF(0, 0))
        assert abs(grid_position.x() + grid.width() / 2 - content.width() / 2) < 1
        for index, (symbol, label) in enumerate(ANALYTICS_BENEFITS):
            icon = visual_item(content, f"analyticsBenefitIcon_{index}")
            text = visual_item(content, f"analyticsBenefitLabel_{index}")
            assert icon.property("name") == symbol and icon.isVisible()
            assert icon.width() == 36 and icon.height() == 36
            assert text.property("text") == label and text.isVisible()
            assert text.property("lineCount") == 1
            for item in (icon, text):
                position = item.mapToItem(content, QPointF(0, 0))
                assert position.x() >= 0 and position.y() >= 0
                assert position.x() + item.width() <= content.width() + 1
                assert position.y() + item.height() <= content.height() + 1

        def descendants(item):
            yield item
            for child in item.childItems():
                yield from descendants(child)

        actions = [
            item
            for item in descendants(content)
            if item.property("label")
            in {"Privacy details", "No thanks", "Share analytics"}
        ]
        assert len(actions) == 3
        for item in actions:
            assert item.isVisible()
            position = item.mapToItem(content, QPointF(0, 0))
            assert position.y() + item.height() <= content.height() + 1
        assert popup.property("height") < (360 if width == 820 else 310)
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("width", [1100, 860, 820])
def test_qt_unified_consent_has_no_provider_control_and_fits(
    tmp_path, monkeypatch, width
):
    from yt_downloader.analytics_consent import AnalyticsConsentOwner

    app = qt_app()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    bridge = qt_main.Bridge(None)
    # Keep every transport disabled, but exercise the real consent/UI owner.
    owner = AnalyticsConsentOwner(tmp_path / "consent")
    bridge._analytics.owner = owner
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.setWidth(width)
        window.setHeight(560)
        window.show()
        bridge.analyticsPromptRequested.emit()
        _wait_for_analytics_prompt(window)
        popup = window.findChild(QObject, "analyticsConsentPopup")
        content = popup.property("contentItem")
        assert visual_item(content, "analyticsPosthogOptIn") is None
        assert not owner.allowed and not owner.posthog_allowed
        actions = [
            item
            for item in popup.findChildren(QObject)
            if item.property("label")
            in {"Privacy details", "No thanks", "Share analytics"}
        ]
        assert len(actions) == 3
        for item in actions:
            assert item.isVisible()
            pos = item.mapToItem(content, QPointF(0, 0))
            assert pos.y() >= 0
            assert pos.y() + item.height() <= content.height() + 1
        assert popup.property("height") <= window.height()
        # Opening the prompt grants no collection before explicit submission.
        assert not owner.posthog_allowed
        assert owner.snapshot().get("posthog_choice") != "granted"
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        bridge.close()


@pytest.mark.usefixtures("production_telemetry_contract")
@pytest.mark.parametrize(
    "choice,consent",
    [
        ("dismiss", True),
        ("dismiss", False),
        ("neither", True),
        ("diagnostics", False),
        ("url", True),
        ("both", False),
    ],
)
def test_failed_download_offers_explicit_support_once(
    tmp_path, monkeypatch, choice, consent
):
    from functools import partial

    from yt_downloader import download_service as download
    from yt_downloader.failure_diagnostics import FailureDiagnostic
    from yt_downloader.qt_quick import analytics

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    analytics_events = []
    monkeypatch.setattr(analytics, "telemetry_collection_allowed", lambda: True)
    monkeypatch.setattr(
        analytics,
        "ProductTelemetryOwner",
        partial(
            analytics.ProductTelemetryOwner,
            d1_recorder=lambda event: (
                analytics_events.append(event.public_payload()) is None
            ),
            posthog_recorder=lambda event: True,
            baseline_recorder=lambda counts: True,
        ),
    )
    monkeypatch.setattr(analytics.QtAnalyticsSession, "start", lambda self: None)
    monkeypatch.setattr(
        analytics.QtAnalyticsSession, "start_first_launch_delivery", lambda self: None
    )
    app = qt_app()
    bridge = qt_main.Bridge(None)
    assert bridge.chooseAnalytics(consent)
    bridge._analytics._presented = True
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    sent = []

    def deliver(kind, data, request_id):
        sent.append(data)
        return "local-test-receipt"

    monkeypatch.setattr(bridge._support.transport, "submit", deliver)

    def finish(source, kind, message):
        job = make_job(tmp_path)
        job.url = "https://youtu.be/" + source + "?si=PRIVATE"
        job.urls = [job.url]
        job.preview_info = {"title": "Second download"}
        job.single_video_only = True
        job.failure_diagnostic = FailureDiagnostic(
            reason="unsupported_format", stage="analysis"
        )
        job.activity_lines = [f"ERROR: [youtube] {source}: no formats for {job.url}"]
        bridge._runtime.recovery.begin(job, [])
        bridge._runtime.active_job = job
        bridge._runtime.events.put(
            ("worker_event", {"job": job, "event": (kind, message)})
        )
        bridge._pump()

    def click(name):
        control = window.findChild(QObject, name)
        position = control.mapToScene(
            QPointF(control.width() / 2, control.height() / 2)
        )
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position.toPoint())
        app.processEvents()

    try:
        window.show()
        window.requestActivate()
        app.processEvents()
        # Use the regular worker, logger, run journal and Qt event pump. The
        # provider is local so the test never makes a request for this source.
        monkeypatch.setattr(download, "load_yt_dlp", lambda: object())
        monkeypatch.setattr(download, "write_diagnostic", lambda *_: None)

        def extract(_module, options, _cookies, url, _label, **kwargs):
            options["logger"].warning(
                "[youtube] PrV8QwT9uNe: Only images are available " + url
            )
            return {"formats": [], "id": "PrV8QwT9uNe", "title": "Garden walk"}, ()

        monkeypatch.setattr(download, "_analyze_source_formats_step", extract)
        job = make_job(tmp_path)
        job.url = "https://youtu.be/PrV8QwT9uNe?si=PRIVATE"
        job.urls = [job.url]
        job.preview_info = {"title": "Garden walk"}
        job.single_video_only = False
        monkeypatch.setattr(
            download,
            "_extract_playlist_source_step",
            lambda *a, **kw: (
                {"id": "PrV8QwT9uNe", "webpage_url": job.url, "title": "Garden walk"},
                (),
            ),
        )
        bridge._runtime.recovery.begin(job, [])
        bridge._runtime._make_worker(job)
        bridge._runtime.worker.join(5)
        assert not bridge._runtime.worker.is_alive()
        bridge._pump()
        assert job.failure_diagnostic.format_list_state == "empty"
        assert job.support_video_id == "PrV8QwT9uNe"
        popup = window.findChild(QObject, "failureReportPopup")
        if choice == "neither":
            # Forge clears a submitted link while the composer can retain keyboard focus.
            source_input = window.findChild(QObject, "forgeUrlInput")
            source_input.forceActiveFocus()
            source_input.setProperty("text", "an unfinished draft")
            qt_waits.watch(
                800, "the failure report to stay closed while the composer has focus"
            )
            assert not popup.property("visible")
            bridge.sourceAccepted.emit()
            assert source_input.hasActiveFocus() and source_input.property("text") == ""
        bridge.checkEditorial(False)
        assert not popup.property("visible") and not sent
        # Wait for the application's own idle timer, rather than invoking its offer.
        qt_waits.until(
            lambda: popup.property("opened"), "the failure report invitation to open"
        )
        qt_waits.until_settled(window)
        assert popup.property("visible") and not popup.property("modal") and not sent
        assert popup.property("failedTitle") == "Garden walk"
        if choice == "neither":
            assert source_input.hasActiveFocus()
        # Another terminal can arrive while the person is reading this invitation.
        finish("OtH3rId8Qw4", "error", "Different failure")
        if choice == "dismiss":
            click("failureReportDismiss")
            assert not bridge.supportKind and not sent
        else:
            click("failureReportOpen")
            form = window.findChild(QObject, "supportPopup")
            assert (
                form.property("visible")
                and form.property("reason") == "Download problem"
            )
            assert not form.property("includeDiagnostics") and not form.property(
                "includeVideoUrl"
            )
            reviewed = bridge.supportAttachmentPreview(True, True, False)
            assert "PrV8QwT9uNe" in reviewed and "OtH3rId8Qw4" not in reviewed
            if choice in {"diagnostics", "both"}:
                click("supportDiagnosticsConsent")
            if choice in {"url", "both"}:
                click("supportVideoUrlConsent")
            assert not sent
            click("supportSubmit")
            qt_waits.until(
                _after(bridge._pump, lambda: bridge.supportSent),
                "the support report to be sent",
            )
            assert bridge.supportSent
            [report] = sent
            assert report["reason"] == "Download problem" and report["message"]
            assert "Garden walk" not in report["message"]
            assert report["video_url"] == (
                "https://www.youtube.com/watch?v=PrV8QwT9uNe"
                if choice in {"url", "both"}
                else ""
            )
            assert bool(report["diagnostics"]) == (choice in {"diagnostics", "both"})
            assert "PrV8QwT9uNe" not in report[
                "diagnostics"
            ] and "PRIVATE" not in json.dumps(report)
            form.close()
        finish("PrV8QwT9uNe", "error", "Failed again")
        bridge.checkEditorial(True)
        assert not popup.property("visible")
        assert bridge._analytics.telemetry.shutdown(5)
        assert bridge.analyticsAllowed is consent
        if consent:
            assert any(
                e.get("failure_detail", {}).get("extractor_warning") == "images_only"
                for e in analytics_events
            )
            assert "PrV8QwT9uNe" not in json.dumps(analytics_events)
        else:
            assert not analytics_events
    finally:
        bridge.close()
        engine.deleteLater()
        app.processEvents()


def test_failure_invitation_requires_a_terminal_media_failure(tmp_path, monkeypatch):
    from yt_downloader.download_error_presentation import youtube_access_message
    from yt_downloader.download_service import DownloadWorkerCore
    from yt_downloader.models import DownloadOutcome

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    runtime = bridge._runtime
    offers = QSignalSpy(bridge.failureReportRequested)

    def begin():
        job = make_job(tmp_path)
        runtime.recovery.begin(job, [])
        runtime.active_job = job
        return job

    def finish(event):
        runtime.events.put(event)
        bridge._pump()

    try:
        for outcome in (
            DownloadOutcome(success_count=1),
            DownloadOutcome(skipped_count=1),
            DownloadOutcome(success_count=1, skipped_count=1),
            DownloadOutcome(success_count=1, sidecar_failure_count=1),
        ):
            worker = DownloadWorkerCore()
            worker.events = runtime.events
            job = begin()
            worker._finish_download_run_outcome(job, outcome, emit_done=True)
            bridge._pump()
            assert bridge._pending_failure_report is None
        begin()
        finish(("log", "WARNING: retrying a temporary failure"))
        assert bridge._pending_failure_report is None
        finish(("stopped", "Stopped by user"))
        assert bridge._pending_failure_report is None
        begin()
        finish(("error", youtube_access_message()))
        assert bridge._pending_failure_report is None
        begin()
        finish(("error", "Failed to export"))
        failed_id = bridge._pending_failure_report[0]
        retry = begin()
        retry.retry_of_run_id = failed_id
        finish(("done", "Completed on retry"))
        assert bridge._pending_failure_report is None
        # A partial with an actual failed media item is reportable once the queue is idle.
        job = begin()
        worker._finish_download_run_outcome(
            job, DownloadOutcome(success_count=1, failure_count=1), emit_done=True
        )
        bridge._pump()
        assert bridge._pending_failure_report[0] == job.run_id
        runtime.queued = [make_job(tmp_path)]
        bridge.checkEditorial(True)
        assert offers.count() == 0
        runtime.queued.clear()
        bridge.checkEditorial(True)
        assert offers.count() == 1
    finally:
        bridge.close()


def test_qt_support_review_matches_selected_attachments_and_protects_footer(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.show()
        window.setWidth(1025)
        window.setHeight(697)
        bridge._latest_failure = FailureContext(
            "Bounded evidence",
            "https://youtu.be/8mv2Gonsdog?token=PRIVATE",
            r"C:\Users\PRIVATE\Videos",
        )
        assert bridge.openSupport("feedback")
        for _ in range(5):
            app.processEvents()
        popup = window.findChild(QObject, "supportPopup")
        consent = window.findChild(QObject, "supportOutputFolderConsent")
        assert consent.isVisible() and not consent.isEnabled()
        assert not popup.property("includeOutputFolder")
        assert (
            bridge.supportAttachmentPreview(False, False, False)
            == "No diagnostic attachments selected."
        )
        popup.setProperty("includeDiagnostics", True)
        app.processEvents()
        assert consent.isEnabled()
        popup.setProperty("includeOutputFolder", True)
        selected = bridge.supportAttachmentPreview(True, True, True)
        assert "PRIVATE" in selected and "token=" not in selected
        from yt_downloader.support_payload import feedback_payload

        payload = feedback_payload(
            reason="Other",
            message="Report",
            context=bridge._latest_failure,
            include_diagnostics=True,
            include_video_url=True,
            include_output_folder=True,
        )
        assert (
            selected
            == payload["diagnostics"]
            + "\n\nYouTube source link: "
            + payload["video_url"]
        )
        assert popup.property("height") <= window.height() - 18
        assert (
            bridge.supportAttachmentPreview(False, False, True)
            == "No diagnostic attachments selected."
        )
        assert bridge.closeSupport()
        assert bridge.openSupport("feedback")
        app.processEvents()
        assert not popup.property("includeOutputFolder")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("context", ["video", "playlist", "batch", "batch_playlist"])
def test_qt_context_controls_share_labels_scope_and_retirement(
    tmp_path, monkeypatch, context
):
    """Both surfaces share execution/source scope, stable controls and retirement.

    Prior menu tests exercised admission only and expected every generic action.
    This matrix independently checks displayed choices, actual dispatch, and a
    source handoff/completion, rather than only the helper's returned strings.
    """
    from dataclasses import replace

    from PySide6.QtQuickControls2 import QQuickStyle

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    QQuickStyle.setStyle("Basic")
    bridge = qt_main.Bridge(None)
    batch = context.startswith("batch")
    playlist = context.endswith("playlist")
    original = replace(
        make_job(tmp_path), batch_mode=batch, single_video_only=not playlist
    )
    source = (
        replace(original, url="https://www.youtube.com/playlist?list=PLtest")
        if playlist
        else original
    )
    if not batch:
        original = source
    bridge._runtime.active_job = original
    bridge._runtime.events.put(("job_metadata", {"job": source, "info": {}}))
    bridge._pump()
    engine = qt_main.create_engine(bridge)
    expected = {
        "video": [("Cancel download", "cancel")],
        "playlist": [("Skip this video", "skip_item"), ("Stop playlist", "cancel")],
        "batch": [("Skip this link", "skip_source"), ("Stop batch", "cancel")],
        "batch_playlist": [
            ("Skip this video", "skip_item"),
            ("Skip playlist", "skip_source"),
            ("Stop batch", "cancel"),
        ],
    }[context]
    try:
        window = engine.rootObjects()[0]
        window.setWidth(1100)
        window.setHeight(820)
        app.processEvents()
        deck = window.findChild(QObject, "forgeRunDeck")
        popup = window.findChild(QObject, "runActionsPopup")
        calls = []
        for operation in ("cancel", "skip_item", "skip_source"):
            monkeypatch.setattr(
                bridge._runtime,
                operation,
                lambda operation=operation: calls.append(operation),
            )
        deck.openActiveActions()
        app.processEvents()
        for index, (label, operation) in enumerate(expected):
            inline = window.findChild(QObject, f"forgeControl{index}")
            menu = window.findChild(QObject, f"deckControl{index}")
            assert inline.property("label") == menu.property("label") == label
            assert (
                inline.property("accessibilityLabel")
                == menu.property("accessibilityLabel")
                == label
            )
            assert inline.property("visible") and menu.property("visible")
            assert inline.width() >= inline.implicitWidth()
            menu.activated.emit()
            app.processEvents()
            assert calls[-1] == operation
            deck.openActiveActions()
            app.processEvents()
        for index in range(len(expected), 3):
            assert not window.findChild(QObject, f"forgeControl{index}").property(
                "visible"
            )
            assert not window.findChild(QObject, f"deckControl{index}").property(
                "visible"
            )
        first = window.findChild(QObject, "deckControl0")
        bridge.runDeckChanged.emit()
        app.processEvents()
        assert window.findChild(QObject, "deckControl0") is first
        assert popup.property("visible")
        if context == "batch_playlist":
            bridge._runtime.events.put(
                ("job_log", {"job": original, "line": "source boundary"})
            )
            bridge._pump()
            app.processEvents()
            assert first.property("label") == "Skip this link"
            assert not window.findChild(QObject, "deckControl2").property("visible")
        bridge._runtime.active_job = None
        bridge.runningChanged.emit()
        bridge.runDeckChanged.emit()
        app.processEvents()
        settle_popups(window)
        assert bridge.runControls == []
        assert not popup.property("visible")
        assert all(
            not window.findChild(QObject, f"forgeControl{i}").property("visible")
            for i in range(3)
        )
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_path_budget_recovery_uses_existing_output_folder_choice(
    tmp_path, monkeypatch
):
    from PySide6.QtCore import QUrl

    from yt_downloader.download_error_presentation import download_error_message
    from yt_downloader.download_service import OutputPathBudgetError

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    requested = []
    bridge.outputFolderRecoveryRequested.connect(requested.append)
    try:
        bridge._runtime.events.put(
            ("error", download_error_message(OutputPathBudgetError()))
        )
        bridge._pump()
        assert requested == [OutputPathBudgetError.user_message]
        app.processEvents()
        window = engine.rootObjects()[0]
        popup = window.findChild(QObject, "outputFolderRecoveryPopup")
        assert popup.property("visible")
        button = window.findChild(QObject, "outputFolderRecoveryChoose")
        assert button.property("label") == "Choose folder"
        assert button.property("visible")
        assert button.property("height") == 40
        popup.close()
        destination = tmp_path / "short"
        destination.mkdir()
        bridge.chooseOutputUrl(QUrl.fromLocalFile(str(destination)))
        assert bridge.outputPath == str(destination)
        assert bridge.outputFolderUrl == QUrl.fromLocalFile(str(destination))
        folder_dialog = window.findChild(QObject, "outputFolderDialog")
        assert folder_dialog.property("currentFolder") == bridge.outputFolderUrl
        bridge._runtime.events.put(("error", "ordinary failure"))
        bridge._pump()
        assert len(requested) == 1
    finally:
        bridge.close()
        engine.deleteLater()
        app.processEvents()


def test_qt_bot_check_offers_youtube_access_settings(tmp_path, monkeypatch):
    from yt_downloader.download_error_presentation import youtube_access_message

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    requested = []
    bridge.youtubeAccessRecoveryRequested.connect(requested.append)
    try:
        message = youtube_access_message(stopped_after=3)
        bridge._runtime.events.put(("error", message))
        bridge._pump()
        assert requested == [message.presentation()]
        app.processEvents()
        window = engine.rootObjects()[0]
        popup = window.findChild(QObject, "youtubeAccessRecoveryPopup")
        assert popup.property("visible")
        title = window.findChild(QObject, "youtubeAccessRecoveryTitle")
        assert title.property("text") == "YouTube wants to confirm you're not a bot"
        summary = window.findChild(QObject, "youtubeAccessRecoverySummary")
        assert "3 videos in a row" in summary.property("text")
        steps = window.findChild(QObject, "youtubeAccessRecoverySteps")
        assert steps.property("count") == 3
        tip = window.findChild(QObject, "youtubeAccessRecoveryTip")
        assert tip.property("visible")
        # Every part of the pop-up fits inside it, buttons included.
        content_bottom = popup.property("height") - popup.property("bottomPadding")
        button = window.findChild(QObject, "youtubeAccessRecoveryOpen")
        bottom = button.mapToItem(
            popup.property("contentItem"), 0, 0
        ).y() + button.property("height")
        assert bottom <= content_bottom - popup.property("topPadding") + 1
        assert button.property("label") == "Open YouTube access"
        button.activated.emit()
        app.processEvents()
        settle_popups(window)
        assert not popup.property("visible")
        assert window.findChild(QObject, "youtubeAccessPopup").property("visible")
        # A partial playlist that kept some videos offers the same shortcut.
        bridge._runtime.events.put(("partial", message.with_kept(2)))
        bridge._pump()
        bridge._runtime.events.put(("error", "ordinary failure"))
        bridge._pump()
        assert len(requested) == 2
        assert requested[1]["kept"] == "2 finished videos were kept."
    finally:
        bridge.close()
        engine.deleteLater()
        app.processEvents()


def test_qt_everyday_default_and_saved_preset_survive_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    assert bridge.exportModeLabel == "Everyday"
    bridge.setExportMode("Streaming")
    bridge.close()
    restored = qt_main.Bridge(None)
    try:
        assert restored.exportModeLabel == "Streaming"
    finally:
        restored.close()


@pytest.mark.parametrize("size", [(1100, 740), (820, 560)])
@pytest.mark.parametrize(
    "state",
    [
        "check",
        "download",
        "repair",
        "available",
        "waiting",
        "error",
        "current",
        "manual",
    ],
)
def test_qt_update_popup_content_fit_state_actions_and_progress(
    tmp_path, monkeypatch, size, state
):
    from PySide6.QtQuickControls2 import QQuickStyle

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    QQuickStyle.setStyle("Basic")
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    updates = bridge._updates
    updates.busy = state in {"check", "download", "repair"}
    updates.stage = (
        "check"
        if state == "check"
        else "downloading_repair"
        if state == "repair"
        else "download"
    )
    updates.available = state in {"available", "download"}
    updates.recovery = state == "error"
    updates.manual = state == "manual"
    updates.pending_install = state == "waiting"
    updates.ready = tmp_path / "verified" if state == "waiting" else None
    updates.status = (
        "Update downloaded. Finish active and queued work; VODForge will restart when it is idle."
        if state == "waiting"
        else "The update couldn't finish. Repair downloads the latest version again and installs it."
        if state == "error"
        else "Downloading and verifying the installer…"
        if updates.busy
        else "VODForge v0.2.3 is available."
        if updates.available
        else "VODForge is up to date."
    )
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.setWidth(size[0])
        window.setHeight(size[1])
        popup = window.findChild(QObject, "updatePopup")
        popup.open()
        qt_waits.until(lambda: popup.property("opened"), "the update panel to open")
        _settle_scene(window)
        app.processEvents()
        assert 0 < popup.property("height") < 300
        assert popup.property("y") + popup.property("height") <= size[1]
        body = window.findChild(QObject, "updateBody")
        footer = window.findChild(QObject, "updateFooter")
        primary = window.findChild(QObject, "updatePrimary")
        dismiss = window.findChild(QObject, "updateDismiss")
        progress = window.findChild(QObject, "updateProgress")
        assert not body.property("truncated")
        assert footer.mapToScene(QPointF()).y() >= body.mapToScene(
            QPointF()
        ).y() + body.property("height")
        assert dismiss.property("enabled") and dismiss.property("height") == 40
        assert dismiss.mapToScene(QPointF()).y() + 40 <= popup.property(
            "y"
        ) + popup.property("height")
        assert progress.property("visible") == updates.busy
        assert primary.property("visible") == (
            not updates.busy and state not in {"waiting", "manual"}
        )
        assert dismiss.property("label") == (
            "Hide"
            if updates.busy or state == "waiting"
            else "Later"
            if state in {"available", "manual", "error"}
            else "Close"
        )
        if updates.busy:
            assert progress.property("indeterminate")
            phase = progress.property("phase")
            qt_waits.until(
                _after(
                    window.requestUpdate, lambda: progress.property("phase") != phase
                ),
                "the busy progress bar to animate",
            )
            assert progress.property("phase") != phase
        elif primary.property("visible"):
            assert (
                primary.property("label")
                == {
                    "available": "Download update",
                    "error": "Repair VODForge",
                    "current": "Check again",
                }[state]
            )
        assert window.findChild(QObject, "updateDownloadPage").property("visible") == (
            state in {"error", "manual"}
        )
        dismiss.activated.emit()
        app.processEvents()
        assert not popup.property("visible")
        assert updates.pending_install == (state == "waiting")
    finally:
        window.close()
        bridge.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.mark.parametrize(
    "blocker",
    ["none", "active", "queued", "local", "helper_failure", "verification_failure"],
)
@pytest.mark.parametrize("platform", ["mac", "windows"])
def test_qt_one_click_update_verifies_waits_then_handoffs_once(
    tmp_path, monkeypatch, blocker, platform
):
    from yt_downloader.qt_quick import update_session
    from yt_downloader.updates import MacUpdatePlan, ReleaseInfo

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    release = ReleaseInfo("0.2.3", "v0.2.3", "VODForge", "https://example.com", "", ())
    session = bridge._updates
    session.release = release
    session.available = True
    starts, verified, signatures, handoffs, quits = [], [], [], [], []

    def start(target, name):
        starts.append(name)
        session.busy = True
        return True

    def verify(*args):
        verified.append(args)
        if blocker == "verification_failure":
            raise RuntimeError("signature refused")
        path = tmp_path / ("verified.zip" if platform == "mac" else "verified.exe")
        path.write_bytes(b"verified fixture")
        return path

    def handoff(*args, **kwargs):
        handoffs.append((args, kwargs))
        if blocker == "helper_failure":
            raise RuntimeError("helper refused")

    plan = MacUpdatePlan(
        tmp_path / "source/VODForge.app", tmp_path / "VODForge.app", tmp_path / "stage"
    )
    (plan.source_app / "Contents/MacOS").mkdir(parents=True)
    (plan.source_app / "Contents/MacOS/VODForge").write_bytes(b"verified fixture")
    monkeypatch.setattr(session, "_start", start)
    monkeypatch.setattr(update_session, "download_verified_update", verify)
    monkeypatch.setattr(update_session, "is_macos", lambda: platform == "mac")
    monkeypatch.setattr(update_session, "is_windows", lambda: platform == "windows")
    monkeypatch.setattr(
        update_session, "verify_windows_authenticode", signatures.append
    )
    monkeypatch.setattr(update_session, "running_macos_app", lambda: plan.target_app)
    monkeypatch.setattr(update_session, "cleanup_stale_macos_updates", lambda *_: None)
    monkeypatch.setattr(update_session, "prepare_macos_update", lambda *_, **__: plan)
    monkeypatch.setattr(update_session, "launch_macos_update", handoff)
    monkeypatch.setattr(update_session, "launch_windows_update", handoff)
    monkeypatch.setattr(
        qt_main.QTimer,
        "singleShot",
        lambda delay, callback: quits.append((delay, callback)),
    )
    monkeypatch.setattr(bridge._runtime, "poll", list)
    try:
        bridge.downloadUpdate()
        bridge.downloadUpdate()
        assert len(starts) == 1 and session.busy and session.pending_install
        session._download_worker(release)
        if blocker == "active":
            bridge._runtime.active_job = make_job(tmp_path)
        elif blocker == "queued":
            bridge._runtime.queued = [make_job(tmp_path)]
        elif blocker == "local":
            bridge._local_running = True
        bridge._pump()
        assert len(verified) == 1
        assert len(signatures) == (
            platform == "windows" and blocker != "verification_failure"
        )
        if blocker in {"verification_failure", "helper_failure"}:
            assert not quits and session.recovery and not session.pending_install
            assert len(handoffs) == (blocker == "helper_failure")
            assert (
                session.ready is not None
                if blocker == "helper_failure"
                else session.ready is None
            )
        else:
            if blocker != "none":
                assert not handoffs and not quits and session.pending_install
                assert "active and queued work" in session.status
                bridge._runtime.active_job = None
                bridge._runtime.queued = []
                bridge._local_running = False
                bridge._pump()
            assert len(handoffs) == len(quits) == 1
            assert handoffs[0][0] == (
                (plan,) if platform == "mac" else (tmp_path / "verified.exe",)
            )
            assert handoffs[0][1]["telemetry_permitted"] is False
            assert handoffs[0][1]["repair"] is False
            assert handoffs[0][1]["telemetry_token"]
            assert session.handoff_started and session.ready is None
            bridge.downloadUpdate()
            bridge._pump()
            assert len(handoffs) == len(quits) == len(starts) == 1
    finally:
        bridge._runtime.active_job = None
        bridge._runtime.queued = []
        bridge._local_running = False
        bridge.close()


def test_qt_player_subtitle_label_fits_native_fonts_and_is_centered(
    tmp_path, monkeypatch
):
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlContext, QQmlEngine

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    context = QQmlContext(QQmlEngine.contextForObject(window))
    component = QQmlComponent(
        engine,
        QUrl.fromLocalFile(str(Path(qt_main.__file__).parent / "PlayerOverlay.qml")),
    )
    overlay = component.createWithInitialProperties(
        {"player": None, "volume": 0.5}, context
    )
    assert overlay is not None, component.errors()
    overlay.setParentItem(window.contentItem())
    overlay.setProperty("surfaceHovered", True)
    try:
        for prefix in ("player", "presentation"):
            overlay.setProperty("controlPrefix", prefix)
            for width in (520, 820, 1100):
                overlay.setWidth(width)
                app.processEvents()
                button = overlay.findChild(QObject, prefix + "SubtitlesButton")
                caption = button.findChild(QObject, "stoneButtonCaption")
                assert button.property("label") == "Sub"
                if sys.platform in ("darwin", "win32"):
                    # These are the shipped Helvetica Neue / Segoe UI fonts.
                    assert not caption.property("truncated")
                    assert caption.width() >= caption.implicitWidth()
                else:
                    # TkDefaultFont is a Tk alias, not a Qt font on Linux.
                    # Its host-dependent fallback is not a shipped typography
                    # contract; still verify the same bounded elision geometry.
                    available = button.width() - 16
                    assert caption.width() == pytest.approx(
                        min(caption.implicitWidth(), available), abs=0.01
                    )
                    assert bool(caption.property("truncated")) == (
                        caption.implicitWidth() > available
                    )
                center = caption.mapToItem(
                    button, caption.width() / 2, caption.height() / 2
                )
                assert abs(center.x() - button.width() / 2) <= 0.5
                assert abs(center.y() - button.height() / 2) <= 0.5
                assert overlay.property("minimumControlsWidth") <= width
    finally:
        overlay.deleteLater()
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("blocker", ["move", "import", "relink", "recovery"])
def test_qt_update_waits_for_library_mutations(tmp_path, monkeypatch, blocker):
    from yt_downloader.qt_quick import update_session

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    handoffs = []
    monkeypatch.setattr(update_session, "is_windows", lambda: True)
    monkeypatch.setattr(
        update_session, "launch_windows_update", lambda *a, **k: handoffs.append(True)
    )
    monkeypatch.setattr(qt_main.QTimer, "singleShot", lambda *a: None)
    monkeypatch.setattr(bridge._runtime, "poll", list)
    monkeypatch.setattr(bridge._files, "poll", lambda: False)
    try:
        bridge._updates.ready = tmp_path / "verified.exe"
        bridge._updates.pending_install = True
        if blocker == "move":
            bridge._file_action_busy = True
        elif blocker == "import":
            bridge._import_pending = True
        elif blocker == "relink":
            monkeypatch.setattr(
                type(bridge._relink), "active", property(lambda self: True)
            )
        else:
            bridge._runtime.recovery_notice = "Uncertain recovery"
        bridge.installUpdate()
        bridge._pump()
        assert not handoffs and bridge._updates.pending_install
        bridge._file_action_busy = False
        bridge._import_pending = False
        if blocker == "relink":
            monkeypatch.setattr(
                type(bridge._relink), "active", property(lambda self: False)
            )
        bridge._runtime.recovery_notice = None
        bridge._pump()
        bridge._pump()
        assert len(handoffs) == 1
    finally:
        bridge._import_pending = False
        bridge.close()


@pytest.mark.parametrize(
    "blocker",
    ["none", "active", "worker", "events", "journal", "queued_journal", "unreadable"],
)
def test_qt_update_poll_fault_keeps_services_and_requires_proven_idle(
    tmp_path, monkeypatch, blocker
):
    from yt_downloader.qt_quick import update_session

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    handoffs, quits, polls, services = [], [], [], []
    monkeypatch.setattr(update_session, "is_windows", lambda: True)
    monkeypatch.setattr(
        update_session, "launch_windows_update", lambda *a, **k: handoffs.append(True)
    )
    monkeypatch.setattr(qt_main.QTimer, "singleShot", lambda *a: quits.append(True))
    monkeypatch.setattr(bridge._local, "poll", lambda: services.append(True) or [])

    def fail_once():
        polls.append(True)
        if len(polls) == 1:
            raise OSError("controlled runtime persistence fault")
        return []

    monkeypatch.setattr(bridge._runtime, "poll", fail_once)
    try:
        bridge._updates.pending_install = True
        bridge._updates.busy = True
        bridge._updates.events.put(("ready", tmp_path / "verified.exe"))
        bridge._pump()
        assert bridge._timer.isActive()
        assert bridge._download_poll_failed and not handoffs and not quits
        assert "state needs attention" in bridge.updateStatus
        bridge.updateOfferClosed(False)
        assert bridge._updates.pending_install
        if blocker == "active":
            bridge._runtime.active_job = make_job(tmp_path)
        elif blocker == "worker":
            bridge._runtime.worker = SimpleNamespace(is_alive=lambda: True)
        elif blocker == "queued_journal":
            monkeypatch.setattr(
                bridge._runtime.recovery.store, "load_queued_jobs", lambda: ["pending"]
            )
        elif blocker == "events":
            bridge._runtime.events.put(("status", "unprocessed event"))
        elif blocker == "journal":
            monkeypatch.setattr(
                bridge._runtime.recovery.store, "load", lambda: {"status": "running"}
            )
        elif blocker == "unreadable":

            def unreadable():
                raise OSError("cannot establish idle")

            monkeypatch.setattr(bridge._runtime.recovery.store, "load", unreadable)
        bridge.installUpdate()
        assert not handoffs
        bridge._pump()
        assert len(services) == 2
        if blocker == "none":
            assert len(handoffs) == len(quits) == 1
            assert not bridge._download_poll_failed
            bridge._pump()
            assert len(handoffs) == 1
        else:
            assert not handoffs and bridge._download_poll_failed and len(polls) == 1
            bridge._runtime.active_job = None
            while not bridge._runtime.events.empty():
                bridge._runtime.events.get_nowait()
            bridge._runtime.worker = None
            monkeypatch.setattr(bridge._runtime.recovery.store, "load", lambda: None)
            monkeypatch.setattr(
                bridge._runtime.recovery.store, "load_queued_jobs", list
            )
            bridge._pump()
            assert len(handoffs) == len(quits) == 1
    finally:
        bridge._runtime.active_job = None
        bridge._runtime.worker = None
        bridge.close()


@pytest.mark.parametrize("status", ["Failed", "Stopped", "Skipped"])
def test_qt_run_remove_requires_confirmation_and_keeps_unowned_files(
    tmp_path, monkeypatch, status
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    job = make_job(tmp_path)
    job.terminal_status = status
    bridge._runtime.recovery.terminal_attempt(job, status, "Test")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    unrelated = tmp_path / "unrelated.txt"
    unrelated.write_text("Keep")
    try:
        assert bridge.openRunIssues(job.run_id)
        assert bridge._issue_run_id == job.run_id
        assert bridge.requestRunRemoval(job.run_id)
        assert bridge._runtime.recovered
        assert "didn't save any files" in bridge.fileActionSummary
        assert "nothing on your computer changes" in bridge.fileActionSummary
        assert "removed only after all selected entries" not in bridge.fileActionSummary
        bridge.dismissFileActionReview()
        assert not bridge.confirmFileAction()
        assert bridge._runtime.recovered
        assert bridge.requestRunRemoval(job.run_id)
        assert bridge.confirmFileAction()
        assert not bridge._runtime.recovered
        assert not bridge.confirmFileAction()
        assert unrelated.read_text() == "Keep"
    finally:
        bridge.close()


def test_qt_recovery_ui_loads_and_create_footer_fits(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    job = make_job(tmp_path)
    job.terminal_status = "Failed"
    bridge._runtime.recovery.terminal_attempt(job, "Failed", "Test")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    engine = qt_main.create_engine(bridge)
    try:
        assert engine.rootObjects()
        window = engine.rootObjects()[0]
        assert bridge.selectRunRecord("terminal:" + job.run_id)
        app.processEvents()
        assert window.findChild(QObject, "forgeFailedActions").property("visible")
        assert (
            window.findChild(QObject, "forgeFailedRemove").property("label") == "Remove"
        )
        assert bridge.openRunIssues(job.run_id)
        app.processEvents()
        toggle = window.findChild(QObject, "libraryIssueRetrySettingsHeading")
        assert not toggle.property("expanded")
        assert window.findChild(QObject, "libraryIssueContextMenu") is not None
        popup = window.findChild(QObject, "localConversionPopup")
        for width, height in [(1280, 800), (1000, 650)]:
            window.setProperty("width", width)
            window.setProperty("height", height)
            popup.open()
            app.processEvents()
            assert popup.property("height") <= height - 40
            assert popup.property("height") > 310
            content = popup.property("contentItem")
            footer_buttons = []

            def inspect_footer(item, buttons=footer_buttons):
                if (
                    item.property("label") in {"Close", "Create MP4"}
                    and item.isVisible()
                ):
                    buttons.append(item)
                for child in item.childItems():
                    inspect_footer(child, buttons)

            inspect_footer(content)
            assert len(footer_buttons) == 2
            for button in footer_buttons:
                bottom = button.mapToItem(content, QPointF(0, button.height())).y()
                assert content.height() - bottom >= 8 - 0.5
            # Prove this oracle rejects a flush footer rather than only the
            # popup's outer height. Mutate only this disposable scene and restore.
            from PySide6.QtQml import QQmlEngine, QQmlExpression

            footer = footer_buttons[0].parentItem()

            def footer_margin(value=None, item=footer):
                expression = QQmlExpression(
                    QQmlEngine.contextForObject(item),
                    item,
                    "Layout.bottomMargin"
                    + ("" if value is None else f" = {float(value)}"),
                )
                result = expression.evaluate()
                assert not expression.hasError(), expression.error().toString()
                return result[0] if isinstance(result, tuple) else result

            original_margin = footer_margin()
            try:
                footer_margin(0)
                _settle_scene(window)
                assert (
                    min(
                        content.height()
                        - button.mapToItem(content, QPointF(0, button.height())).y()
                        for button in footer_buttons
                    )
                    < 8 - 0.5
                )
            finally:
                footer_margin(original_margin)
            popup.close()
    finally:
        for window in engine.rootObjects():
            window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("fault", ["none", "trash", "changed", "active"])
def test_qt_run_remove_trashes_only_verified_owned_files(tmp_path, monkeypatch, fault):
    from yt_downloader import archive_file_operations as ops
    from yt_downloader.history import save_history
    from yt_downloader.qt_quick import library_files

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    job = make_job(tmp_path)
    job.terminal_status = "Failed"
    bridge._runtime.recovery.terminal_attempt(job, "Failed", "Test")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    folder = (tmp_path / "owned").resolve()
    folder.mkdir()
    media = folder / "video.mp4"
    media.write_bytes(b"synthetic media")
    personal = folder / "personal.txt"
    personal.write_text("keep")
    record = {
        "id": "synthetic",
        "title": "Synthetic",
        "vodforge_run_id": job.run_id,
        "vodforge_output_type": "MP4",
        "vodforge_output_path": str(media),
        "vodforge_output_dir": str(folder),
        "vodforge_recorded_at": "2026-10-10T00:00:00+00:00",
    }
    bridge._runtime.history = [record]
    save_history(bridge._files.history_path, [record])
    trash = tmp_path / "synthetic-trash"
    trash.mkdir()

    def fake_trash(path):
        if fault == "trash":
            raise OSError("Synthetic Trash failure")
        target = trash / path.name
        path.rename(target)
        return str(target)

    monkeypatch.setattr(library_files, "system_trash_available", lambda: True)
    monkeypatch.setattr(
        library_files,
        "delete_files",
        lambda *a, **k: ops.delete_files(*a, **k, trash=fake_trash),
    )
    try:
        assert bridge.requestRunRemoval(job.run_id)
        bridge._files.worker.join(timeout=10)
        bridge._pump()
        assert bridge.fileActionEligible
        assert str(media) in bridge.fileActionPaths
        assert bridge._runtime.recovered
        if fault == "changed":
            media.write_bytes(b"replacement")
        if fault == "active":
            bridge._local_running = True
            assert not bridge.confirmFileAction()
            bridge._local_running = False
            assert media.exists()
            return
        assert bridge.confirmFileAction()
        assert not bridge.confirmFileAction()
        bridge._files.worker.join(timeout=10)
        bridge._pump()
        assert personal.read_text() == "keep"
        if fault == "none":
            assert not media.exists()
            assert (trash / "video.mp4").read_bytes() == b"synthetic media"
            assert not bridge._runtime.recovered
            assert not bridge._runtime.history
        else:
            assert media.exists()
            assert bridge._runtime.recovered
            assert bridge._runtime.history
            assert "kept" in bridge.fileActionSummary
    finally:
        bridge.close()


def test_qt_list_composer_sync_picker_edits_and_toggle(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    first = tmp_path / "first list.txt"
    first.write_text("https://example.com/one\nhttps://example.com/two\n")
    second = tmp_path / "second.txt"
    second.write_text("https://example.com/three\n")
    invalid = tmp_path / "invalid.txt"
    invalid.write_text("Not a URL")
    engine = qt_main.create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        field = window.findChild(QObject, "forgeUrlInput")
        button = window.findChild(QObject, "forgeLoadListButton")
        bridge.loadBatchUrl(QUrl.fromLocalFile(str(first)))
        app.processEvents()
        assert field.property("text") == str(first)
        assert bridge.batchLoaded and button.property("selected")
        assert button.property("label") == "List loaded"
        button.activated.emit()
        app.processEvents()
        assert not bridge.batchLoaded and field.property("text") == ""
        assert first.exists()
        for value in (str(first), '"' + str(second) + '"', "'" + str(first) + "'"):
            field.setProperty("text", value)
            app.processEvents()
            assert bridge.batchLoaded
        for value in (
            "",
            "https://example.com/video",
            str(invalid),
            str(tmp_path / "missing.txt"),
            str(tmp_path),
        ):
            field.setProperty("text", value)
            app.processEvents()
            assert not bridge.batchLoaded
            assert not button.property("selected")
        for _ in range(3):
            field.setProperty("text", str(second))
            app.processEvents()
            assert bridge._batch_urls == ["https://example.com/three"]
            bridge.clearBatchList()
            app.processEvents()
            assert field.property("text") == ""
            assert not bridge._batch_urls
    finally:
        for window in engine.rootObjects():
            window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_qt_issue_inspector_height_stays_bounded_after_selection(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    job = make_job(tmp_path)
    job.terminal_status = "Failed"
    bridge._runtime.recovery.terminal_attempt(job, "Failed", "Synthetic failure")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    engine = qt_main.create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        window.setProperty("width", 1100)
        window.setProperty("height", 740)
        assert bridge.openRunIssues(job.run_id)
        for _ in range(20):
            qt_waits.watch(20, "the issue panel to stay inside the window")
            browser = window.findChild(QObject, "libraryFolderBrowser")
            panel = window.findChild(QObject, "libraryIssueInspector")
            assert 0 < panel.height() < window.height()
            assert 0 < browser.height() <= window.height()
            point = panel.mapToItem(window.contentItem(), 0, 0)
            assert 500 < point.x() < window.width()
            assert 50 < point.y() < window.height()
        toggle = window.findChild(QObject, "libraryIssueRetrySettingsHeading")
        toggle.activated.emit()
        app.processEvents()
        toggle.activated.emit()
        qt_waits.watch(
            100, "the issue panel to stay inside the window while its settings toggle"
        )
        assert panel.height() < window.height()
    finally:
        for window in engine.rootObjects():
            window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("label", ["Skip this link", "Stop batch"])
def test_qt_short_tooltip_single_line_and_clamped_edges(tmp_path, monkeypatch, label):
    from PySide6.QtQml import QQmlContext, QQmlEngine
    from PySide6.QtQuick import QQuickItem

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    context = QQmlContext(QQmlEngine.contextForObject(window))
    anchor = QQuickItem(window.contentItem())
    anchor.setWidth(30)
    anchor.setHeight(30)
    component = QQmlComponent(
        engine,
        QUrl.fromLocalFile(str(Path(qt_main.__file__).parent / "LiquidToolTip.qml")),
    )
    tooltip = component.createWithInitialProperties(
        {"parent": anchor, "singleLine": True, "text": label, "delay": 0}, context
    )
    try:
        assert tooltip is not None, component.errors()
        for width in (960, 1280):
            window.setProperty("width", width)
            for x in (0, window.width() - 30):
                anchor.setX(x)
                anchor.setY(window.height() - 30)
                tooltip.open()
                app.processEvents()
                text = tooltip.findChild(QObject, "liquidTooltipLabel")
                assert text.property("lineCount") == 1
                assert not text.property("truncated")
                left = anchor.x() + tooltip.property("x")
                assert left >= 11
                assert left + tooltip.property("width") <= window.width() - 11
                assert (
                    anchor.y() + tooltip.property("y") + tooltip.property("height")
                    <= window.height() - 11
                )
                tooltip.close()
    finally:
        tooltip.deleteLater()
        anchor.deleteLater()
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_watch_recently_added_and_see_all_preserve_history_recency(tmp_path):
    # Newest entry has a late playlist position and title; neither may reorder
    # the global recent rail. A new audio variant still prefers video playback.
    newer_audio = saved(tmp_path, "Zulu", "MP3")
    older_video = saved(tmp_path, "Zulu", "MP4")
    middle = saved(tmp_path, "Alpha", "MP4")
    for row in (newer_audio, older_video):
        row["playlist_index"] = 9
    middle["playlist_index"] = 1
    records = [newer_audio, middle, older_video]
    for route in ("home", "videos"):
        scene = watch_scene(records, route)
        assert [row["title"] for row in scene["videos"]] == ["Zulu", "Alpha"]
        assert scene["videos"][0]["index"] == 2
    home = watch_scene(records, "home")
    playlist = home["playlists"][0]
    group = watch_scene(
        records, "group", group_key=playlist["key"], group_kind="playlist"
    )
    assert [row["title"] for row in group["videos"]] == ["Alpha", "Zulu"]


@pytest.mark.parametrize("outcome_kind", ["success", "failure", "skipped"])
def test_batch_current_metadata_and_whole_batch_progress(
    tmp_path, monkeypatch, outcome_kind
):
    from yt_downloader.download_service import DownloadWorkerCore
    from yt_downloader.models import DownloadOutcome
    from yt_downloader.qt_quick.runtime import _WorkerEventQueue
    from yt_downloader.worker_events import job_info_event

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    runtime = bridge._runtime
    job = make_job(tmp_path)
    job.batch_mode = True
    job.urls = ["https://example.com/one", "https://example.com/two"]
    job.url = job.urls[0]
    runtime.recovery.begin(job, [])
    runtime.active_job = job
    runtime._reset_active_feedback(job)
    monkeypatch.setattr(
        bridge._artwork,
        "request",
        lambda info, *args, **kwargs: info.get("thumbnail", ""),
    )
    worker = DownloadWorkerCore()
    worker.events = _WorkerEventQueue(runtime.events, job)
    worker.cancel_requested = False
    monkeypatch.setattr(worker, "_emit_job_log", lambda *args: None)
    observed = []
    children = []

    def child_download(child, **kwargs):
        runtime.poll()
        assert job.preview_info == {}  # Old thumbnail/title retired at boundary.
        index = job.urls.index(child.url)
        info = {
            "title": f"Video {index + 1}",
            "thumbnail": f"https://example.com/{index}.jpg",
        }
        if children:
            worker.events.put(
                job_info_event("job_metadata", children[-1], {"title": "Stale child"})
            )
            runtime.poll()
            assert job.preview_info == {}
        children.append(child)
        worker.events.put(job_info_event("job_metadata", child, info))
        worker.events.put(("progress", 50))
        runtime.poll()
        assert job.preview_info["title"] == info["title"]
        assert job.preview_info["thumbnail"] == info["thumbnail"]
        observed.append(runtime.active_progress)
        # Audio/video phases must not move the overall indicator backward.
        worker.events.put(("progress", 0))
        runtime.poll()
        assert runtime.active_progress == observed[-1]
        return DownloadOutcome(**{outcome_kind + "_count": 1})

    monkeypatch.setattr(worker, "_download_worker_single", child_download)
    try:
        worker._coordinate_download_batch(job, job.urls)
        runtime.poll()
        assert observed == [25, 75]
        assert runtime.active_progress == 100
        assert bridge.runDeck["records"][0]["title"] == "Video 2"
        assert bridge.runDeck["records"][0]["artwork"] == "https://example.com/1.jpg"
    finally:
        runtime.active_job = None
        bridge.close()


def test_forge_retry_chooses_settings_without_starting_download(tmp_path, monkeypatch):
    from tests.test_qt_click_reliability import center

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    job = make_job(tmp_path)
    job.terminal_status = "Failed"
    bridge._runtime.recovered = [job]
    bridge.selectRunRecord("terminal:" + job.run_id)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        wait_for_scene_frame(window)
        retry = window.findChild(QObject, "forgeFailedRetry")
        assert retry.isVisible() and retry.isEnabled()
        QTest.mouseClick(window, Qt.LeftButton, pos=center(retry))
        settle_popups(window)
        popup = window.findChild(QObject, "forgeRetryPopup")
        assert popup.property("opened")
        assert popup.property("preferAbove")
        assert bridge._runtime.active_job is None
        change = window.findChild(QObject, "forgeRetryChangeSettings")
        QTest.mouseClick(window, Qt.LeftButton, pos=center(change))
        wait_for_scene_frame(window)
        assert bridge.selection == "Library"
        assert bridge._issue_run_id == job.run_id
        assert window.findChild(QObject, "libraryIssueRetrySettingsHeading").property(
            "expanded"
        )
        assert bridge._runtime.active_job is None
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("has_list_path", [False, True])
def test_paused_forge_run_has_resume_and_retains_batch(
    tmp_path, monkeypatch, has_list_path
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    job = make_job(tmp_path)
    job.urls = [job.url, "https://example.com/remaining"]
    job.completed_batch_items = 1
    job.batch_mode = True
    job.batch_list_path = str(tmp_path / "original-list.txt") if has_list_path else ""
    if has_list_path:
        Path(job.batch_list_path).write_text("\n".join(job.urls))
    bridge._runtime.recovery.terminal_attempt(job, "Paused", "Paused on exit")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    monkeypatch.setattr(
        bridge._runtime,
        "_make_worker",
        lambda job: setattr(bridge._runtime, "active_job", job),
    )
    bridge.selectRunRecord("terminal:" + job.run_id)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        button = window.findChild(QObject, "forgeFailedRetry")
        qt_waits.until(
            lambda: button.property("label") == "Resume",
            "the paused run to offer Resume",
        )
        # The composer takes the saved source back after the scene is built.
        qt_waits.until(
            lambda: window.findChild(QObject, "forgeUrlInput").property("text"),
            "the paused source to return to the composer",
        )
        assert button.property("label") == "Resume"
        assert (
            window.findChild(QObject, "forgeDownloadButton").property("label")
            == "Resume"
        )
        assert window.findChild(QObject, "forgeLoadListButton").property("selected")
        assert window.findChild(QObject, "forgeUrlInput").property("text") == (
            job.batch_list_path or bridge._runtime.recovered[0].url
        )
        assert bridge.runDeck["records"][0]["status"] == "Paused"
        assert bridge.runDeck["records"][0]["title"] == "Batch List"
        assert bridge.runDeck["records"][0]["progress"] == 50
        deck = window.findChild(QObject, "forgeRunDeck")
        placeholder = visual_item(deck, "runDeckPlaceholder_0")
        assert placeholder is not None
        assert placeholder.property("visible")
        assert placeholder.property("source").toString().endswith("brand/icon-180.png")
        popup = window.findChild(QObject, "allRunsPopup")
        popup.open()
        popup_placeholder = qt_waits.until(
            lambda: visual_item(window.contentItem(), "allRunsPlaceholder"),
            "the run list placeholder to be created",
        )
        assert popup_placeholder is not None
        assert popup_placeholder.property("visible")
        popup.close()
        window.findChild(QObject, "forgeUrlInput").setProperty("text", "")
        assert not bridge.composerResume
        assert not bridge.batchLoaded
        assert (
            window.findChild(QObject, "forgeDownloadButton").property("label")
            == "Paste link"
        )
        assert bridge._runtime.recovered[0].terminal_status == "Paused"
        bridge.selectRunRecord("terminal:" + job.run_id)
        button.activated.emit()
        assert bridge._runtime.active_job is not None
        assert bridge._runtime.active_job.urls[-1] == job.urls[-1]
        assert len(bridge._runtime.active_job.urls) == 2
        assert bridge._runtime.active_job.completed_batch_items == 1
        assert not window.findChild(QObject, "forgeRetryPopup").property("opened")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_paused_batch_and_exported_child_both_remain_in_deck_after_resume(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    job = make_job(tmp_path)
    job.batch_mode = True
    job.urls = [job.url, "https://example.com/two"]
    job.completed_batch_items = 1
    item = saved(tmp_path, "Already completed", "MP4")
    item["vodforge_run_id"] = job.run_id
    bridge._runtime.history = [item]
    bridge._runtime.recovery.terminal_attempt(job, "Paused", "Closed")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    monkeypatch.setattr(
        bridge._runtime,
        "_make_worker",
        lambda job: setattr(bridge._runtime, "active_job", job),
    )
    try:
        records = bridge.runDeck["records"]
        assert records[0]["status"] == "Paused"
        assert any(row["title"] == "Already completed" for row in records)
        assert bridge.openRunIssues(job.run_id)
        assert bridge.retryTerminal(job.run_id)
        assert any(
            row["title"] == "Already completed" for row in bridge.runDeck["records"]
        )
        bridge._runtime._finish("partial", "One URL failed; completed files retained")
        assert any(row["status"] == "Partial" for row in bridge.runDeck["records"])
        assert any(
            row["title"] == "Already completed" for row in bridge.runDeck["records"]
        )
    finally:
        bridge.close()


@pytest.mark.parametrize("admitted", [False, True])
def test_missing_list_clears_only_unsubmitted_composer(tmp_path, monkeypatch, admitted):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    path = tmp_path / "list.txt"
    urls = ["https://example.com/one", "https://example.com/two"]
    path.write_text("\n".join(urls))
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        bridge.loadBatchUrl(QUrl.fromLocalFile(str(path)))
        if admitted:
            monkeypatch.setattr(
                bridge._runtime,
                "_make_worker",
                lambda job: setattr(bridge._runtime, "active_job", job),
            )
            assert bridge.submit(str(path), "MP4")
            job = bridge._runtime.active_job
            assert job.urls == urls
        path.unlink()
        bridge._batch_path_checked_at = 0
        bridge._pump()
        field = window.findChild(QObject, "forgeUrlInput")
        loaded = window.findChild(QObject, "forgeLoadListButton")
        if admitted:
            # Admission already clears the draft; losing its file cannot stop it.
            assert "Batch list missing" not in bridge.status
            assert bridge._runtime.active_job is job
            assert job.urls == urls
            bridge._runtime._closing = True
            bridge._runtime._finish("stopped", "Closing")
            bridge.restorePausedComposer()
            assert bridge.composerResume and bridge.batchLoaded
            assert field.property("text") == str(path)
        else:
            assert not bridge.batchLoaded and not loaded.property("selected")
            assert loaded.property("label") == "Load list"
            assert field.property("text") == ""
            notice = window.findChild(QObject, "operationNotice")
            assert (
                notice.property("message")
                == "Batch list missing. Choose the list again by clicking Load list."
            )
            assert bridge._runtime.active_job is None
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize("size", [(1220, 810), (905, 692)])
@pytest.mark.parametrize("status", ["Paused", "Partial"])
@pytest.mark.parametrize("batch", [False, True])
def test_issue_resume_ignores_edited_draft_and_keeps_saved_settings(
    tmp_path, monkeypatch, status, batch, size
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    # A returning user has dismissed onboarding. A first-run dialog can
    # otherwise disable the workspace while the paused run is restored.
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    job = make_job(tmp_path)
    job.batch_mode = batch
    if batch:
        job.urls = [job.url, "https://example.com/two"]
        job.completed_batch_items = 1
        job.batch_list_path = str(tmp_path / "missing-after-admission.txt")
    bridge._runtime.recovery.terminal_attempt(job, status, "Interrupted")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    saved_job = bridge._runtime.recovered[0]
    monkeypatch.setattr(
        bridge._runtime,
        "_make_worker",
        lambda resumed: setattr(bridge._runtime, "active_job", resumed),
    )
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.resize(*size)
        # Complete startup restoration before selecting Issues.
        _wait_for_startup_restoration(
            bridge, window, job if status == "Paused" else None
        )
        assert bridge.openRunIssues(job.run_id)

        # The inline inspector stays in the tree while the compact popup owns
        # the action. Both buttons can exist before either has been laid out.
        def visible_action():
            return next(
                (
                    item
                    for item in window.findChildren(QObject, "libraryIssueDownload")
                    if item.property("visible") and item.width() > 0
                ),
                None,
            )

        button = qt_waits.until(visible_action, "the visible recovery action")
        qt_waits.until_settled(window)
        assert button.property("visible")
        assert button.property("label") == (
            "Resume" if status == "Paused" else "Retry remaining"
        )
        assert button.property("enabled")
        bridge.setIssueRetrySetting("output_type", "MP3")
        bridge.setIssueRetrySetting("export_mode", "Manual Override")
        bridge.setIssueRetrySetting("quality", "360p")
        bridge.setIssueManualValue("manual_crf", "not a number")
        bridge._issue_settings["output_dir"] = str(tmp_path / "missing-draft-folder")
        # Neither global settings nor an invalid edited retry draft may block or
        # redirect Resume. The admitted snapshot owns its saved configuration.
        bridge._settings_writable = False
        button.activated.emit()
        resumed = bridge._runtime.active_job
        assert resumed is not None
        assert resumed.output_dir == job.output_dir
        assert resumed.output_type == job.output_type
        assert resumed.export_mode == job.export_mode
        assert resumed.quality_label == job.quality_label
        assert resumed.manual_settings == job.manual_settings
        assert resumed.urls == saved_job.urls
        assert resumed.batch_mode == batch
        # A paused run resumes its unfinished suffix; a terminal partial batch
        # retries the list with its saved settings, including failed earlier URLs.
        assert resumed.completed_batch_items == (
            saved_job.completed_batch_items if status == "Paused" else 0
        )
        assert resumed.retry_of_run_id == job.run_id
        assert bridge.selection == "Library"
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize(
    ("saved_format", "composer_format", "expected_hint"),
    [
        (OutputType.MP4, "MP3", "MP4  ·  CTV  ·  Up to 1080p"),
        (OutputType.MP3, "MP4", "MP3  ·  320 kbps"),
        (OutputType.ORIGINAL, "MP4", "Original audio  ·  No conversion"),
    ],
)
def test_resumed_forge_format_hint_uses_saved_job(
    tmp_path, monkeypatch, saved_format, composer_format, expected_hint
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    job = make_job(tmp_path)
    job.output_type = saved_format
    bridge._runtime.recovery.terminal_attempt(job, "Paused", "Interrupted")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    monkeypatch.setattr(
        bridge._runtime,
        "_make_worker",
        lambda resumed: setattr(bridge._runtime, "active_job", resumed),
    )
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        _wait_for_startup_restoration(bridge, window, job)
        bridge.setOutputFormat(composer_format)
        planned = window.findChild(QObject, "forgeOutputSummary")
        assert planned.property("text") == expected_hint
        assert window.findChild(QObject, "forgeDestinationField").property(
            "path"
        ) == str(job.output_dir)
        assert not window.findChild(QObject, "forgeFormatButton").isEnabled()
        assert bridge.retryTerminal(job.run_id)
        resumed = bridge._runtime.active_job
        assert resumed is not None and resumed.output_type == saved_format
        assert bridge.selectRunRecord("active:" + resumed.run_id)
        hint = window.findChild(QObject, "forgeRunDescription")
        qt_waits.until(
            lambda: hint.isVisible() and expected_hint in hint.property("text"),
            "the resumed run to describe its saved format",
        )
        assert bridge.forgeSelection["type"] == saved_format.value
        hint = window.findChild(QObject, "forgeRunDescription")
        assert hint.isVisible() and expected_hint in hint.property("text")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_rating_counts_only_actual_current_completed_runtime_events(
    tmp_path, monkeypatch
):
    from tests.worker_fixtures import _worker_test_job
    from yt_downloader.qt_quick.main import Bridge

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = Bridge(None)
    try:
        for kind in ("partial", "error", "stopped", "done", "done", "done"):
            job = _worker_test_job(tmp_path)
            bridge._runtime.recovery.begin(job, [])
            bridge._runtime.active_job = job
            bridge._runtime.events.put(
                (
                    "worker_event",
                    {"job": job, "event": (kind, "Controlled terminal event")},
                )
            )
            bridge._pump()
            if kind != "done":
                assert not bridge._engagement.rating_pending
                assert not bridge._engagement.snapshot().get("rating_successes", [])
        assert bridge._engagement.rating_pending
    finally:
        bridge.close()


def _removal_bridge(tmp_path, monkeypatch, status="Stopped"):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    bridge = qt_main.Bridge(None)
    bridge._timer.stop()
    job = make_job(tmp_path)
    job.terminal_status = status
    bridge._runtime.recovery.terminal_attempt(job, status, "Test")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    return bridge, job


def test_run_that_saved_nothing_can_be_removed_while_a_download_runs(
    tmp_path, monkeypatch
):
    """Field report: Remove was refused whenever any download was running, even
    for a run that never saved a file (removing it changes nothing on disk)."""
    from dataclasses import replace

    bridge, job = _removal_bridge(tmp_path, monkeypatch, "Paused")
    other = replace(make_job(tmp_path), run_id="running-now")
    monkeypatch.setattr(bridge._runtime, "active_job", other)
    feedback = []
    bridge.operationFeedback.connect(feedback.append)
    try:
        assert bridge.requestRunRemoval(job.run_id), feedback
        assert "didn't save any files" in bridge.fileActionSummary
        assert bridge.confirmFileAction()
        assert not [j for j in bridge._runtime.recovered if j.run_id == job.run_id]
        assert bridge._runtime.active_job is other
        assert "Nothing on your computer changed" in bridge.fileActionSummary
    finally:
        monkeypatch.setattr(bridge._runtime, "active_job", None)
        bridge.close()


def test_run_with_saved_files_waits_for_downloads_and_says_why(tmp_path, monkeypatch):
    from dataclasses import replace

    bridge, job = _removal_bridge(tmp_path, monkeypatch, "Partial")
    media = tmp_path / "saved.mp4"
    media.write_bytes(b"saved")
    bridge._runtime.history = [
        {
            "id": "abc123",
            "title": "Saved part",
            "vodforge_run_id": job.run_id,
            "vodforge_output_type": "MP4",
            "vodforge_output_path": str(media),
            "vodforge_output_dir": str(tmp_path),
        }
    ]
    monkeypatch.setattr(
        bridge._runtime, "active_job", replace(make_job(tmp_path), run_id="running-now")
    )
    feedback = []
    bridge.operationFeedback.connect(feedback.append)
    try:
        assert not bridge.requestRunRemoval(job.run_id)
        assert feedback and "changes files on disk" in feedback[-1]
        assert media.read_bytes() == b"saved"
    finally:
        monkeypatch.setattr(bridge._runtime, "active_job", None)
        bridge.close()


@pytest.mark.parametrize("action", ["dequeue", "remove_failed_retry"])
def test_removing_a_retry_accounts_for_its_inherited_partial(
    tmp_path, monkeypatch, action
):
    from dataclasses import replace

    from yt_downloader.safe_output import create_private_staging_directory

    bridge, job = _removal_bridge(tmp_path, monkeypatch, "Paused")
    runtime = bridge._runtime
    store = runtime.recovery.store
    assert store.clear(job.run_id, terminal_only=True)
    store.begin(job)
    stage = create_private_staging_directory(job.output_dir)
    partial = stage / "video.ts.part"
    partial.write_bytes(b"part of the first attempt")
    store.add_staging_dir(job.run_id, stage)
    store.mark_terminal("Paused", "Closed during download", paused_stage=stage)
    runtime.recovered = store.load_terminal_jobs()
    unrelated = replace(
        make_job(tmp_path),
        url="https://example.org/other",
        urls=["https://example.org/other"],
    )
    try:
        if action == "dequeue":
            runtime.recovery.begin(unrelated, [])
            runtime.active_job = unrelated
            assert bridge.retryTerminal(job.run_id)
            [retry] = runtime.queued
            assert bridge.removeQueued(retry.run_id)
            assert partial.read_bytes() == b"part of the first attempt"
            assert not store.load_queued_jobs() and runtime.active_job is unrelated
            [saved] = store.load_terminal_jobs()
            assert (saved.run_id, saved.terminal_status) == (retry.run_id, "Paused")
            assert [j.run_id for j in runtime.recovered] == [saved.run_id]
            assert runtime.activity[0]["status"] == "Paused"
            assert store.clear(unrelated.run_id)
            runtime.active_job = None
        else:
            retry = replace(job, run_id="failed-retry", retry_of_run_id=job.run_id)
            store.begin(retry, superseded_run_id=job.run_id)
            store.mark_terminal("Failed", "Unavailable during preparation")
            runtime.recovered = store.load_terminal_jobs()

        runtime.active_job = unrelated
        assert not bridge.requestRunRemoval(retry.run_id)
        runtime.active_job = None
        assert bridge.requestRunRemoval(retry.run_id)
        assert "unfinished download" in bridge.fileActionSummary
        bridge.dismissFileActionReview()
        assert partial.read_bytes() == b"part of the first attempt"
        assert bridge.requestRunRemoval(retry.run_id)
        assert bridge.confirmFileAction()
        assert not stage.exists() and not store.load_terminal_jobs()
        assert "unfinished download was deleted" in bridge.fileActionSummary
    finally:
        runtime.active_job = None
        bridge.close()


@pytest.mark.parametrize("state", ["failed", "cancelled", "pending"])
def test_remove_is_not_offered_while_recovery_protects_unfinished_files(
    tmp_path, monkeypatch, state
):
    bridge, job = _removal_bridge(tmp_path, monkeypatch, "Paused")
    store = bridge._runtime.recovery.store
    monkeypatch.setattr(store, "removal_state", lambda run_id: "protected")
    feedback = []
    bridge.operationFeedback.connect(feedback.append)
    try:
        assert not bridge.requestRunRemoval(job.run_id)
        assert "Retry recovery" in feedback[-1]
        assert bridge._runtime.recovered
    finally:
        bridge.close()


def test_removal_state_reads_the_recovery_record(tmp_path):
    from yt_downloader.run_state import ActiveRunStore

    store = ActiveRunStore(tmp_path / "run-state.json")
    job = make_job(tmp_path)
    store.record_terminal_attempt(job, "Stopped", "Test")
    assert store.removal_state(job.run_id) == "none"
    payload = store._read_unlocked()
    record = payload["recovered_failures"][0]
    record["ownership"] = {
        "children": [],
        "staging_dirs": [str(tmp_path / ".vfstage" / "t")],
    }
    for recovery_state, expected in [
        ("ready", "partial"),
        ("failed", "protected"),
        ("cancelled", "protected"),
        ("pending", "protected"),
    ]:
        record["recovery_state"] = recovery_state
        store._write_unlocked(payload)
        assert store.removal_state(job.run_id) == expected, recovery_state
    record["recovery_state"] = "ready"
    record["ownership"]["children"] = [{"pid": 1}]
    store._write_unlocked(payload)
    assert store.removal_state(job.run_id) == "protected"
