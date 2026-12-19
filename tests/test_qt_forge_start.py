"""First download, keyboard access and ownership of the visible source."""

from __future__ import annotations

from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import saved
from yt_downloader.qt_quick import main as qt_main
from yt_downloader.qt_quick import metadata_preview

SINGLE = "https://www.youtube.com/watch?v=abcdefghijk"
MIX = SINGLE + "&list=RDabcdefghijk"


def _preview_finished(bridge):
    def finished():
        bridge._pump()
        return bridge._metadata.phase != "loading"

    until(finished, "the preview to finish loading")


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


@pytest.fixture
def scene(tmp_path, monkeypatch):
    (tmp_path / "Downloads").mkdir()
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    window.resize(820, window.minimumHeight())
    window.requestActivate()
    until_settled(window)
    try:
        yield bridge, window, lambda name: window.findChild(QObject, name)
    finally:
        bridge._runtime.active_job = None
        _close(bridge, engine, window)


def test_first_paste_never_probes_or_starts_the_source(scene, monkeypatch):
    bridge, window, item = scene
    calls = []
    monkeypatch.setattr(
        qt_main.QGuiApplication,
        "clipboard",
        lambda: SimpleNamespace(text=lambda: calls.append("paste") or " " + MIX + "\n"),
    )
    monkeypatch.setattr(
        bridge._metadata, "begin", lambda *_a, **_kw: pytest.fail("provider")
    )
    monkeypatch.setattr(
        bridge._runtime, "start", lambda *_a, **_kw: pytest.fail("transfer")
    )
    assert item("forgeIntroduction").isVisible()
    assert not item("forgeRunDeck").isVisible()
    assert not item("forgeSelectedProgressLabel").isVisible()
    assert not item("forgeSelectedProgress").isVisible()
    assert not item("forgeActivityViewport").isVisible()
    button = item("forgeDownloadButton")
    assert button.property("label") == "Paste link"
    assert not calls
    button.forceActiveFocus()
    QTest.keyClick(window, Qt.Key_Return)
    until(
        lambda: (
            item("forgeUrlInput").property("text") == MIX
            and item("forgeUrlInput").hasActiveFocus()
            and button.property("label") == "This video"
        ),
        "the pasted link to fill the focused field",
    )
    until_settled(window)
    assert calls == ["paste"]
    assert item("forgeUrlInput").property("text") == MIX
    assert item("forgeUrlInput").hasActiveFocus()
    assert button.property("label") == "This video"
    assert (
        item("forgeChoosePlaylist").isVisible()
        and item("forgeAlternateScope").isVisible()
    )
    assert not item("forgeOutputSummary").property("truncated")
    assert not bridge._runtime.active_job
    assert bridge.forgePreview["phase"] == "idle"


@pytest.mark.parametrize(
    "source",
    [
        "file:///private/draft.txt",
        "private words",
        "http://[invalid",
        "https://name:password@example.org/private",
        SINGLE + "\n" + MIX,
        SINGLE + "&v=anotherlink",
    ],
)
def test_paste_rejects_non_links_credentials_and_ambiguous_input(
    scene, monkeypatch, source
):
    bridge, _window, item = scene
    monkeypatch.setattr(
        qt_main.QGuiApplication,
        "clipboard",
        lambda: SimpleNamespace(text=lambda: source),
    )
    assert bridge.sourceProblem(source)
    item("forgeDownloadButton").activated.emit()
    assert not item("forgeUrlInput").property("text")
    notice = item("operationNotice")
    assert notice.property("visible") and source not in notice.property("message")


