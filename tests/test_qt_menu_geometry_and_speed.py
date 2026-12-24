"""Menus fit their rows, line up with their trigger, open fast, and moving
around the Library does not rebuild hidden views.

Measured on the real app: menus had hard-coded heights a few pixels off their
rows (extra space at the bottom, or the last row clipped), six different
insets, row heights and gaps, value dropdowns narrower or wider than their
field, and a 240 ms ease-in-out reveal whose text stayed invisible for the
first ~130 ms. A Library section switch rebuilt Forge's hidden run deck 16-24
times, and every thumbnail that finished loading refreshed every view.
"""

from __future__ import annotations

import gc
import weakref
from pathlib import Path

import pytest
from PySide6.QtCore import QMetaObject, QObject, QPoint, QPointF, Qt, QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled, watch
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import qt_app, saved, select_settings_section
from yt_downloader.qt_quick import main as qt_main

ROW = qt_main.MENU_METRICS["row"]
GAP = qt_main.MENU_METRICS["gap"]
PAD = qt_main.MENU_METRICS["padding"]
QML = Path(qt_main.__file__).with_name("Main.qml").parent


def test_modal_blocks_background_accessibility_actions_and_restores_focus(
    tmp_path, monkeypatch
):
    from PySide6.QtGui import QAccessible, QAccessibleActionInterface

    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "One", "MP4")]
    )

    def press(control):
        interface = QAccessible.queryAccessibleInterface(control)
        action = QAccessibleActionInterface.pressAction()
        assert action in interface.actionInterface().actionNames()
        interface.actionInterface().doAction(action)
        until_settled(window)

    try:
        window.requestActivate()
        until_settled(window)
        options = window.findChild(QObject, "forgeOptionsButton")
        details = window.findChild(QObject, "forgeDetailsButton")
        facts = window.findChild(QObject, "forgeOutputDetailsPopup")
        menu = window.findChild(QObject, "optionsMenu")
        settings = window.findChild(QObject, "downloadSettingsPopup")
        options.forceActiveFocus(Qt.TabFocusReason)
        assert details.isVisible() and details.isEnabled()
        press(options)
        until(lambda: menu.property("opened"), "the options menu to open")
        assert menu.property("opened") and window.property("dialogOpen")
        # A Mac accessibility client can retain a reference across a modal.
        # Even a direct press on that stale action must be harmless.
        press(details)
        watch(180, "output details stay closed behind the menu")
        assert not facts.property("visible")
        assert QAccessible.queryAccessibleInterface(details).state().disabled
        more = window.findChild(QObject, "composerAllSettingsButton")
        assert more.isEnabled()
        press(more)
        until(
            lambda: settings.property("opened") and not menu.property("visible"),
            "Settings to open in place of the options menu",
        )
        assert settings.property("opened") and not menu.property("visible")
        assert not details.isEnabled()
        QTest.keyClick(window, Qt.Key_Escape)
        until(
            lambda: not window.property("dialogOpen") and options.hasActiveFocus(),
            "Settings to close and return focus to Options",
        )
        assert not window.property("dialogOpen")
        assert options.hasActiveFocus() and details.isEnabled()
        press(details)
        until(lambda: facts.property("opened"), "output details to open")
        assert facts.property("opened")
    finally:
        _close(bridge, engine, window)


def _walk(root):
    """Every item in the scene from ``root`` down, parents first.

    ``_rows`` asks items for their ``metaObject()``. PySide can keep that
    wrapper after Qt deletes the object, and Qt can then create an item at the
    same address. PySide returns the old wrapper for it, with the wrong type,
    until Python collects it. Automatic collection is off in Qt tests, so
    waiting never helps. Collect and read the scene again.
    """
    for _attempt in range(3):
        items, pending, stale = [], [root], False
        while pending and not stale:
            item = pending.pop()
            stale = not isinstance(item, QQuickItem)
            if not stale:
                items.append(item)
                pending.extend(reversed(item.childItems()))
        if not stale:
            return items
        del items, pending, item
        gc.collect()
    raise AssertionError("The scene still contains a stale PySide wrapper")


def _shown(item):
    while item is not None:
        if not item.isVisible():
            return False
        item = item.parentItem()
    return True


def _rect(item, root):
    point = item.mapToItem(root, QPointF(0, 0))
    return point.x(), point.y(), item.width(), item.height()


def _popup_rect(popup, root):
    parent = popup.property("parent")
    origin = parent.mapToItem(root, QPointF(0, 0))
    return (
        popup.property("x") + origin.x(),
        popup.property("y") + origin.y(),
        popup.property("width"),
        popup.property("height"),
    )


