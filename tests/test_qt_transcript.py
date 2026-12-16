"""Search local captions and seek in the same player without changing playback tracks."""

import shutil
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEventLoop, QObject, QPointF, Qt, QTimer
from PySide6.QtTest import QTest

from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import saved, visual_item, wait_for_scene_frame
from yt_downloader.qt_quick import subtitle_session
from yt_downloader.subtitle_cues import Cue, Transcript, file_identity


def local_record(tmp_path, *, identified=True):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("Existing FFmpeg toolchain is required")
    source = tmp_path / "trail.srt"
    other = tmp_path / "extra.srt"
    captions = [
        "First light on the ridge.",
        "The trail leaves the trees and follows a narrow ledge.",
        "Just beyond the pass, we found a quiet",
        "lake beneath the peaks.",
        "Listen to the wind in the pines.",
        "A few minutes later the mist rolled in.",
        "The return route runs along the river.",
        "We stopped at the last crossing.",
    ]
    source.write_text(
        "\n\n".join(
            f"{i + 1}\n00:00:{i * 5:02},000 --> 00:00:{i * 5 + 4:02},800\n{line}"
            for i, line in enumerate(captions)
        )
        + "\n",
        encoding="utf-8",
    )
    other.write_text(
        "1\n00:00:05,500 --> 00:00:09,000\nOtro idioma\n", encoding="utf-8"
    )
    record = saved(tmp_path, "Above the tree line", "MP4")
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x212131:s=320x180:r=4:d=41",
            "-i",
            str(source),
            "-i",
            str(other),
            "-map",
            "0:v",
            "-map",
            "1:s",
            "-map",
            "2:s",
            "-c:v",
            "libx264",
            "-c:s",
            "mov_text",
            "-metadata:s:s:0",
            "language=eng",
            "-metadata:s:s:0",
            "handler_name=Original captions (manual)"
            if identified
            else "handler_name=Text",
            "-metadata:s:s:1",
            "language=spa",
            record["vodforge_output_path"],
        ],
        check=True,
        timeout=25,
        capture_output=True,
    )
    return record


def until(predicate):
    deadline = time.monotonic() + 5
    while not predicate():
        assert time.monotonic() < deadline
        loop = QEventLoop()
        QTimer.singleShot(15, loop.quit)
        loop.exec()


def click(window, item):
    wait_for_scene_frame(window)
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    assert item.isVisible() and item.isEnabled()
    assert 0 < point.x() < window.width() and 0 < point.y() < window.height()
    QTest.mouseClick(window, Qt.LeftButton, pos=point)


def test_real_transcript_seeks_copies_and_rejects_an_old_owner(tmp_path, monkeypatch):
    record = local_record(tmp_path)
    before = file_identity(tmp_path / "Above the tree line.mp4")
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        window.resize(820, 584)
        seeks = []
        bridge.playbackSeekRequested.connect(seeks.append)
        copied = []
        monkeypatch.setattr(
            subtitle_session,
            "QGuiApplication",
            SimpleNamespace(clipboard=lambda: SimpleNamespace(setText=copied.append)),
        )
        assert bridge.openLibraryItem(0)
        session = bridge._subtitles
        button = window.findChild(QObject, "playerOpenTranscript")
        until(lambda: button.isVisible() and button.width() > 0)
        assert session.state["readable"][0]["index"] == 1
        click(window, button)
        popup = window.findChild(QObject, "transcriptDialog")
        until(lambda: popup.property("opened") and session.transcript["count"] == 8)
        query = window.findChild(QObject, "transcriptQuery")
        assert query.hasActiveFocus()
        original = session.transcript["revision"]
        query.setProperty("text", "QUIET   lake")
        QTest.keyClick(window, Qt.Key_Return)
        until(lambda: session.transcript["count"] == 1)
        item = session.transcript["rows"][0]
        assert item["startMs"] == 10000
        assert "quiet lake" in item["text"]
        assert session.transcriptTime(original, 0) == -1
        assert not session.copyTranscriptLine(original, 0)
        content = popup.property("contentItem")
        until(lambda: visual_item(content, "transcriptGo_0") is not None)
        copy = visual_item(content, "transcriptCopy_0")
        assert copy.property("displayedText") == item["text"]
        click(window, copy)
        assert copied == ["00:00:10  " + item["text"]]
        assert not session.enabled and session.selected == -1
        seek = visual_item(content, "transcriptGo_0")
        until(seek.isEnabled)
        click(window, seek)
        until(lambda: not popup.property("visible"))
        assert seeks[-1] == 10
        assert session.transcript["rows"] == []
        click(window, button)
        until(lambda: session.transcript["count"] == 8)
        click(window, window.findChild(QObject, "transcriptTrackButton"))
        menu = window.findChild(QObject, "transcriptTracks")
        until(lambda: menu.property("opened"))
        click(window, visual_item(menu.property("contentItem"), "transcriptTrack_2"))
        until(lambda: session.transcript["count"] == 1)
        assert session.transcript["rows"][0]["text"] == "Otro idioma"
        assert not session.enabled and session.selected == -1
        last = session.transcript["revision"]
        session.load(None)
        until(lambda: not popup.property("visible"))
        assert session.transcriptTime(last, 0) == -1
        assert not session.copyTranscriptLine(last, 0)
        assert len(copied) == 1 and not query.property("text")
        assert file_identity(tmp_path / "Above the tree line.mp4") == before
    finally:
        _close(bridge, engine, window)