@pytest.mark.parametrize(
    "width,height", [(820, 584), (920, 690), (1100, 740), (1440, 900), (1920, 1080)]
)
def test_forge_modes_keep_the_primary_choices_readable(scene, width, height):
    bridge, window, item = scene
    window.resize(width, max(window.minimumHeight(), height))
    for link in ("", SINGLE, MIX):
        item("forgeUrlInput").setProperty("text", link)
        until(
            lambda link=link: (
                item("forgePreviewButton").isVisible() == (link == SINGLE)
                and item("forgeChoosePlaylist").isVisible() == (link == MIX)
            ),
            "the choices for this link to show",
        )
        until_settled(window)
        assert item("forgePreviewButton").isVisible() == (link == SINGLE)
        assert item("forgeChoosePlaylist").isVisible() == (link == MIX)
        for row in ("forgeCommandRow", "forgeLocalRow", "forgeLocalStart"):
            current = item(row)
            previous = 0
            for child in current.childItems():
                if not child.isVisible():
                    continue
                point = child.mapToScene(QPointF())
                assert previous <= point.x() <= window.width() - child.width() + 1
                previous = point.x() + child.width() - 1
                assert 0 <= point.y() < point.y() + child.height() <= window.height()
        assert not item("forgeOutputSummary").property("truncated")
        assert not item("forgeStartDescription").property("truncated")
        assert not bridge._runtime.active_job


@pytest.mark.parametrize("when", ["after", "pending", "close"])
def test_preview_selection_and_edit_cannot_start_an_old_source(
    scene, monkeypatch, tmp_path, when
):
    bridge, _window, item = scene
    bridge._runtime.history = [saved(tmp_path, "Previous file", "MP4")]
    bridge.historyChanged.emit()
    assert bridge.selectRunRecord(bridge.forgeSelection["selectionKey"])
    event = Event()

    def provider(*_a, **_kw):
        assert event.wait(3)
        return {
            "id": "abcdefghijk",
            "title": "New title",
            "webpage_url": SINGLE,
            "vodforge_output_type": "MP4",
        }

    monkeypatch.setattr(metadata_preview, "fetch_metadata_preview", provider)
    item("forgeUrlInput").setProperty("text", SINGLE)
    item("forgePreviewButton").activated.emit()
    assert bridge.forgeSelection["kind"] == "preview"
    if when == "pending":
        item("forgeUrlInput").setProperty("text", MIX)
    event.set()
    _preview_finished(bridge)
    assert bridge._metadata.phase == "complete"
    if when != "pending":
        assert bridge.forgeSelection["title"] == "New title"
        assert not item("operationNotice").isVisible()
        if when == "after":
            item("forgeUrlInput").setProperty("text", MIX)
        else:
            item("forgeClosePreview").activated.emit()
    assert bridge.forgePreview["phase"] == "idle"
    assert bridge.forgeSelection["title"] == "Previous file"
    assert not bridge.startPreviewDownload()
    assert not bridge._runtime.active_job
    assert len(bridge._runtime.history) == 1


def test_preview_track_is_local_to_one_video_and_survives_retry(
    scene, monkeypatch, tmp_path
):
    from tests.test_audio_tracks import multitrack
    from yt_downloader.run_state import serialize_download_job

    bridge, window, item = scene
    calls = []
    monkeypatch.setattr(
        metadata_preview,
        "fetch_metadata_preview",
        lambda *args, **kw: calls.append(args[0]) or multitrack(),
    )
    item("forgeUrlInput").setProperty("text", SINGLE)
    bridge.setOutputFormat("MP4")
    bridge.setQuality("1080p Full HD")
    item("forgePreviewButton").activated.emit()
    _preview_finished(bridge)
    facts = bridge.previewMedia(bridge.quality, bridge.exportMode)
    assert facts["audio"] == "Spanish  ·  Marked original  ·  Opus"
    assert "About 10.0 MB" in facts["transfer"]
    assert "secret" not in str(facts)
    assert not bridge.choosePreviewAudio("expired", "en:dubbed")
    assert not bridge.choosePreviewAudio(facts["owner"], "de:dubbed")
    item("forgeTrackButton").activated.emit()
    until(
        lambda: item("forgePreviewTrackMenu").property("opened"),
        "the audio track menu to open",
    )
    assert item("forgePreviewTrackMenu").property("visible")
    QTest.keyClick(window, Qt.Key.Key_Down)
    QTest.keyClick(window, Qt.Key.Key_Return)
    until(
        lambda: (
            not item("forgePreviewTrackMenu").property("visible")
            and "English" in item("forgeSelectedStatus").property("text")
        ),
        "the chosen track to show after the menu closes",
    )
    until_settled(window)
    assert "English" in item("forgeSelectedStatus").property("text")
    assert "Dubbed" in item("forgeSelectedStatus").property("text")
    assert "9.0 MB" in item("forgeRunDescription").property("text")
    assert not item("forgeRunDescription").property("truncated")
    assert calls == [SINGLE]
    bridge.setOutputFormat("Original audio")
    assert "1.0 MB" in item("forgeRunDescription").property("text")
    admitted = []
    monkeypatch.setattr(bridge._runtime, "start_job", admitted.append)
    assert bridge.submit(SINGLE, "Original audio")
    job = admitted[0]
    assert job.single_video_only and job.audio_track == "en:dubbed"
    assert "secret" not in str(serialize_download_job(job))
    assert not bridge.choosePreviewAudio(facts["owner"], "es:original")
    assert bridge.forgePreview["phase"] == "idle"
    assert not bridge._runtime.history

    bridge._runtime.recovery.terminal_attempt(job, "Failed", "Connection interrupted")
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    monkeypatch.setattr(
        bridge._runtime,
        "_make_worker",
        lambda current: setattr(bridge._runtime, "active_job", current),
    )
    assert bridge.openRunRetrySettings(job.run_id)
    assert bridge.downloadSelectedIssue()
    assert bridge._runtime.active_job.audio_track == "en:dubbed"
    assert bridge._runtime.recovery.store.load()["job"]["audio_track"] == "en:dubbed"
    assert calls == [SINGLE]