def _records(tmp_path, count=6):
    rows = [
        saved(tmp_path, f"Video {index}", "MP4" if index % 2 else "MP3")
        for index in range(count)
    ]
    for row in rows:
        Path(row["vodforge_output_path"]).write_bytes(b"fixture")
    return rows


def _trigger(window, name):
    return until(
        lambda: next(
            (
                item
                for item in _walk(window.contentItem())
                if item.objectName() == name and _shown(item)
            ),
            None,
        ),
        f"{name} to be shown",
    )


def _scroll_into_view(app, trigger):
    """Scroll the nearest scrolling ancestor so the whole trigger shows, as a
    user would before opening its menu (font metrics move it per platform)."""
    item = trigger.parentItem()
    while item is not None and item.property("contentY") is None:
        item = item.parentItem()
    if item is None:
        return
    flick = item
    top = trigger.mapToItem(flick, QPointF(0, 0)).y()
    bottom = top + trigger.height()
    margin = 80
    content_y = flick.property("contentY")
    if bottom + margin > flick.height():
        content_y += bottom + margin - flick.height()
    elif top < margin:
        content_y -= margin - top
    limit = max(0.0, flick.property("contentHeight") - flick.height())
    flick.setProperty("contentY", max(0.0, min(limit, content_y)))
    for _ in range(4):
        app.processEvents()


def _open_from(app, window, trigger_name, popup_name):
    trigger = _trigger(window, trigger_name)
    _scroll_into_view(app, trigger)
    QMetaObject.invokeMethod(trigger, "activated")
    popup = window.findChild(QObject, popup_name)
    until(
        lambda: (
            popup.property("visible")
            and popup.property("opened")
            and popup.property("reveal") == 1
        ),
        f"{popup_name} to finish opening",
    )
    assert popup.property("visible"), popup_name
    until_settled(window)
    return trigger, popup


def _rows(popup):
    content = popup.property("contentItem")
    return [
        item
        for item in _walk(content)
        if item.metaObject().className().startswith(("StoneButton", "OutputChoice_"))
        and item.isVisible()
    ]


def test_walk_reads_the_scene_again_when_a_wrapper_is_stale():
    qt_app()

    class Leftover:
        """Stands in for the wrapper of an object Qt already deleted."""

        def __init__(self):
            self.cycle = self

    class Parent(QQuickItem):
        reads = 0

        def childItems(self):
            self.reads += 1
            return [leftover() or child]

    parent, child, grandchild = Parent(), QQuickItem(), QQuickItem()
    grandchild.setParentItem(child)
    leftover = weakref.ref(Leftover())
    # Looking again is not enough: only collecting lets go of the wrapper.
    assert not isinstance(parent.childItems()[0], QQuickItem)
    assert not isinstance(parent.childItems()[0], QQuickItem)
    assert _walk(parent) == [parent, child, grandchild]
    assert parent.reads == 4
    assert leftover() is None


def test_only_the_focused_menu_handles_arrows_and_disabled_rows(tmp_path, monkeypatch):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, _records(tmp_path))
    try:
        window.requestActivate()
        _go(app, bridge, window, "Library")
        trigger = _trigger(window, "librarySortButton")
        trigger.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Return)
        popup = window.findChild(QObject, "librarySortPopup")
        _until_opened(popup)
        first, second = _rows(popup)
        QTest.keyClick(window, Qt.Key_Down)
        assert first.hasActiveFocus()
        second.setEnabled(False)
        QTest.keyClick(window, Qt.Key_Down)
        assert first.hasActiveFocus()
        second.setEnabled(True)
        QTest.keyClick(window, Qt.Key_Up)
        assert second.hasActiveFocus()
        QTest.keyClick(window, Qt.Key_Return)
        until(
            lambda: not popup.property("visible") and trigger.hasActiveFocus(),
            "the sort menu to close and return focus",
        )
        assert bridge.librarySort == "title"
        assert trigger.hasActiveFocus() and not popup.property("visible")
    finally:
        _close(bridge, engine, window)


