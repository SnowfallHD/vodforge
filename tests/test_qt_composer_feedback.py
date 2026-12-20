"""Composer feedback geometry and execution ownership."""

import pytest
from PySide6.QtCore import QObject, QPoint, QPointF, QUrl
from PySide6.QtTest import QSignalSpy, QTest

from tests import test_qt_inspector_actions as inspector_actions
from tests.qt_waits import until, until_settled, watch
from tests.test_qt_runtime_event_ownership import DormantThread
from tests.test_run_identity import make_job
from yt_downloader.qt_quick import runtime as runtime_module

feedback_scene = inspector_actions.scene


@pytest.mark.parametrize("width,height", [(720, 620), (1100, 740), (1440, 900)])
def test_notice_tracks_composer_bounds(feedback_scene, width, height):
    app, bridge, window = feedback_scene
    window.setWidth(width)
    window.setHeight(height)
    bridge.operationFeedback.emit(
        "Settings need attention before a download can start."
    )
    for _ in range(8):
        app.processEvents()
    notice = window.findChild(QObject, "operationNotice")
    composer = window.findChild(QObject, "forgeCommandRow")
    destination = window.findChild(QObject, "forgeDestinationField")
    origin = composer.mapToItem(window.contentItem(), QPointF(0, 0))
    bottom = destination.mapToItem(
        window.contentItem(), QPointF(0, destination.height())
    )
    expected_x = max(
        10,
        min(
            width - notice.property("width") - 10,
            origin.x() + (composer.width() - notice.property("width")) / 2,
        ),
    )
    notice_origin = notice.mapToItem(window.contentItem(), QPointF(0, 0))
    assert notice_origin.x() == pytest.approx(expected_x, abs=1)
    assert notice_origin.y() >= bottom.y()
    assert notice_origin.y() + notice.property("height") <= height - 18
    assert not notice.property("modal")


@pytest.mark.parametrize("batch", [False, True])
def test_admitted_run_preparing_is_not_notice(
    feedback_scene, tmp_path, monkeypatch, batch
):
    app, bridge, window = feedback_scene
    bridge._timer.stop()
    monkeypatch.setattr(runtime_module.threading, "Thread", DormantThread)
    job = make_job(tmp_path)
    if batch:
        source_list = tmp_path / "sources.txt"
        source_list.write_text(job.url + "\nhttps://example.com/two\n")
        bridge.loadBatchUrl(QUrl.fromLocalFile(str(source_list)))
    spy = QSignalSpy(bridge.operationFeedback)
    assert bridge.submit(job.url, "MP4")
    app.processEvents()
    assert spy.count() == 0
    notice = window.findChild(QObject, "operationNotice")
    # The prior list-loaded notice retracts through its animation.
    until(
        lambda: (
            (window.property("selectedForgeRun") or {}).get("kind") == "active"
            and not notice.property("visible")
        ),
        "the admitted run to be selected with no notice showing",
    )
    selected = window.property("selectedForgeRun")
    assert selected["kind"] == "active"
    assert "Preparing" in selected["status"]
    assert not window.findChild(QObject, "operationNotice").property("visible")
    bridge._settings_writable = False
    assert not bridge.submit(job.url, "MP4")
    assert spy.count() == 1
    assert "Settings" in spy.at(0)[0]
    assert window.property("selectedForgeRun")["status"] == selected["status"]


