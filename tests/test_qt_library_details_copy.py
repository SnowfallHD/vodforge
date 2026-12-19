"""Annotation copy wiring and tag mutation feedback in an offscreen scene."""

import time

import pytest
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QMetaObject,
    QObject,
    QPointF,
    QRectF,
    Qt,
)
from PySide6.QtTest import QTest

from tests.qt_waits import TIMEOUT_SECONDS, pump, until, until_settled
from tests.test_qt_library_window_model import cards, visual_descendants
from tests.test_qt_scene_port import qt_app, saved, visual_item
from yt_downloader.qt_quick import main


@pytest.fixture
def detail(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = main.Bridge(None)
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = main.SHOWCASE_ID
    bridge._runtime.history = [saved(tmp_path, "Saved", "MP4")]
    bridge.select("Library")
    bridge.navigateLibrary("all")
    owner = bridge.libraryScene["media"][0]["owner"]
    assert bridge.openLibraryDetails(owner)
    engine = main.create_engine(bridge)
    window = engine.rootObjects()[0]
    window.resize(1400, 1000)
    window.show()
    window.requestActivate()
    until_settled(window)
    for _ in range(3):
        app.processEvents()
    yield app, bridge, owner, engine, window
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    bridge.close()


def test_distinct_copy_controls_use_annotations_and_displayed_note_without_save(
    detail, monkeypatch
):
    app, bridge, owner, _engine, window = detail
    tags = window.findChild(QObject, "libraryCopyTagsButton")
    note = window.findChild(QObject, "libraryCopyNoteButton")
    editor = window.findChild(QObject, "libraryNoteInput")
    clipboard = app.clipboard()
    clipboard.setText("sentinel")
    assert tags.property("label") == note.property("label") == "⧉"
    assert tags.width() == note.width() == 36
    assert not tags.property("enabled")
    assert not note.property("enabled")
    assert not bridge.copyLibraryText(owner, "tags")
    assert clipboard.text() == "sentinel"
    assert bridge.editLibraryTag(owner, "first", False)
    assert bridge.editLibraryTag(owner, "second", False)
    editor.setProperty("text", "Saved note")
    assert bridge.saveLibraryNote(owner, "Saved note")
    for _ in range(3):
        app.processEvents()
    assert tags.property("enabled") and note.property("enabled")
    assert "tags" in tags.property("accessibilityLabel")
    assert "note" in note.property("accessibilityLabel")
    assert QMetaObject.invokeMethod(tags, "activated")
    assert clipboard.text() == "first, second"
    assert tags.property("label") == "⧉"
    assert tags.property("copied") and tags.property("emphasized")
    assert bridge.status == "Copied tags."
    editor.setProperty("text", "Unsaved note\nwith lines")
    snapshot = bridge._annotations.snapshot
    raw_history = [dict(row) for row in bridge._runtime.history]
    events = []
    monkeypatch.setattr(
        bridge, "_record_update_feature", lambda *args: events.append(args)
    )
    assert QMetaObject.invokeMethod(note, "activated")
    assert clipboard.text() == "Unsaved note\nwith lines"
    assert note.property("label") == "⧉"
    assert note.property("copied") and note.property("emphasized")
    assert bridge.status == "Copied note."
    assert bridge._annotations.snapshot == snapshot
    assert bridge._runtime.history == raw_history
    assert events == [("library", "personal_note_copied")]
    assert bridge.libraryDetail["note"] == "Saved note"
    assert not bridge.copyLibraryText("stale-owner", "note", "wrong")
    assert not bridge.copyLibraryText(owner, "tags", "wrong")
    assert clipboard.text() == "Unsaved note\nwith lines"
    editor.setProperty("text", "")
    app.processEvents()
    assert not note.property("enabled")
    assert bridge.editLibraryTag(owner, "first", True)
    assert bridge.editLibraryTag(owner, "second", True)
    app.processEvents()
    assert not tags.property("enabled")


def test_existing_and_new_copy_controls_share_emblem_and_dispatch(detail):
    app, bridge, owner, _engine, window = detail
    controls = [
        item
        for item in visual_descendants(window.contentItem())
        if "CopyButton" in item.metaObject().className()
    ]
    assert len(controls) >= 5
    assert {item.property("field") for item in controls} >= {
        "description",
        "tags",
        "note",
    }
    for item in controls:
        assert item.property("label") == "⧉"
        assert item.width() <= 36
    assert bridge.saveLibraryDescription(owner, "Current shared description")
    app.processEvents()
    description = next(
        item for item in controls if item.property("field") == "description"
    )
    assert QMetaObject.invokeMethod(description, "activated")
    assert app.clipboard().text() == "Current shared description"
    assert description.property("copied")
    assert description.property("label") == "⧉"
    fact = next(
        item for item in controls if item.property("factLabel") == "Saved Location"
    )
    assert QMetaObject.invokeMethod(fact, "activated")
    assert fact.property("copied")
    assert app.clipboard().text() == bridge._runtime.history[0]["vodforge_output_dir"]


def test_tag_bursts_retain_unrelated_chips_and_preserve_real_press_feedback(detail):
    app, bridge, owner, engine, window = detail
    repeater = window.findChild(QObject, "libraryTagRepeater")
    for tag in ["first", "middle", "last"]:
        assert bridge.editLibraryTag(owner, tag, False)
    for _ in range(3):
        app.processEvents()
    before = cards(engine, repeater)
    for index in range(12):
        assert bridge.editLibraryTag(owner, f"tag{index}", False)
        for _ in range(3):
            app.processEvents()
        after = cards(engine, repeater)
        assert all(after[tag] == before[tag] for tag in before)
    for tag in ["first", "middle", *[f"tag{i}" for i in range(12)]]:
        last = cards(engine, repeater)["user:last"]
        assert bridge.editLibraryTag(owner, tag, True)
        for _ in range(3):
            app.processEvents()
        assert cards(engine, repeater)["user:last"] == last
    chip = next(
        item
        for item in visual_descendants(window.contentItem())
        if item.objectName() == "libraryTagChip" and item.isVisible()
    )
    viewport = window.findChild(QObject, "libraryDetailViewport")
    flickable = viewport.property("contentItem")
    relative_y = chip.mapToItem(viewport, 0, 0).y()
    flickable.setProperty(
        "contentY",
        max(
            0,
            min(
                flickable.property("contentHeight") - viewport.height(),
                flickable.property("contentY") + relative_y - viewport.height() / 2,
            ),
        ),
    )
    for _ in range(3):
        app.processEvents()
    point = chip.mapToScene(QPointF(chip.width() / 2, chip.height() / 2)).toPoint()
    QTest.mouseMove(window, QPointF(2, 2).toPoint())
    until_settled(window)
    QTest.mouseMove(window, point)
    until(lambda: chip.property("hovered"), "the tag chip to show hover")
    app.processEvents()
    assert chip.property("hovered")
    assert chip.property("emphasized")  # Flat accent hover remains visible.
    assert not chip.property("activeFace")
    face = next(
        item
        for item in chip.childItems()
        if item.property("presentationRole") == "control"
    )
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, point)
    app.processEvents()
    assert "/pressed/" in face.property("source").toString()
    # Release away from the chip must retire press without deleting the tag.
    away = QPointF(window.width() - 5, window.height() - 5).toPoint()
    QTest.mouseMove(window, away)
    until_settled(window)
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, away)
    for _ in range(3):
        app.processEvents()
    assert bridge.libraryDetail["tags"] == ["last"]
    assert not chip.property("hovered")
    assert "/pressed/" not in face.property("source").toString()
    assert not window.grabWindow().isNull()