def test_keyboard_can_enter_scroll_leave_and_choose_a_collection(tmp_path, monkeypatch):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, _records(tmp_path, 10))
    try:
        for index, row in enumerate(bridge.collectionCandidates):
            assert bridge.createCollection(f"Trips {index}", [row["owner"]])
        window.resize(860, 600)
        window.requestActivate()
        _go(app, bridge, window, "Library")
        trigger = _trigger(window, "libraryFilterButton")
        trigger.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Return)
        parent = window.findChild(QObject, "libraryFilterPopup")
        child = window.findChild(QObject, "libraryCollectionsSubmenu")
        _until_opened(parent)
        row = _trigger(window, "libraryCollectionsFilterButton")
        QTest.keyClick(window, Qt.Key_End)
        assert row.hasActiveFocus()
        QTest.keyClick(window, Qt.Key_Right)
        QTest.keyClick(window, Qt.Key_End)
        _until_opened(child)
        until_settled(window)
        assert parent.property("opened") and child.property("opened")
        last = window.activeFocusItem()
        assert last.property("label") == bridge.libraryCategories[-1]
        x, y, width, height = _rect(last, window.contentItem())
        px, py, pw, ph = _popup_rect(child, window.contentItem())
        assert px <= x and x + width <= px + pw
        assert py <= y and y + height <= py + ph
        # The shared overlap is measured from the trigger row, inside
        # the parent popup's padding. The submenu flipped to its left.
        row_left = _rect(row, window.contentItem())[0]
        assert px + pw == pytest.approx(row_left + child.property("overlap"), abs=0.5)
        QTest.keyClick(window, Qt.Key_Left)
        until(
            lambda: row.hasActiveFocus() and not child.property("visible"),
            "the submenu to close and return focus to its row",
        )
        assert row.hasActiveFocus() and not child.property("visible")
        assert parent.property("opened") and bridge.libraryCategory == "All categories"
        QTest.keyClick(window, Qt.Key_Right)
        _until_opened(child)
        QTest.keyClick(window, Qt.Key_Down)
        QTest.keyClick(window, Qt.Key_Return)
        until(
            lambda: (
                not child.property("visible")
                and not parent.property("visible")
                and trigger.hasActiveFocus()
            ),
            "both menus to close and return focus to Filter",
        )
        assert not child.property("visible") and not parent.property("visible")
        assert trigger.hasActiveFocus() and bridge.libraryCategory == "Trips 0"
        assert len(bridge.libraryScene["media"]) == 1
    finally:
        _close(bridge, engine, window)


def test_long_choice_menu_keeps_the_focused_row_inside_its_own_viewport(
    tmp_path, monkeypatch
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.requestActivate()
        _go(app, bridge, window, "Settings")
        trigger, popup = _open_from(
            app, window, "translatedSubtitleButton", "translatedSubtitleMenu"
        )
        original = trigger.property("label")
        choices = _rows(popup)
        assert len(choices) > 14
        scroll = window.findChild(QObject, "settingsBodyViewport").property(
            "contentItem"
        )
        start = scroll.property("contentY")
        for key, index in (
            (Qt.Key_End, -1),
            (Qt.Key_Up, -2),
            (Qt.Key_Home, 0),
            (Qt.Key_Down, 1),
            *((Qt.Key_Tab, index) for index in range(2, 12)),
        ):
            QTest.keyClick(window, key)
            focused = window.activeFocusItem()
            assert focused == choices[index]
            _, y, _, height = _rect(focused, popup.property("contentItem"))
            assert y >= 0 and y + height <= popup.property("availableHeight") + 1
            assert scroll.property("contentY") == start
        QTest.keyClick(window, Qt.Key_Escape)
        until(lambda: not popup.property("visible"), "the language menu to close")
        assert not popup.property("visible") and trigger.property("label") == original
        assert window.findChild(QObject, "downloadSettingsPopup").property("visible")
        # A choice at the bottom must be in view on the next open, even
        # though the list delegates are created and measured lazily.
        _open_from(app, window, "translatedSubtitleButton", "translatedSubtitleMenu")
        QTest.keyClick(window, Qt.Key_End)
        QTest.keyClick(window, Qt.Key_Return)
        until(lambda: not popup.property("visible"), "the language menu to close")
        _open_from(app, window, "translatedSubtitleButton", "translatedSubtitleMenu")
        selected = _rows(popup)[-1]
        assert selected.property("selected") and selected.hasActiveFocus()
        _, y, _, height = _rect(selected, popup.property("contentItem"))
        assert y >= 0 and y + height <= popup.property("availableHeight") + 1
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize(
    ("trigger_name", "menu_name"),
    [
        ("translatedSubtitleButton", "translatedSubtitleMenu"),
        ("settingsQualityButton", "settingsQualityMenu"),
    ],
)
def test_keys_during_reveal_stay_on_the_chosen_row(
    tmp_path, monkeypatch, trigger_name, menu_name
):
    monkeypatch.setattr(qt_main, "_system_reduced_motion", lambda: False)
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.requestActivate()
        _go(app, bridge, window, "Settings")
        trigger = _trigger(window, trigger_name)
        _scroll_into_view(app, trigger)
        trigger.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Return)
        menu = window.findChild(QObject, menu_name)
        assert menu.property("visible") and not menu.property("opened")
        choices = _rows(menu)
        selected = next(row for row in choices if row.property("selected"))
        index = (choices.index(selected) + 1) % len(choices)
        QTest.keyClick(window, Qt.Key_Down)
        assert choices[index].hasActiveFocus()
        _until_opened(menu)
        assert menu.property("opened") and choices[index].hasActiveFocus()
    finally:
        _close(bridge, engine, window)