def test_notice_retains_page_geometry_and_retracts(feedback_scene):
    def wait_for_animation(predicate):
        until(predicate, "the notice animation to reach its end")

    _app, bridge, window = feedback_scene
    until_settled(window)
    composer = window.findChild(QObject, "forgeCommandRow")
    original = (composer.x(), composer.y(), composer.width(), composer.height())
    hero = window.findChild(QObject, "forgeHeroArtwork")
    hero_origin = hero.mapToItem(window.contentItem(), QPointF(0, 0))
    notice = window.findChild(QObject, "operationNotice")
    # Exercise animation independently of the runner's accessibility preference.
    # Observe actual frames: a fixed sleep can miss the intermediate state when
    # the event loop returns late on a busy hosted builder.
    notice.setProperty("reducedMotion", False)
    frames = []
    notice.revealChanged.connect(lambda: frames.append(notice.property("reveal")))

    def partly_shown():
        return any(0 < value < 1 for value in frames)

    # One stall longer than the animation hides every intermediate frame. Replay
    # it; a notice that really jumps never shows one.
    shown_gradually = hidden_gradually = False
    for _attempt in range(5):
        frames.clear()
        bridge.operationFeedback.emit("Choose an output folder")
        wait_for_animation(lambda: notice.property("reveal") == 1)
        shown_gradually = shown_gradually or partly_shown()
        assert notice.width() < composer.width()
        assert original == (
            composer.x(),
            composer.y(),
            composer.width(),
            composer.height(),
        )
        assert hero.mapToItem(window.contentItem(), QPointF(0, 0)) == hero_origin
        frames.clear()
        notice.setProperty("expanded", False)
        wait_for_animation(lambda: not notice.isVisible())
        hidden_gradually = hidden_gradually or partly_shown()
        if shown_gradually and hidden_gradually:
            break
    assert shown_gradually
    assert hidden_gradually
    assert original == (composer.x(), composer.y(), composer.width(), composer.height())
    assert hero.mapToItem(window.contentItem(), QPointF(0, 0)) == hero_origin


def test_notice_reduced_motion_and_long_text_clamp(feedback_scene):
    app, bridge, window = feedback_scene
    notice = window.findChild(QObject, "operationNotice")
    notice.setProperty("reducedMotion", True)
    bridge.operationFeedback.emit("Long settings notice " * 80)
    app.processEvents()
    assert notice.property("reveal") == 1
    assert notice.width() <= 440
    assert notice.height() <= 116
    notice.setProperty("expanded", False)
    app.processEvents()
    assert notice.property("reveal") == 0


@pytest.mark.parametrize("preference", [False, True])
def test_system_reduced_motion_reads_mac_preference(monkeypatch, preference):
    from yt_downloader.qt_quick import mac_preferences, main

    monkeypatch.setattr(mac_preferences, "system_reduced_motion", lambda: preference)
    assert main._system_reduced_motion() is preference


@pytest.mark.parametrize("width,height", [(720, 560), (820, 560), (1100, 800)])
def test_long_notice_floats_without_moving_page(feedback_scene, width, height):

    _app, bridge, window = feedback_scene
    window.setWidth(width)
    window.setHeight(height)
    until_settled(window)
    composer = window.findChild(QObject, "forgeCommandRow")
    before = (composer.x(), composer.y(), composer.width(), composer.height())
    hero = window.findChild(QObject, "forgeHeroArtwork")
    original_hero_y = hero.mapToItem(window.contentItem(), QPointF(0, 0)).y()
    notice = window.findChild(QObject, "operationNotice")
    notice.setProperty("reducedMotion", True)
    bridge.operationFeedback.emit("Settings need review before continuing. " * 20)
    until(lambda: notice.property("reveal") == 1, "the notice to be shown")
    until_settled(window)
    hero_y = hero.mapToItem(window.contentItem(), QPointF(0, 0)).y()
    assert hero_y == pytest.approx(original_hero_y)
    notice_y = notice.mapToItem(window.contentItem(), QPointF(0, 0)).y()
    assert before == (composer.x(), composer.y(), composer.width(), composer.height())
    assert notice_y + notice.height() <= height - 18
    notice.setProperty("expanded", False)
    # Reveal and the containing Qt Quick layout settle on separate event-loop
    # turns. Wait for the measured result.
    until(
        lambda: (
            notice.property("reveal") == 0
            and abs(
                hero.mapToItem(window.contentItem(), QPointF(0, 0)).y()
                - original_hero_y
            )
            <= 1
        ),
        "the notice to retract with the artwork where it was",
    )
    assert notice.property("reveal") == 0
    assert hero.mapToItem(window.contentItem(), QPointF(0, 0)).y() == pytest.approx(
        original_hero_y, abs=1
    )
    assert before == (composer.x(), composer.y(), composer.width(), composer.height())