def fact_item(window, name):
    return next(
        (
            item
            for item in visual_descendants(window.contentItem())
            if item.objectName() == name
        ),
        None,
    )


def test_unrecorded_facts_collapse_until_requested_and_recorded_facts_stay(detail):
    app, bridge, _owner, _engine, window = detail
    output = bridge.libraryDetail["output"]
    unrecorded = [row["label"] for row in output if row["value"] == "Not recorded"]
    recorded = [row["label"] for row in output if row["value"] != "Not recorded"]
    assert unrecorded and recorded  # The fixture exercises both kinds of fact.
    for label in recorded:
        assert fact_item(window, f"libraryFactRow_output_{label}") is not None
    for label in unrecorded:
        assert fact_item(window, f"libraryFactRow_output_{label}") is None
    toggle = fact_item(window, "libraryUnrecordedToggle_output")
    noun = "field" if len(unrecorded) == 1 else "fields"
    assert toggle.property("visible")
    assert toggle.property("label") == f"Show {len(unrecorded)} unrecorded {noun}"
    toggle.activated.emit()
    for _ in range(5):
        app.processEvents()
    # Nothing is removed from the record: every fact is one activation away.
    for label in recorded + unrecorded:
        row = fact_item(window, f"libraryFactRow_output_{label}")
        assert row is not None and row.property("visible")
    toggle = fact_item(window, "libraryUnrecordedToggle_output")
    assert toggle.property("label") == "Hide unrecorded fields"
    toggle.activated.emit()
    for _ in range(5):
        app.processEvents()
    assert fact_item(window, f"libraryFactRow_output_{unrecorded[0]}") is None


