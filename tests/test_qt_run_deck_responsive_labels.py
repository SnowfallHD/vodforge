"""Offscreen layout regression; native small-window acceptance remains separate."""

import pytest
from PySide6.QtCore import QObject, QPointF
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QSignalSpy, QTest

from tests.qt_waits import until, until_settled
from tests.test_qt_all_runs_hover_seam import run_scene  # noqa: F401
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import make_job, saved, visual_item, wait_for_scene_frame
from tests.test_qt_shared_popup_motion import wait_until
from yt_downloader.button_metrics import BUTTON_METRICS


def text_items(item):
    for child in item.childItems():
        if child.property("text") is not None:
            yield child
        yield from text_items(child)


def test_recently_saved_card_keeps_its_outline_over_text_and_actions(
    tmp_path, monkeypatch
):
    records = [saved(tmp_path, name, "MP4") for name in ("First", "Second")]
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        wait_for_scene_frame(window)
        more = visual_item(window.contentItem(), "runDeckAction_1")
        card = more.parentItem().parentItem()
        outline = visual_item(card, "fieldInteractionOutline")
        assert not card.property("selected") and not card.hasActiveFocus()
        QTest.mouseMove(window, card.mapToScene(QPointF(4, 10)).toPoint())
        wait_until(
            lambda: outline.opacity() == pytest.approx(0.55), "recent card hover"
        )
        # The fade's last step can land just after the value first matches,
        # so the value must also hold across a drawn frame.

        def fade_at_rest():
            before = outline.opacity()
            until_settled(window)
            return before == pytest.approx(0.55) and outline.opacity() == before

        until(fade_at_rest, "the hover fade to come to rest")
        changes = QSignalSpy(outline.opacityChanged)
        for item in (
            visual_item(card, "runDeckCardTitle"),
            visual_item(card, "runDeckStatus"),
            more,
        ):
            QTest.mouseMove(
                window, item.mapToScene(item.boundingRect().center()).toPoint()
            )
            wait_for_scene_frame(window)
            assert outline.opacity() > 0
        assert more.property("hovered")
        assert not changes.count()
        QTest.mouseMove(window, card.mapToScene(QPointF(-3, 10)).toPoint())
        wait_until(lambda: outline.opacity() == 0, "recent card exit")
    finally:
        _close(bridge, engine, window)


def test_saved_card_identifies_the_selection_and_preserves_clipped_text(
    tmp_path, monkeypatch
):
    records = [
        saved(tmp_path, f"Mountain trail study number {i}", "MP4") for i in range(4)
    ]
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        window.resize(820, window.minimumHeight())
        wait_for_scene_frame(window)
        cards = [
            visual_item(window.contentItem(), f"runDeckAction_{i}")
            .parentItem()
            .parentItem()
            for i in range(4)
        ]
        for card in cards:
            title = card.findChild(QObject, "runDeckCardTitle")
            status = card.findChild(QObject, "runDeckStatus")
            assert title.property("truncated")
            assert not status.property("truncated")
            assert status.property("text").startswith("Saved")
            assert title.property("text") in card.property("accessibilityLabel")
            assert "Completed" in card.property("accessibilityLabel")
        for index in (0, 2, 3):
            cards[index].activated.emit()
            app.processEvents()
            assert [card.property("selected") for card in cards] == [
                i == index for i in range(4)
            ]
            assert (
                cards[index].property("record")["selectionKey"]
                == bridge.forgeSelection["selectionKey"]
            )
        window.resize(1550, 900)
        wait_for_scene_frame(window)
        assert all(
            card.findChild(QObject, "runDeckStatus").property("text")
            == "Completed  •  MP4"
            for card in cards
        )
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("width", [280, 320, 400, 560, 800])
def test_deck_labels_do_not_paint_into_adjacent_controls(run_scene, width):  # noqa: F811
    _app, bridge, window, _button, _popup = run_scene
    queued = make_job(bridge._runtime.active_job.output_dir)
    terminal = make_job(bridge._runtime.active_job.output_dir)
    terminal.terminal_status = "Failed"
    bridge._runtime.queued = [queued]
    bridge._runtime.recovered = [terminal]
    bridge.runDeckChanged.emit()
    deck = window.findChild(QObject, "forgeRunDeck")
    host = QQuickItem(window.contentItem())
    host.setWidth(width)
    host.setHeight(139)
    deck.setParentItem(host)
    deck.setWidth(width)
    deck.setHeight(139)
    wait_for_scene_frame(window)
    texts = list(text_items(deck))
    summary = next(
        text for text in texts if text.property("text") == deck.property("workSummary")
    )
    policy = next(
        text
        for text in texts
        if text.property("text") == "Queued downloads start in order"
    )
    heading = next(text for text in texts if text.property("text") == "Downloads")
    button = window.findChild(QObject, "allRunsButton")
    assert heading.x() + heading.width() <= button.x()
    assert summary.x() + summary.width() <= policy.x()
    assert policy.x() + policy.width() <= width + 0.1
    assert summary.property("contentWidth") <= summary.width() + 1.0
    assert heading.property("contentWidth") <= heading.width() + 1.0
    assert button.property("visible")
    assert policy.width() >= policy.property("implicitWidth") - 0.1