def test_compact_notice_and_deck_fit_without_outer_dashboard_scroll(feedback_scene):
    _app, bridge, window = feedback_scene
    # The smallest window users can have (fb858b9); offscreen allows less.
    window.resize(820, window.minimumHeight())
    until_settled(window)
    viewport = window.findChild(QObject, "forgeViewport")
    flickable = viewport.property("contentItem")
    notice = window.findChild(QObject, "operationNotice")
    notice.setProperty("reducedMotion", True)
    bridge.operationFeedback.emit("Settings need review before continuing. " * 20)
    until(lambda: notice.property("reveal") == 1, "the notice to be shown")
    until_settled(window)
    assert flickable.property("contentY") == 0
    assert flickable.property("contentHeight") <= viewport.height() + 0.5
    before = notice.mapToItem(window.contentItem(), QPointF(0, 0)).y()
    # Long feedback stays in its existing bounded notice, without making the
    # static Forge dashboard a scrolling page or displacing its Run Deck.
    QTest.mouseMove(window, QPoint(2, 2))
    watch(100, "the notice stays where it is when the pointer moves")
    after = notice.mapToItem(window.contentItem(), QPointF(0, 0)).y()
    assert flickable.property("contentY") == 0
    assert after == pytest.approx(before, abs=1)
    deck = window.findChild(QObject, "forgeRunDeck")
    deck_bottom = deck.mapToItem(window.contentItem(), QPointF(0, deck.height())).y()
    viewport_bottom = viewport.mapToItem(
        window.contentItem(), QPointF(0, viewport.height())
    ).y()
    assert deck_bottom <= viewport_bottom + 1


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("terminal", ["stopped", "partial", "error"])
def test_window_close_pauses_active_download_and_retires_after_worker(
    feedback_scene, tmp_path, monkeypatch, batch, terminal
):
    from dataclasses import replace

    app, bridge, window = feedback_scene
    bridge._timer.stop()
    monkeypatch.setattr(runtime_module.threading, "Thread", DormantThread)
    job = make_job(tmp_path)
    job.batch_mode = batch
    if batch:
        job.urls = [job.url, "https://example.com/second"]
        job.completed_batch_items = 1
    bridge._runtime.start_job(job)
    queued = replace(
        job,
        run_id="queued-at-close",
        url="https://example.com/queued",
        urls=["https://example.com/queued"],
        activity_lines=[],
    )
    bridge._runtime.start_job(queued)
    sink = bridge._runtime._worker_app.events
    window.close()
    app.processEvents()
    # Closing with work running or waiting asks first; nothing is paused yet.
    confirm = window.findChild(QObject, "closeConfirmation")
    assert confirm.property("visible")
    assert not bridge._runtime._closing
    message = window.findChild(QObject, "closeConfirmationMessage").property("text")
    assert "A download is running and 1 download is waiting" in message
    assert "paused" in message and "Resume all" in message
    window.findChild(QObject, "closeConfirmationClose").activated.emit()
    until(lambda: bridge._runtime._closing, "the runtime to begin closing")
    assert bridge._runtime._closing
    assert window.isVisible(), "Wait for the active worker before retiring the window"
    sink.put((terminal, "Interrupted while closing"))
    bridge._pump()
    until(lambda: not window.isVisible(), "the window to close after the worker")
    assert not window.isVisible()
    assert bridge._runtime.active_job is None
    assert bridge._runtime.queued == [queued]
    paused = next(
        item for item in bridge._runtime.recovered if item.run_id == job.run_id
    )
    assert paused.terminal_status == "Paused"
    assert paused.completed_batch_items == job.completed_batch_items


@pytest.mark.parametrize(
    ("waiting", "running", "expected"),
    [
        (0, False, None),
        (3, False, "3 downloads are waiting"),
        (1, False, "1 download is waiting"),
    ],
)
def test_close_warns_only_when_work_would_pause(
    feedback_scene, tmp_path, monkeypatch, waiting, running, expected
):
    from dataclasses import replace

    from PySide6.QtCore import QObject

    app, bridge, window = feedback_scene
    bridge._timer.stop()
    job = make_job(tmp_path)
    monkeypatch.setattr(
        bridge._runtime,
        "queued",
        [replace(job, run_id=f"waiting-{n}") for n in range(waiting)],
    )
    assert bridge.waitingCount == waiting and not bridge.running
    window.close()
    app.processEvents()
    confirm = window.findChild(QObject, "closeConfirmation")
    if expected is None:
        assert not confirm.property("visible")
        until(lambda: not window.isVisible(), "the window to close")
        assert not window.isVisible()
        return
    assert confirm.property("visible") and window.isVisible()
    message = window.findChild(QObject, "closeConfirmationMessage").property("text")
    assert expected in message
    assert ("Resume all" in message) is (waiting > 1)
    window.findChild(QObject, "closeConfirmationKeepOpen").activated.emit()
    until(lambda: not confirm.property("visible"), "the confirmation to close")
    assert window.isVisible() and not confirm.property("visible")


