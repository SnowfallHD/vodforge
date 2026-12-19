"""Popup toggle order: use pointer and keyboard delivery, not direct activation."""

import threading
import time

import pytest
from PySide6.QtCore import QObject, QPoint, Qt, QTimer
from PySide6.QtTest import QTest

from tests.qt_waits import TIMEOUT_SECONDS, pump, until, until_settled, watch
from tests.test_qt_click_reliability import center
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import saved, select_settings_section


def _moving_popups(window):
    # An exit that has just begun still reports reveal == 1, so exitInProgress
    # counts as motion too; otherwise a closing popup looks settled-open.
    return [
        item
        for item in window.findChildren(QObject)
        if item.property("liquidMotion")
        and item.property("visible")
        and (item.property("reveal") < 1 or item.property("exitInProgress"))
    ]


LIQUID_SETTLE_BUDGET_S = TIMEOUT_SECONDS


def settle_liquid(window):
    """Wait until no popup is moving and the scene has drawn the result.

    The motion lasts under 300 ms. The budget is far wider because a popup's
    first open in a process also builds its border and shadow, which can take
    over a second with software rendering; a stuck popup still fails.
    """
    deadline = time.monotonic() + LIQUID_SETTLE_BUDGET_S
    while _moving_popups(window) and time.monotonic() < deadline:
        pump()
    # One event dispatch can cross the deadline, so judge the state after it.
    assert not _moving_popups(window), (
        "Liquid popup lifecycle did not finish within its bounded budget"
    )
    # Motion can end before the final row positions have been drawn. Drawing
    # also runs deferred work, which may start another popup.
    until_settled(window)
    until(lambda: not _moving_popups(window), "popup motion to finish")


def click(window, item):
    QTest.mouseMove(window, center(item))
    QTest.mouseClick(window, Qt.LeftButton, pos=center(item))
    settle_liquid(window)


def _block_event_loop(seconds):
    """Hold the GUI thread without running events, as a busy machine would."""
    threading.Event().wait(seconds)


@pytest.mark.parametrize("dismissal", ["trigger", "escape", "choice"])
def test_category_trigger_closes_after_text_field_focus_open(
    tmp_path, monkeypatch, dismissal
):
    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "Fixture", "MP4")]
    )
    try:
        owner = bridge.collectionPicker["videos"][0]["owner"]
        assert bridge.createCollection("Travel", [owner])
        assert bridge.openAnnotationOwner(owner)
        dialog = window.findChild(QObject, "libraryAnnotationPopup")
        dialog.open()
        until(lambda: dialog.property("opened"), "the annotation dialog to open")
        until_settled(window)
        field = window.findChild(QObject, "annotationCategoryInput")
        arrow = window.findChild(QObject, "annotationCategoryButton")
        menu = window.findChild(QObject, "annotationCategoryMenu")
        states = []
        focus_states = []
        field.activeFocusChanged.connect(
            lambda: focus_states.append(
                (field.hasActiveFocus(), str(field.property("focusReason")))
            )
        )
        menu.visibleChanged.connect(
            lambda: states.append(bool(menu.property("visible")))
        )
        click(window, field)
        assert menu.property("visible")
        if dismissal == "trigger":
            click(window, arrow)
        elif dismissal == "escape":
            QTest.keyClick(window, Qt.Key_Escape)
            until(lambda: not menu.property("visible"), "Escape to close the menu")
            settle_liquid(window)
        else:
            from tests.test_qt_interaction_invariants import _visual_descendants

            choice = next(
                item
                for item in _visual_descendants(menu.property("contentItem"))
                if item.property("label") == "Travel"
            )
            click(window, choice)
            assert field.property("text") == "Travel"
        assert not menu.property("visible"), (states, focus_states)
        assert dialog.property("visible"), (
            dismissal,
            states,
            focus_states,
        )
        click(window, arrow)
        assert menu.property("visible")
        click(window, arrow)
        assert not menu.property("visible"), (states, focus_states)
        QTest.keyClick(window, Qt.Key_Escape)
        until(lambda: not dialog.property("visible"), "Escape to close the dialog")
        assert not dialog.property("visible")
    finally:
        _close(bridge, engine, window)


