"""Synthetic offscreen pointer checks; not native macOS acceptance evidence."""

import pytest
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QMetaObject,
    QObject,
    QPoint,
    QPointF,
    Qt,
)
from PySide6.QtGui import QCursor
from PySide6.QtQuick import QQuickItem
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled, watch
from tests.test_qt_scene_port import (
    make_job,
    qt_app,
    qt_main,
    saved,
    settle_popups,
    visual_item,
)


@pytest.fixture
def run_scene(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    QQuickStyle.setStyle("Basic")
    bridge = qt_main.Bridge(None)
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = qt_main.SHOWCASE_ID
    bridge._runtime.history = [saved(tmp_path, "One", "MP4")]
    bridge._runtime.active_job = make_job(tmp_path)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    window.show()
    app.processEvents()
    # QTest offscreen events do not own the hardware cursor. Mirror their
    # delivered global coordinates only for the public pointer-query oracle.
    window.setProperty("qaPointerPosition", window.mapToGlobal(QPoint(2, 2)))
    monkeypatch.setattr(QCursor, "pos", lambda: window.property("qaPointerPosition"))
    QTest.mouseMove(window, QPoint(2, 2))
    until_settled(window)
    button = window.findChild(QObject, "allRunsButton")
    popup = window.findChild(QObject, "allRunsPopup")
    yield app, bridge, window, button, popup
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    bridge.close()


def wait_visible(popup, visible, timeout_ms=2000):
    """Poll for the popup's state: hover timers fire later on slow runners."""
    until(
        lambda: popup.property("visible") == visible,
        f"popup visible={visible}",
        timeout=max(timeout_ms / 1000, 10),
    )


def _hover_close_timers(window):
    deck = window.findChild(QObject, "forgeRunDeck")
    return [
        timer
        for timer in (deck.findChildren(QObject) if deck else [])
        if timer.inherits("QQmlTimer")
    ]


def move(window, point):
    window.setProperty("qaPointerPosition", window.mapToGlobal(point.toPoint()))
    QTest.mouseMove(window, QPoint(round(point.x()), round(point.y())))
    # The move is reported on the next event loop turn. It then either opens
    # the list or starts the timer that closes it.
    until_settled(window)
    timers = _hover_close_timers(window)
    until(
        lambda: not any(timer.property("running") for timer in timers),
        "the hover close timer to finish",
    )
    until_settled(window)


def test_edge_touch_and_held_face_across_padding_and_seam(run_scene):
    _app, _bridge, window, button, popup = run_scene
    face = button.findChild(QObject, "allRunsTriggerFace")
    center = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    move(window, center)
    wait_visible(popup, True)
    assert button.property("held")
    assert "/pressed/" in face.property("source").toString()
    content = popup.property("contentItem")
    bottom = content.mapToScene(
        QPointF(0, content.height() + popup.property("padding"))
    ).y()
    top = button.mapToScene(QPointF(0, 0)).y()
    assert bottom == pytest.approx(top, abs=0.01)
    # Repeated crossings include the frame's 9px padding, excluded previously.
    for dy in (-1, -5, -9, -1, 0, 1, -1, 1):
        move(window, QPointF(center.x(), top + dy))
        wait_visible(popup, True)
        assert button.property("held")
        assert "/pressed/" in face.property("source").toString()
    move(window, QPointF(2, 2))
    assert not button.property("hovered")
    until(lambda: not popup.property("visible"), "the list to close")
    settle_popups(window)
    wait_visible(popup, False)
    assert not button.property("held")
    assert "/normal/" in face.property("source").toString()


def test_click_navigates_without_another_press_face_or_toggle(run_scene):
    app, bridge, window, button, popup = run_scene
    face = button.findChild(QObject, "allRunsTriggerFace")
    point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    move(window, point)
    before = face.property("source")
    QTest.mousePress(
        window, Qt.LeftButton, Qt.NoModifier, QPoint(round(point.x()), round(point.y()))
    )
    app.processEvents()
    assert face.property("source") == before
    wait_visible(popup, True)
    QTest.mouseRelease(
        window, Qt.LeftButton, Qt.NoModifier, QPoint(round(point.x()), round(point.y()))
    )
    app.processEvents()
    assert bridge.selection == "Library"
    settle_popups(window)
    wait_visible(popup, False)


@pytest.mark.parametrize("gesture", ["ellipsis", "right_click"])
def test_overflow_actions_keep_owner_and_anchor_alive(run_scene, gesture):
    app, bridge, window, button, popup = run_scene
    center = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    move(window, center)
    card = visual_item(popup.property("contentItem"), "allRunsCard_0")
    assert card.property("showActions")
    owner = card.property("record")["runId"]
    selection = bridge.selection
    if gesture == "ellipsis":
        action = card.findChild(QObject, "allRunsAction")
        QMetaObject.invokeMethod(action, "activated")
    else:
        point = card.mapToScene(QPointF(card.width() / 2, card.height() / 2))
        QTest.mouseClick(
            window,
            Qt.RightButton,
            Qt.NoModifier,
            QPoint(round(point.x()), round(point.y())),
        )
    app.processEvents()
    actions = window.findChild(QObject, "runActionsPopup")
    assert actions.property("visible")
    assert bridge.selection == selection
    # Moving into the actions must not retire the overflow delegate/anchor.
    content = actions.property("contentItem")
    move(window, content.mapToScene(QPointF(20, 20)))
    wait_visible(popup, True)
    assert actions.property("visible")
    assert card.property("record")["runId"] == owner


@pytest.mark.parametrize("side", ["top", "bottom", "tight"])
def test_window_edge_clamping_keeps_edge_contact(run_scene, side):
    app, _bridge, window, _button, popup = run_scene
    # A fixed window-space surface avoids the Forge ColumnLayout rearranging
    # the synthetic anchor as another layout child.
    parent = QQuickItem(window.contentItem())
    parent.setWidth(window.width())
    parent.setHeight(300)
    popup.setProperty("parent", parent)
    anchor = QQuickItem(parent)
    anchor.setWidth(120)
    anchor.setX(parent.width() - 120)
    if side == "top":
        anchor.setY(2)
        anchor.setHeight(24)
    elif side == "bottom":
        anchor.setY(parent.height() - 26)
        anchor.setHeight(24)
    else:
        anchor.setY(20)
        anchor.setHeight(parent.height() - 40)
    popup.setProperty("anchorItem", anchor)
    popup.open()
    assert QMetaObject.invokeMethod(popup, "reposition")
    app.processEvents()
    y, height = popup.property("y"), popup.property("height")
    assert y >= 0
    assert y + height <= parent.height()
    assert y + height == pytest.approx(anchor.y(), abs=0.01) or y == pytest.approx(
        anchor.y() + anchor.height(), abs=0.01
    )
    assert popup.property("x") >= 0
    assert popup.property("x") + popup.property("width") <= parent.width()
    if side == "tight":
        assert height == pytest.approx(20)
    popup.close()
    anchor.deleteLater()
    parent.deleteLater()


def test_hovering_overflow_ellipsis_keeps_listing_open(run_scene):
    _app, _bridge, window, button, popup = run_scene
    move(window, button.mapToScene(QPointF(button.width() / 2, button.height() / 2)))
    card = visual_item(popup.property("contentItem"), "allRunsCard_0")
    action = card.findChild(QObject, "allRunsAction")
    move(window, action.mapToScene(QPointF(action.width() / 2, action.height() / 2)))
    until(lambda: action.property("hovered"), "the action to be hovered")
    watch(250, "the list to stay open under the hovered action")
    assert action.property("hovered")
    wait_visible(popup, True)


def test_stale_hover_delivery_after_pointer_left_cannot_open(run_scene, monkeypatch):
    from PySide6.QtGui import QCursor

    _app, _bridge, window, button, popup = run_scene
    # A delayed Qt hover can arrive after native resize/capture moved the real
    # pointer elsewhere. Keep the current global position independently away.
    monkeypatch.setattr(QCursor, "pos", lambda: window.mapToGlobal(QPoint(2, 2)))
    move(window, button.mapToScene(QPointF(button.width() / 2, button.height() / 2)))
    assert button.findChild(QObject, "allRunsPointerArea").property("containsMouse")
    assert not button.property("hovered")
    settle_popups(window)
    wait_visible(popup, False)


@pytest.mark.parametrize("size", [(820, 560), (1400, 900)])
def test_primed_hover_is_retired_on_resize_with_pointer_at_corner(
    run_scene, monkeypatch, size
):
    from PySide6.QtGui import QCursor

    _app, _bridge, window, button, popup = run_scene
    move(window, button.mapToScene(QPointF(button.width() / 2, button.height() / 2)))
    wait_visible(popup, True)
    # No Qt move delivery: native resize capture can keep containsMouse stale.
    monkeypatch.setattr(
        QCursor,
        "pos",
        lambda: window.mapToGlobal(QPoint(window.width() - 2, window.height() - 2)),
    )
    for width, height in (size, (1100, 740), size):
        window.resize(width, height)
        until_settled(window)
        watch(150, "the list to stay closed after the resize")
        settle_popups(window)
        wait_visible(popup, False)
    popup.close()
    window.resize(1100, 740)
    until_settled(window)
    watch(150, "the list to stay closed after the resize")
    settle_popups(window)
    wait_visible(popup, False)


@pytest.mark.parametrize("primed", [False, True])
def test_held_corner_cross_requires_release_and_new_motion(run_scene, primed):
    _app, bridge, window, button, popup = run_scene
    center = lambda: button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    if primed:
        move(window, center())
        wait_visible(popup, True)
    corner = QPoint(window.width() - 2, window.height() - 2)
    move(window, QPointF(corner))
    settle_popups(window)
    wait_visible(popup, False)
    QTest.mousePress(window, Qt.LeftButton, pos=corner)
    assert bridge.isPointerPressed()
    move(window, center())
    settle_popups(window)
    wait_visible(popup, False)
    QTest.mouseRelease(window, Qt.LeftButton, pos=center().toPoint())
    watch(120, "the list to stay closed after the release")
    settle_popups(window)
    wait_visible(popup, False)
    move(window, center() + QPointF(1, 0))
    wait_visible(popup, True)
    popup.close()
    for size in ((1400, 900), (820, 560), (1100, 740), (820, 560)):
        window.resize(*size)
        until_settled(window)
        watch(130, "the list to stay closed after the resize")
        settle_popups(window)
        wait_visible(popup, False)
    move(window, center())
    wait_visible(popup, True)


@pytest.mark.parametrize("dismiss", ["resize", "keyboard"])
def test_pending_motion_cannot_reopen_after_geometry_or_dismiss(run_scene, dismiss):
    _app, _bridge, window, button, popup = run_scene
    point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    move(window, point)
    wait_visible(popup, True)
    # Queue another legitimate move, then invalidate it before the deferred
    # admission callback. Neither resize nor Escape may resurrect that motion.
    point += QPointF(1, 0)
    window.setProperty("qaPointerPosition", window.mapToGlobal(point.toPoint()))
    QTest.mouseMove(window, point.toPoint())
    if dismiss == "resize":
        window.resize(1400, 900)
    else:
        QTest.keyClick(window, Qt.Key_Escape)
    watch(160, "the cancelled move not to reopen the list")
    settle_popups(window)
    wait_visible(popup, False)


def test_public_pointer_query_checks_live_rect_visibility_and_stale_item(run_scene):
    _app, bridge, window, button, _popup = run_scene
    point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    window.setProperty("qaPointerPosition", window.mapToGlobal(point.toPoint()))
    assert bridge.isPointerOverItem(button)
    window.setProperty("qaPointerPosition", window.mapToGlobal(QPoint(2, 2)))
    assert not bridge.isPointerOverItem(button)
    window.setProperty("qaPointerPosition", window.mapToGlobal(point.toPoint()))
    button.setEnabled(False)
    assert not bridge.isPointerOverItem(button)
    button.setEnabled(True)
    item = QQuickItem(window.contentItem())
    item.setWidth(10)
    item.setHeight(10)
    item.setVisible(False)
    assert not bridge.isPointerOverItem(item)
    item.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not bridge.isPointerOverItem(item)


@pytest.mark.parametrize("cover", ["options_panel", "run_menu", "notice"])
def test_all_runs_list_does_not_open_through_what_is_in_front(run_scene, cover):
    """Field report: with a menu or the Options panel open, hovering where the
    All runs button sits underneath opened the list anyway."""
    app, _bridge, window, button, popup = run_scene
    center = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    if cover == "options_panel":
        panel = window.findChild(QObject, "optionsMenu")
        QMetaObject.invokeMethod(panel, "open")
        app.processEvents()
        settle_popups(window)
        assert panel.property("visible")
    elif cover == "run_menu":
        # Open a deck card's menu, as a right-click on the card does.
        from PySide6.QtCore import Q_ARG

        deck = window.findChild(QObject, "forgeRunDeck")
        record = deck.property("visibleRecords").toVariant()[0]
        trigger = window.findChild(QObject, "runDeckHeading")
        QMetaObject.invokeMethod(
            deck,
            "showActions",
            Q_ARG("QVariant", record),
            Q_ARG("QVariant", trigger),
            Q_ARG("QVariant", None),
        )
        app.processEvents()
        assert window.findChild(QObject, "runActionsPopup").property("visible")
    else:
        notice = window.findChild(QObject, "operationNotice")
        notice.setProperty("message", "A notice over the page.")
        notice.setProperty("x", center.x() - 40)
        notice.setProperty("y", center.y() - 20)
        QMetaObject.invokeMethod(notice, "open")
        until(lambda: notice.property("visible"), "the notice to open")
        until_settled(window)
        assert notice.property("visible")
    move(window, center)
    move(window, QPointF(center.x() + 1, center.y()))
    watch(200, "the list to stay closed behind what is in front")
    assert not popup.property("visible")
    assert not button.property("hovered")


def test_docked_mini_player_leaves_run_actions_and_saved_cards_clear(
    run_scene, tmp_path
):
    from PySide6.QtCore import QUrl

    _app, bridge, window, button, _popup = run_scene
    bridge._runtime.history = [
        saved(tmp_path, name, "MP4") for name in ("One", "Two", "Three", "Four")
    ]
    bridge.historyChanged.emit()
    bridge._playback_url = QUrl.fromLocalFile(str(tmp_path / "Playing.mp4"))
    bridge.playbackUrlChanged.emit()
    mini = window.findChild(QObject, "miniPlayer")
    deck = window.findChild(QObject, "forgeRunDeck")
    until(
        lambda: len(deck.property("allRunsRecords").toVariant()) == 5,
        "the run deck to list five runs",
    )
    records = deck.property("allRunsRecords").toVariant()
    assert len(records) == 5
    bridge.selectRunRecord(records[3]["selectionKey"])
    for width, height, count in ((1440, 817, 4), (820, 584, 2), (920, 730, 3)):
        window.resize(width, height)
        for corner in (3, 2, 0, 1):
            mini.setProperty("corner", corner)
            mini.snap(False)
            until(
                lambda: (
                    mini.isVisible()
                    and not deck.mapRectToScene(deck.boundingRect()).intersects(
                        mini.mapRectToScene(mini.boundingRect())
                    )
                ),
                "the mini player to dock clear of the run deck",
            )
            until_settled(window)
            panel = deck.mapRectToScene(deck.boundingRect())
            video = mini.mapRectToScene(mini.boundingRect())
            assert mini.isVisible() and not panel.intersects(video)
            if corner >= 2:
                assert (
                    max(video.left() - panel.right(), panel.left() - video.right())
                    >= 10
                )
            rows = deck.property("visibleRecords").toVariant()
            assert len(rows) == (count if corner >= 2 else 4)
            assert rows[0]["kind"] == "active"
            assert records[3]["selectionKey"] in [r["selectionKey"] for r in rows]
            assert panel.contains(button.mapRectToScene(button.boundingRect()))
            (action,) = [
                control
                for name in ("forgeRunActionsButton", "forgeControl0")
                if (control := window.findChild(QObject, name)).isVisible()
            ]
            assert action.width() > 60
            assert panel.contains(action.mapRectToScene(action.boundingRect()))


def test_mini_player_blocks_only_the_covered_part_of_all_runs(run_scene, tmp_path):
    from PySide6.QtCore import QUrl

    _app, bridge, window, button, popup = run_scene
    window.resize(1440, 817)
    bridge._playback_url = QUrl.fromLocalFile(str(tmp_path / "Playing.mp4"))
    bridge.playbackUrlChanged.emit()
    mini = window.findChild(QObject, "miniPlayer")
    until(lambda: mini.isVisible(), "the mini player to appear")
    until_settled(window)
    video = window.findChild(QObject, "miniVideoSurface")
    center = button.mapToScene(button.boundingRect().center())
    assert not mini.contains(mini.mapFromScene(center))
    # Dragging over the controls must shield them until the player docks.
    mini.setX(center.x() - mini.width() / 2)
    assert mini.isVisible() and video.contains(video.mapFromScene(center))
    for offset in (-12, 0, 12):
        move(window, center + QPointF(offset, 0))
        assert not popup.property("visible")
        assert not button.property("held")
        assert not bridge.isPointerOverItem(button)

    # The uncovered half still admits the list. Its frame sits above the
    # video, so crossing back into their shared area must keep the list open.
    mini.setX(center.x())
    move(window, center - QPointF(12, 0))
    wait_visible(popup, True)
    frame = popup.property("contentItem").parentItem()
    overlap = center + QPointF(12, -40)
    assert video.contains(video.mapFromScene(overlap))
    assert frame.contains(frame.mapFromScene(overlap))
    move(window, overlap)
    assert bridge.isPointerOverItem(frame)
    assert popup.property("visible")
    move(window, center + QPointF(12, 0))
    wait_visible(popup, False)
    assert not button.property("held")

    bridge._playback_url = QUrl()
    bridge.playbackUrlChanged.emit()
    until(lambda: not mini.isVisible(), "the mini player to go away")
    until_settled(window)  # The deck lays out again without the player.
    assert not mini.isVisible() and not popup.property("visible")
    center = button.mapToScene(button.boundingRect().center())
    move(window, center)
    wait_visible(popup, True)


def test_pointer_query_reports_a_control_covered_by_an_open_popup(run_scene):
    app, bridge, window, button, _popup = run_scene
    center = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    window.setProperty("qaPointerPosition", window.mapToGlobal(center.toPoint()))
    assert bridge.isPointerOverItem(button)
    panel = window.findChild(QObject, "optionsMenu")
    QMetaObject.invokeMethod(panel, "open")
    app.processEvents()
    settle_popups(window)
    assert not bridge.isPointerOverItem(button)
    QMetaObject.invokeMethod(panel, "close")
    settle_popups(window)
    until(lambda: bridge.isPointerOverItem(button), "the button to be uncovered")
    assert bridge.isPointerOverItem(button)


def test_arrow_keys_hold_a_run_by_identity_and_escape_restores_button(run_scene):
    app, bridge, window, button, popup = run_scene
    button.forceActiveFocus()
    QTest.keyClick(window, Qt.Key_Down)
    wait_visible(popup, True)
    settle_popups(window)
    listing = window.findChild(QObject, "allRunsScrollView")
    assert listing.hasActiveFocus()
    assert listing.property("currentIndex") == 0
    QTest.keyClick(window, Qt.Key_Down)
    assert listing.property("currentIndex") == 1
    deck = window.findChild(QObject, "forgeRunDeck")
    intended = deck.property("keyboardRun")
    assert intended
    # A completed entry moves up when the active run retires.
    bridge._runtime.active_job = None
    bridge._emit_run_deck()
    app.processEvents()
    assert listing.property("currentIndex") == 0
    assert deck.property("keyboardRun") == intended
    QTest.keyClick(window, Qt.Key_Return)
    settle_popups(window)
    wait_visible(popup, False)
    assert bridge.selection == "Forge"
    assert bridge.forgeSelection["selectionKey"] == intended
    assert button.hasActiveFocus()
    QTest.keyClick(window, Qt.Key_Up)
    wait_visible(popup, True)
    QTest.keyClick(window, Qt.Key_Escape)
    settle_popups(window)
    wait_visible(popup, False)
    assert button.hasActiveFocus()
    assert not deck.property("keyboardRun")