def test_resume_all_restarts_every_paused_run_in_order(
    feedback_scene, tmp_path, monkeypatch
):
    """The field case: VODForge closed with downloads waiting; they reopen Paused."""
    from dataclasses import replace

    from PySide6.QtCore import QObject

    from yt_downloader.run_state import RunRecoveryOwner

    app, bridge, window = feedback_scene
    bridge._timer.stop()
    monkeypatch.setattr(runtime_module.threading, "Thread", DormantThread)
    runtime = bridge._runtime
    first = make_job(tmp_path)
    waiting = [
        replace(
            first,
            run_id=f"waiting-{n}",
            url=f"https://www.youtube.com/watch?v=w{n}",
            urls=[f"https://www.youtube.com/watch?v=w{n}"],
        )
        for n in range(3)
    ]
    runtime.recovery.queue_changed(waiting)
    restored, queued = RunRecoveryOwner(runtime.recovery.store.path).prepare_startup()
    assert queued == [] and [j.terminal_status for j in restored] == ["Paused"] * 3
    runtime.recovered = restored
    bridge.runDeckChanged.emit()
    app.processEvents()
    assert bridge.pausedCount == 3
    button = window.findChild(QObject, "resumeAllPausedButton")
    assert button.property("visible") and button.property("label") == "Resume all 3"
    feedback = []
    bridge.operationFeedback.connect(feedback.append)
    assert bridge.resumeAllPaused() == 3
    assert runtime.active_job is not None
    started = [runtime.active_job, *runtime.queued]
    assert [job.url for job in started] == [job.url for job in waiting]
    assert not [job for job in runtime.recovered if job.terminal_status == "Paused"]
    assert bridge.pausedCount == 0
    app.processEvents()
    assert not button.property("visible")
    assert feedback and feedback[-1].startswith("Resumed 3 downloads")


def test_forge_notice_tab_is_drawn_above_the_page_title(feedback_scene):
    """Field report: the hero title "MP4 download" painted over the notice's tab."""
    from PySide6.QtCore import QObject
    from PySide6.QtQuick import QQuickItem

    _app, bridge, window = feedback_scene
    bridge.select("Forge")
    notice = window.findChild(QObject, "operationNotice")
    notice.setProperty("message", "A notice that hangs over the hero title.")
    from PySide6.QtCore import QMetaObject

    QMetaObject.invokeMethod(notice, "open")
    drop = window.findChild(QQuickItem, "forgeNoticeDropLayer")
    until(
        lambda: drop.isVisible() and notice.property("reveal") == 1,
        "the notice and its tab to be shown",
    )
    until_settled(window)
    title = window.findChild(QQuickItem, "forgeSelectedTitle")
    assert drop.isVisible()
    content = window.contentItem()

    def top_level(item):
        while item.parentItem() is not content:
            item = item.parentItem()
        return item

    page = top_level(title)
    # Stacking among the window's top-level items: page < notice tab < notice text.
    assert page.z() < drop.z() < notice.property("z")
    # The tab covers the part of the page right under the composer, where the
    # hero title sits.
    tab = window.findChild(QQuickItem, "forgeNoticeDrop")
    tab_top = tab.mapToScene(QPointF(0, tab.property("shellHeight"))).y()
    notice_top = notice.mapToScene(QPointF(0, 0)).y()
    assert abs(tab_top - notice_top) <= 1
    # The notice stops the pointer from reaching what is underneath.
    shield = window.findChild(QQuickItem, "noticePointerShield")
    assert shield.isEnabled() and shield.property("hoverEnabled")
    # A mini player (z 100) never covers a notice.
    assert notice.property("z") > 100