# (view setup, trigger, popup, is a value dropdown)
MENUS = [
    ("Forge", "forgeFormatButton", "forgeFormatPopup", True),
    ("Library", "librarySortButton", "librarySortPopup", True),
    ("Library", "libraryFilterButton", "libraryFilterPopup", False),
    ("Library", "libraryGroupMore", "libraryGroupMenu", False),
    ("Watch", "watchHeroMoreButton", "watchHeroMorePopup", False),
    ("Settings", "settingsQualityButton", "settingsQualityMenu", True),
    ("Settings", "settingsOutputModeButton", "settingsOutputModeMenu", True),
    ("Settings", "settingsAppearanceThemeButton", "appearanceThemeMenu", True),
    ("Settings", "settingsArtworkButton", "appearanceArtworkMenu", True),
]


def _until_opened(popup):
    """A busy machine can take longer than the reveal's nominal time."""
    until(lambda: popup.property("opened"), "the menu to finish opening")


def _until_steady(read, what):
    """Wait until a measurement is the same on two settled scenes in a row."""
    last = [read()]

    def steady():
        until_settled()
        now = read()
        same = now == last[0]
        last[0] = now
        return same

    until(steady, what)


def _go(app, bridge, window, view):
    if view == "Settings":
        bridge.selectHome("Forge")
        app.processEvents()
        settings = window.findChild(QObject, "downloadSettingsPopup")
        QMetaObject.invokeMethod(settings, "open")
        select_settings_section(window, "output")
        _until_opened(settings)
    else:
        bridge.selectHome(view)
    for _ in range(6):
        app.processEvents()
    until_settled(window)


@pytest.mark.parametrize("view,trigger_name,popup_name,dropdown", MENUS)
def test_menu_fits_rows_uses_shared_inset_and_meets_its_trigger(
    tmp_path, monkeypatch, view, trigger_name, popup_name, dropdown
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, _records(tmp_path))
    try:
        window.resize(1280, 800)
        _go(app, bridge, window, view)
        if trigger_name in {"settingsAppearanceThemeButton", "settingsArtworkButton"}:
            select_settings_section(window, "appearance")
        trigger, popup = _open_from(app, window, trigger_name, popup_name)
        root = window.contentItem()
        # One inset on every side, shared by every menu.
        for side in ("topPadding", "bottomPadding", "leftPadding", "rightPadding"):
            assert popup.property(side) == PAD, (popup_name, side)
        # Every row is the shared row height, and the menu is exactly its rows:
        # no leftover space at the bottom and no clipped last row.
        rows = _rows(popup)
        assert rows, popup_name
        assert {row.height() for row in rows} == {ROW}, popup_name
        expected = len(rows) * ROW + (len(rows) - 1) * GAP
        assert popup.property("availableHeight") == pytest.approx(expected), popup_name
        # Opens from the trigger's edge, touching it (overlap), and grows out
        # of that edge.
        px, py, pw, ph = _popup_rect(popup, root)
        ax, ay, aw, ah = _rect(trigger, root)
        overlap = popup.property("overlap")
        if popup.property("growUp"):
            assert py + ph == pytest.approx(ay + overlap, abs=0.5), popup_name
        else:
            assert py == pytest.approx(ay + ah - overlap, abs=0.5), popup_name
        # Lines up with one edge of its trigger.
        aligned_left = abs(px - ax) <= 0.5
        aligned_right = abs((px + pw) - (ax + aw)) <= 0.5
        assert aligned_left or aligned_right, (popup_name, px, ax, pw, aw)
        if dropdown:
            # A value dropdown is at least as wide as its field.
            assert pw >= aw - 0.5, (popup_name, pw, aw)
        # Never touches the window edge.
        margin = popup.property("edgeMargin")
        assert px >= margin - 0.5 and px + pw <= window.width() - margin + 0.5
        assert py >= margin - 0.5 and py + ph <= window.height() - margin + 0.5
    finally:
        _close(bridge, engine, window)


def test_sort_menu_names_choices_like_its_button_and_marks_the_current_one(
    tmp_path, monkeypatch
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, _records(tmp_path))
    try:
        window.resize(1280, 800)
        _go(app, bridge, window, "Library")
        trigger, popup = _open_from(
            app, window, "librarySortButton", "librarySortPopup"
        )
        labels = {
            row.property("label"): row.property("selected") for row in _rows(popup)
        }
        assert labels == {"Newest first": True, "Title A–Z": False}
        assert trigger.property("label") == "Newest first  ▾"
    finally:
        _close(bridge, engine, window)