@pytest.mark.parametrize("width", [820, 1400])
@pytest.mark.parametrize("wrapped", [False, True])
def test_fact_copy_targets_do_not_add_row_gaps_or_clip_wrapped_values(
    detail, monkeypatch, width, wrapped, tmp_path
):
    app, bridge, _owner, _engine, window = detail
    projection = bridge.libraryDetail
    if wrapped:
        projection["source"] = [
            dict(row, value="https://example.test/" + "part/" * 60)
            if row["label"] == "Source URL"
            else row
            for row in projection["source"]
        ]
        projection["output"] = [
            dict(row, value="/tmp/" + "folder/" * 60)
            if row["label"] == "Saved Location"
            else row
            for row in projection["output"]
        ]
    monkeypatch.setattr(bridge, "_library_detail_projection", lambda *_: projection)
    bridge.historyChanged.emit()
    window.resize(width, 1000)
    for _ in range(5):
        app.processEvents()
    # Unrecorded facts are collapsed by default; this contract covers the full table.
    fact_item(window, "libraryUnrecordedToggle_output").activated.emit()
    for _ in range(5):
        app.processEvents()
    for section, label, next_label in [
        ("source", "Source URL", "Original Title"),
        ("output", "Saved Location", "Frame rate"),
    ]:
        row = next(
            item
            for item in visual_descendants(window.contentItem())
            if item.objectName() == f"libraryFactRow_{section}_{label}"
        )
        following = next(
            item
            for item in visual_descendants(window.contentItem())
            if item.objectName() == f"libraryFactRow_{section}_{next_label}"
        )
        texts = [item for item in row.childItems() if item.property("text") is not None]
        assert row.height() == max(
            30, *(item.property("implicitHeight") for item in texts)
        )
        assert abs(following.y() - row.y() - row.height()) < 0.1
        button = next(
            item for item in row.childItems() if item.property("factLabel") == label
        )
        assert button.height() == 30  # Existing copy target remains usable.
        assert abs(button.y() - (row.height() - 30) / 2) < 0.1
        panel_column = row.parentItem()
        target_point = button.mapToItem(panel_column, 0, 0)
        target = QRectF(target_point, button.size())
        assert button.y() >= 0 and button.y() + button.height() <= row.height()
        for neighbor in panel_column.childItems():
            if neighbor is row or not neighbor.objectName().startswith(
                "libraryFactRow_"
            ):
                continue
            assert not target.intersects(QRectF(neighbor.position(), neighbor.size()))
        # Actual offscreen hit delivery at both target edges proves that the
        # copy action isn't limited to the smaller label/value row rectangle.
        viewport = window.findChild(QObject, "libraryDetailViewport")
        flickable = viewport.property("contentItem")
        relative_y = button.mapToItem(viewport, 0, 0).y()
        flickable.setProperty(
            "contentY",
            max(
                0,
                min(
                    flickable.property("contentHeight") - viewport.height(),
                    flickable.property("contentY") + relative_y - viewport.height() / 2,
                ),
            ),
        )
        for _ in range(3):
            app.processEvents()
        for y in [2, 28]:
            app.clipboard().setText("sentinel")
            point = button.mapToScene(QPointF(button.width() / 2, y)).toPoint()
            QTest.mouseMove(window, QPointF(2, 2).toPoint())
            until_settled(window)
            QTest.mouseMove(window, point)
            until_settled(window)
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
            # No assertion here: a miss is reported below with a screenshot.
            deadline = time.monotonic() + TIMEOUT_SECONDS
            while app.clipboard().text() == "sentinel" and time.monotonic() < deadline:
                pump()
            app.processEvents()
            if app.clipboard().text() == "sentinel":
                window.grabWindow().save(str(tmp_path / "hit-failure.png"))
            assert app.clipboard().text() != "sentinel", (
                str(tmp_path / "hit-failure.png"),
                button.property("hovered"),
                bridge.status,
                section,
                wrapped,
                width,
                y,
                point,
                button.isVisible(),
                button.mapToItem(viewport, 0, 0),
            )
        if wrapped:
            assert row.height() > 30
    assert not window.grabWindow().isNull()


