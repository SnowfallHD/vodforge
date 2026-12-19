"""Application fullscreen uses one main-window owner, preserving Qt restore state."""

import sys

import pytest
from PySide6.QtCore import QMetaObject, QObject, Qt
from PySide6.QtGui import QWindow
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled, watch
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import visual_item


def settle(app):
    until_settled()
    app.processEvents()


def wait_for_state(window, visibility):
    until(lambda: window.visibility() == visibility, f"the window to be {visibility}")
    until_settled(window)


def toggle(window):
    assert QMetaObject.invokeMethod(window, "toggleApplicationFullscreen")


@pytest.mark.parametrize("maximized", [False, True])
def test_application_fullscreen_repeated_toggle_restores_prior_state_and_geometry(
    tmp_path, monkeypatch, maximized
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        shortcut = window.findChild(QObject, "mainFullscreenToggle")
        assert shortcut is not None
        assert shortcut.property("context") == Qt.WindowShortcut
        assert bool(shortcut.property("enabled")) == (sys.platform == "win32")
        window.showNormal()
        window.setGeometry(47, 63, 1080, 710)
        settle(app)
        normal = window.geometry()
        if maximized:
            window.showMaximized()
            wait_for_state(window, QWindow.Maximized)
        original = window.visibility()
        geometry = window.geometry()
        for _ in range(3):
            toggle(window)
            wait_for_state(window, QWindow.FullScreen)
            until(
                lambda: window.geometry() == window.screen().geometry(),
                "the window to cover the screen",
            )
            assert window.visibility() == QWindow.FullScreen
            assert window.geometry() == window.screen().geometry()
            header = window.findChild(QObject, "focusHeader")
            assert header.y() == pytest.approx(5)
            toggle(window)
            wait_for_state(window, original)
            until(
                lambda: window.geometry() == geometry,
                "the window to return to its earlier geometry",
            )
            assert window.visibility() == original
            assert window.geometry() == geometry
        if maximized:
            window.showNormal()
            wait_for_state(window, QWindow.Windowed)
            until(
                lambda: window.geometry() == normal,
                "the window to return to its normal geometry",
            )
            assert window.geometry() == normal
    finally:
        _close(bridge, engine, window)


def test_fullscreen_escape_restores_maximized_and_modal_escape_priority(
    tmp_path, monkeypatch
):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        window.showMaximized()
        wait_for_state(window, QWindow.Maximized)
        toggle(window)
        wait_for_state(window, QWindow.FullScreen)
        popup = window.findChild(QObject, "downloadSettingsPopup")
        QMetaObject.invokeMethod(popup, "open")
        until(lambda: popup.property("opened"), "Settings to open")
        escape = window.findChild(QObject, "mainFullscreenEscape")
        assert not escape.property("enabled")
        QMetaObject.invokeMethod(popup, "close")
        until(lambda: not popup.property("visible"), "Settings to close")
        window.requestActivate()
        until(
            lambda: window.isActive() and escape.property("enabled"),
            "the window to be active with its Escape shortcut ready",
        )
        QTest.keyClick(window, Qt.Key_Escape)
        until(
            lambda: window.visibility() == QWindow.Maximized,
            "Escape to leave fullscreen",
        )
        settle(app)
        assert window.visibility() == QWindow.Maximized
    finally:
        _close(bridge, engine, window)


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Actual Windows F11 dispatch; other hosts test shared controller",
)
def test_windows_f11_with_focused_input_and_another_window(tmp_path, monkeypatch):
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    other = QQuickWindow()
    try:
        editor = visual_item(window.contentItem(), "forgeUrlInput")
        window.requestActivate()
        editor.forceActiveFocus()
        editor.setProperty("text", "Fictional preserved input")
        settle(app)
        until(lambda: editor.hasActiveFocus(), "the link field to take focus")
        for _ in range(2):
            QTest.keyClick(window, Qt.Key_F11)
            wait_for_state(window, QWindow.FullScreen)
            assert window.visibility() == QWindow.FullScreen
            QTest.keyClick(window, Qt.Key_F11)
            wait_for_state(window, QWindow.Windowed)
            assert window.visibility() == QWindow.Windowed
            assert editor.property("text") == "Fictional preserved input"
            assert editor.hasActiveFocus()
        other.show()
        other.requestActivate()
        assert QTest.qWaitForWindowExposed(other, 5000)
        settle(app)
        QTest.keyClick(other, Qt.Key_F11)
        watch(75, "F11 in another window leaves the main window alone")
        assert window.visibility() == QWindow.Windowed, (
            "Main app shortcut must not capture another presentation window"
        )
    finally:
        other.close()
        _close(bridge, engine, window)