_COMPONENTS: list = []


def _component(engine, window, source):
    component = QQmlComponent(engine)
    component.setData(
        source.encode(), QUrl.fromLocalFile(str(QML / "menu_geometry_probe.qml"))
    )
    item = component.create(QQmlEngine.contextForObject(window))
    assert item is not None, [str(error) for error in component.errors()]
    QQmlEngine.setObjectOwnership(item, QQmlEngine.ObjectOwnership.CppOwnership)
    item.setParentItem(window.contentItem())
    # The component must outlive the object it created.
    _COMPONENTS.append(component)
    return item


def test_tall_card_menu_follows_window_header_and_avoids_its_trigger(
    tmp_path, monkeypatch
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, _records(tmp_path, 4))
    try:
        window.resize(1190, 800)
        _go(app, bridge, window, "Library")
        more = next(
            item
            for item in _walk(window.contentItem())
            if _shown(item) and item.property("label") == "More"
        )
        QMetaObject.invokeMethod(more, "activated")
        popup = window.findChild(QObject, "librarySavedActionsPopup")
        for size in [(1190, 800), (1190, 584), (820, 584)]:
            window.resize(*size)
            _until_steady(
                lambda: _popup_rect(popup, window.contentItem()),
                "the menu to settle after the resize",
            )
            assert popup.property("visible")
            x, y, width, height = _popup_rect(popup, window.contentItem())
            assert y >= window.property("integratedHeaderHeight") + 8
            assert y + height <= window.height() - 8
            center = more.mapToScene(more.boundingRect().center())
            assert not (x < center.x() < x + width and y < center.y() < y + height)
    finally:
        _close(bridge, engine, window)


def test_submenu_reveal_tracks_the_row_on_either_side(tmp_path, monkeypatch):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    probe = None
    try:
        window.resize(900, 650)
        app.processEvents()
        probe = _component(
            engine,
            window,
            """import QtQuick
Item {
    anchors.fill: parent
    Item { id: row; objectName: "row"; x: 40; y: 210; width: 100; height: 40 }
    AnchoredPopup {
        objectName: "submenu"; anchorItem: row; openRight: true
        width: 200; height: 230
    }
}""",
        )
        row = probe.findChild(QObject, "row")
        popup = probe.findChild(QObject, "submenu")
        popup.open()
        _until_opened(popup)
        for left in (False, True):
            row.setX(755 if left else 40)
            popup.setProperty("reveal", 0.18)
            app.processEvents()
            face = popup.property("background")
            hinge = face.x() + (face.width() if left else 0)
            assert hinge == pytest.approx(popup.property("width") if left else 0)
            assert face.width() < popup.property("width") / 2
            midline = row.y() + row.height() / 2 - popup.property("y")
            assert face.y() < midline < face.y() + face.height()
            popup.setProperty("reveal", 1)
            assert face.x() == face.y() == 0
    finally:
        if probe is not None:
            probe.deleteLater()
        _close(bridge, engine, window)


def test_window_margin_applies_at_the_window_edge_only(tmp_path, monkeypatch):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    probe = None
    try:
        window.resize(900, 600)
        app.processEvents()
        probe = _component(
            engine,
            window,
            """import QtQuick
Item {
    anchors.fill: parent
    Item { id: edgeAnchor; objectName: "edgeAnchor"; x: 0; y: 100; width: 60; height: 30 }
    AnchoredPopup { id: edgePopup; objectName: "edgeProbePopup"; anchorItem: edgeAnchor; width: 200
        Column { width: parent.width
            Rectangle { width: parent.width; height: menuMetrics.row } } }
    // A page inset inside the window: its own left edge is not the window edge.
    Item { id: page; x: 120; y: 0; width: 600; height: 500
        Item { id: innerAnchor; x: 0; y: 100; width: 60; height: 30 }
        AnchoredPopup { id: innerPopup; objectName: "innerProbePopup"; parent: page; anchorItem: innerAnchor; width: 200
            Column { width: parent.width
                Rectangle { width: parent.width; height: menuMetrics.row } } } }
}""",
        )
        edge = probe.findChild(QObject, "edgeProbePopup")
        inner = probe.findChild(QObject, "innerProbePopup")
        for popup in (edge, inner):
            popup.open()
        for popup in (edge, inner):
            _until_opened(popup)
        until_settled(window)
        app.processEvents()
        # Pushed 8 px off the window edge...
        assert edge.property("x") == edge.property("edgeMargin")
        # ...but flush with an anchor at a page edge inside the window.
        assert inner.property("x") == 0
        # Sized to its one row plus the shared inset.
        assert edge.property("height") == ROW + 2 * PAD
    finally:
        if probe is not None:
            probe.deleteLater()
        _close(bridge, engine, window)