def test_original_tags_are_read_only_and_personal_removal_preserves_source(detail):
    app, bridge, owner, _engine, window = detail
    original = ["Science", "Shared", "Science"]
    row = {
        **bridge._runtime.history[0],
        "tags": list(original),
        "description": "Original source description",
    }
    bridge._runtime.history = [row]
    bridge.historyChanged.emit()
    assert bridge.editLibraryTag(owner, "Shared", False)
    assert bridge.editLibraryTag(owner, "Personal", False)
    for _ in range(4):
        app.processEvents()
    assert bridge.libraryDetail["sourceTags"] == ["Science", "Shared"]
    assert bridge.libraryDetail["userTags"] == ["Shared", "Personal"]
    assert bridge.copyLibraryText(owner, "tags")
    assert app.clipboard().text() == "Science, Shared, Personal"
    assert bridge.copyLibraryText(owner, "source_tags")
    assert app.clipboard().text() == "Science, Shared"
    chip = next(
        item
        for item in visual_descendants(window.contentItem())
        if item.objectName() == "libraryTagChip"
        and "read-only" in str(item.property("accessibilityLabel"))
    )
    before = bridge._annotations.snapshot
    assert not chip.property("interactive") and not chip.activeFocusOnTab()
    assert QMetaObject.invokeMethod(chip, "activated")
    app.processEvents()
    assert bridge._annotations.snapshot == before
    assert bridge.editLibraryTag(owner, "Shared", True)
    assert bridge.libraryDetail["tags"] == ["Science", "Shared", "Personal"]
    assert (
        row["tags"] == original and row["description"] == "Original source description"
    )
    assert bridge.libraryDetail["note"] == ""
    assert bridge.openAnnotationOwner(owner)
    assert bridge.annotationValues["sourceTags"] == ["Science", "Shared"]
    assert bridge.annotationValues["tags"] == "Personal"
    popup = window.findChild(QObject, "libraryAnnotationPopup")
    popup.open()
    app.processEvents()
    source_tags = popup.findChild(QObject, "annotationSourceTags")
    assert source_tags.property("readOnly") and source_tags.property("selectByMouse")
    assert source_tags.property("text") == "Science, Shared"
    assert bridge.saveAnnotation("A personal note", "Personal", "")
    assert row["tags"] == original
    assert bridge.libraryDetail["sourceTags"] == ["Science", "Shared"]
    assert bridge.libraryDetail["note"] == "A personal note"