def test_preview_rejects_an_unrelated_video(scene, monkeypatch):
    from tests.test_audio_tracks import multitrack

    bridge, _window, item = scene
    monkeypatch.setattr(
        metadata_preview,
        "fetch_metadata_preview",
        lambda *args, **kw: {**multitrack(), "id": "aaaaaaaaaaa"},
    )
    item("forgeUrlInput").setProperty("text", SINGLE)
    item("forgePreviewButton").activated.emit()
    _preview_finished(bridge)
    assert bridge.forgePreview["phase"] == "failed"
    assert not bridge.previewMedia(bridge.quality, bridge.exportMode)
    assert not bridge._runtime.history
    assert not bridge.startPreviewDownload()


@pytest.mark.parametrize(
    "base,actual,expected",
    [
        ("/User/Movies", "/User/Movies/Channel/Title [id]", "Movies"),
        ("/User/Movies", "/Drive/New location", "New location"),
        (r"D:\Saved", r"D:\Saved\Title", "Saved"),
        ("", "/Drive/Moved", "Moved"),
    ],
)
def test_saved_summary_uses_measured_file_and_its_own_output_root(
    base, actual, expected
):
    from yt_downloader.library_scene_facts import saved_media_summary

    item = {
        "vodforge_output_dir": actual,
        "vodforge_retry_job": {"output_dir": base},
        "vodforge_encoding_summary": {
            "source": {"Source resolution": "1920x1080", "File size estimate": "24 MB"},
            "output": {"Output resolution": "1280x720", "Output file size": "15 MB"},
        },
    }
    assert saved_media_summary(item) == "1280 × 720  ·  15 MB  ·  " + expected
    item["vodforge_encoding_summary"].pop("output")
    assert saved_media_summary(item) == expected