def test_reveal_shows_text_once_the_surface_has_its_shape(tmp_path, monkeypatch):
    monkeypatch.setattr(qt_main, "_system_reduced_motion", lambda: False)
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        motion = engine.rootContext().contextProperty("motion")
        # Menus appear quickly and leave faster.
        assert motion["menuIn"] <= 160 and motion["menuOut"] < motion["menuIn"]
        assert motion["tipIn"] <= motion["menuIn"]
        popup = window.findChild(QObject, "forgeFormatPopup")
        popup.setProperty("anchorItem", window.findChild(QObject, "forgeFormatButton"))
        popup.open()
        # A reveal still running would overwrite the values set below.
        _until_opened(popup)
        assert popup.property("opened")
        content = popup.property("contentItem")
        surface = popup.property("background")
        for reveal, opacity in ((0.3, 0.0), (0.6, 0.0), (0.8, 0.5), (1.0, 1.0)):
            popup.setProperty("reveal", reveal)
            app.processEvents()
            assert content.property("opacity") == pytest.approx(opacity)
            if reveal >= 0.6:
                # Fully shaped before any text shows.
                assert surface.property("height") == pytest.approx(
                    popup.property("height")
                )
                assert surface.property("width") == pytest.approx(
                    popup.property("width")
                )
    finally:
        _close(bridge, engine, window)


def test_reduced_motion_makes_every_timing_instant(tmp_path, monkeypatch):
    monkeypatch.setattr(qt_main, "_system_reduced_motion", lambda: True)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        motion = engine.rootContext().contextProperty("motion")
        assert set(motion.values()) == {0}
    finally:
        _close(bridge, engine, window)


def test_interface_motion_uses_the_shared_timing_table():
    # Every reveal reads its duration from the one table; none keeps the old
    # slow ease-in-out curve that holds a menu still for its first frames.
    for name in (
        "StonePopup.qml",
        "LiquidToolTip.qml",
        "InlineSelector.qml",
        "ComposerNotice.qml",
    ):
        source = (QML / name).read_text(encoding="utf-8")
        assert "InOutCubic" not in source, name
        # The notice applies its own Reduce Motion switch to the base timings.
        assert "motion." in source or "motionBase." in source, name
    main = (QML / "Main.qml").read_text(encoding="utf-8")
    assert "duration: bridge.reducedMotion ? 0 : 280" not in main


@pytest.mark.parametrize("where", ["deck", "library"])
def test_right_click_opens_its_menu_at_the_pointer_on_press(
    tmp_path, monkeypatch, where
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, _records(tmp_path))
    try:
        window.resize(1400, 900)
        if where == "deck":
            bridge.selectHome("Forge")
            area_name, popup_name = "runCardContextArea", "runActionsPopup"
        else:
            bridge.selectHome("Library")
            bridge.navigateLibrary("all")
            area_name, popup_name = (
                "libraryMediaContextArea",
                "librarySavedActionsPopup",
            )
        for _ in range(6):
            app.processEvents()
        until_settled(window)
        area = until(
            lambda: next(
                (
                    item
                    for item in _walk(window.contentItem())
                    if item.objectName() == area_name
                    and _shown(item)
                    and item.width() > 0
                ),
                None,
            ),
            f"{area_name} to be shown",
        )
        root = window.contentItem()
        point = area.mapToItem(root, QPointF(area.width() / 3, area.height() / 2))
        press = QPoint(round(point.x()), round(point.y()))
        QTest.mousePress(window, Qt.RightButton, Qt.NoModifier, press)
        app.processEvents()
        popup = window.findChild(QObject, popup_name)
        # Opens on the press, before the button comes back up.
        assert popup.property("visible")
        _until_opened(popup)
        until_settled(window)
        px, py, pw, ph = _popup_rect(popup, root)
        # Like a native context menu: a corner at the pointer.
        assert min(abs(px - press.x()), abs(px + pw - press.x())) <= 1
        assert min(abs(py - press.y()), abs(py + ph - press.y())) <= 1
        QTest.mouseRelease(window, Qt.RightButton, Qt.NoModifier, press)
        app.processEvents()
        assert popup.property("visible"), "the release must not close it again"
    finally:
        _close(bridge, engine, window)


def test_category_list_is_not_offered_when_there_are_no_categories(
    tmp_path, monkeypatch
):
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, _records(tmp_path))
    try:
        owner = bridge._projected_library()[0]["vodforge_projection_owner"]
        assert bridge.openAnnotationOwner(owner)
        QMetaObject.invokeMethod(
            window.findChild(QObject, "libraryAnnotationPopup"), "open"
        )
        _until_opened(window.findChild(QObject, "libraryAnnotationPopup"))
        assert len(bridge.libraryCategories) <= 1
        button = window.findChild(QQuickItem, "annotationCategoryButton")
        assert not button.isVisible()
    finally:
        _close(bridge, engine, window)