@pytest.fixture
def chapter_details(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from tests.test_qt_interaction_invariants import _close, _launch
    from yt_downloader.history import sanitize_chapters

    record = saved(tmp_path, "Chapter fixture", "MP4")
    record.update(
        chapters=[
            {
                "start_time": 3661 if n == 11 else n * 86,
                "end_time": (3661 if n == 11 else n * 86) + 85,
                "title": f"Chapter {n}",
            }
            for n in range(12)
        ],
        tags=["Original", "Source tag"],
        vodforge_user_tags=["Personal"],
        vodforge_user_note="A private note.",
    )
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    from PySide6.QtCore import QUrl

    from yt_downloader.history import history_archive_owner, history_output_path

    owner = history_archive_owner(record)
    assert bridge.openLibraryDetails(owner)
    assert bridge.editLibraryTag(owner, "Personal", False)
    assert bridge.saveLibraryNote(owner, "A private note.")
    bridge._playback_record = record
    bridge._playback_path = history_output_path(record)
    bridge._playback_url = QUrl.fromLocalFile(str(bridge._playback_path))
    bridge._playback_chapters = sanitize_chapters(record["chapters"])
    bridge.select("Watch")
    scene = window.findChild(QObject, "watchPlayerScene")
    scene.setProperty("visible", True)
    scene.setProperty("player", None)
    bridge.playerSceneChanged.emit()
    bridge.playbackUrlChanged.emit()
    seeks = []
    bridge._playback_binding = SimpleNamespace(
        manual_seek=lambda snapshot: seeks.append(snapshot.position)
    )
    until_settled(window)
    try:
        yield app, bridge, window, scene, record, seeks
    finally:
        bridge._playback_binding = None
        _close(bridge, engine, window)


@pytest.mark.parametrize("size", [(1100, 740), (820, 560)])
def test_chapters_follow_recent_rail_and_horizontal_overflow_preserves_seek_copy(
    chapter_details, size
):
    app, bridge, window, scene, _record, seeks = chapter_details
    window.resize(*size)
    until(
        lambda: (window.width(), window.height()) == size,
        "the window to take its new size",
    )
    until_settled(window)
    chapters = scene.findChild(QObject, "watchChapters")
    recent = scene.findChild(QObject, "playerRecentRail")
    assert chapters.y() >= recent.y() + recent.height()
    rail = scene.findChild(QObject, "playerChapterRail")
    cards = [visual_item(scene, "playerChapterCard_" + str(n)) for n in range(12)]
    assert all(card.y() == cards[0].y() for card in cards)
    assert cards[1].x() >= cards[0].x() + cards[0].width()
    flick = rail.property("contentItem")
    assert flick.property("contentWidth") > flick.width()
    flick.setProperty("contentX", flick.property("contentWidth") - flick.width())
    app.processEvents()
    assert cards[-1].mapToItem(flick, 0, 0).x() < flick.width()
    copy = scene.findChild(QObject, "playerCopyChaptersButton")
    assert len(scene.findChildren(QObject, "playerCopyChaptersButton")) == 1
    before = [dict(row) for row in bridge._runtime.history]
    assert QMetaObject.invokeMethod(copy, "activated")
    assert app.clipboard().text().splitlines() == [
        (
            "1:01:01 Chapter 11"
            if n == 11
            else f"{n * 86 // 60}:{n * 86 % 60:02d} Chapter {n}"
        )
        for n in range(12)
    ]
    assert copy.property("copied") and bridge.status == "Copied chapters."
    assert seeks == [] and before == bridge._runtime.history
    assert not bridge.copyPlayerChapters("stale-owner")
    assert QMetaObject.invokeMethod(
        visual_item(scene, "playerChapterSeek_11"), "activated"
    )
    assert seeks == [3661]
    bridge._playback_record = None
    assert not bridge.copyPlayerChapters(scene.property("displayedOwner"))


def test_player_personal_groups_and_selected_chapter_text_do_not_seek(chapter_details):
    from PySide6.QtGui import QKeySequence

    app, _bridge, window, scene, record, seeks = chapter_details
    values = [
        visual_item(scene, "playerPersonalValue_" + label)
        for label in ("Source tags", "Your tags", "Your note")
    ]
    assert [v.property("text") for v in values] == [
        "Original, Source tag",
        "Personal",
        "A private note.",
    ]
    assert all(v.property("readOnly") and v.property("selectByMouse") for v in values)
    groups = [
        visual_item(scene, "playerPersonalGroup_" + label)
        for label in ("Source tags", "Your tags", "Your note")
    ]
    assert groups[0].y() + groups[0].height() <= groups[1].y()
    text = visual_item(scene, "playerChapterText_0")
    text.forceActiveFocus()
    text.selectAll()
    QTest.keySequence(window, QKeySequence(QKeySequence.StandardKey.Copy))
    assert app.clipboard().text() == "0:00  Chapter 0"
    assert seeks == [] and record["tags"] == ["Original", "Source tag"]


def test_compact_detail_actions_and_draft_survive_organize_cancel(detail):
    app, bridge, owner, _, window = detail
    window.resize(820, 584)
    until_settled(window)
    viewport = window.findChild(QObject, "libraryDetailViewport")
    actions = [
        window.findChild(QObject, "libraryDetail" + name)
        for name in ("Play", "Organize", "Folder", "More")
    ]
    for button in actions:
        assert button.isVisible() and not button.property("flat")
        assert viewport.boundingRect().contains(
            button.mapRectToItem(viewport, button.boundingRect())
        )
    assert len({item.mapToScene(QPointF()).y() for item in actions}) == 1
    metadata = window.findChild(QObject, "libraryDetailMetadata")
    popup = window.findChild(QObject, "libraryAnnotationPopup")
    for item in [metadata, actions[1]]:
        center = item.mapToScene(item.boundingRect().center()).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, pos=center)
        assert popup.property("visible") is (item is actions[1])
    popup.close()
    inline = window.findChild(QObject, "libraryNoteInput")
    editor = window.findChild(QObject, "annotationNoteInput")
    inline.setProperty("text", "A draft on this item")
    actions[1].forceActiveFocus()
    QTest.keyClick(window, Qt.Key_Space)
    assert editor.property("text") == "A draft on this item"
    editor.setProperty("text", "Discard this edit")
    QTest.keyClick(window, Qt.Key_Escape)
    app.processEvents()
    assert not popup.property("visible")
    assert inline.property("text") == "A draft on this item"
    assert bridge.libraryDetail["note"] == ""
    page = window.findChild(QObject, "libraryBrowseScene")
    assert page.noteForEdit(owner, "Changed on disk") == "Changed on disk"
    assert page.noteForEdit("other", "") == ""


