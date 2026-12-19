"""Rendered cross-surface regressions for the Qt interaction controls."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PySide6.QtCore import Property, QCoreApplication, QEvent, QObject, QPointF, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QSignalSpy, QTest

from tests.qt_waits import pump, until, until_settled, watch
from tests.test_qt_scene_port import qt_app, saved, select_settings_section
from tests.test_run_identity import make_job
from yt_downloader.qt_quick import main as qt_main


def _launch(tmp_path, monkeypatch, records):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    bridge._runtime.history = records
    # Start after onboarding so an idle renderer cannot interrupt the journey.
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    # As main() does: pointer-motion admission listens on this window.
    bridge._window = window
    window.show()
    for _ in range(4):
        app.processEvents()
    return app, bridge, engine, window


def _close(bridge, engine, window):
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    bridge.close()


def _assert_popup_closed(popup):
    # Liquid exits retain visible until their 180ms transition completes.
    # Still require immediate close intent and detect a delayed reopen.
    assert not popup.property("opened"), "popup did not begin closing"
    until(lambda: not popup.property("visible"), "the popup to finish closing")
    watch(250, "the popup stays closed")
    assert not popup.property("visible"), "popup reopened after closing"


def _visual_descendants(item):
    for child in item.childItems():
        yield child
        yield from _visual_descendants(child)


def test_collection_picker_separates_single_media_from_playlist_batches(
    tmp_path, monkeypatch
):
    records = [saved(tmp_path, "First", "MP4"), saved(tmp_path, "Second", "MP3")]
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        picker = bridge.collectionPicker
        assert len(picker["videos"]) == 2
        assert len(picker["playlists"]) == 1
        assert len(picker["channels"]) == 1
        assert set(picker["playlists"][0]["owners"]) == {
            item["owner"] for item in picker["videos"]
        }
        bridge.selectHome("Library")
        app.processEvents()
        window.findChild(QObject, "addLibraryCollectionCard").activated.emit()
        dialog = window.findChild(QObject, "libraryCollectionPopup")
        until(lambda: dialog.property("opened"), "the collection dialog to open")
        until_settled(window)
        picker_list = window.findChild(QObject, "collectionPickerList")
        cards = [
            item
            for item in _visual_descendants(picker_list)
            if item.objectName() == "collectionPickerCard"
        ]
        assert dialog.property("visible") is True
        name = window.findChild(QObject, "collectionNameInput")
        search = window.findChild(QObject, "collectionPickerSearch")
        assert name is not None
        until(name.hasActiveFocus, "the collection name field to take focus")
        for field in (name, search):
            hint = field.property("placeholderTextColor")
            assert hint.alpha() >= 220 and hint.lightness() > 90
        assert len(cards) == 2, (
            picker_list.property("count"),
            picker_list.width(),
            picker_list.height(),
        )
        assert all(
            any(
                item.objectName() == "collectionPickerArtwork"
                for item in _visual_descendants(card)
            )
            for card in cards
        )
        cards[0].activated.emit()
        app.processEvents()
        assert len(dialog.property("selectedOwners").toVariant()) == 1
        playlist_tab = next(
            item
            for item in _visual_descendants(dialog.property("contentItem"))
            if item.property("label") == "Playlists"
        )
        playlist_tab.activated.emit()
        app.processEvents()
        batch = [
            item
            for item in _visual_descendants(picker_list)
            if item.objectName() == "collectionPickerCard"
        ]
        assert len(batch) == 1
        batch[0].activated.emit()
        app.processEvents()
        assert set(dialog.property("selectedOwners").toVariant()) == set(
            picker["playlists"][0]["owners"]
        )
    finally:
        _close(bridge, engine, window)


def test_library_filter_menu_keeps_type_and_collection_choices_separate(
    tmp_path, monkeypatch
):
    records = [
        saved(tmp_path, "Movie", "MP4", category="Travel"),
        saved(tmp_path, "Song", "MP3", category="Travel"),
    ] + [saved(tmp_path, f"Extra {index}", "MP4") for index in range(20)]
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        assert bridge.createCollection(
            "Travel", [bridge.collectionPicker["videos"][0]["owner"]]
        )
        bridge.selectHome("Library")
        app.processEvents()
        button = window.findChild(QObject, "libraryFilterButton")
        viewport = window.findChild(QObject, "libraryViewport")
        flickable = viewport.property("contentItem")

        # The responsive category tiles place Filter below the initial fold.
        # A real user must reveal the anchor before opening its popup.
        def reveal_filter():
            flickable.setProperty(
                "contentY",
                max(
                    0,
                    button.mapToItem(
                        flickable.property("contentItem"), QPointF(0, 0)
                    ).y()
                    - 30,
                ),
            )
            until_settled(window)
            assert (
                0 <= button.mapToItem(viewport, QPointF(0, 0)).y() < viewport.height()
            )

        reveal_filter()
        reveal_filter()
        button.activated.emit()
        app.processEvents()
        menu = window.findChild(QObject, "libraryFilterPopup")
        assert menu.property("visible") is True
        anchor = button.mapToItem(menu.property("parent"), 0, button.height())
        assert abs(menu.property("x") - anchor.x()) < 2
        anchor_top = button.mapToItem(menu.property("parent"), 0, 0).y()
        assert (
            min(
                abs(menu.property("y") - (anchor.y() - 3)),
                abs(menu.property("y") + menu.property("height") - anchor_top - 3),
            )
            < 2
        )
        audio = next(
            item
            for item in _visual_descendants(menu.property("contentItem"))
            if item.property("label") == "Audio"
        )
        audio.activated.emit()
        app.processEvents()
        assert bridge.libraryType == "Audio"
        assert [item["title"] for item in bridge.libraryScene["media"]] == ["Song"]
        reveal_filter()
        button.activated.emit()
        app.processEvents()
        collections = window.findChild(QObject, "libraryCollectionsFilterButton")
        collections.activated.emit()
        submenu = window.findChild(QObject, "libraryCollectionsSubmenu")
        until(lambda: submenu.property("opened"), "the collections submenu to open")
        until_settled(window)
        assert submenu.property("visible") is True
        assert submenu.property("x") >= menu.property("x") + menu.property("width") - 8
        assert "Travel" in bridge.libraryCategories
        assert window.findChild(QObject, "libraryCollectionsFilterList").property(
            "count"
        ) == len(bridge.libraryCategories)
        submenu.close()
        menu.close()
        bridge.setLibraryType("All")
        reveal_filter()
        button.activated.emit()
        app.processEvents()
        viewport = window.findChild(QObject, "libraryViewport")
        viewport.property("contentItem").setProperty("contentY", 10000)
        app.processEvents()
        assert viewport.property("contentItem").property("contentY") > 540
        _assert_popup_closed(menu)
    finally:
        _close(bridge, engine, window)


def test_library_description_and_notes_share_height_and_copy_current_text(
    tmp_path, monkeypatch
):
    row = saved(tmp_path, "Ocean", "MP4")
    row["description"] = "The reef at dawn"

    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [row])
    try:
        bridge.selectHome("Library")
        bridge.navigateLibrary("all")
        owner = bridge.libraryScene["media"][0]["owner"]
        assert bridge.openLibraryDetails(owner)
        assert bridge.editLibraryTag(owner, "reef", False)
        assert bridge.editLibraryTag(owner, "travel", False)
        app.processEvents()
        description = window.findChild(QObject, "libraryDescriptionPanel")
        notes = window.findChild(QObject, "libraryTagsNotesPanel")
        assert abs(description.height() - notes.height()) < 1
        more = next(
            item
            for item in _visual_descendants(window.contentItem())
            # Forge's compact action row also has a (hidden) "More actions".
            if item.property("accessibilityLabel") == "More actions"
            and item.isVisible()
        )
        more.activated.emit()
        app.processEvents()
        actions = window.findChild(QObject, "librarySavedActionsPopup")
        trigger_top = more.mapToItem(actions.property("parent"), 0, 0).y()
        assert actions.property("visible") is True
        assert actions.property("y") >= 0
        trigger_bottom = trigger_top + more.height()
        assert (
            actions.property("y") + actions.property("height") <= trigger_top + 4
            or actions.property("y") >= trigger_bottom - 4
        )
        assert bridge.copyLibraryText(owner, "description")
        assert QGuiApplication.clipboard().text() == "The reef at dawn"
        assert bridge.copyLibraryText(owner, "tags")
        assert QGuiApplication.clipboard().text() == "reef, travel"
        bridge.selectHome("Library")
        until(
            lambda: not actions.property("opened"),
            "the actions menu to begin closing after navigation",
        )
        _assert_popup_closed(actions)
        bridge._playback_record = row
        assert bridge.copyLibraryText(owner, "description")
        assert window.findChild(QObject, "playerCopyDescriptionButton") is not None
        assert window.findChild(QObject, "playerCopyTagsButton") is not None
        assert not bridge.copyLibraryText("wrong-owner", "description")
    finally:
        _close(bridge, engine, window)


def test_settings_quality_output_and_help_have_own_button_menus(tmp_path, monkeypatch):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.findChild(QObject, "headerSettingsButton").activated.emit()
        app.processEvents()
        settings = window.findChild(QObject, "downloadSettingsPopup")
        assert settings.property("visible") is True
        select_settings_section(window, "output")
        quality_button = window.findChild(QObject, "settingsQualityButton")
        output_button = window.findChild(QObject, "settingsOutputModeButton")
        quality = window.findChild(QObject, "settingsQualityMenu")
        output = window.findChild(QObject, "settingsOutputModeMenu")
        quality_button.activated.emit()
        app.processEvents()
        assert quality.property("visible") is True
        assert output.property("visible") is False
        quality.close()
        output_button.activated.emit()
        app.processEvents()
        assert output.property("visible") is True
        _assert_popup_closed(quality)
        output.close()
        help_button = next(
            item
            for item in settings.findChildren(QObject)
            if item.property("label") == "Help"
        )
        help_button.activated.emit()
        app.processEvents()
        help_menu = window.findChild(QObject, "helpMenu")
        assert help_menu.property("visible") is True
        assert settings.property("visible") is True
        assert (
            abs(
                help_menu.property("x")
                - help_button.mapToItem(help_menu.property("parent"), 0, 0).x()
            )
            < 4
        )
    finally:
        _close(bridge, engine, window)


def test_current_folder_opens_its_selected_location_without_relink_controls(
    tmp_path, monkeypatch
):
    app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "Stored", "MP4")]
    )
    try:
        bridge.selectHome("Library")
        bridge.navigateLibrary("folders")
        root = bridge.libraryFolders
        assert bridge.openLibraryFolderComponent(root["locations"][0]["key"])
        app.processEvents()
        open_button = window.findChild(QObject, "libraryFolderOpenLocationButton")
        relink_button = window.findChild(QObject, "libraryFolderRelinkButton")
        assert open_button.property("visible") is True
        assert open_button.property("label") == "Open this folder"
        assert relink_button is None
        explanation = window.findChild(QObject, "libraryFolderRelinkExplanation")
        assert explanation is None
        opened = []
        monkeypatch.setattr(
            qt_main,
            "QDesktopServices",
            SimpleNamespace(
                openUrl=lambda url: opened.append(url.toLocalFile()) or True
            ),
        )
        open_button.activated.emit()
        assert [Path(path) for path in opened] == [Path(bridge.libraryFolders["path"])]
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("route", ["all", "playlists", "channels"])
def test_library_card_hover_crosses_captions_and_nested_controls(
    route, tmp_path, monkeypatch
):
    from tests.test_qt_scene_port import visual_item, wait_for_scene_frame

    record = saved(tmp_path, "A long caption that needs the full title hint", "MP4")
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        bridge.selectHome("Library")
        bridge.navigateLibrary(route)
        wait_for_scene_frame(window)
        scene = window.findChild(QObject, "libraryBrowseScene")
        media = route == "all"
        prefix = "libraryMedia" if media else "libraryGroup"

        def move(item, x=None, y=None):
            point = item.mapToScene(
                QPointF(
                    item.width() / 2 if x is None else x,
                    item.height() / 2 if y is None else y,
                )
            )
            QTest.mouseMove(window, point.toPoint())

        for selecting in (False, True):
            if selecting:
                scene.startSelection("media" if media else "groups")
                wait_for_scene_frame(window)
            image = visual_item(scene, prefix + "ArtworkImage")
            card = image.parentItem()
            assert card.isVisible() and not card.hasActiveFocus()
            captions = [
                item
                for item in _visual_descendants(card)
                if item.property("text")
                in (record["title"], record["channel"], record["playlist_title"])
            ]
            assert len(captions) == (2 if media else 1)
            move(card, -4, 40)
            movement = [
                QSignalSpy(signal)
                for signal in (
                    image.xChanged,
                    image.yChanged,
                    image.widthChanged,
                    image.heightChanged,
                )
            ]
            move(card, 6, 40)
            assert card.property("hovered")
            transitions = QSignalSpy(card.hoveredChanged)
            for caption in captions:
                move(caption)
                assert card.property("activeFace"), caption.property("text")
            targets = ["Play", "More"] if media else ["More"]
            if selecting:
                targets = ["SelectionCheckbox"]
            for target in targets:
                button = visual_item(card, prefix + target)
                assert button.isVisible()
                move(button)
                assert button.property("hovered"), target
                assert card.property("activeFace"), target
                move(button, -2, button.height() / 2)
                assert not button.property("hovered")
            move(card, 6, 40)
            assert not transitions.count(), "card hover changed inside its bounds"
            move(card, -4, 40)
            assert not card.property("hovered") and transitions.count() == 1
            assert not any(spy.count() for spy in movement), "artwork moved on hover"
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("page", ["Library", "Watch"])
def test_card_hints_wait_for_dwell_and_yield_to_menus(page, tmp_path, monkeypatch):
    from tests.test_qt_scene_port import visual_item, wait_for_scene_frame

    record = saved(tmp_path, "A very long title with a <b>literal</b> tag " * 3, "MP4")
    record["channel"] = "A long creator name that will not fit on one line " * 2
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        bridge.selectHome(page)
        if page == "Watch":
            bridge.navigateWatch("videos")
        else:
            bridge.navigateLibrary("all")
        wait_for_scene_frame(window)
        scene = window.findChild(QObject, page.lower() + "BrowseScene")
        card = visual_item(scene, page.lower() + "MediaArtworkImage").parentItem()
        titles = [
            item.parentItem()
            for item in _visual_descendants(card)
            if item.objectName() == "cardCaptionHint"
        ]
        assert len(titles) == 2
        title, creator = titles
        first, second = [visual_item(item, "cardCaptionHint") for item in titles]
        QTest.mouseMove(
            window, title.mapToScene(title.boundingRect().center()).toPoint()
        )
        assert title.property("wantsHint") and not first.property("active")
        transitions = QSignalSpy(card.hoveredChanged)
        QTest.mouseMove(
            window, creator.mapToScene(creator.boundingRect().center()).toPoint()
        )
        assert creator.property("wantsHint")
        until(
            lambda: second.property("item") is not None,
            "the creator hint to appear after its dwell",
        )
        assert first.property("item") is None
        assert second.property("item").property("text") == record["channel"]
        assert card.property("hovered") and not transitions.count()
        assert scene.setProperty("hintsEnabled", False)
        assert second.property("item") is None
        assert card.property("hovered") and not transitions.count()
    finally:
        _close(bridge, engine, window)


def test_saved_media_cards_embed_artwork_in_hover_face(tmp_path, monkeypatch):
    app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "Stored", "MP4")]
    )
    try:
        assert QTest.qWaitForWindowExposed(window, 1000)
        bridge.selectHome("Library")
        bridge.navigateLibrary("all")
        until_settled(window)
        repeater = window.findChild(QObject, "libraryMediaRepeater")
        card = until(
            lambda: next(
                (
                    item
                    for item in _visual_descendants(repeater.parent())
                    if item.property("accessibilityLabel") == "Details for Stored"
                ),
                None,
            ),
            "the Stored card to be created",
        )
        artwork = next(
            item
            for item in _visual_descendants(card)
            if item.objectName() == "libraryMediaArtworkImage"
        )
        assert card.property("artworkFaceInset") == 9
        assert artwork.x() == 9
        resized = QSignalSpy(artwork.widthChanged)
        assert card.isVisible()
        # Bulk selection also uses the recessed face and must carry its artwork.
        assert card.setProperty("selected", True)
        app.processEvents()
        assert card.property("activeFace") is True
        assert card.property("artworkFaceInset") == 9
        assert artwork.x() == 9
        assert card.setProperty("selected", False)
        app.processEvents()
        assert card.property("artworkFaceInset") == 9
        # Keyboard focus uses the same recessed material face as pointer hover.
        # This drives the rendered face deterministically on offscreen runners.
        card.forceActiveFocus()
        app.processEvents()
        assert card.property("activeFocus") is True
        assert card.property("activeFace") is True
        assert card.property("artworkFaceInset") == 9
        assert artwork.x() == 9
        assert artwork.width() == card.width() - 18
        assert not resized.count()
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("status", ["Stopped", "Failed", "Skipped"])
def test_interrupted_download_stays_visible_when_newer_downloads_complete(
    tmp_path, monkeypatch, status
):
    from PIL import Image

    app, bridge, engine, window = _launch(
        tmp_path,
        monkeypatch,
        [saved(tmp_path, "Just finished", "MP4")]
        + [saved(tmp_path, f"Earlier {index}", "MP4") for index in range(4)],
    )
    try:
        requested = []

        def artwork(record, size=(320, 180), role="media"):
            assert role in {"media", "run"}
            requested.append(record["title"])
            path = tmp_path / (record["title"] + ".png")
            if not path.exists():
                Image.new("RGB", (160, 90), "#7197b8").save(path)
            return path.as_uri()

        monkeypatch.setattr(bridge._artwork, "request", artwork)
        stopped = make_job(tmp_path)
        stopped.preview_info = {"title": "Old stopped run"}
        stopped.terminal_status = status
        bridge._runtime.recovered = [stopped]
        bridge.runDeckChanged.emit()
        bridge.selectHome("Forge")
        app.processEvents()
        records = bridge.runDeck["records"]
        assert records[0]["kind"] == "completed"
        assert records[-1]["kind"] == "terminal"
        assert not records[-1]["artwork"]
        deck = window.findChild(QObject, "forgeRunDeck")
        assert [
            item["kind"] for item in deck.property("allRunsRecords").toVariant()[:2]
        ] == ["terminal", "completed"]
        assert "Old stopped run" in requested
        artwork_item = next(
            item
            for item in _visual_descendants(deck)
            if item.objectName() == "runDeckArtwork_0"
        )
        assert Path(artwork_item.property("source").toLocalFile()) == (
            tmp_path / "Old stopped run.png"
        )
        assert [
            item["kind"] for item in deck.property("visibleRecords").toVariant()[:2]
        ] == ["terminal", "completed"]
        assert bridge.forgeSelection["title"] == "Just finished"
        assert bridge.forgeSelection["status"].startswith("Completed")
    finally:
        _close(bridge, engine, window)


def test_folder_navigation_keeps_columns_fixed_while_async_contents_change(
    tmp_path, monkeypatch
):
    import time

    nested = tmp_path / ("A long readable directory name " * 5).strip()
    nested.mkdir()
    record = saved(nested, "Video", "MP4")
    Path(record["vodforge_output_path"]).write_bytes(b"video")
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        window.resize(1180, 800)
        bridge.select("Library")
        bridge.navigateLibrary("folders")
        app.processEvents()
        navigation = window.findChild(QObject, "libraryFolderNavigationColumn")
        content = window.findChild(QObject, "libraryFolderContentColumn")
        inspector = window.findChild(QObject, "libraryFolderInspector")

        def geometry():
            return tuple(
                (item.x(), item.width()) for item in (navigation, content, inspector)
            )

        baseline = geometry()
        for target in (nested, tmp_path, nested):
            bridge._folder_browser.navigate(qt_main.ArchivePath.parse(str(target)))
            bridge._queue_folder_listing()
            bridge.historyChanged.emit()
            # Polled by hand because the columns are checked at every step.
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                bridge._pump()
                app.processEvents()
                assert geometry() == baseline
                if not bridge.libraryFolders["checkingFolder"]:
                    break
                pump(10)
            assert not bridge.libraryFolders["checkingFolder"]
        assert navigation.width() == 184
        browser = window.findChild(QObject, "libraryFolderBrowser")
        expected_inspector_width = min(
            680,
            max(
                350 if browser.width() + 40 < 1000 else 380,
                round(browser.width() * 0.34),
            ),
        )
        assert inspector.width() == expected_inspector_width
    finally:
        _close(bridge, engine, window)


def test_folder_scan_preserves_known_routes_until_a_verified_result(
    tmp_path, monkeypatch
):
    from yt_downloader.archive_work import ArchiveWorkResult

    nested = tmp_path / "Documents" / "Saved video"
    nested.mkdir(parents=True)
    record = saved(nested, "Video", "MP4")
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        monkeypatch.setattr(bridge, "_start_availability_scan", lambda: None)
        monkeypatch.setattr(bridge._availability_work, "poll", lambda: None)
        bridge.select("Library")
        bridge.navigateLibrary("folders")
        bridge._folder_browser.navigate(qt_main.ArchivePath.parse(str(tmp_path)))
        expected = bridge.libraryFolders["components"]
        assert expected
        bridge._queue_folder_listing()
        app.processEvents()
        assert bridge.libraryFolders["components"] == expected
        label = window.findChild(QObject, "libraryFolderEmptyLabel")
        assert not label.property("visible")
        result = ArchiveWorkResult(
            1, "folder_list", {"path": str(tmp_path), "entries": []}
        )
        monkeypatch.setattr(bridge._availability_work, "poll", lambda: result)
        bridge._pump()
        app.processEvents()
        assert not bridge.libraryFolders["checkingFolder"]
        assert bridge.libraryFolders["components"] == []
        assert label.property("visible")
        assert label.property("text") == "This folder is empty."
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("outcome", ["empty", "file", "error"])
def test_folder_loading_feedback_only_appears_for_a_slow_current_navigation(
    tmp_path, monkeypatch, outcome
):
    from yt_downloader.archive_work import ArchiveWorkResult

    nested = tmp_path / "Saved video"
    nested.mkdir()
    record = saved(nested, "Video", "MP4")
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        monkeypatch.setattr(bridge, "_start_availability_scan", lambda: None)
        monkeypatch.setattr(bridge._availability_work, "poll", lambda: None)
        bridge.select("Library")
        bridge.navigateLibrary("folders")
        app.processEvents()
        until_settled(window)
        target = nested / "Empty child"
        bridge._folder_browser.navigate(qt_main.ArchivePath.parse(str(target)))
        bridge._queue_folder_listing()
        app.processEvents()
        label = window.findChild(QObject, "libraryFolderEmptyLabel")
        watch(40, "no loading label before its delay")
        assert bridge.libraryFolders["checkingFolder"]
        assert not label.property("visible"), (
            window.findChild(QObject, "libraryFolderBrowser").property(
                "checkingFolder"
            ),
            window.findChild(QObject, "libraryFolderBrowser").property(
                "showFolderOpening"
            ),
            label.property("text"),
        )
        # Qt timers run on rendered frames, so CI may deliver the timeout later
        # than its 300 ms interval. Retain the no-flash assertion above and wait
        # boundedly for the delayed feedback's actual visible outcome.
        until(lambda: label.property("visible"), "the delayed loading label")
        assert label.property("visible")
        assert label.property("text") == "Opening folder…"

        # A second navigation must get its own delay, not inherit the first's.
        target = nested / "Next child"
        bridge._folder_browser.navigate(qt_main.ArchivePath.parse(str(target)))
        bridge._queue_folder_listing()
        app.processEvents()
        until(
            lambda: not label.property("visible"),
            "the loading label to hide for the new navigation",
        )
        watch(40, "the new navigation waits for its own delay")
        assert not label.property("visible")
        result = ArchiveWorkResult(
            2,
            "folder_list",
            {"path": str(target), "entries": [("note.txt", "file", 10)]}
            if outcome == "file"
            else {"path": str(target), "entries": []},
            error="PermissionError" if outcome == "error" else "",
        )
        monkeypatch.setattr(bridge._availability_work, "poll", lambda: result)
        bridge._pump()
        app.processEvents()
        outcome_text = (
            "This folder could not be opened."
            if outcome == "error"
            else "This folder is empty."
        )
        if outcome == "file":
            watch(330, "no label for a folder that has files")
        else:
            until(
                lambda: (
                    label.property("visible") and label.property("text") == outcome_text
                ),
                "the label to describe the folder result",
            )
        assert not bridge.libraryFolders["checkingFolder"]
        if outcome == "file":
            assert not label.property("visible")
            assert bridge.libraryFolders["components"][0]["title"] == "note.txt"
        else:
            assert label.property("visible")
            assert label.property("text") == (
                "This folder could not be opened."
                if outcome == "error"
                else "This folder is empty."
            )
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("origin", ["library_detail", "folders", "watch_group"])
@pytest.mark.parametrize("playing", [True, False])
def test_player_back_restores_origin_and_mini_close_keeps_that_route(
    tmp_path, monkeypatch, origin, playing
):
    from PySide6.QtMultimedia import QMediaPlayer

    from yt_downloader.history import history_archive_owner

    class Provider(QObject):
        # Keep provider timing independent from the navigation owner under test.
        @Property(int, constant=True)
        def playbackState(self):
            return (
                QMediaPlayer.PlayingState.value
                if playing
                else QMediaPlayer.PausedState.value
            )

        @Slot()
        def stop(self):
            pass

    record = saved(tmp_path, "Return to this item", "MP4")
    Path(record["vodforge_output_path"]).write_bytes(b"media")
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        owner = history_archive_owner(record)
        if origin == "watch_group":
            bridge.select("Watch")
            bridge.navigateWatchGroup("channel", "Creator")
            bridge.setWatchSearch("Return")
        else:
            bridge.select("Library")
            bridge.navigateLibrary("folders")
            bridge._folder_browser.navigate(qt_main.ArchivePath.parse(str(tmp_path)))
            if origin == "library_detail":
                assert bridge.openLibraryDetails(owner)
        before = (
            bridge.selection,
            bridge._library_scene_route,
            bridge._library_detail_owner,
            str(bridge._folder_browser.path),
            bridge._watch_scene_route,
            bridge._watch_group_kind,
            bridge._watch_group_key,
            bridge._watch_search,
        )
        assert bridge.openLibraryItem(0)
        app.processEvents()
        assert bridge.selection == "Watch"
        provider = Provider(window)
        window.setProperty("mediaPlayer", provider)
        scene = window.findChild(QObject, "watchPlayerScene")
        scene.closeRequested.emit()
        app.processEvents()
        assert (
            bridge.selection,
            bridge._library_scene_route,
            bridge._library_detail_owner,
            str(bridge._folder_browser.path),
            bridge._watch_scene_route,
            bridge._watch_group_kind,
            bridge._watch_group_key,
            bridge._watch_search,
        ) == before
        assert window.property("miniPlayerActive") is playing
        if playing:
            assert not bridge.playbackUrl.isEmpty()
            window.findChild(QObject, "miniPlayerClose").activated.emit()
            app.processEvents()
            assert bridge.selection == before[0]
            assert bridge._library_detail_owner == before[2]
            assert bridge._watch_scene_route == before[4]
            assert bridge._watch_search == before[7]
        assert bridge.playbackUrl.isEmpty()
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize(
    ("page", "producer", "changed"),
    [
        ("Library", "library_scene", "librarySceneChanged"),
        ("Watch", "watch_scene", "watchSceneChanged"),
    ],
)
def test_catalog_refresh_builds_once_on_screen(
    tmp_path, monkeypatch, page, producer, changed
):
    app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "First", "MP4")]
    )
    try:
        bridge.selectHome(page)
        app.processEvents()
        signal = getattr(bridge, changed)
        with patch.object(
            qt_main, producer, wraps=getattr(qt_main, producer)
        ) as builder:
            signal.emit()
            assert builder.call_count == 1
            bridge.select("Forge")
            app.processEvents()
            builder.reset_mock()
            signal.emit()
            builder.assert_not_called()
            bridge.select(page)
            app.processEvents()
            assert builder.call_count == 1
    finally:
        _close(bridge, engine, window)


def test_folder_views_share_one_projection_and_refresh_after_hidden_changes(
    tmp_path, monkeypatch
):
    calls = []
    reconcile = qt_main.Bridge._reconcile_folder_browser

    def observe(bridge):
        calls.append(bridge._library_scene_route)
        return reconcile(bridge)

    monkeypatch.setattr(qt_main.Bridge, "_reconcile_folder_browser", observe)
    app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "First", "MP4")]
    )
    try:
        browser = window.findChild(QObject, "libraryFolderBrowser")
        bridge.selectHome("Library")
        bridge.navigateLibrary("all")
        bridge.historyChanged.emit()
        app.processEvents()
        assert not browser.isVisible()
        assert not calls

        bridge.navigateLibrary("folders")
        bridge.navigateLibraryFolders("all")
        app.processEvents()
        assert browser.isVisible()
        first = browser.property("model")["components"][0]["key"]
        assert bridge.selectLibraryFolderComponent(first)
        app.processEvents()
        calls.clear()
        bridge.libraryViewChanged.emit()
        assert len(calls) == 1
        bridge.select("Activity")
        app.processEvents()
        calls.clear()
        bridge._runtime.history.append(saved(tmp_path, "Second", "MP4"))
        bridge.historyChanged.emit()
        app.processEvents()
        assert not calls

        changes = QSignalSpy(bridge.libraryViewChanged)
        bridge.select("Library")
        app.processEvents()
        model = browser.property("model")
        # Reopening consumes the hidden changes once. A folder scan can also
        # finish during processEvents and deliver a new visible update.
        assert 1 <= len(calls) <= 1 + changes.count()
        assert model["count"] == 2 and model["selectedKey"] == first
        assert browser.property("inspectorItem")["title"] == "First"
    finally:
        _close(bridge, engine, window)


def test_all_media_loads_more_by_scrolling_without_losing_selected_item(
    tmp_path, monkeypatch
):
    records = [saved(tmp_path, f"Video {index:03}", "MP4") for index in range(100)]
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        window.resize(1180, 800)
        bridge.select("Library")
        bridge.navigateLibrary("folders")
        bridge.navigateLibraryFolders("all")
        app.processEvents()
        assert len(bridge.libraryFolders["components"]) == 48
        owner = bridge.libraryFolders["components"][0]["key"]
        bridge.selectLibraryFolderComponent(owner)
        app.processEvents()
        viewport = window.findChild(QObject, "libraryFolderViewport")
        flickable = viewport.property("contentItem")
        for count in (96, 100):
            flickable.setProperty(
                "contentY", flickable.property("contentHeight") - flickable.height()
            )
            app.processEvents()
            assert len(bridge.libraryFolders["components"]) == count
            assert bridge.libraryFolders["selectedKey"] == owner
            assert bridge._folder_component(owner) is not None
        assert not any(
            item.property("label") in {"Previous", "Next"}
            for item in _visual_descendants(window.contentItem())
            if item.isVisible()
        )
    finally:
        _close(bridge, engine, window)


def test_existing_collection_choice_is_a_draft_until_apply(tmp_path, monkeypatch):
    from PySide6.QtCore import Qt

    records = [saved(tmp_path, "Lake", "MP4"), saved(tmp_path, "Trail", "MP4")]
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        window.resize(820, 584)
        bridge.selectHome("Library")
        owners = [row["owner"] for row in bridge.collectionCandidates]
        assert bridge.createCollection("Coast", [owners[0]])
        forest = "Forest " + "photography and field recordings " * 2 + "2026"
        assert bridge.createCollection(forest, [owners[1]])
        before = bridge._annotations.snapshot
        dialog = window.findChild(QObject, "libraryCollectionTargetPopup")
        apply = window.findChild(QObject, "collectionTargetApply")
        choices = window.findChild(QObject, "collectionTargetList")
        dialog.setProperty("selectedOwners", owners)
        for confirm in (False, True):
            dialog.open()
            until(lambda: dialog.property("opened"), "the collection chooser to open")
            until_settled(window)
            assert dialog.property("height") < 350 and not apply.isEnabled()
            assert dialog.property("destination") == ""
            row = next(
                candidate
                for candidate in _visual_descendants(choices)
                if candidate.property("label") == forest
            )
            point = row.mapToScene(row.boundingRect().center()).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, pos=point)
            app.processEvents()
            assert row.property("selected") and apply.isEnabled()
            caption = row.findChild(QObject, "stoneButtonCaption")
            mark = row.findChild(QObject, "outputChoiceCheck")
            assert caption.property("truncated")
            assert caption.mapToItem(row, 0, 0).x() + caption.width() <= mark.x() - 7
            assert dialog.property("visible") and bridge._annotations.snapshot == before
            if confirm:
                apply.forceActiveFocus()
                QTest.keyClick(window, Qt.Key_Return)
            else:
                QTest.keyClick(window, Qt.Key_Escape)
                assert bridge._annotations.snapshot == before
            assert not dialog.property("visible")
        assert all(
            bridge._annotations.annotation_for(owner).category == forest
            for owner in owners
        )
    finally:
        _close(bridge, engine, window)


def test_empty_library_can_clear_both_filters_and_show_matching_media(
    tmp_path, monkeypatch
):
    records = [saved(tmp_path, "Ocean", "MP4"), saved(tmp_path, "Desert", "MP4")]
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        assert bridge.createCollection(
            "Coast", [bridge.collectionCandidates[0]["owner"]]
        )
        bridge.selectHome("Library")
        bridge.setLibrarySearch("Ocean")
        bridge.setLibraryType("Audio")
        bridge.setLibraryCategory("Coast")
        app.processEvents()
        empty = window.findChild(QObject, "libraryMediaEmptyPanel")
        clear = empty.findChild(QObject, "libraryEmptyClearFilters")
        assert clear.isVisible() and not bridge.libraryScene["media"]
        clear.activated.emit()
        app.processEvents()
        assert bridge.libraryType == "All"
        assert bridge.libraryCategory == "All categories" and not bridge.librarySearch
        assert len(bridge.libraryScene["media"]) == 2 and not empty.isVisible()
        filter_button = window.findChild(QObject, "libraryFilterButton")
        bridge.setLibraryCategory("Coast")
        app.processEvents()
        assert filter_button.property("selected")
        assert "Coast" in filter_button.property("accessibilityLabel")
        filter_button.activated.emit()
        app.processEvents()
        reset = window.findChild(QObject, "libraryResetMediaFilters")
        assert reset.isVisible()
        reset.activated.emit()
        app.processEvents()
        assert not filter_button.property("selected")
        assert len(bridge.libraryScene["media"]) == 2
        bridge.navigateLibrary("channels")
        app.processEvents()
        assert not filter_button.isVisible()
        assert not window.findChild(QObject, "librarySortButton").isVisible()
    finally:
        _close(bridge, engine, window)


def test_watch_organization_category_offers_existing_and_accepts_new(
    tmp_path, monkeypatch
):
    app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "Ocean", "MP4")]
    )
    try:
        owner = bridge.collectionPicker["videos"][0]["owner"]
        assert bridge.createCollection("Travel", [owner])
        assert bridge.openAnnotationOwner(owner)
        dialog = window.findChild(QObject, "libraryAnnotationPopup")
        dialog.open()
        app.processEvents()
        window.findChild(QObject, "annotationCategoryButton").activated.emit()
        app.processEvents()
        menu = window.findChild(QObject, "annotationCategoryMenu")
        assert menu.property("visible") is True
        travel = next(
            item
            for item in _visual_descendants(menu.property("contentItem"))
            if item.property("label") == "Travel"
        )
        travel.activated.emit()
        category = window.findChild(QObject, "annotationCategoryInput")
        assert category.property("text") == "Travel"
        category.setProperty("text", "New collection")
        save = next(
            item
            for item in _visual_descendants(dialog.property("contentItem"))
            if item.property("label") == "Save"
        )
        save.activated.emit()
        assert dialog.property("visible") is False
        assert bridge._annotations.annotation_for(owner).category == "New collection"
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("width", [1025, 1600])
@pytest.mark.parametrize("depth", [0, 8])
def test_file_path_trail_is_one_line_with_reachable_hidden_parents(
    tmp_path, monkeypatch, width, depth
):
    from tests.test_qt_scene_port import visual_item

    root = tmp_path / "My saved media"
    nested = root
    for index in range(depth):
        nested /= f"Long descriptive folder name number {index}"
    nested.mkdir(parents=True)
    record = saved(nested, "Video", "MP4")
    record["vodforge_retry_job"] = {"output_dir": str(root)}
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        window.resize(width, 800)
        bridge.select("Library")
        bridge.navigateLibrary("folders")
        bridge._folder_browser.navigate(qt_main.ArchivePath.parse(str(nested)))
        bridge._queue_folder_listing()
        bridge.historyChanged.emit()
        until(
            lambda: not bridge._folder_listing_pending,
            "the folder listing to arrive",
        )
        until_settled(window)
        trail = window.findChild(QObject, "libraryFolderBreadcrumbs")
        back = window.findChild(QObject, "libraryFolderBackButton")
        assert trail.height() == 32
        assert trail.y() + trail.height() <= back.parentItem().y()
        assert trail.width() <= trail.parentItem().width()
        crumbs = bridge.libraryFolders["breadcrumbs"]
        current = visual_item(
            window.contentItem(), "libraryFolderCrumb_" + crumbs[-1]["key"]
        )
        assert current.property("selected")
        assert current.property("quiet")
        assert not current.property("interactive")
        assert current.width() >= 44
        for item in _visual_descendants(trail):
            if item.objectName().startswith("libraryFolderCrumb_") and item.isVisible():
                assert item.mapToItem(trail, 0, 0).x() >= -1
                assert item.mapToItem(trail, item.width(), 0).x() <= trail.width() + 1
        if depth:
            button = visual_item(window.contentItem(), "libraryFolderAncestorsButton")
            assert button.isVisible()
            button.activated.emit()
            popup = window.findChild(QObject, "libraryFolderAncestorsPopup")
            until(lambda: popup.property("opened"), "the parent folders menu to open")
            assert popup.property("visible")
            hidden = crumbs[1]
            ancestor = visual_item(
                window.contentItem(), "libraryFolderAncestor_" + hidden["key"]
            )
            # Popup delegates belong to the overlay's visual tree.
            if ancestor is None:
                ancestor = window.findChild(
                    QObject, "libraryFolderAncestor_" + hidden["key"]
                )
            assert ancestor is not None
            ancestor.activated.emit()
            app.processEvents()
            assert bridge.libraryFolders["path"] == hidden["key"]
            _assert_popup_closed(popup)
        else:
            assert not back.property("enabled")
            back.activated.emit()
            app.processEvents()
            assert bridge.libraryScene["route"] == "folders"
            assert bridge.libraryFolders["path"] == str(root)
            library = window.findChild(QObject, "libraryFolderLibraryButton")
            assert library.property("visible")
            library.activated.emit()
            app.processEvents()
            assert bridge.libraryScene["route"] == "home"
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize(
    "popup_name", ["libraryFolderAncestorsPopup", "allRunsPopup", "optionsMenu"]
)
def test_floating_surfaces_cast_shadow_outside_unchanged_input_bounds(
    tmp_path, monkeypatch, popup_name
):
    root = tmp_path / "Media"
    nested = root / "Channel" / "Playlist" / "Video"
    nested.mkdir(parents=True)
    record = saved(nested, "Video", "MP4")
    record["vodforge_retry_job"] = {"output_dir": str(root)}
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        window.resize(1600, 1000)
        if popup_name == "libraryFolderAncestorsPopup":
            bridge.select("Library")
            bridge.navigateLibrary("folders")
            bridge._folder_browser.navigate(qt_main.ArchivePath.parse(str(nested)))
            bridge._queue_folder_listing()
            bridge.historyChanged.emit()
        # Folder results can change navigationKey and close an open ancestor
        # menu; admit the settled route before comparing consecutive frames.
        until(
            lambda: not bridge._folder_listing_pending,
            "the folder listing to arrive",
        )
        assert not bridge._folder_listing_pending
        until(
            lambda: not bridge.libraryFolders["checkingFolder"],
            "the folder check to finish",
        )
        until_settled(window)
        popup = window.findChild(QObject, popup_name)
        opened = QSignalSpy(popup.opened)
        if popup_name == "libraryFolderAncestorsPopup":
            from tests.test_qt_scene_port import visual_item

            visual_item(
                window.contentItem(), "libraryFolderAncestorsButton"
            ).activated.emit()
        else:
            popup.open()
        assert popup.property("opened") or opened.wait(3000)
        assert popup.property("opened") and popup.property("reveal") == 1
        # The Options menu also animates its height after opening.
        size = None
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            current = (popup.property("width"), popup.property("height"))
            if current == size:
                break
            size = current
            watch(60, "the popup size holds still")
        assert popup.property("visible")
        background = popup.property("background")
        shadow = background.findChild(QObject, "popupElevationShadow")
        assert shadow is not None
        assert shadow.property("sourceSize").width() > 0
        # Compare a few shadow-on/off frame pairs: content behind the popup can
        # still change between two grabs (seen once on Ubuntu, where the flat
        # frame came out darker). A missing shadow can never darken the pixel,
        # so requiring one darker pair keeps the check meaningful.
        samples = []
        for _ in range(4):
            elevated = window.grabWindow()
            # A hidden menu's rows can complete layout during its first render.
            # Compare the input bounds in the two frames we actually sample.
            bounds = (popup.property("width"), popup.property("height"))
            assert popup.property("availableHeight") > 0
            origin = background.mapToItem(window.contentItem(), 0, 0)
            x = round(origin.x() + background.width() + 6)
            y = round(origin.y() + background.height() / 2)
            assert 0 <= x < elevated.width() and 0 <= y < elevated.height()
            shadow.setProperty("visible", False)
            until_settled(window)
            flat = window.grabWindow()
            assert popup.property("visible")
            assert bounds == (popup.property("width"), popup.property("height"))
            shadow.setProperty("visible", True)
            samples.append(
                (
                    elevated.pixelColor(x, y).lightness(),
                    flat.pixelColor(x, y).lightness(),
                )
            )
            if samples[-1][0] < samples[-1][1]:
                break
            until_settled(window)
        assert any(on < off for on, off in samples), samples
        popup.close()
        app.processEvents()
        _assert_popup_closed(popup)
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("menu", ["format", "options", "run", "active", "folders"])
def test_popup_trigger_click_closes_without_reopening(tmp_path, monkeypatch, menu):
    from PySide6.QtCore import QPoint, Qt

    from tests.test_qt_scene_port import visual_item

    root = tmp_path / "Media"
    nested = root / "Channel" / "Playlist" / "Video"
    nested.mkdir(parents=True)
    record = saved(nested, "Video", "MP4")
    record["vodforge_retry_job"] = {"output_dir": str(root)}
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        window.resize(1600, 1000)
        if menu == "active":
            bridge._runtime.active_job = make_job(root)
            bridge.historyChanged.emit()
        if menu == "folders":
            bridge.select("Library")
            bridge.navigateLibrary("folders")
            bridge._folder_browser.navigate(qt_main.ArchivePath.parse(str(nested)))
            bridge._queue_folder_listing()
            bridge.historyChanged.emit()
            until(
                lambda: not bridge._folder_listing_pending,
                "the folder listing to arrive",
            )
            until(
                lambda: not bridge.libraryFolders["checkingFolder"],
                "the folder check to finish",
            )
        until_settled(window)
        trigger_name, popup_name = {
            "format": ("forgeUrlField", "forgeFormatPopup"),
            "options": ("forgeOptionsButton", "optionsMenu"),
            "run": ("runDeckAction_0", "runActionsPopup"),
            "active": ("runDeckAction_0", "runActionsPopup"),
            "allruns": ("allRunsButton", "allRunsPopup"),
            "folders": ("libraryFolderAncestorsButton", "libraryFolderAncestorsPopup"),
        }[menu]
        trigger = visual_item(window.contentItem(), trigger_name)
        if menu == "format":
            trigger = next(
                item
                for item in _visual_descendants(trigger)
                if item.property("label") == "MP4  ▾"
            )
        popup = window.findChild(QObject, popup_name)
        point = trigger.mapToItem(
            window.contentItem(), trigger.width() / 2, trigger.height() / 2
        )
        position = QPoint(round(point.x()), round(point.y()))
        QTest.mouseMove(window, position)
        until_settled(window)
        states = (
            (False, True, False, True, False)
            if menu == "allruns"
            else (True, False, True, False)
        )
        for click, expected in enumerate(states):
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
            if expected:
                until(
                    lambda: popup.property("opened"),
                    f"the popup to open on click {click + 1}",
                )
            else:
                # Closing clears opened before the 180ms liquid exit finishes.
                until(
                    lambda: not popup.property("opened"),
                    f"the popup to begin closing on click {click + 1}",
                )
                assert not popup.property("opened"), "trigger did not begin closing"
                until(
                    lambda: not popup.property("visible"),
                    "the popup to finish closing",
                )
            # A trigger reopen must still fail the final state, not be hidden
            # by disabling the product transition for this interaction test.
            watch(250, "the popup keeps the state the click gave it")
            assert popup.property("visible") is expected, (
                click,
                expected,
                position,
                trigger.isVisible(),
                trigger.property("hovered"),
                popup.property("dismissedByTriggerPress"),
            )
            if menu == "active":
                assert (
                    bridge._run_menu_admitted_job is bridge._runtime.active_job
                ) is expected
        # Dismissal elsewhere must allow a new trigger click, rather than leave
        # behind a consumed-click flag from an unrelated outside press.
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
        until(lambda: popup.property("opened"), "the popup to open again")
        assert popup.property("visible")
        QTest.keyClick(window, Qt.Key.Key_Escape)
        until(lambda: not popup.property("opened"), "Escape to begin closing it")
        _assert_popup_closed(popup)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
        until(lambda: popup.property("opened"), "the popup to open after Escape")
        assert popup.property("visible")
        # Model a real outside-click trajectory. Synthetic clicks can teleport
        # without sending the hover exit that precedes a physical press.
        QTest.mouseMove(window, QPoint(2, 2))
        until_settled(window)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
        until(
            lambda: not popup.property("opened"),
            "the outside click to begin closing it",
        )
        _assert_popup_closed(popup)
        QTest.mouseMove(window, position)
        if menu != "allruns":
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
        until(
            lambda: popup.property("visible"),
            "the popup to open after an outside dismissal",
        )
        assert popup.property("visible")
    finally:
        _close(bridge, engine, window)


def test_explicit_popup_close_does_not_consume_the_next_pointer_activation(
    tmp_path, monkeypatch
):
    from PySide6.QtCore import QPoint, Qt

    from tests.test_qt_scene_port import visual_item

    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        until_settled(window)
        trigger = visual_item(window.contentItem(), "forgeOptionsButton")
        popup = window.findChild(QObject, "optionsMenu")
        point = trigger.mapToItem(
            window.contentItem(), trigger.width() / 2, trigger.height() / 2
        )
        position = QPoint(round(point.x()), round(point.y()))
        QTest.mouseMove(window, position)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
        until(lambda: popup.property("opened"), "the Options menu to open")
        until_settled(window)
        assert popup.property("visible")
        # Hold a press across explicit activation, independently of Qt's
        # outside-press dismissal. Both close origins must remain distinct.
        popup.setProperty("closePolicy", 0)
        popup.setProperty("modal", False)
        popup.setProperty("x", 0)
        popup.setProperty("y", window.height() - popup.property("height"))
        QTest.mouseMove(window, QPoint(2, 2))
        QTest.mouseMove(window, position)
        until(lambda: trigger.property("hovered"), "the trigger to show hover")
        QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=position)
        assert bridge.isPointerPressed() and trigger.property("hovered")
        trigger.activated.emit()
        app.processEvents()
        _assert_popup_closed(popup)
        assert not popup.property("dismissedByTriggerPress")
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
        QTest.mouseMove(window, position)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
        until(lambda: popup.property("visible"), "the Options menu to open again")
        assert popup.property("visible")
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("inside", [False, True])
def test_popup_dismissal_binds_actual_press_despite_stale_hover(
    tmp_path, monkeypatch, inside
):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtQuick import QQuickItem

    class StaleHoverItem(QQuickItem):
        @Property(bool, constant=True)
        def hovered(self):
            return True

    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    trigger = StaleHoverItem(window.contentItem())
    trigger.setX(100)
    trigger.setY(100)
    trigger.setWidth(40)
    trigger.setHeight(40)
    try:
        popup = window.findChild(QObject, "optionsMenu")
        popup.setProperty("modal", False)
        popup.setProperty("closePolicy", 0)
        popup.setProperty("triggerItem", trigger)
        popup.open()
        app.processEvents()
        position = QPoint(120, 120) if inside else QPoint(2, 2)
        QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=position)
        assert bridge.isPointerPressOnItem(trigger) is inside
        # Model Qt's dismissal while hover still describes the earlier pointer.
        popup.close()
        app.processEvents()
        assert popup.property("dismissedByTriggerPress") is inside
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=position)
        app.processEvents()
        assert not popup.property("dismissedByTriggerPress")
    finally:
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
        trigger.setParentItem(None)
        trigger.deleteLater()
        _close(bridge, engine, window)


@pytest.mark.parametrize("diagnostics", [False, True])
def test_support_consent_is_visible_and_form_fits_its_contents(
    tmp_path, monkeypatch, diagnostics
):
    from PySide6.QtCore import QPoint, Qt

    from yt_downloader.support_diagnostics import FailureContext

    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.resize(1600, 1000)
        if diagnostics:
            bridge._latest_failure = FailureContext("Bounded sanitized diagnostic")
        assert bridge.openSupport("feedback")
        popup = window.findChild(QObject, "supportPopup")
        until(lambda: popup.property("opened"), "the support form to open")
        until_settled(window)
        consent = window.findChild(QObject, "supportDiagnosticsConsent")
        body = window.findChild(QObject, "supportBody")
        fields = window.findChild(QObject, "supportFields")
        assert consent.property("visible")
        assert consent.property("enabled") is diagnostics
        assert consent.property("checkable")
        assert not consent.property("checked")
        assert consent.property("background") is None
        reply = window.findChild(QObject, "supportReplyConsent")
        assert reply.property("background") is None
        assert not reply.property("checked")
        reply.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        assert popup.property("reply")
        QTest.keyClick(window, Qt.Key.Key_Space)
        assert not popup.property("reply")
        assert body.height() <= fields.height() + 1
        if diagnostics:
            point = consent.mapToItem(
                window.contentItem(), consent.width() / 2, consent.height() / 2
            )
            position = QPoint(round(point.x()), round(point.y()))
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
            assert popup.property("includeDiagnostics")
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
            assert not popup.property("includeDiagnostics")
        assert not bridge.supportBusy
    finally:
        _close(bridge, engine, window)


def test_social_utility_opens_only_the_public_account(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(
        qt_main.QDesktopServices,
        "openUrl",
        lambda url: opened.append(url.toString()) or True,
    )
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        button = window.findChild(QObject, "headerXButton")
        assert button.property("visible")
        assert button.property("accessibilityLabel") == "VODForge on X"
        assert button.property("quiet")
        button.activated.emit()
        app.processEvents()
        assert opened == ["https://x.com/VODForge"]
    finally:
        _close(bridge, engine, window)