def test_collection_picker_filters_without_stealing_the_caret(tmp_path, monkeypatch):
    records = [saved(tmp_path, f"Item {n}", "MP4") for n in range(5)]
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        window.resize(820, 560)
        owners = [row["owner"] for row in bridge.collectionPicker["videos"]]
        for owner, name in zip(owners, ["Review", "Wildlife", "Winter", "Trips"]):
            assert bridge.createCollection(name, [owner])
        assert bridge.openAnnotationOwner(owners[-1])
        dialog = window.findChild(QObject, "libraryAnnotationPopup")
        dialog.open()
        until(lambda: dialog.property("opened"), "the annotation dialog to open")
        until_settled(window)
        field = window.findChild(QObject, "annotationCategoryInput")
        menu = window.findChild(QObject, "annotationCategoryMenu")
        results = window.findChild(QObject, "annotationCategoryResults")
        click(window, field)
        QTest.keyClick(window, Qt.Key_W)
        assert field.hasActiveFocus() and menu.property("opened")
        assert results.property("count") == 4  # Three matches and the typed name.
        click(window, field)
        assert results.property("count") == 4
        QTest.keyClick(window, Qt.Key_Down)
        assert results.property("currentItem").property("label") == "Wildlife"
        QTest.keyClick(window, Qt.Key_I)
        assert field.property("text") == "wi"
        assert results.property("count") == 3
        assert results.property("currentIndex") == -1
        QTest.keyClick(window, Qt.Key_Down)
        QTest.keyClick(window, Qt.Key_Down)
        QTest.keyClick(window, Qt.Key_Return)
        settle_liquid(window)
        assert field.property("text") == "Winter"
        assert field.hasActiveFocus() and not menu.property("visible")
        assert dialog.property("opened") and not bridge.annotationValues["category"]
        field.selectAll()
        QTest.keyClick(window, Qt.Key_X)
        settle_liquid(window)
        assert results.property("count") == 1 and menu.property("opened")
        QTest.keyClick(window, Qt.Key_Escape)
        settle_liquid(window)
        assert field.property("text") == "x"
        assert dialog.property("opened") and not menu.property("visible")
        click(window, window.findChild(QObject, "annotationSave"))
        assert not dialog.property("visible")
        assert bridge._annotations.annotation_for(owners[-1]).category == "x"
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("touchpad", [False, True])
def test_long_collection_list_scrolls_and_keeps_the_caret(
    tmp_path, monkeypatch, touchpad
):
    from tests.test_qt_watch_scroll_extent import gesture

    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "Fixture", "MP4")]
    )
    try:
        window.resize(820, 560)
        assert bridge.openAnnotation(0)
        dialog = window.findChild(QObject, "libraryAnnotationPopup")
        names = [f"Collection {index:03}" for index in range(150)] + ["Zoom"]
        dialog.setProperty("collections", names)
        dialog.open()
        until(lambda: dialog.property("opened"), "the annotation dialog to open")
        until_settled(window)
        field = window.findChild(QObject, "annotationCategoryInput")
        menu = window.findChild(QObject, "annotationCategoryMenu")
        results = window.findChild(QObject, "annotationCategoryResults")
        click(window, field)
        assert results.property("count") == len(names)
        assert results.property("contentHeight") > 20 * results.height()
        assert menu.property("y") + menu.property("height") < window.height()
        start = results.property("contentY")
        gesture(window, center(results), dy=-180, touchpad=touchpad)
        assert results.property("contentY") > start
        assert field.hasActiveFocus()
        QTest.keyClick(window, Qt.Key_Up)
        until(
            lambda: (
                results.property("currentIndex") == len(names) - 1
                and results.property("atYEnd")
            ),
            "the list to wrap to its last row and show it",
        )
        assert results.property("currentIndex") == len(names) - 1
        assert results.property("atYEnd")
        QTest.keyClick(window, Qt.Key_Return)
        settle_liquid(window)
        assert field.property("text") == "Zoom" and field.hasActiveFocus()
        field.selectAll()
        QTest.keyClick(window, Qt.Key_Z)
        settle_liquid(window)
        assert menu.property("opened")
        assert results.property("count") == 2 and results.property("atYBeginning")
        QTest.keyClick(window, Qt.Key_Down)
        click(window, results.property("currentItem"))
        assert field.property("text") == "Zoom" and field.hasActiveFocus()
    finally:
        _close(bridge, engine, window)


