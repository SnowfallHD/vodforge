"""Retire outgoing hidden editors without claiming an intermittent native click fix."""

from PySide6.QtCore import QObject, QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled
from tests.test_qt_interaction_invariants import _close, _launch, _visual_descendants
from tests.test_qt_scene_port import saved, settle_popups, visual_item


def click(window, item):
    # The item must be drawn where it will stay before its centre is clicked.
    until(
        lambda: item.isVisible() and item.width() > 0 and item.height() > 0,
        "the item to be shown before it is clicked",
    )
    until_settled(window)
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(
        window, Qt.LeftButton, pos=QPoint(round(point.x()), round(point.y()))
    )
    until_settled(window)


def test_hidden_composer_retires_focus_then_watch_first_clicks_work(
    tmp_path, monkeypatch
):
    records = [saved(tmp_path, "First", "MP4"), saved(tmp_path, "Second", "MP4")]
    records[1]["channel"] = "Second channel"
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        window.resize(1400, 800)
        editor = window.findChild(QObject, "forgeUrlInput")
        editor.forceActiveFocus()
        assert window.property("editingText")
        bridge.select("Watch")
        until(
            lambda: (
                not editor.isVisible()
                and not editor.hasActiveFocus()
                and not window.property("editingText")
            ),
            "the hidden composer to give up focus",
        )
        assert not editor.isVisible()
        assert not editor.hasActiveFocus()
        assert not window.property("editingText")
        assert window.activeFocusItem().isVisible()
        trigger = visual_item(window.contentItem(), "watchHeroMoreButton")
        popup = window.findChild(QObject, "watchHeroMorePopup")
        click(window, trigger)
        until(lambda: popup.property("opened"), "the More popup to open")
        assert popup.property("visible")
        QTest.keyClick(window, Qt.Key_Escape)
        settle_popups(window)
        until(lambda: not popup.property("visible"), "the More popup to close")
        assert not popup.property("visible")
        assert not editor.hasActiveFocus()
        assert not window.property("editingText")
        # First pointer request after closing the popup still opens it.
        click(window, trigger)
        until(lambda: popup.property("visible"), "the More popup to open again")
        assert popup.property("visible")
        popup.close()
        bridge.navigateWatch("channels")

        def channel_cards():
            return [
                item
                for item in _visual_descendants(window.contentItem())
                if item.property("channel") is True
                and item.property("group") is not None
                and item.isVisible()
            ]

        until(lambda: len(channel_cards()) >= 2, "both channel cards to be shown")
        until(lambda: not popup.property("visible"), "the More popup to close")
        until_settled(window)
        cards = channel_cards()
        card = cards[1]
        group = card.property("group")
        if hasattr(group, "toVariant"):
            group = group.toVariant()
        viewport = window.findChild(QObject, "watchViewport")
        page = viewport.property("contentItem")
        page.setProperty(
            "contentY", max(0, card.mapToItem(page, QPointF(0, 0)).y() - 80)
        )
        click(window, card)
        until(
            lambda: bridge.watchScene["route"] == "group",
            "the channel card to open its group",
        )
        assert bridge.watchScene["route"] == "group"
        assert bridge.watchScene["groupTitle"] == group["title"]
        assert not window.property("editingText")
        assert not editor.hasActiveFocus()
        app.processEvents()
    finally:
        _close(bridge, engine, window)


def test_visible_shared_editor_focus_is_not_retired(tmp_path, monkeypatch):
    app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "First", "MP4")]
    )
    try:
        bridge.select("Library")
        editor = window.findChild(QObject, "headerSearchInput")
        until(editor.isVisible, "the search field to be shown")
        until_settled(window)
        editor.forceActiveFocus()
        app.processEvents()
        until(editor.hasActiveFocus, "the search field to take focus")
        bridge.select("Watch")
        until(lambda: bridge.selection == "Watch", "Watch to be selected")
        # Let the scene change finish: focus must still be held afterwards.
        until_settled(window)
        assert editor.isVisible()
        assert editor.hasActiveFocus()
        assert window.property("editingText")
    finally:
        _close(bridge, engine, window)


def test_tab_and_enter_remain_available_after_hidden_focus_retirement(
    tmp_path, monkeypatch
):
    _app, bridge, engine, window = _launch(
        tmp_path, monkeypatch, [saved(tmp_path, "First", "MP4")]
    )
    try:
        window.findChild(QObject, "forgeUrlInput").forceActiveFocus()
        bridge.select("Watch")
        until(
            lambda: not window.property("editingText"),
            "the hidden composer to give up focus",
        )
        until_settled(window)
        QTest.keyClick(window, Qt.Key_Tab)
        until(
            lambda: (
                window.activeFocusItem() is not None
                and window.activeFocusItem().isVisible()
            ),
            "Tab to reach a visible item",
        )
        assert window.activeFocusItem().isVisible()
        trigger = visual_item(window.contentItem(), "watchHeroMoreButton")
        trigger.forceActiveFocus()
        until(trigger.hasActiveFocus, "the More button to take focus")
        QTest.keyClick(window, Qt.Key_Return)
        more = window.findChild(QObject, "watchHeroMorePopup")
        until(lambda: more.property("visible"), "Return to open the More popup")
        assert more.property("visible")
    finally:
        _close(bridge, engine, window)