@pytest.mark.parametrize(
    "folder,expected",
    [("First light", ""), ("One playlist", ""), ("Archive", "Archive")],
)
def test_forge_avoids_repeating_the_title_or_playlist_as_a_folder(
    tmp_path, monkeypatch, folder, expected
):
    record = saved(tmp_path / folder, "First light", "MP4")
    record.update(id="abcdefghijk", webpage_url=SINGLE)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        summary = window.findChild(QObject, "savedMediaSummary")
        assert bridge.forgeSelectedFacts["summary"] == folder
        assert bridge.forgeSelectedFacts["playlistTitle"] == "One playlist"
        assert (
            window.findChild(QObject, "forgeSelectedTitle").property("text")
            == "First light"
        )
        assert summary.property("text") == expected
        assert summary.isVisible() is bool(expected)
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize(
    ("target", "count", "expected"),
    [
        (None, 0, "No captions found"),
        ("ru", 0, "No captions found"),
        ("ru", 1, "English captions · Russian unavailable"),
        ("ru", 2, "English and Russian captions"),
        ("en", 1, "English captions"),
    ],
)
def test_completed_caption_facts_are_neutral_and_belong_to_the_file(
    tmp_path, monkeypatch, target, count, expected
):
    record = saved(tmp_path, "First light", "MP4")
    record.update(
        id="abcdefghijk",
        webpage_url=SINGLE,
        vodforge_subtitle_tracks=[
            {"language": "en", "role": "original", "source_kind": "automatic"},
            {
                "language": "ru",
                "role": "translated",
                "source_kind": "automatic_translation",
            },
        ][:count],
        vodforge_output_config_display={
            "access": "Public",
            "translated_subtitle_language": target,
        },
    )
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        bridge.setTranslatedSubtitleLanguage("fr")
        app.processEvents()
        details = window.findChild(QObject, "forgeRunDescription")
        status = window.findChild(QObject, "forgeSelectedStatus")
        assert status.property("text") == "Completed  •  MP4"
        assert not bridge.forgeSelection.get("optionalWarning")
        assert bridge.forgeSelection["kind"] == "completed"
        assert (expected in details.property("text")) == bool(target)
        assert {"label": "Captions", "value": expected} in bridge.forgeSelectedFacts[
            "rows"
        ]
        owner = bridge.forgeSelection["owner"]
        library = bridge._library_detail_projection(owner, [], False)
        assert {"label": "Captions", "value": expected} in library["output"]
        assert not bridge._runtime.recovered
    finally:
        _close(bridge, engine, window)


def test_preview_keeps_artwork_and_controls_in_bounds_after_reflow(scene, monkeypatch):
    from tests.test_audio_tracks import multitrack
    from tests.test_qt_scene_port import wait_for_scene_frame

    bridge, window, item = scene
    info = {**multitrack(), "title": "A long title across several lines " * 8}
    monkeypatch.setattr(
        metadata_preview, "fetch_metadata_preview", lambda *a, **kw: info
    )
    item("forgeUrlInput").setProperty("text", SINGLE)
    item("forgePreviewButton").activated.emit()
    _preview_finished(bridge)
    assert bridge.forgeSelection["title"] == info["title"]

    def bounds(name):
        obj = item(name)
        assert obj.isVisible()
        corner = obj.mapToScene(QPointF(0, 0))
        return (
            corner.x(),
            corner.y(),
            corner.x() + obj.width(),
            corner.y() + obj.height(),
        )

    for width, height in [(820, 584), (1120, 744), (1053, 640), (820, 584)]:
        window.resize(width, height)
        wait_for_scene_frame(window)
        x, y, right, bottom = bounds("forgeHeroArtwork")
        left, top, end, lower = bounds("forgeSelectedTitle")
        button, above, edge, below = bounds("forgeClosePreview")
        assert bottom - y == pytest.approx((right - x) * 9 / 16, abs=1)
        assert 0 < x < right < left < end < width
        assert 0 < y < bottom < height
        assert 0 < top < lower < above < below < height
        assert left <= button < edge < width