def _count_deck_builds(bridge, monkeypatch):
    count = [0]
    build = bridge._build_run_deck

    def counted():
        count[0] += 1
        return build()

    monkeypatch.setattr(bridge, "_build_run_deck", counted)
    return count


@pytest.mark.parametrize(
    "move",
    [
        lambda bridge: bridge.navigateLibraryFolders("folders"),
        lambda bridge: bridge.navigateLibraryFolders("issues"),
        lambda bridge: bridge.navigateLibraryFolders("all"),
        lambda bridge: bridge.navigateLibrary("videos"),
        lambda bridge: bridge.navigateLibrary("home"),
        lambda bridge: bridge.setLibrarySort("title"),
        lambda bridge: bridge.navigateWatch("channels"),
    ],
)
def test_moving_around_library_and_watch_does_not_rebuild_forge(
    tmp_path, monkeypatch, move
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, _records(tmp_path))
    try:
        bridge.selectHome("Library")
        for _ in range(4):
            app.processEvents()
        builds = _count_deck_builds(bridge, monkeypatch)
        history = []
        bridge.historyChanged.connect(lambda: history.append(True))
        move(bridge)
        # Navigation is not a change to saved history, so Forge's run deck,
        # Watch and the player are not rebuilt.
        assert builds[0] == 0
        assert history == []
    finally:
        _close(bridge, engine, window)


def test_one_run_deck_build_per_change_and_never_a_stale_one(tmp_path, monkeypatch):
    from dataclasses import replace

    from tests.test_run_identity import make_job

    app, bridge, engine, window = _launch(tmp_path, monkeypatch, _records(tmp_path))
    try:
        bridge.selectHome("Forge")
        app.processEvents()
        builds = _count_deck_builds(bridge, monkeypatch)
        bridge._emit_run_deck()
        # Forge reads the deck through several properties; one build serves all.
        assert builds[0] == 1
        builds[0] = 0
        bridge._emit_activity()
        # A saved file has no live transfer readout, so idle updates are free.
        assert builds[0] == 0
        # Subscribers that do need the deck still share one live projection.
        bridge.activityChanged.connect(lambda: (bridge.runDeck, bridge.forgeSelection))
        bridge._emit_activity()
        assert builds[0] == 1
        # A change made without any signal is still seen by the next read.
        job = make_job(tmp_path)
        bridge._runtime.queued = [replace(job, run_id="queued-probe")]
        assert any(
            record["runId"] == "queued-probe" for record in bridge.runDeck["records"]
        )
        bridge._runtime.queued = []
        assert not any(
            record["runId"] == "queued-probe" for record in bridge.runDeck["records"]
        )
    finally:
        _close(bridge, engine, window)


