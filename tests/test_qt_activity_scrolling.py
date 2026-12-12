"""Activity keeps its native selection while large logs are read and extended."""

import time

import pytest
from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest

from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import wait_for_scene_frame
from yt_downloader.qt_quick import main as qt_main


def _scrollable_tail(window):
    view = window.findChild(QObject, "activityLogViewport").property("contentItem")
    wait_for_scene_frame(window)
    deadline = time.monotonic() + 3
    while not (
        view.property("atYEnd") and view.property("contentY") > view.property("originY")
    ):
        assert time.monotonic() < deadline, (
            "The newest entry never became visible in a scrollable viewport"
        )
        QTest.qWait(10)
    return view


@pytest.mark.parametrize("select_from_menu", [True, False])
def test_large_activity_log_keeps_history_selection_and_scroll_position(
    tmp_path, monkeypatch, select_from_menu
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        # Use the normal append path. Include astral characters and literal markup.
        lines = [
            f"entry {i:04} 🌙 <b>plain text</b> " + "data " * 8 for i in range(2500)
        ]
        bridge._append_activity_line("\n".join(lines))
        bridge.selectHome("Activity")
        view = _scrollable_tail(window)
        log = window.findChild(QObject, "activityLogText")
        shown = log.property("text")
        assert shown.endswith(lines[-1]) and lines[0] not in shown
        assert len(shown) < 10_000 and view.property("atYEnd")
        view.setProperty("contentY", 0)
        app.processEvents()
        assert log.property("text").endswith(shown)
        assert len(log.property("text")) > len(shown)
        assert view.property("contentY") > 0
        log.select(70, 95)
        selected = log.property("selectedText")
        assert selected
        top = view.property("contentY")
        bridge._append_activity_line("new event")
        app.processEvents()
        bridge.selectHome("Watch")
        bridge.selectHome("Activity")
        app.processEvents()
        assert log.property("selectedText") == selected
        assert view.property("contentY") == pytest.approx(top, abs=1)
        log.forceActiveFocus()
        if select_from_menu:
            log.selectAll()
        else:
            QTest.keySequence(window, QKeySequence(QKeySequence.StandardKey.SelectAll))
        assert lines[0] in log.property("selectedText")
        assert log.property("selectedText").endswith("new event")
    finally:
        _close(bridge, engine, window)


def test_log_rotation_tracks_utf16_offsets(tmp_path, monkeypatch):
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        monkeypatch.setattr(qt_main, "ACTIVITY_LOG_RENDER_CHARS", 45)
        bridge._append_activity_line("🌙 multiline\n" + "x" * 24)
        before = bridge.activityLog
        start = bridge.activityLogStart
        bridge._append_activity_line("new " + "y" * 20)
        full = before + "\nnew " + "y" * 20
        dropped = full.removesuffix(bridge.activityLog)
        assert bridge.activityLogStart == start + len(dropped.encode("utf-16-le")) // 2
        assert bridge.activityLog == "new " + "y" * 20
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("enlarge_after_open", [False, True])
def test_wide_activity_view_shows_the_latest_entry_and_can_scroll_back(
    tmp_path, monkeypatch, enlarge_after_open
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        if not enlarge_after_open:
            window.resize(2560, 1440)
        text = "start " + "word " * 45_000 + "latest entry"
        bridge._append_activity_line(text)
        bridge.selectHome("Activity")
        if enlarge_after_open:
            _scrollable_tail(window)
            window.resize(2560, 1440)
        view = _scrollable_tail(window)
        log = window.findChild(QObject, "activityLogText")
        tail = log.property("text")
        assert 8192 < len(tail) < len(text)
        assert tail.endswith("latest entry")
        view.setProperty("contentY", view.property("originY"))
        app.processEvents()
        assert len(log.property("text")) > len(tail)
        assert view.property("contentY") > view.property("originY")
    finally:
        _close(bridge, engine, window)


def test_log_search_is_literal_wraps_and_keeps_the_original_selection(
    tmp_path, monkeypatch
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.resize(820, 584)
        bridge._append_activity_line(
            "İ 🌙 [test].* item\n" + "ordinary event\n" * 1600 + "🪴 [TEST].* end"
        )
        bridge.selectHome("Activity")
        view = _scrollable_tail(window)
        log = window.findChild(QObject, "activityLogText")
        query = window.findChild(QObject, "activityFindInput")
        result = window.findChild(QObject, "activityFindResult")
        assert "[test]" not in log.property("text")
        QTest.keySequence(window, QKeySequence(QKeySequence.StandardKey.Find))
        app.processEvents()
        assert query.hasActiveFocus()
        query.setProperty("text", "[test].*")
        QTest.keyClick(window, Qt.Key_Return)
        assert log.property("selectedText") == "[test].*"
        assert result.property("text") == "1 of 2"
        assert view.property("contentY") < view.height()
        QTest.keyClick(window, Qt.Key_Return, Qt.ShiftModifier)
        assert log.property("selectedText") == "[TEST].*"
        assert result.property("text") == "2 of 2"
        bridge._append_activity_line("A later line")
        app.processEvents()
        assert log.property("selectedText") == "[TEST].*"
        query.setProperty("text", "(missing)")
        QTest.keyClick(window, Qt.Key_Return)
        assert result.property("text") == "No matches"
        latest = window.findChild(QObject, "activityGoToEnd")
        latest.activated.emit()
        app.processEvents()
        assert not log.property("selectedText")
        assert view.property("atYEnd")
        assert log.property("text") == bridge.activityLog
        window.findChild(QObject, "activityRecovery").activated.emit()
        app.processEvents()
        assert bridge.selection == "Library"
        assert bridge.libraryScene["route"] == "folders"
        assert bridge.libraryFolders["mode"] == "issues"
    finally:
        _close(bridge, engine, window)