def test_organize_refuses_a_note_that_would_be_cut_short(detail):
    from yt_downloader.library_annotations import MAX_NOTE_CHARS

    _, bridge, owner, _, _ = detail
    assert bridge.openAnnotationOwner(owner)
    assert bridge.saveAnnotation("Keep this", "trail", "Study")
    assert bridge.openAnnotationOwner(owner)
    assert not bridge.saveAnnotation("A" * (MAX_NOTE_CHARS + 1), "new tag", "Other")
    assert "10,000" in bridge.status and "note" in bridge.status
    assert bridge.openAnnotationOwner(owner)
    assert bridge.annotationValues["note"] == "Keep this"
    assert bridge.annotationValues["category"] == "Study"


def test_organize_protects_unsaved_edits_and_only_shows_its_own_error(detail):
    from yt_downloader.library_annotations import MAX_NOTE_CHARS

    app, bridge, owner, _, window = detail
    window.resize(820, 584)
    assert bridge.openAnnotationOwner(owner)
    assert bridge.saveAnnotation("Remember", "coast", "Travel")
    assert bridge.openAnnotationOwner(owner)
    popup = window.findChild(QObject, "libraryAnnotationPopup")
    popup.open()
    until(lambda: popup.property("opened"), "the Organize dialog to open")
    until_settled(window)
    note = popup.findChild(QObject, "annotationNoteInput")
    save = popup.findChild(QObject, "annotationSave")
    error = popup.findChild(QObject, "annotationError")
    assert popup.findChild(QObject, "annotationTitle").property("text") == "Saved"
    assert not error.isVisible() and not popup.property("edited")
    note.setProperty("text", "Updated")
    QTest.mouseClick(window, Qt.LeftButton, pos=QPointF(26, 265).toPoint())
    assert popup.property("visible") and popup.property("edited")
    note.setProperty("text", "x" * (MAX_NOTE_CHARS + 1))
    save.activated.emit()
    app.processEvents()
    assert popup.property("visible") and error.isVisible()
    assert "10,000" in error.property("text") and save.isVisible()
    assert bridge.libraryDetail["note"] == "Remember"
    note.setProperty("text", "Updated")
    save.activated.emit()
    assert not popup.property("visible")
    assert bridge.openAnnotationOwner(owner)
    popup.open()
    app.processEvents()
    assert not error.isVisible() and note.property("text") == "Updated"