def test_unattributed_text_can_be_displayed_without_claiming_an_original(
    tmp_path, monkeypatch
):
    record = local_record(tmp_path, identified=False)
    before = file_identity(tmp_path / "Above the tree line.mp4")
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, [record])
    try:
        assert bridge.openLibraryItem(0)
        session = bridge._subtitles
        until(lambda: not session.loading and len(session.state["readable"]) == 2)
        wait_for_scene_frame(window)
        assert not session.state["originalAvailable"]
        assert not session.catalog["translations"]
        assert session.state["subtitleTracks"] == session.state["readable"]
        session.selectSubtitle(96)
        assert session.selected == -1
        overlay = window.findChild(QObject, "embeddedPlayerOverlay")
        stage = window.findChild(QObject, "playerMediaStage")
        QTest.mouseMove(
            window, stage.mapToScene(stage.boundingRect().center()).toPoint()
        )
        until(overlay.isVisible)
        captions = overlay.findChild(QObject, "playerCaptionsButton")
        assert not captions.isEnabled()
        assert "Sub" in captions.property("accessibilityLabel")
        button = overlay.findChild(QObject, "playerSubtitlesButton")
        assert button.isEnabled() and "Translated" not in button.property(
            "accessibilityLabel"
        )
        click(window, button)
        menu = window.findChild(QObject, "playerCaptionsMenu")
        until(lambda: menu.property("opened"))
        row = visual_item(menu.property("contentItem"), "playerCaptionsMenu_track_2")
        # The choice is over the picture. Returning hover from the popup
        # must not hide the controls or drop the caption baseline for a frame.
        position = row.mapToScene(row.boundingRect().center())
        assert stage.contains(stage.mapFromScene(position))
        visibility = []

        def sample():
            visibility.append(overlay.property("controlsShown") and overlay.isVisible())

        window.afterAnimating.connect(sample)
        try:
            click(window, row)
            until(lambda: session.textAt(6000)["translation"] == "Otro idioma")
            until(lambda: not menu.property("visible"))
            until(lambda: overlay.property("surfaceHovered"))
            wait_for_scene_frame(window)
        finally:
            window.afterAnimating.disconnect(sample)
        assert visibility and all(visibility)
        assert session.textAt(6000)["original"] == ""
        assert not session.enabled and session.selected == 2
        assert button.property("selected")
        assert "Original track unknown" in captions.property("accessibilityLabel")
        click(window, button)
        until(lambda: menu.property("opened"))
        session.load(None)
        until(lambda: not menu.property("visible"))
        assert session.selected == -1
        assert file_identity(tmp_path / "Above the tree line.mp4") == before
    finally:
        _close(bridge, engine, window)


def test_literal_search_handles_accents_cuts_and_silence():
    cues = (
        Cue(0, 800, "CAFE\u0301"),
        Cue(900, 1400, "Leche.*"),
        Cue(8500, 9200, "Leche.* café"),
        Cue(9350, 11100, "Leche.*"),
    )
    found = Transcript.search(cues, "café   leche.*", threading.Event())
    assert found.matches == ((0, 1), (2, 3))
    assert found.page(1, 1) == [
        {"number": 1, "startMs": 8500, "text": "Leche.* café Leche.*"}
    ]
    assert not Transcript.search(cues, "leche.* leche", threading.Event()).matches
    assert not Transcript.search(cues, "leche.*xyz", threading.Event()).matches
    with pytest.raises(ValueError):
        Transcript.search(cues, "a" * 161, threading.Event())
    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(InterruptedError):
        Transcript.search(cues, "leche", cancelled)