def action_buttons(window):
    inline = [window.findChild(QObject, f"forgeControl{i}") for i in range(3)]
    dropdown = next(
        item
        for item in window.findChildren(QObject)
        if item.property("label") == "Run actions"
    )
    return [item for item in [*inline, dropdown] if item.isVisible()]


def test_saved_file_actions_stay_above_a_lower_dock(tmp_path, monkeypatch, capfd):
    from PySide6.QtCore import QUrl

    records = [saved(tmp_path, name, "MP4") for name in ("First", "Second")]
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        bridge._playback_url = QUrl.fromLocalFile(str(tmp_path / "Playing.mp4"))
        bridge.playbackUrlChanged.emit()
        mini = window.findChild(QObject, "miniPlayer")
        details = window.findChild(QObject, "forgeDetailsButton")
        play = window.findChild(QObject, "forgeCompletedPlay")
        deck = window.findChild(QObject, "forgeRunDeck")
        for width, height in ((820, 584), (1440, 650), (910, 690), (1100, 740)):
            height = max(height, window.minimumHeight())
            window.resize(width, height)
            for corner in (2, 3):
                mini.setProperty("corner", corner)
                mini.snap(False)
                wait_for_scene_frame(window)
                assert mini.isVisible() and details.isVisible() and play.isVisible()
                for button in (details, play):
                    bounds = button.mapRectToScene(button.boundingRect())
                    assert bounds.bottom() + 8 <= mini.y()
                assert deck.mapRectToScene(deck.boundingRect()).bottom() <= height
        assert "Binding loop detected" not in capfd.readouterr().err
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("context", ["video", "playlist", "batch", "batch_playlist"])
def test_active_actions_share_deck_header_and_button_metrics(run_scene, context):  # noqa: F811
    from dataclasses import replace

    from PySide6.QtCore import QPointF

    from tests.test_qt_scene_port import polish_scene

    _app, bridge, window, _button, _popup = run_scene
    original = replace(
        bridge._runtime.active_job,
        batch_mode=context.startswith("batch"),
        single_video_only=not context.endswith("playlist"),
    )
    bridge._runtime.active_job = original
    bridge._runtime.events.put(("job_metadata", {"job": original, "info": {}}))
    bridge._pump()
    deck = window.findChild(QObject, "forgeRunDeck")
    all_runs = window.findChild(QObject, "allRunsButton")
    problems = []
    for size in [
        (820, 560),
        (821, 561),
        (900, 640),
        (1100, 689),
        (1100, 690),
        (1100, 740),
        (1400, 900),
        (820, 560),
    ]:
        # Native users cannot resize below the reviewed dashboard minimum.
        window.resize(size[0], max(size[1], window.minimumHeight()))
        polish_scene(window.contentItem())
        until_settled(window)
        heading = next(
            text for text in text_items(deck) if text.property("text") == "Downloads"
        )
        hp = heading.mapToScene(QPointF())
        ap = all_runs.mapToScene(QPointF())
        buttons = action_buttons(window)
        assert buttons
        for button in buttons:
            caption = button.findChild(QObject, "stoneButtonCaption")
            assert (
                caption.property("font").pixelSize()
                == BUTTON_METRICS["inline"].font_pixels
            )
            assert button.height() == BUTTON_METRICS["inline"].height
            point = button.mapToScene(QPointF())
            if not (
                point.x() >= hp.x() + heading.width()
                and point.x() + button.width() <= ap.x() + 0.5
                and abs(point.y() - ap.y()) < 0.5
            ):
                problems.append(
                    (size, button.property("label"), "not shared header", point, hp, ap)
                )
            if abs(button.height() - all_runs.height()) > 0.5:
                problems.append(
                    (
                        size,
                        button.property("label"),
                        "height",
                        button.height(),
                        all_runs.height(),
                    )
                )
        assert deck.mapToScene(QPointF(0, deck.height())).y() <= window.height()
    assert not problems, problems