def test_collections_hover_trigger_second_click_remains_closed(tmp_path, monkeypatch):
    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "Fixture", "MP4")]
    )
    try:
        bridge.select("Library")
        bridge.navigateLibrary("all")
        until_settled(window)
        click(window, window.findChild(QObject, "libraryFilterButton"))
        trigger = window.findChild(QObject, "libraryCollectionsFilterButton")
        popup = window.findChild(QObject, "libraryCollectionsSubmenu")
        QTest.mouseMove(window, center(trigger))
        until(lambda: popup.property("visible"), "hover to open the submenu")
        settle_liquid(window)
        assert popup.property("visible")
        click(window, trigger)
        assert not popup.property("visible")
        click(window, trigger)
        assert popup.property("visible")
        click(window, trigger)
        assert not popup.property("visible")
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize(
    "trigger_name,popup_name",
    [
        ("forgeOptionsButton", "optionsMenu"),
        ("headerSettingsButton", "downloadSettingsPopup"),
    ],
)
def test_trigger_close_survives_leave_and_return_during_same_press(
    tmp_path, monkeypatch, trigger_name, popup_name
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        until_settled(window)
        trigger = window.findChild(QObject, trigger_name)
        popup = window.findChild(QObject, popup_name)
        popup.setProperty("modal", False)
        click(window, trigger)
        assert popup.property("visible")
        position = center(trigger)
        QTest.mousePress(window, Qt.LeftButton, pos=position)
        app.processEvents()
        assert not popup.property("visible")
        assert popup.property("dismissedByTriggerPress")
        QTest.mouseMove(window, QPoint(2, 2))
        app.processEvents()
        assert bridge.isPointerPressed()
        QTest.mouseMove(window, position)
        QTest.mouseRelease(window, Qt.LeftButton, pos=position)
        watch(40, "the popup stays closed after the release")
        assert not popup.property("visible")
        click(window, trigger)
        assert popup.property("visible")
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("stall_event_loop", [False, True])
@pytest.mark.parametrize("remove_exit_after_close", [False, True])
def test_trigger_toggle_during_exit_does_not_poison_next_close(
    tmp_path, monkeypatch, stall_event_loop, remove_exit_after_close
):
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent

    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        until_settled(window)
        trigger = window.findChild(QObject, "forgeOptionsButton")
        popup = window.findChild(QObject, "optionsMenu")
        popup.setProperty("modal", False)
        component = QQmlComponent(engine)
        component.setParent(engine)
        component.setData(
            b"""import QtQuick
            Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: 140 } }
        """,
            QUrl(),
        )
        animation = component.create()
        assert animation is not None, component.errors()
        popup.setProperty("exit", animation)
        events = []
        popup.opened.connect(lambda: events.append("opened"))
        popup.closed.connect(lambda: events.append("closed"))

        def wait_closed():
            deadline = time.monotonic() + TIMEOUT_SECONDS
            while popup.property("visible") and time.monotonic() < deadline:
                pump()
            assert not popup.property("visible"), events

        click(window, trigger)
        assert popup.property("visible")
        QTest.mousePress(window, Qt.LeftButton, pos=center(trigger))
        app.processEvents()
        assert popup.property("visible")  # exit is in flight
        QTest.mouseRelease(window, Qt.LeftButton, pos=center(trigger))
        if stall_event_loop:
            QTimer.singleShot(10, lambda: _block_event_loop(0.25))
        wait_closed()
        assert events == ["opened", "closed"]
        if remove_exit_after_close:
            popup.setProperty("exit", None)
        click(window, trigger)
        assert popup.property("visible")
        click(window, trigger)
        wait_closed()
        assert events == ["opened", "closed", "opened", "closed"]
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize(
    "menu",
    [
        "quality",
        "output",
        "subtitles",
        "theme",
        "artwork",
        "help",
        "profile",
        "support-reason",
        "sort",
        "format",
        "mp3",
        "conversion",
        "group",
        "selection",
        "saved-actions",
    ],
)
def test_dropdown_matrix_repeated_pointer_and_keyboard(tmp_path, monkeypatch, menu):
    from PySide6.QtCore import QPointF

    from tests.test_qt_interaction_invariants import _visual_descendants

    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "Fixture", "MP4")]
    )
    try:
        window.resize(1600, 1000)
        # Resize schedules a Qt Quick layout pass. Deliver the first pointer
        # gesture only after that pass, using the control's displayed bounds.
        until_settled(window)
        settings = menu in (
            "quality",
            "output",
            "subtitles",
            "theme",
            "artwork",
            "help",
        )
        if settings:
            click(window, window.findChild(QObject, "headerSettingsButton"))
            if menu in ("theme", "artwork"):
                select_settings_section(window, "appearance")
            elif menu != "help":
                select_settings_section(window, "output")
        elif menu == "profile":
            click(window, window.findChild(QObject, "forgeCreateVideoButton"))
        elif menu == "support-reason":
            assert bridge.openSupport("feedback")
        elif menu == "sort":
            bridge.select("Library")
            bridge.navigateLibrary("all")
        elif menu in ("group", "selection", "saved-actions"):
            bridge.select("Library")
            if menu != "group":
                bridge.navigateLibrary("all")
            until_settled(window)
            if menu == "selection":
                click(window, window.findChild(QObject, "librarySelectButton"))
                click(window, window.findChild(QObject, "librarySelectionBarSelectAll"))
            elif menu == "saved-actions":
                assert bridge.openLibraryDetails(
                    bridge.libraryScene["media"][0]["owner"]
                )
        elif menu == "mp3":
            bridge.setOutputFormat("MP3")
        until_settled(window)
        names = {
            "quality": "settingsQualityButton",
            "theme": "settingsAppearanceThemeButton",
            "artwork": "settingsArtworkButton",
            "output": "settingsOutputModeButton",
            "subtitles": "translatedSubtitleButton",
            "mp3": "forgeOptionsButton",
            "conversion": "forgeCreateVideoButton",
            "selection": "librarySelectionActionsButton",
            "group": "libraryGroupMore",
        }
        if menu in names:
            trigger = next(
                item
                for item in _visual_descendants(window.contentItem())
                if item.isVisible() and item.objectName() == names[menu]
            )
        elif menu == "saved-actions":
            trigger = next(
                item
                for item in _visual_descendants(window.contentItem())
                if item.isVisible()
                and item.property("accessibilityLabel") == "More actions"
            )
        else:
            label = {
                "help": "Help",
                "profile": bridge.localProfile + "  ▾",
                "support-reason": "Select one…  ▾",
                "sort": "Newest first  ▾",
                "format": "MP4  ▾",
            }[menu]
            matches = [
                item
                for item in _visual_descendants(window.contentItem())
                if item.isVisible() and item.property("label") == label
            ]
            assert len(matches) == 1, {
                "menu": menu,
                "expected_label": label,
                "local_conversion_visible": window.findChild(
                    QObject, "localConversionPopup"
                ).property("visible"),
                "visible_labels": [
                    item.property("label")
                    for item in _visual_descendants(window.contentItem())
                    if item.isVisible() and item.property("label") is not None
                ],
            }
            trigger = matches[0]
        assert trigger is not None and trigger.isVisible()
        if settings and menu != "help":
            body = window.findChild(QObject, "settingsBodyViewport")
            flick = body.property("contentItem")
            origin = trigger.mapToItem(flick, QPointF(0, 0))
            maximum = max(0, flick.property("contentHeight") - flick.height())
            flick.setProperty(
                "contentY",
                min(
                    maximum,
                    max(
                        0, flick.property("contentY") + origin.y() - flick.height() / 2
                    ),
                ),
            )
            until_settled(window)
        click(window, trigger)
        popup = next(
            item
            for item in window.findChildren(QObject)
            if item.property("triggerItem") == trigger and item.property("visible")
        )
        click(window, trigger)
        assert not popup.property("visible"), menu
        for _ in range(3):
            # A complete rapid pair includes both press/release sequences.
            QTest.mouseDClick(window, Qt.LeftButton, pos=center(trigger), delay=10)
            settle_liquid(window)
            assert not popup.property("visible"), (menu, "rapid pair")
            click(window, trigger)
            assert popup.property("visible"), (menu, "separated open")
            click(window, trigger)
            assert not popup.property("visible"), (menu, "separated close")
        for key in (Qt.Key_Space, Qt.Key_Return):
            trigger.forceActiveFocus(Qt.TabFocusReason)
            QTest.keyClick(window, key)
            until(lambda: popup.property("visible"), "the key to open the menu")
            settle_liquid(window)
            assert popup.property("visible"), (menu, "keyboard open")
            QTest.keyClick(window, Qt.Key_Escape)
            until(lambda: not popup.property("visible"), "Escape to close the menu")
            settle_liquid(window)
            assert not popup.property("visible"), (menu, "escape close")
        # A parent close/navigation must not poison the next use of the trigger.
        if settings:
            window.findChild(QObject, "downloadSettingsPopup").close()
            click(window, window.findChild(QObject, "headerSettingsButton"))
        elif menu in ("format", "mp3", "conversion", "sort"):
            section = bridge.selection
            bridge.select("Activity")
            bridge.select(section)
        until_settled(window)
        click(window, trigger)
        assert popup.property("visible"), (menu, "reopen after interruption")
    finally:
        _close(bridge, engine, window)