@pytest.mark.parametrize("width,height", [(820, 584), (1210, 760)])
def test_open_the_exact_playlist_from_a_save_and_a_captioned_player(
    tmp_path, monkeypatch, width, height
):
    from tests.test_playlist_review import fixture_job, save_file
    from tests.test_qt_transcript import click, local_record
    from yt_downloader.history import history_archive_owner
    from yt_downloader.qt_quick.scene_projection import saved_playlist_context

    job = fixture_job(tmp_path)
    first = save_file(job, 1)
    captioned = local_record(tmp_path)
    second = save_file(
        job, 2, body=Path(captioned["vodforge_output_path"]).read_bytes()
    )
    third = save_file(job, 3)
    first["channel"] = "From A"
    second["channel"] = "From B"
    title = "Across a valley " + ("very long title " * 8)
    first["playlist_title"] = second["playlist_title"] = third["playlist_title"] = title
    third["playlist_id"] = "PLdifferent"
    for key in (
        "vodforge_output_dir",
        "vodforge_output_path",
        "title",
        "vodforge_subtitle_tracks",
    ):
        if key in captioned:
            second[key] = captioned[key]
    assert not saved_playlist_context({**first, "playlist_id": ""})
    assert not saved_playlist_context({**first, "playlist_id": "fake&list=other"})
    monkeypatch.setattr(
        metadata_preview,
        "fetch_metadata_preview",
        lambda *_a, **_k: pytest.fail("Unexpected provider lookup"),
    )
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [second, third, first])

    def control(name):
        return window.findChild(QObject, name)

    def current_group():
        view = bridge.libraryScene
        assert view["route"] == "group" and view["isPlaylist"]
        assert (
            view["playlistSource"] == "https://www.youtube.com/playlist?list=PLreview"
        )
        assert [item["title"] for item in view["media"]] == [
            first["title"],
            second["title"],
        ]

    try:
        window.resize(width, height)
        bridge.setLibrarySearch("other unrelated query")
        bridge.setLibraryType("Audio")
        assert not bridge.openSavedPlaylist("retired")
        assert bridge.forgeSelection["owner"] == history_archive_owner(second)
        button = control("forgeOpenPlaylist")
        until(button.isVisible, "the playlist button to show")
        click(window, button)
        until(lambda: bridge.selection == "Library", "Library to open")
        current_group()
        bridge.openLibraryOwner(history_archive_owner(second))
        assert bridge.selection == "Watch"
        until(
            lambda: control("playerOpenTranscript").isVisible(),
            "the player controls to show",
        )
        button = control("playerOpenPlaylist")
        click(window, button)
        until(lambda: bridge.selection == "Library", "Library to open")
        current_group()
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("width,cards", [(1100, 4), (1920, 4), (2560, 6), (3440, 8)])
def test_forge_fills_wide_windows_like_the_other_tabs(
    tmp_path, monkeypatch, width, cards
):
    """Forge kept a centered 1320-point column while every other tab filled the window."""
    rows = [saved(tmp_path, f"Video {index}", "MP4") for index in range(10)]
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, rows)
    try:
        window.resize(width, 1040)
        until_settled(window)
        until(
            lambda: (
                window.findChild(QObject, "forgeRunDeck").property("cardCapacity")
                == cards
            ),
            f"the run deck to hold {cards} cards",
        )

        def span(name):
            item = window.findChild(QObject, name)
            left = item.mapToItem(None, QPointF(0, 0)).x()
            return left, left + item.width()

        for name in ("forgeCommandRow", "forgeRunDeck"):
            left, right = span(name)
            assert left <= 64 and right >= width - 64, (name, left, right)
        deck = window.findChild(QObject, "forgeRunDeck")
        assert deck.property("cardCapacity") == cards
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("size,kept", [((3440, 1392), True), ((1100, 740), False)])
def test_log_opens_below_the_artwork_when_both_fit(tmp_path, monkeypatch, size, kept):
    """The log shrank the artwork even when a large window had room for both."""
    rows = [saved(tmp_path, f"Video {index}", "MP4") for index in range(5)]
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, rows)
    try:
        window.resize(*size)
        until_settled(window)

        def bounds(name):
            item = window.findChild(QObject, name)
            origin = item.mapToItem(None, QPointF(0, 0))
            return origin.x(), origin.y(), item.width(), item.height()

        _until_steady(
            lambda: bounds("forgeHeroArtwork"), "the artwork to settle after the resize"
        )
        closed = bounds("forgeHeroArtwork")
        pane = window.findChild(QObject, "forgeActivityViewport")
        pane.setProperty("technical", True)
        until(pane.isVisible, "the log to show")
        _until_steady(
            lambda: (bounds("forgeHeroArtwork"), bounds("forgeActivityViewport")),
            "the artwork and log to settle",
        )
        opened = bounds("forgeHeroArtwork")
        log = bounds("forgeActivityViewport")
        assert pane.isVisible()
        assert (opened == closed) is kept
        assert log[1] >= opened[1] + opened[3]
        assert log[3] >= (160 if kept else 80)
        assert log[1] + log[3] <= bounds("forgeRunDeck")[1]
    finally:
        _close(bridge, engine, window)
