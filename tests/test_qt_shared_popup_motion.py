"""The app-owned dropdown owner reuses liquid motion without resizing hit bounds."""

import pytest
from PySide6.QtCore import QEventLoop, QObject, QTimer
from PySide6.QtTest import QTest

from tests.qt_waits import TIMEOUT_SECONDS, until
from tests.test_qt_interaction_invariants import _close, _launch


def wait_until(condition, what, timeout_ms=None):
    """Wait for a state: slow (software-rendered CI) runners start and finish
    animations at different times, but must pass through the same states.

    ``timeout_ms`` is accepted for older callers; the shared limit applies.
    """
    until(condition, what)


def midway(popup):
    return popup.property("visible") and 0 < popup.property("reveal") < 1


def wait_until_midway(popup, what):
    """Stop on the animation frame itself; polling can step over a short motion."""
    if midway(popup):
        return
    loop = QEventLoop()

    def check():
        if midway(popup):
            loop.quit()

    popup.revealChanged.connect(check)
    # Only a limit for a motion that never starts; the signal ends the wait.
    limit = QTimer()
    limit.setSingleShot(True)
    limit.timeout.connect(loop.quit)
    limit.start(int(TIMEOUT_SECONDS * 1000))
    try:
        loop.exec()
    finally:
        limit.stop()
        popup.revealChanged.disconnect(check)
    assert midway(popup), f"Timed out waiting for {what}"


@pytest.mark.parametrize("reduced", [False, True])
def test_page_entrance_leaves_one_interactive_destination(
    tmp_path, monkeypatch, reduced
):
    from yt_downloader.qt_quick import main as qt_main

    monkeypatch.setattr(qt_main, "_system_reduced_motion", lambda: reduced)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        body = window.findChild(QObject, "workspace")
        assert body.opacity() == 1
        library = window.findChild(QObject, "libraryBrowseScene")
        watch = window.findChild(QObject, "watchBrowseScene")
        bridge.selectHome("Library")
        assert library.isVisible() and library.isEnabled() and not watch.isVisible()
        assert body.opacity() == 1 if reduced else 0.65 <= body.opacity() < 1
        bridge.selectHome("Watch")
        assert watch.isVisible() and watch.isEnabled() and not library.isVisible()
        if reduced:
            assert body.opacity() == 1
        else:
            wait_until(lambda: body.opacity() == 1, "Watch entrance")
        bridge.selectHome("Watch")
        assert body.opacity() == 1
        bridge.setWatchSearch("an")
        wait_until(lambda: body.opacity() == 1, "search results")
        bridge.setWatchSearch("another")
        assert body.opacity() == 1
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("reduced", [False, True])
def test_dialog_opens_in_place_and_never_holds_an_outgoing_click(
    tmp_path, monkeypatch, reduced
):
    from yt_downloader.qt_quick import main as qt_main

    monkeypatch.setattr(qt_main, "_system_reduced_motion", lambda: reduced)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        dialog = window.findChild(QObject, "downloadSettingsPopup")
        content = dialog.property("contentItem")
        face = dialog.property("background")
        for interrupt in (True, False):
            dialog.open()
            assert dialog.property("opened") and face.opacity() == 1
            assert not window.property("menuNavigationAllowed")
            origin = face.mapToScene(face.boundingRect().topLeft())
            if reduced:
                assert content.opacity() == 1
            else:
                assert 0 < content.opacity() < 1
                if not interrupt:
                    wait_until(lambda: content.opacity() == 1, "dialog content")
            assert face.mapToScene(face.boundingRect().topLeft()) == origin
            dialog.close()
            assert not dialog.property("visible")
            assert content.opacity() == 1
            assert window.property("menuNavigationAllowed")
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("reduced", [False, True])
def test_composer_dropdown_liquid_open_close(tmp_path, monkeypatch, reduced):
    from yt_downloader.qt_quick import main as qt_main

    monkeypatch.setattr(qt_main, "_system_reduced_motion", lambda: reduced)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        popup = window.findChild(QObject, "forgeFormatPopup")
        trigger = window.findChild(QObject, "forgeFormatButton")
        popup.setProperty("anchorItem", trigger)
        popup.open()
        assert popup.property("liquidMotion") is True
        if reduced:
            until(lambda: popup.property("reveal") == 1, "the popup to open")
            assert popup.property("reveal") == 1
        else:
            assert popup.property("reveal") == 0
            wait_until_midway(popup, "the open animation part-way")
        width, height = popup.property("width"), popup.property("height")
        wait_until(
            lambda: popup.property("reveal") == 1, "the open animation to finish"
        )
        assert (popup.property("width"), popup.property("height")) == (width, height)
        popup.close()
        if reduced:
            until(lambda: not popup.property("visible"), "the popup to close")
            assert not popup.property("visible")
        else:
            wait_until_midway(popup, "the close animation part-way")
            partway = popup.property("reveal")
            popup.open()
            assert popup.property("reveal") == partway, "Reopening cannot snap to zero"
            wait_until(lambda: popup.property("reveal") == 1, "the reopen to finish")
            popup.close()
            wait_until(lambda: not popup.property("visible"), "the popup to close")
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("dismissal", ["escape", "trigger"])
def test_trigger_reopens_during_liquid_exit_without_extra_click(
    tmp_path, monkeypatch, dismissal
):
    from PySide6.QtCore import Qt

    from tests.test_qt_click_reliability import center
    from yt_downloader.qt_quick import main as qt_main

    # This test is about the animated exit; a runner with the system "Reduce
    # motion" setting on would make the exit instant.
    monkeypatch.setattr(qt_main, "_system_reduced_motion", lambda: False)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        popup = window.findChild(QObject, "forgeFormatPopup")
        trigger = window.findChild(QObject, "forgeFormatButton")

        def press_trigger():
            QTest.mouseClick(window, Qt.LeftButton, pos=center(trigger))

        press_trigger()
        wait_until(
            lambda: popup.property("visible") and popup.property("reveal") == 1,
            "the popup to open",
        )
        if dismissal == "escape":
            QTest.keyClick(window, Qt.Key_Escape)
        else:
            press_trigger()
        wait_until_midway(popup, "the exit animation part-way")
        press_trigger()
        # A new click during the exit must reopen without the popup ever
        # disappearing in between.
        closed_in_between = []

        def reopened():
            if not popup.property("visible"):
                closed_in_between.append(True)
            return popup.property("reveal") == 1 and not popup.property(
                "exitInProgress"
            )

        wait_until(reopened, "the popup to reopen")
        assert not closed_in_between, "A new click during exit must reopen"
        press_trigger()
        wait_until(lambda: not popup.property("visible"), "the popup to close")
    finally:
        _close(bridge, engine, window)