def test_compact_output_details_is_a_modal_that_keeps_presses_inside(
    tmp_path, monkeypatch
):
    """Pressing the covered part of the trigger must stay inside File details."""
    from PySide6.QtCore import QPointF

    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "Fixture", "MP4")]
    )
    try:
        # At the supported minimum the dialog covers the right edge of
        # File details. The taller layout leaves the trigger below its body.
        window.resize(820, 584)
        until_settled(window)
        trigger = next(
            item
            for item in window.findChildren(QObject)
            if item.property("label") == "File details" and item.isVisible()
        )
        popup = window.findChild(QObject, "forgeOutputDetailsPopup")
        activations = []
        trigger.activated.connect(lambda: activations.append(True))
        for dismiss in ("covered-press", "escape", "background"):
            click(window, trigger)
            assert popup.property("visible"), dismiss
            body = popup.property("contentItem")
            origin = body.mapToScene(QPointF(0, 0))
            spot = trigger.mapToScene(
                QPointF(trigger.width() - 10, trigger.height() / 2)
            ).toPoint()
            covered = (
                origin.x() <= spot.x() <= origin.x() + body.width()
                and origin.y() <= spot.y() <= origin.y() + body.height()
            )
            opened = len(activations)
            if dismiss == "covered-press":
                assert covered  # the layout case this test exists for
                QTest.mouseClick(window, Qt.LeftButton, pos=spot)
                watch(40, "the dialog stays open after a press inside it")
                settle_liquid(window)
                assert popup.property("visible")
                assert len(activations) == opened  # never reached the button
                QTest.keyClick(window, Qt.Key_Escape)
            elif dismiss == "escape":
                QTest.keyClick(window, Qt.Key_Escape)
            else:
                QTest.mouseClick(window, Qt.LeftButton, pos=QPoint(8, 8))
            until(lambda: not popup.property("visible"), "File details to close")
            settle_liquid(window)
            assert not popup.property("visible"), dismiss
    finally:
        _close(bridge, engine, window)
