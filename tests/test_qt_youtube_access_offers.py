"""A failure that signing in can fix offers YouTube access where the person is."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QObject, QPointF

from tests.qt_waits import until, until_settled
from tests.test_qt_menu_geometry_and_speed import _walk
from tests.test_qt_recovery_choices import fail, original, recovery  # noqa: F401
from tests.test_qt_scene_port import visual_item
from yt_downloader import download_error_presentation as presentation
from yt_downloader.download_error_presentation import youtube_access_message

KINDS = [
    "bot_challenge",
    "login_required",
    "http_forbidden",
    "age_restricted",
    "members_only",
    "premium_only",
    "private_video",
]


class Observer:
    def __init__(self):
        self.events = []

    def record_feature(self, feature, action, *, dimensions=None):
        if feature == "guidance":
            self.events.append((action, dimensions))

    def permitted(self):
        return False


@pytest.fixture
def guidance(recovery):  # noqa: F811
    bridge = recovery[0]
    observer = Observer()
    bridge._analytics.telemetry = observer
    yield observer.events
    bridge._analytics.telemetry = None


def offer(bridge, window, message, event="error"):
    bridge._runtime.events.put((event, message))
    bridge._pump()
    popup = window.findChild(QObject, "youtubeAccessRecoveryPopup")
    until(lambda: popup.property("opened"), "the YouTube access suggestion to open")
    until_settled(window)
    return popup


@pytest.mark.parametrize("browsers", [["Safari", "Firefox"], ["Firefox"]])
@pytest.mark.parametrize("cookies_on", [False, True])
@pytest.mark.parametrize("kind", ["bot_challenge", "http_forbidden", "members_only"])
def test_every_suggestion_fits_the_smallest_window(
    recovery,  # noqa: F811
    guidance,
    monkeypatch,
    kind,
    cookies_on,
    browsers,
):
    bridge, window, item = recovery
    monkeypatch.setattr(presentation, "available_cookie_browsers", lambda: browsers)
    longest = youtube_access_message(
        kind=kind, cookies_on=cookies_on, blocks=dict.fromkeys(KINDS, 40)
    ).with_kept(140)

    popup = offer(bridge, window, longest, "partial")

    content = popup.property("contentItem")
    button = item("youtubeAccessRecoveryOpen")
    corner = button.mapToItem(content, QPointF(button.width(), button.height()))
    assert corner.x() <= content.width() + 0.5
    assert corner.y() <= content.height() + 0.5
    assert popup.property("y") >= 0
    assert popup.property("y") + popup.property("height") <= window.height() + 0.5
    # Every step is shown in full, in order, above the buttons.
    shown = {
        entry.property("text"): entry
        for entry in _walk(content)
        if entry.property("text") in longest.steps
    }
    assert list(shown) == list(longest.steps)
    top = 0.0
    for text in shown.values():
        assert not text.property("truncated")
        assert text.width() >= text.property("contentWidth") - 0.5
        start = text.mapToItem(content, QPointF(0, 0)).y()
        assert start >= top - 0.5
        top = start + text.height()
    assert top <= button.mapToItem(content, QPointF(0, 0)).y() + 0.5
    assert item("youtubeAccessRecoveryTip").property("visible") is bool(longest.tip)
    # Say what the setting does, unless the person already uses it.
    about = item("youtubeAccessRecoveryAbout")
    assert about.property("visible") is not cookies_on
    assert not about.property("truncated")


def test_a_suggestion_records_why_it_was_shown_and_that_it_was_used(
    recovery,  # noqa: F811
    guidance,
):
    bridge, window, item = recovery
    offer(bridge, window, youtube_access_message(kind="http_forbidden"))
    assert guidance == [
        (
            "access_offered",
            {"cookie_access": "disabled", "failure_code": "http_forbidden"},
        )
    ]

    item("youtubeAccessRecoveryOpen").activated.emit()

    until(
        lambda: item("youtubeAccessPopup").property("opened"), "YouTube access to open"
    )
    assert guidance[1:] == [("access_opened", {"cookie_access": "disabled"})]


def test_an_ordinary_failure_suggests_nothing(recovery, guidance):  # noqa: F811
    bridge, window, item = recovery
    bridge._runtime.events.put(("error", "The download could not finish."))
    bridge._pump()
    until_settled(window)
    assert not item("youtubeAccessRecoveryPopup").property("visible")
    assert guidance == []


@pytest.mark.parametrize("hint, offered", [("access", True), ("source", False)])
def test_issues_and_recovery_has_its_own_youtube_access_button(
    recovery,  # noqa: F811
    guidance,
    tmp_path,
    hint,
    offered,
):
    bridge, window, item = recovery
    window.resize(1280, 800)
    job = original(tmp_path)
    job.retry_hint = hint
    fail(bridge, job, "This video is age-restricted.")
    bridge.openRunIssues(job.run_id)
    until(
        lambda: visual_item(window.contentItem(), "libraryIssueReason"),
        "the issue to be shown",
    )
    until_settled(window)
    button = visual_item(window.contentItem(), "libraryIssueYoutubeAccess")
    assert bool(button and button.isVisible()) is offered
    if offered:
        button.activated.emit()
        until(
            lambda: item("youtubeAccessPopup").property("opened"),
            "YouTube access to open",
        )
        assert guidance == [("access_opened", {"cookie_access": "disabled"})]