def test_active_action_width_tracks_text_and_falls_back_when_it_cannot_fit(run_scene):  # noqa: F811
    _app, bridge, window, _button, _popup = run_scene
    window.resize(1100, 820)
    until_settled(window)
    inline = window.findChild(QObject, "forgeControl0")
    dropdown = window.findChild(QObject, "forgeRunActionsButton")
    until(
        lambda: inline.isVisible() and not dropdown.isVisible(),
        "the inline action to show at this width",
    )
    until_settled(window)
    assert inline.isVisible() and not dropdown.isVisible()
    original = inline.property("label")
    original_width = inline.width()
    inline.setProperty("label", "Cancel download and preserve completed files")
    until(
        lambda: (
            inline.width() > original_width
            and inline.width() == pytest.approx(inline.implicitWidth())
        ),
        "the action to grow to its longer label",
    )
    assert inline.width() > original_width
    assert inline.width() == pytest.approx(inline.implicitWidth())
    inline.setProperty("label", "Very long translated action label " * 20)
    until(
        lambda: (
            dropdown.isVisible()
            and not inline.isVisible()
            and dropdown.width() == pytest.approx(dropdown.implicitWidth())
        ),
        "the menu button to replace an action that cannot fit",
    )
    assert dropdown.isVisible() and not inline.isVisible()
    assert dropdown.width() == pytest.approx(dropdown.implicitWidth())
    inline.setProperty("label", original)
    until(
        lambda: (
            inline.isVisible()
            and not dropdown.isVisible()
            and inline.width() == pytest.approx(original_width)
        ),
        "the inline action to return at its first width",
    )
    assert inline.isVisible() and not dropdown.isVisible()
    assert inline.width() == pytest.approx(original_width)
    bridge._runtime.active_job = None
    bridge.runningChanged.emit()
    bridge.runDeckChanged.emit()
    until(lambda: action_buttons(window) == [], "the run actions to leave")
    assert action_buttons(window) == []


@pytest.mark.parametrize("compact", [False, True])
def test_active_cancel_hit_region_uses_exact_current_owner(
    run_scene,  # noqa: F811
    monkeypatch,
    compact,
):
    from dataclasses import replace

    from PySide6.QtCore import QPointF, Qt

    from tests.test_qt_scene_port import polish_scene

    _app, bridge, window, _button, _popup = run_scene
    original = bridge._runtime.active_job
    calls = []
    monkeypatch.setattr(bridge._runtime, "cancel", lambda: calls.append("cancel"))
    window.resize(820 if compact else 1100, 560 if compact else 820)
    until_settled(window)

    def click(item):
        polish_scene(window.contentItem())
        point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        assert 0 <= point.x() < window.width() and 0 <= point.y() < window.height()
        QTest.mouseClick(window, Qt.LeftButton, pos=point.toPoint())
        # Lets a menu the click opened or closed finish its transition.
        until_settled(window)

    if compact:
        dropdown = window.findChild(QObject, "forgeRunActionsButton")
        click(dropdown)
        popup = window.findChild(QObject, "runActionsPopup")
        until(lambda: popup.property("opened"), "the run actions menu to open")
        until_settled(window)
        assert popup.property("visible")
        cancel = window.findChild(QObject, "deckControl0")
        assert cancel.property("label") == "Cancel download"
        bridge._runtime.active_job = replace(original)
        click(cancel)
        assert calls == [], "Retired menu execution must not cancel a successor"
        bridge._runtime.active_job = original
        bridge.runDeckChanged.emit()
        click(dropdown)
        until(lambda: popup.property("opened"), "the run actions menu to reopen")
        until_settled(window)
        assert popup.property("visible")
        click(cancel)
    else:
        click(window.findChild(QObject, "forgeControl0"))
    assert calls == ["cancel"]


@pytest.mark.parametrize("width", [820, 1320])
def test_last_playlist_result_stays_with_its_attempt_and_clear_of_controls(
    run_scene,  # noqa: F811
    width,
):
    from PySide6.QtCore import QPointF

    from tests.test_qt_scene_port import polish_scene
    from yt_downloader.playlist_selection import PlaylistSelection

    app, bridge, window, button, _popup = run_scene
    window.resize(width, 584)
    runtime = bridge._runtime
    job = runtime.active_job
    job.playlist_selection = PlaylistSelection(
        "PLreview", "<b>Walk</b>" * 15, ((2, "AAAAAAAAAAA"), (5, "BBBBBBBBBBB"))
    )
    summary = (
        "1 of 2 selected items ready  ·  1 reused  ·  1 skipped  ·  1 extra failed"
    )
    job.selection_result = summary
    runtime._activity_upsert(job, "Partial", "One skipped")
    bridge.activityChanged.emit()
    received = window.findChild(QObject, "playlistOutcome")
    assert not received.isVisible()
    runtime.active_job = None
    bridge.runningChanged.emit()
    bridge.runDeckChanged.emit()
    polish_scene(window.contentItem())
    wait_for_scene_frame(window)
    assert received.isVisible()
    assert (
        received.property("text") == summary + "   ·   " + job.playlist_selection.title
    )
    assert received.property("truncated")
    heading = window.findChild(QObject, "runDeckHeading")

    def left(item):
        return item.mapToScene(QPointF()).x()

    assert left(heading) + heading.width() <= left(received)
    assert left(received) + received.width() <= left(button)
    assert received.property("contentWidth") <= received.width() + 1
    runtime._activity_upsert(make_job(job.output_dir), "Completed", "Unrelated")
    bridge.activityChanged.emit()
    app.processEvents()
    assert not received.isVisible()