@pytest.mark.parametrize("modal", [False, True], ids=["details", "organize"])
def test_long_private_note_scrolls_with_the_caret_and_reopens_intact(detail, modal):
    app, bridge, owner, _, window = detail
    if modal:
        window.resize(820, 584)
        assert bridge.openAnnotationOwner(owner)
        popup = window.findChild(QObject, "libraryAnnotationPopup")
        popup.open()
        until(lambda: popup.property("opened"), "the Organize dialog to open")
    until_settled(window)
    editor = window.findChild(
        QObject, "annotationNoteInput" if modal else "libraryNoteInput"
    )
    assert editor is not None
    editor.forceActiveFocus()
    body = "A walk past the waterfall, under the trees.\n" * 31 + "<last>"
    editor.setProperty("text", body)
    editor.setProperty("cursorPosition", len(body))
    QTest.keyClick(window, Qt.Key.Key_Exclam)
    expected = body + "!"
    until(lambda: editor.property("text") == expected, "the typed character")
    until_settled(window)
    assert editor.property("text") == expected
    viewport = editor.parentItem().parentItem()
    rect = editor.property("cursorRectangle")
    top = editor.mapToItem(viewport, rect.topLeft()).y()
    assert 0 <= top and top + rect.height() <= viewport.height() + 1
    if modal:
        assert bridge.saveAnnotation(editor.property("text"), "", "")
        popup.close()
    else:
        assert bridge.saveLibraryNote(owner, editor.property("text"))
    assert bridge.openAnnotationOwner(owner)
    app.processEvents()
    assert bridge.annotationValues["note"] == expected


def test_detail_follows_saved_note_but_keeps_draft_when_tags_change(detail):
    app, bridge, owner, _, window = detail
    editor = window.findChild(QObject, "libraryNoteInput")
    assert bridge.openAnnotationOwner(owner)
    assert bridge.saveAnnotation("In Organize", "", "")
    app.processEvents()
    assert editor.property("text") == "In Organize"
    editor.forceActiveFocus()
    editor.setProperty("cursorPosition", len("In Organize"))
    QTest.keyClick(window, Qt.Key.Key_Exclam)
    assert bridge.editLibraryTag(owner, "trail", False)
    app.processEvents()
    assert editor.property("text") == "In Organize!"
    assert bridge.libraryDetail["note"] == "In Organize"


def test_cancel_organize_discards_an_explicit_category_selection(detail, tmp_path):
    app, bridge, owner, _, window = detail
    bridge._runtime.history.append(saved(tmp_path, "Second", "MP3"))
    bridge.historyChanged.emit()
    second = next(
        item["owner"]
        for item in bridge.collectionPicker["videos"]
        if item["owner"] != owner
    )
    assert bridge.createCollection("B", [second])
    assert bridge.openAnnotationOwner(owner)
    assert bridge.saveAnnotation("Note", "tag", "A")
    assert bridge.openAnnotationOwner(owner)
    popup = window.findChild(QObject, "libraryAnnotationPopup")
    popup.open()
    app.processEvents()
    category = window.findChild(QObject, "annotationCategoryInput")
    assert category.property("text") == "A"
    window.findChild(QObject, "annotationCategoryButton").activated.emit()
    app.processEvents()
    menu = window.findChild(QObject, "annotationCategoryMenu")
    selection = next(
        item
        for item in visual_descendants(menu.property("contentItem"))
        if item.property("label") == "B"
    )
    selection.activated.emit()
    assert category.property("text") == "B"
    popup.close()
    app.processEvents()
    assert bridge.openAnnotationOwner(owner)
    popup.open()
    app.processEvents()
    assert category.property("text") == "A"
    popup.close()