def test_thumbnails_arriving_one_by_one_refresh_the_library_once_per_burst(
    tmp_path, monkeypatch
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, _records(tmp_path))
    try:
        bridge.selectHome("Library")
        bridge.navigateLibraryFolders("folders")
        app.processEvents()
        # Start between bursts, with no real thumbnail work arriving meanwhile.
        bridge._timer.stop()
        bridge._artwork_view_timer.stop()
        bridge._artwork_view_pending = False
        app.processEvents()
        refreshes = []
        bridge.libraryViewChanged.connect(lambda: refreshes.append(True))
        for _ in range(8):
            bridge._refresh_library_for_artwork()
        # The first arrival shows at once; the rest wait for one more refresh.
        assert len(refreshes) == 1
        until(lambda: len(refreshes) >= 2, "the one refresh that ends the burst")
        app.processEvents()
        assert len(refreshes) == 2
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("output_format", ["MP4", "MP3", "Original audio"])
def test_picking_a_format_never_opens_options_on_its_own(
    tmp_path, monkeypatch, output_format
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        if output_format == "MP4":
            bridge.setOutputFormat("MP3")
        _trigger_item, popup = _open_from(
            app, window, "forgeFormatButton", "forgeFormatPopup"
        )
        row = next(
            item for item in _rows(popup) if item.property("label") == output_format
        )
        QMetaObject.invokeMethod(row, "activated")
        until(
            lambda: bridge.outputFormat == output_format,
            f"{output_format} to become the format",
        )
        watch(120, "the options menu stays closed after picking a format")
        app.processEvents()
        assert bridge.outputFormat == output_format
        assert not window.findChild(QObject, "optionsMenu").property("visible")
    finally:
        _close(bridge, engine, window)


def _tip_settle(app):
    app.processEvents()
    until_settled()


def test_forge_title_waits_for_intent_and_cancels_a_pass_through(tmp_path, monkeypatch):
    from tests.test_qt_click_reliability import center

    record = saved(tmp_path, "River", "MP4")
    record["title"] = "Around the river bend " * 12
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        _tip_settle(app)
        title = window.findChild(QObject, "forgeSelectedTitle")
        tip = window.findChild(QObject, "forgeSelectedTitleTip")
        assert title.property("truncated")
        assert 300 <= tip.property("delay") <= 500
        opened = []
        tip.aboutToShow.connect(lambda: opened.append(True))
        QTest.mouseMove(window, center(title))
        watch(80, "the tip stays closed while the pointer passes over")
        QTest.mouseMove(window, QPoint(14, 145))
        watch(tip.property("delay") + 80, "the tip stays closed after a pass")
        assert not opened and not tip.property("visible")
        QTest.mouseMove(window, center(title))
        until(lambda: tip.property("opened"), "the title tip to open")
        assert opened == [True] and tip.property("text") == record["title"]
        QTest.mouseMove(window, QPoint(14, 145))
        until(lambda: not tip.property("visible"), "the title tip to close")
    finally:
        _close(bridge, engine, window)


def test_tooltip_opens_at_its_item_after_layout_moves_it(tmp_path, monkeypatch):
    # The tip once mapped its position in a binding, evaluated before layouts
    # placed the item and never again: the Forge title tip opened hundreds of
    # pixels away, at the left edge below the thumbnail.
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.resize(1400, 900)
        _tip_settle(app)
        title = window.findChild(QObject, "forgeSelectedTitle")
        tip = window.findChild(QObject, "forgeSelectedTitleTip")
        root = window.contentItem()
        origin = title.mapToItem(root, QPointF(0, 0))
        tip.setProperty("delay", 0)  # Test layout independently of pointer dwell.
        tip.setProperty("text", "A long title that does not fit in the row")
        tip.setProperty("pointerX", float("nan"))
        tip.setProperty("visible", True)
        _tip_settle(app)
        anchor = tip.property("anchorPosition")
        assert (anchor.x(), anchor.y()) == (origin.x(), origin.y())
        width = tip.property("width")
        # Without a pointer the tip centers on its item.
        assert tip.property("x") == pytest.approx((title.width() - width) / 2, abs=1)
        assert tip.property("y") == pytest.approx(title.height() + 6, abs=1)
        tip.setProperty("visible", False)
        _tip_settle(app)
        # With a pointer it centers on the pointer, not the middle of a wide
        # title, and stays put while the pointer moves.
        tip.setProperty("pointerX", 500.0)
        tip.setProperty("visible", True)
        _tip_settle(app)
        assert tip.property("x") == pytest.approx(500 - width / 2, abs=1)
        tip.setProperty("pointerX", 100.0)
        watch(200, "the tip stays put while the pointer moves")
        assert tip.property("x") == pytest.approx(500 - width / 2, abs=1)
        # Near an edge it stays inside the window.
        tip.setProperty("visible", False)
        _tip_settle(app)
        tip.setProperty("pointerX", -origin.x())
        tip.setProperty("visible", True)
        _tip_settle(app)
        left = origin.x() + tip.property("x")
        assert left >= tip.property("margins") - 0.5
    finally:
        _close(bridge, engine, window)


def test_long_hint_wraps_clear_of_its_title_then_shrinks(tmp_path, monkeypatch):
    app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "Autumn", "MP4")]
    )
    try:
        window.resize(820, 584)
        _tip_settle(app)
        title = window.findChild(QObject, "forgeSelectedTitle")
        tip = window.findChild(QObject, "forgeSelectedTitleTip")
        text = tip.findChild(QObject, "liquidTooltipLabel")
        assert title.isVisible()
        tip.setProperty("delay", 0)
        tip.setProperty("text", "Autumn by the river " * 120)
        tip.open()
        for size in ((820, 584), (1160, 760), (820, 584)):
            window.resize(*size)
            _tip_settle(app)
            y = title.mapToScene(QPointF()).y()
            top = y + tip.property("y")
            bottom = top + tip.property("height")
            assert top >= tip.property("topMargin") - 0.5
            assert bottom <= window.height() - tip.property("margins") + 0.5
            assert bottom < y or top > y + title.height()
            assert 1 < text.property("lineCount") <= 12
            assert text.property("truncated")
        tip.setProperty("text", "See all\nTwo items")
        _tip_settle(app)
        until(lambda: text.property("lineCount") == 2, "the short hint to lay out")
        assert text.property("lineCount") == 2
        assert not text.property("truncated")
        assert 0 < tip.property("width") < 140
        assert 0 < tip.property("height") < 80
    finally:
        _close(bridge, engine, window)