def test_result_pages_are_bounded_and_retired_with_their_request():
    session = subtitle_session.SubtitleSession(None)
    session._transcript = Transcript.search(
        tuple(Cue(i * 1000, (i + 1) * 1000, "word") for i in range(95)),
        "",
        threading.Event(),
    )
    first = session.transcript
    assert first["count"] == 95 and len(first["rows"]) == 40
    session.turnTranscriptPage(first["revision"], 1)
    page2 = session.transcript
    assert len(page2["rows"]) == 40
    assert session.transcriptTime(first["revision"], 0) == -1
    session.turnTranscriptPage(first["revision"], 1)
    assert session.transcript == page2
    session.turnTranscriptPage(page2["revision"], 1)
    page3 = session.transcript
    assert len(page3["rows"]) == 15
    assert session.transcriptTime(page3["revision"], 94) == 94000
    assert session.transcriptTime(page3["revision"], 39) == -1
    session.closeTranscript()
    assert not session.transcript["rows"]


def test_rolling_phrase_keeps_both_seeks_and_copies_each_line_once(
    tmp_path, monkeypatch
):
    from tests.test_qt_scene_port import qt_app

    qt_app()
    source = tmp_path / "captions.mp4"
    source.touch()
    cues = tuple(
        cue
        for start in (3960, 23960)
        for cue in (
            Cue(start, start + 2630, "Into the light,"),
            Cue(start + 2630, start + 2640, "Into the light,"),
            Cue(start + 2640, start + 5000, "Into the light,\nwe go"),
        )
    )
    copied = []
    monkeypatch.setattr(
        subtitle_session,
        "QGuiApplication",
        SimpleNamespace(clipboard=lambda: SimpleNamespace(setText=copied.append)),
    )
    monkeypatch.setattr(subtitle_session, "extract_saved_cues", lambda *_: cues)
    session = subtitle_session.SubtitleSession("local-decoder")
    session.path = source
    session.identity = file_identity(source)
    session.catalog["readable"] = [{"index": 2, "language": "en"}]
    session.page_size = 1
    session.searchTranscript(session.generation, 2, "into the light we go")
    until(lambda: session.transcript["count"] == 2)
    first = session.transcript["revision"]
    assert session.transcriptTime(first, 0) == 3960
    assert session.copyTranscriptLine(first, 0)
    session.turnTranscriptPage(first, 1)
    second = session.transcript["revision"]
    assert session.transcriptTime(second, 1) == 23960
    assert session.copyTranscriptLine(second, 1)
    assert copied == [
        "00:00:03  Into the light, we go",
        "00:00:23  Into the light, we go",
    ]
    session.searchTranscript(session.generation, 2, "we go")
    until(lambda: session.transcript["count"] == 2)
    assert session.transcript["rows"][0]["startMs"] == 6600
    assert session.transcriptTime(second, 1) == -1
    session.searchTranscript(session.generation, 2, "")
    until(lambda: session.transcript["count"] == len(cues))
    session.load(None)


def test_search_cancel_or_file_change_retires_every_result(tmp_path, monkeypatch):
    from tests.test_qt_scene_port import qt_app

    app = qt_app()
    source = tmp_path / "local.mp4"
    source.write_bytes(b"one")
    session = subtitle_session.SubtitleSession("local-decoder")
    session.path = source
    session.identity = file_identity(source)
    session.catalog["readable"] = [{"index": 3, "language": ""}]
    assert session.state["readable"] == [
        {"index": 3, "label": "Language unknown · Track 4"}
    ]
    started = threading.Event()
    release = threading.Event()
    stopped = threading.Event()

    def blocking(_decoder, _path, index, cancel):
        assert index == 3
        started.set()
        release.wait(3)
        if cancel.is_set():
            stopped.set()
        return (Cue(50, 700, "First word"),)

    monkeypatch.setattr(subtitle_session, "extract_saved_cues", blocking)
    session.searchTranscript(session.generation, 8, "word")
    assert not session.transcript["pending"]
    session.searchTranscript(session.generation, 3, "word")
    assert started.wait(2)
    assert session.transcript["pending"]
    old = session.generation
    session.load(None)
    release.set()
    assert stopped.wait(2)
    app.processEvents()
    assert not session.transcript["rows"]
    session.searchTranscript(old, 3, "word")
    assert not session.transcript["pending"]
    session.path = source
    session.identity = file_identity(source)
    session.catalog["readable"] = [{"index": 3, "language": ""}]
    source.write_bytes(b"replacement")
    session.searchTranscript(session.generation, 3, "word")
    until(lambda: not session.transcript["pending"])
    assert session.transcript["error"] and not session.transcript["rows"]
