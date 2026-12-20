"""Waits for Qt tests that end on an observed state, never on elapsed time.

A test that sleeps for a fixed time passes on a fast machine and fails when a
busy one has not drawn, opened or delivered yet. Use these instead:

* ``until(condition, what)`` when the test knows the state it needs.
* ``until_settled(window)`` when it only needs the scene drawn and at rest.
* ``watch(milliseconds, what)`` when it checks that something does *not*
  happen, which has no state to wait for. This is the only timed wait.

A popup's ``opened`` only says its animation is over. With Reduce Motion on
(GitHub's Macs) that is before its first layout, when its rows still share one
position. Call ``until_settled`` as well before clicking or measuring in it.

``tests/test_qt_wait_discipline.py`` keeps other timed waits out of Qt tests.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickWindow
from shiboken6 import isValid

T = TypeVar("T")

# Generous on purpose: the limit only matters when the state never arrives.
TIMEOUT_SECONDS = 10.0
# Nested layouts can need one frame per level before their geometry is final.
SETTLED_FRAMES = 3


def pump(milliseconds: int = 5) -> None:
    """Run the Qt event loop briefly. A polling step, not a wait for a result."""
    if QCoreApplication.instance() is None:
        # Without an application a Qt event loop never ends. Tests that only
        # poll a worker still need its thread to get time to run.
        time.sleep(milliseconds / 1000)
        return
    loop = QEventLoop()
    QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


def until(condition: Callable[[], T], what: str, timeout: float = TIMEOUT_SECONDS) -> T:
    """Run the event loop until ``condition()`` is truthy and return its value."""
    deadline = time.monotonic() + timeout
    while True:
        value = condition()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise AssertionError(f"Timed out after {timeout:g} s waiting for {what}")
        pump()


def _popups_in_transition(window: QQuickWindow) -> list[QObject]:
    return [
        popup
        for popup in window.findChildren(QObject)
        if popup.inherits("QQuickPopup")
        and popup.property("visible")
        and not popup.property("opened")
    ]


def until_settled(window: QQuickWindow | None = None) -> None:
    """Wait until each exposed scene has drawn its latest layout and is at rest.

    At rest means ``SETTLED_FRAMES`` frames were presented after the call and
    no popup is part-way through opening or closing. With no ``window`` every
    exposed Qt Quick window is waited for.
    """
    windows = [
        candidate
        for candidate in (
            [window] if window is not None else QGuiApplication.allWindows()
        )
        if isinstance(candidate, QQuickWindow) and candidate.isExposed()
    ]
    drawn = [0] * len(windows)
    connections = []
    for number, candidate in enumerate(windows):

        def count(number: int = number, candidate: QQuickWindow = candidate) -> None:
            drawn[number] += 1
            if drawn[number] < SETTLED_FRAMES:
                candidate.update()

        connections.append((candidate, count))
        candidate.frameSwapped.connect(count)
        candidate.update()

    def at_rest() -> bool:
        return all(
            not isValid(candidate)
            or not candidate.isExposed()
            or (
                drawn[number] >= SETTLED_FRAMES and not _popups_in_transition(candidate)
            )
            for number, candidate in enumerate(windows)
        )

    try:
        pump(1)
        until(at_rest, "the scene to draw and come to rest")
    finally:
        for candidate, count in connections:
            if isValid(candidate):
                candidate.frameSwapped.disconnect(count)


def watch(milliseconds: int, what: str) -> None:
    """Keep the event loop running for a set time to show ``what`` holds.

    Only for checks that something stays as it is or never happens. If the
    test is waiting for something to happen, use ``until``.
    """
    assert what, "Say what is being watched"
    pump(milliseconds)
