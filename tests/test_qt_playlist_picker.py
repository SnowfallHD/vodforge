"""An explicit playlist selection survives admission, cold recovery and provider reorder."""

import json
from dataclasses import replace
from queue import Queue
from threading import Event

import pytest
from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled
from tests.test_qt_interaction_invariants import _close
from tests.test_qt_scene_port import polish_scene, qt_app, visual_item
from tests.test_run_identity import make_job
from yt_downloader import download_service as service
from yt_downloader.playlist_selection import PlaylistSelection
from yt_downloader.qt_quick import main as qt_main
from yt_downloader.qt_quick import metadata_preview
from yt_downloader.run_identity import matching_attempt
from yt_downloader.run_state import (
    RunStateError,
    deserialize_download_job,
    serialize_download_job,
)

URL = "https://www.youtube.com/playlist?list=PLfixture"
# Stable YouTube item ids are eleven characters.
IDS = ("firstvid001", "othervid002", "lastvid0003")


def _rows_arrived(bridge):
    bridge._pump()
    return bool(bridge.playlistChoices["rows"])


def _report_saved(bridge, report):
    bridge._pump()
    return report.phase != "saving"


def entry(idx):
    return {
        "id": IDS[idx],
        "url": IDS[idx],
        "ie_key": "Youtube",
        "title": f"Field recording {idx + 1}",
        "duration": 60 + idx,
    }


def test_only_checked_rows_reach_worker_after_reorder_and_restart(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    (tmp_path / "Downloads").mkdir()
    app = qt_app()
    calls = []

    def fetch(url, _kind, **kwargs):
        calls.append(url)
        assert kwargs["flat_playlist"] and not kwargs["ignore_playlists"]
        return {
            "id": "PLfixture",
            "title": "Field recordings",
            "entries": [entry(i) for i in range(3)],
        }

    monkeypatch.setattr(metadata_preview, "fetch_metadata_preview", fetch)
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    window.resize(1120, 780)
    window.show()
    until(window.isExposed, "the window to be exposed")
    until_settled(window)
    recorded = []

    def admit(job):
        recorded.append(job)
        return job

    monkeypatch.setattr(bridge._runtime, "start_job", admit)
    try:
        window.findChild(QObject, "forgeUrlInput").setProperty("text", URL)
        app.processEvents()
        button = window.findChild(QObject, "forgeChoosePlaylist")
        assert button.property("visible")
        button.activated.emit()
        picker = window.findChild(QObject, "playlistPicker")
        assert picker.property("visible")
        until(lambda: _rows_arrived(bridge), "the playlist rows")
        assert [r["position"] for r in bridge.playlistChoices["rows"]] == [1, 2, 3]
        assert not bridge.submitPlaylistChoices(URL, "MP4", [])
        assert not bridge.submitPlaylistChoices(URL, "MP4", [1, 4])
        assert not bridge.submitPlaylistChoices(URL, "MP4", [1, 1])
        assert not bridge.submitPlaylistChoices("https://example.org", "MP4", [1])
        root = window.contentItem()
        until(
            lambda: all(
                (row := visual_item(root, f"playlistChoice{pos}")) is not None
                and row.isVisible()
                for pos in (1, 2, 3)
            ),
            "the three playlist rows to show",
        )
        until_settled(window)
        polish_scene(window.contentItem())
        rows = [visual_item(root, f"playlistChoice{pos}") for pos in (1, 2, 3)]
        assert all(row is not None and row.isVisible() for row in rows)

        def click(item):
            point = item.mapToItem(root, QPointF(item.width() / 2, item.height() / 2))
            QTest.mouseClick(window, Qt.LeftButton, pos=point.toPoint())
            app.processEvents()

        for row in (rows[0], rows[1], rows[2], rows[1]):
            click(row)
        assert [row.property("checked") for row in rows] == [True, False, True]
        click(window.findChild(QObject, "submitPlaylistChoices"))
        app.processEvents()
        [job] = recorded
        restored = deserialize_download_job(
            json.loads(json.dumps(serialize_download_job(job)))
        )
        assert restored.playlist_selection.items == ((1, IDS[0]), (3, IDS[2]))
        assert matching_attempt(restored, [job]) is job
        assert matching_attempt(replace(job, playlist_selection=None), [job]) is None
        other = replace(
            job,
            playlist_selection=replace(job.playlist_selection, items=((2, IDS[1]),)),
        )
        assert matching_attempt(other, [job]) is None

        # After a reorder the worker must never ask the playlist for these positions again.
        def reject_refetch(*args, **kwargs):
            raise AssertionError("refetched playlist")

        monkeypatch.setattr(service, "_extract_playlist_source_step", reject_refetch)
        worker = service.DownloadWorkerCore()
        worker.events = Queue()
        monkeypatch.setattr(service, "write_diagnostic", lambda *_a: None)
        result = worker._expand_download_source(
            restored,
            None,
            service.ProviderNetworkCoordinator(),
            control_check=lambda: None,
            blocking_step_cancelled=lambda: False,
        )
        assert [(e["id"], e["playlist_index"]) for e in result.entries] == [
            (IDS[0], 1),
            (IDS[2], 3),
        ]
        assert result.playlist_info["playlist_title"] == "Field recordings"
        assert calls == [URL]
        assert not bridge._runtime.history
    finally:
        _close(bridge, engine, window)


def test_late_provider_result_cannot_submit_after_source_change(monkeypatch):
    entered, release = Event(), Event()

    def fetch(*args, **kw):
        entered.set()
        release.wait(2)
        return {"id": "PLfixture", "entries": [entry(0)]}

    monkeypatch.setattr(metadata_preview, "fetch_metadata_preview", fetch)
    picker = metadata_preview.QtPlaylistPicker(service.ProviderNetworkCoordinator())
    try:
        picker.begin(URL, (False, None, None), None)
        assert entered.wait(1)
        picker.reset()
        release.set()
        with pytest.raises(ValueError):
            picker.selection(URL, [1])
        assert not picker.poll()
    finally:
        release.set()
        picker.close()


def test_link_scope_review_protects_gaps_and_never_changes_global_preferences(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    (tmp_path / "Downloads").mkdir()
    app = qt_app()
    monkeypatch.setattr(
        metadata_preview,
        "fetch_metadata_preview",
        lambda *_a, **_kw: {
            "id": "PLfixture",
            "entries": [entry(0), None, entry(1), dict(entry(2), playlist_index=7)],
        },
    )
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    window.resize(820, 584)
    window.show()
    recorded = []
    monkeypatch.setattr(
        bridge._runtime, "start_job", lambda job: recorded.append(job) or job
    )

    def ui(name):
        return window.findChild(QObject, name)

    try:
        until(window.isExposed, "the window to be exposed")
        until_settled(window)
        prefs = bridge.downloadOptions.copy()
        primary = ui("forgeDownloadButton")
        original_bounds = (primary.x(), primary.width(), ui("forgeUrlField").width())
        ui("forgeUrlInput").setProperty("text", URL)
        app.processEvents()
        polish_scene(window.contentItem())
        assert primary.property("label") == "Review playlist"
        assert not visual_item(primary, "stoneButtonCaption").property("truncated")
        assert original_bounds == (
            primary.x(),
            primary.width(),
            ui("forgeUrlField").width(),
        )
        ui("forgeUrlInput").accepted.emit()
        until(lambda: _rows_arrived(bridge), "the playlist rows")
        assert not recorded
        count = ui("playlistSelectionCount")
        until(
            lambda: "3 of 3 selected" in count.property("text"),
            "the selection count to show the rows",
        )
        until_settled(window)
        polish_scene(window.contentItem())
        assert "3 of 3 selected" in count.property(
            "text"
        ) and "4 unavailable" in count.property("text")
        hole = visual_item(window.contentItem(), "playlistChoice2")
        assert hole.isVisible() and not hole.isEnabled()
        assert not bridge.submitPlaylistChoices(URL, "MP4", [1, 2, 3])
        ui("submitPlaylistChoices").activated.emit()
        until(lambda: recorded, "the selection to be admitted")
        assert recorded[0].playlist_selection.items == (
            (1, IDS[0]),
            (3, IDS[1]),
            (7, IDS[2]),
        )
        assert prefs == bridge.downloadOptions
        share = f"https://youtube.com/shorts/{IDS[0]}?list=PLfixture"
        bridge.setDownloadOption("single_video_only", False)
        ui("forgeUrlInput").setProperty("text", share)
        app.processEvents()
        alternate = ui("forgeAlternateScope")
        assert (
            alternate.property("visible")
            and alternate.property("label") == "This video"
        )
        alternate.activated.emit()
        app.processEvents()
        assert len(recorded) == 2 and recorded[1].single_video_only
        assert recorded[1].url == share
        assert not bridge.downloadOptions["single_video_only"]
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize(
    "change",
    [
        {"playlist_id": "PLother"},
        {"items": []},
        {"items": [[1, "invalid"]]},
        {"items": [[2, IDS[0]], [1, IDS[1]]]},
        {"items": [[True, IDS[0]]]},
    ],
)
def test_damaged_saved_selection_stops_without_expanding_to_whole_playlist(
    tmp_path, change
):
    base = replace(make_job(tmp_path), url=URL, urls=[URL], single_video_only=False)
    payload = serialize_download_job(base)
    assert deserialize_download_job(payload).playlist_selection is None
    payload["playlist_selection"] = {
        "playlist_id": "PLfixture",
        "title": "Field recordings",
        "items": [[1, IDS[0]]],
        **change,
    }
    with pytest.raises(RunStateError):
        deserialize_download_job(payload)


def test_picker_requires_matching_playlist_and_verified_item_ids():
    result = service.playlist_choice_rows(
        {
            "id": "PLfixture",
            "entries": [
                dict(entry(0), url="https://example.com/other"),
                entry(1),
                dict(entry(2), playlist_index=7),
            ],
        },
        URL,
    )
    assert [r["position"] for r in result] == list(range(1, 8))
    assert [(r["id"], r["position"], r["duration"]) for r in result if r["id"]] == [
        (IDS[1], 2, 61),
        (IDS[2], 7, 62),
    ]
    assert all(r["title"] and not r["duration"] for r in result if not r["id"])
    with pytest.raises(ValueError):
        service.playlist_choice_rows({"id": "PLother", "entries": [entry(0)]}, URL)
    with pytest.raises(ValueError):
        PlaylistSelection.from_record(
            {"playlist_id": "PLfixture", "title": "", "items": [[1, IDS[0]]]},
            "https://example.com/?list=PLfixture",
        )


@pytest.mark.parametrize("prefix", ["RD", "RDMM", "RDAMVM", "PL"])
def test_mix_lookup_preserves_only_the_verified_seed_and_public_list(
    monkeypatch, prefix
):
    playlist = prefix + IDS[0]
    source = f"https://music.youtube.com/watch?list={playlist}&v={IDS[0]}&si=private"
    calls = []

    def fetch(url, *_args, **options):
        calls.append(url)
        return {"id": playlist, "entries": [entry(0), None, entry(1)]}

    monkeypatch.setattr(metadata_preview, "fetch_metadata_preview", fetch)
    qt_app()
    picker = metadata_preview.QtPlaylistPicker(service.ProviderNetworkCoordinator())
    try:
        picker.begin(source, (False, None, None), None)
        until(picker.poll, "the playlist lookup to finish")
        path = (
            f"watch?v={IDS[0]}&list={playlist}"
            if prefix.startswith("RD")
            else f"playlist?list={playlist}"
        )
        assert calls == ["https://www.youtube.com/" + path]
        assert [r["position"] for r in picker.rows] == [1, 2, 3]
        assert not picker.rows[1]["id"]
        with pytest.raises(ValueError):
            picker.selection(source, [1, 2, 3])
        assert picker.selection(source, [3, 1]).items == ((1, IDS[0]), (3, IDS[1]))
    finally:
        picker.close()


@pytest.mark.parametrize("interrupt", [False, True])
def test_selected_items_transfer_decode_and_reopen_in_the_library(
    tmp_path, monkeypatch, interrupt
):
    """Only the provider's watch-page metadata is simulated; file transfer and export are real."""
    import shutil
    import subprocess
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from yt_downloader.qt_quick.runtime import DownloadRuntime

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("Requires the FFmpeg and ffprobe executables")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    monkeypatch.setattr(service, "write_diagnostic", lambda *_a: None)
    samples = tmp_path / "sources"
    samples.mkdir()
    output = tmp_path / "exports"
    output.mkdir()
    for index in (0, 2):
        subprocess.run(
            [
                ffmpeg,
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={440 + index * 100}:duration={1 + index}",
                "-c:a",
                "aac",
                str(samples / f"{IDS[index]}.m4a"),
            ],
            check=True,
            timeout=20,
        )
    requests = []

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            super().do_GET()

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(Handler, directory=str(samples))
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    analyzed = []
    blocked, release = Event(), Event()

    def analyze(_ydl, _opts, _cookies, source, _label, **_kwargs):
        video_id = service.youtube_url_video_id(source)
        assert video_id in {IDS[0], IDS[2]}
        if interrupt and video_id == IDS[2] and not blocked.is_set():
            blocked.set()
            assert release.wait(20)
            raise service._DownloadControlRequestError(
                service._DownloadControlKind.CANCEL_RUN
            )
        if blocked.is_set() and video_id == IDS[0]:
            analyzed.append(video_id)
            raise RuntimeError("This recording is no longer online.")
        analyzed.append(video_id)
        fmt = {
            "format_id": "140",
            "ext": "m4a",
            "acodec": "mp4a.40.2",
            "vcodec": "none",
            "abr": 128,
            "url": f"http://127.0.0.1:{server.server_port}/{video_id}.m4a",
        }
        return {
            "id": video_id,
            "title": video_id,
            "extractor": "youtube",
            "extractor_key": "Youtube",
            "webpage_url": source,
            "formats": [fmt],
            "duration": 1 + IDS.index(video_id),
            "playlist_id": "changed-list",
            "playlist_index": 99,
            "playlist_title": "Changed title",
        }, ()

    monkeypatch.setattr(service, "_analyze_source_formats_step", analyze)
    selection = PlaylistSelection(
        "PLfixture", "Field recordings", ((1, IDS[0]), (3, IDS[2]))
    )
    runtime = DownloadRuntime()
    try:
        runtime.start(URL, output, "MP3", "Everyday", playlist_selection=selection)
        if interrupt:
            assert blocked.wait(20)
            runtime.poll()
            assert len(runtime.history) == 1
            first = next(output.rglob("*.mp3"))
            initial_bytes = first.read_bytes()
            first_written = first.stat().st_mtime_ns
            runtime.begin_shutdown()
            release.set()
            runtime.worker.join(20)
            runtime.close()
            runtime = DownloadRuntime()
            parent = next(r for r in runtime.recovered if r.playlist_selection)
            assert (
                parent.terminal_status == "Paused"
                and parent.playlist_selection == selection
            )
            runtime.retry_terminal(parent.run_id)
        runtime.worker.join(40)
        assert not runtime.worker.is_alive()
        events = runtime.poll()
        assert any(k == "done" for k, _ in events), [
            p for k, p in events if k in {"error", "partial"}
        ]
        if interrupt:
            assert (
                initial_bytes == first.read_bytes()
                and first_written == first.stat().st_mtime_ns
            )
            assert not any(
                k == "history_record" and p["info"]["id"] == IDS[0] for k, p in events
            )
            assert len(runtime.history) == 2
    finally:
        release.set()
        runtime.close()
        server.shutdown()
        server.server_close()
        thread.join(2)
    assert analyzed == [IDS[0], IDS[2]]
    assert requests == [f"/{IDS[0]}.m4a", f"/{IDS[2]}.m4a"]
    reopened = DownloadRuntime()
    try:
        rows = sorted(reopened.history, key=lambda row: row["playlist_index"])
        assert [(r["id"], r["playlist_index"], r["playlist_title"]) for r in rows] == [
            (IDS[0], 1, "Field recordings"),
            (IDS[2], 3, "Field recordings"),
        ]
        files = sorted(output.rglob("*.mp3"))
        assert len(files) == 2
        durations = []
        for path in files:
            probe = subprocess.check_output(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=nw=1:nk=1",
                    str(path),
                ],
                text=True,
                timeout=10,
            )
            durations.append(round(float(probe)))
            subprocess.run(
                [
                    ffmpeg,
                    "-nostdin",
                    "-v",
                    "error",
                    "-xerror",
                    "-i",
                    str(path),
                    "-f",
                    "null",
                    "-",
                ],
                check=True,
                timeout=10,
            )
        assert sorted(durations) == [1, 3]

        from yt_downloader.history import RETRY_JOB_METADATA_KEY, history_output_path
        from yt_downloader.library_media_recovery import LibraryMediaRecoveryOwner

        assert all("playlist_selection" not in r[RETRY_JOB_METADATA_KEY] for r in rows)
        target = history_output_path(rows[1])
        assert target in files
        target.unlink()
        plan = LibraryMediaRecoveryOwner(
            artifact_directory=service.video_output_dir
        ).plan(rows[1])
        assert plan.can_redownload
        assert plan.job.single_video_only and plan.job.playlist_selection is None
        assert service.youtube_url_video_id(plan.job.url) == IDS[2]
    finally:
        reopened.close()


def test_provider_returning_another_id_cannot_assign_it_to_a_selected_slot():
    with pytest.raises(ValueError, match="different video"):
        service.apply_playlist_context(
            {"id": IDS[1]},
            {"id": IDS[0], "playlist_index": 1},
            {"playlist_id": "PLfixture", "playlist_title": "Field recordings"},
            URL,
            1,
            selected=True,
        )


@pytest.mark.parametrize("status", ["Failed", "Paused"])
def test_queued_retry_keeps_exact_selection_after_cold_start(
    tmp_path, monkeypatch, status
):
    from yt_downloader.qt_quick.runtime import DownloadRuntime

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    selection = PlaylistSelection(
        "PLfixture", "Field recordings", ((1, IDS[0]), (3, IDS[2]))
    )
    old = DownloadRuntime()
    original = old.prepare_job(
        f"https://music.youtube.com/watch?v={IDS[2]}&list=PLfixture&si=private-share",
        tmp_path,
        "MP4",
        "Everyday",
        playlist_selection=selection,
    )
    assert original.url == URL and original.urls == [URL]
    old.recovery.terminal_attempt(original, status, "Interrupted")
    old.close()
    runtime = DownloadRuntime()
    try:
        active = replace(
            make_job(tmp_path),
            url="https://example.org/other",
            urls=["https://example.org/other"],
            run_id="other",
        )
        runtime.recovery.begin(active, [])
        runtime.active_job = active
        # Even if a saved run's last preview described an individual item, retry the selection.
        [saved] = runtime.recovered
        saved.preview_info = {
            "id": IDS[2],
            "webpage_url": f"https://www.youtube.com/watch?v={IDS[2]}",
        }
        assert runtime.terminal_retry_source(saved.run_id) == (status, URL)
        retry = runtime.retry_terminal(
            saved.run_id,
            current_job=replace(
                original, single_video_only=True, playlist_selection=None
            ),
        )
        assert retry.playlist_selection == selection and not retry.single_video_only
        [queued] = runtime.recovery.store.load_queued_jobs()
        assert queued.playlist_selection == selection
        assert queued.urls == [URL]
    finally:
        runtime.close()


def test_library_refresh_preserves_the_draft_and_selects_only_new_videos(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from tests.test_playlist_review import URL as saved_url
    from tests.test_playlist_review import save_file, video

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    (tmp_path / "Downloads").mkdir()
    app = qt_app()
    bridge = qt_main.Bridge(None)
    args, options = bridge._forge_inputs(saved_url, bridge.outputFormat)
    job = bridge._runtime.prepare_job(*args, **options, for_playlist_review=True)
    original = replace(job, output_dir=tmp_path / "archive", single_video_only=True)
    history = [dict(save_file(original, i), channel=f"Band {i}") for i in (1, 2, 3, 5)]
    Path(history[1]["vodforge_output_path"]).unlink()
    Path(history[2]["vodforge_output_path"]).write_bytes(b"a local edit")
    history[1].pop("vodforge_output_variant")
    history[1].pop("vodforge_output_integrity")
    bridge._runtime.history = history
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    window.resize(820, 584)
    window.show()
    recorded, calls = [], []

    def fetch(url, *_args, **_kwargs):
        calls.append(url)
        return {
            "id": "PLreview",
            "playlist_count": 6,
            "title": "Session",
            "entries": [
                dict(entry(0), id=video(n), url=video(n), title=f"Part {n}")
                for n in (1, 4, 3, 2, 4)
            ],
        }

    monkeypatch.setattr(metadata_preview, "fetch_metadata_preview", fetch)
    monkeypatch.setattr(
        bridge._runtime, "start_job", lambda job: recorded.append(job) or job
    )

    def ui(name):
        return window.findChild(QObject, name)

    try:
        draft = "https://www.youtube.com/watch?v=firstvid001"
        ui("forgeUrlInput").setProperty("text", draft)
        bridge.select("Library")
        bridge.navigateLibrary("playlists")
        [group] = bridge.libraryScene["groups"]
        assert group["count"] == 4 and bridge.libraryScene["counts"]["channels"] == 4
        bridge.navigateLibraryGroup("playlist", group["key"])
        until(
            lambda: ui("checkSavedPlaylist").property("visible"),
            "the saved playlist page to show its check button",
        )
        assert ui("checkSavedPlaylist").property("visible")
        assert ui("checkSavedPlaylist").property("label") == "Find new videos"
        assert not calls
        ui("checkSavedPlaylist").activated.emit()
        until(lambda: _rows_arrived(bridge), "the playlist rows")
        until(
            lambda: "1 of 5 selected" in ui("playlistSelectionCount").property("text"),
            "the selection count to show the rows",
        )
        until_settled(window)
        assert calls == [saved_url]
        assert "1 of 5 selected" in ui("playlistSelectionCount").property("text")
        assert ui("playlistPicker").property("selectedPositions").toVariant() == [2]
        ui("playlistOnlyNeeded").activated.emit()
        app.processEvents()
        assert "2 of 5 selected" in ui("playlistSelectionCount").property("text")
        ui("playlistNewOnly").activated.emit()
        app.processEvents()
        assert ui("playlistPicker").property("selectedPositions").toVariant() == [2]
        assert "1 verified" in ui("playlistReviewSummary").property("text")
        assert "1 saved but absent here" in ui("playlistReviewSummary").property("text")
        assert [row["state"] for row in bridge.playlistChoices["rows"]] == [
            "verified",
            "new",
            "changed",
            "missing",
            "new",
            "unavailable",
        ]
        ui("playlistClear").activated.emit()
        ui("playlistSearch").setProperty("text", "2-4")
        app.processEvents()
        ui("playlistSelectAll").activated.emit()
        app.processEvents()
        assert "3 of 5 selected" in ui("playlistSelectionCount").property("text")
        from PySide6.QtCore import QUrl

        assert not bridge.previewPlaylistReport("wrong-source")
        button = ui("playlistOpenReport")
        point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
        hint = ui("playlistReportHint")
        hint.setProperty("delay", 0)
        QTest.mouseMove(window, point.toPoint())
        until(lambda: hint.property("visible"), "the report hint to show")
        assert hint.property("visible")
        QTest.mouseClick(window, Qt.LeftButton, pos=point.toPoint())
        until(
            lambda: (
                ui("fileReviewDialog").property("opened")
                and not hint.property("visible")
            ),
            "the report to open and its hint to hide",
        )
        assert ui("fileReviewDialog").property("visible")
        assert not hint.property("visible")
        assert not button.isEnabled()
        assert ui("fileReviewDialog").property("playlist")
        report = bridge.fileReview
        assert (
            report.absentCount == 1
            and report.playlistCount == 1
            and len(report.files) == 6
        )
        assert report.files[4]["repeatedFrom"] == 2
        assert report.files[3]["previousPosition"] == 2
        assert report.files[5]["state"] == "unavailable"
        assert not ui("fileReviewOfferFiles").isVisible()
        assert ui("fileReviewSavePlaylist").isEnabled()
        assert "1 verified" in ui("fileReviewSummary").property("text")
        assert not bridge.previewPlaylistReport(saved_url)
        target = tmp_path / "All positions.json"
        report.save(QUrl.fromLocalFile(str(target)), "json")
        until(lambda: _report_saved(bridge, report), "the report to be saved", 20)
        document = json.loads(target.read_text(encoding="utf-8"))
        assert len(document["files"]) == 6
        assert document["notListed"] == 1
        assert (
            document["files"][0]["sha256"]
            == history[0]["vodforge_output_integrity"]["sha256"]
        )
        assert document["files"][-1] == {
            "order": 6,
            "position": 6,
            "status": "unavailable",
        }
        assert report.phase == "ready"
        playlist = original.output_dir / "Verified.m3u8"
        report.save(QUrl.fromLocalFile(str(playlist)), "m3u8")
        until(lambda: _report_saved(bridge, report), "the report to be saved", 20)
        assert report.phase == "ready"
        assert playlist.read_text(encoding="utf-8").splitlines() == [
            "#EXTM3U",
            f"./Series/{video(1)}.mp4",
        ]
        QTest.keyClick(window, Qt.Key.Key_Escape)
        until(
            lambda: not ui("fileReviewDialog").property("visible"),
            "the report to close",
        )
        assert not ui("fileReviewDialog").property("visible")
        assert ui("playlistPicker").property("visible")
        assert button.isEnabled()
        assert not report.files and not recorded and calls == [saved_url]
        assert ui("playlistSearch").property("text") == "2-4"
        assert "3 of 5 selected" in ui("playlistSelectionCount").property("text")
        assert not ui("playlistOnlyNeeded").isVisible()
        assert not ui("playlistNewOnly").isVisible()
        assert ui("playlistSelectAll").property("label") == "Add shown"
        clear = ui("playlistClearSearch")
        point = clear.mapToScene(QPointF(clear.width() / 2, clear.height() / 2))
        QTest.mouseClick(window, Qt.LeftButton, pos=point.toPoint())
        until(
            lambda: ui("playlistSearch").property("text") == "",
            "the search to clear",
        )
        until_settled(window)
        assert ui("playlistSearch").property("text") == ""
        assert "3 of 5 selected" in ui("playlistSelectionCount").property("text")
        assert ui("playlistOnlyNeeded").isVisible() and not clear.isVisible()
        ui("playlistOnlyNeeded").activated.emit()
        app.processEvents()
        ui("submitPlaylistChoices").activated.emit()
        until(lambda: recorded, "the selection to be admitted")
        assert ui("forgeUrlInput").property("text") == draft
        assert len(recorded) == 1 and recorded[0].playlist_selection.items == (
            (2, video(4)),
            (4, video(2)),
        )
        assert recorded[0].output_dir == job.output_dir
        assert Path(history[2]["vodforge_output_path"]).read_bytes() == b"a local edit"
    finally:
        _close(bridge, engine, window)


def test_picker_handles_reported_tail_and_rejects_impossible_counts():
    payload = {"id": "PLfixture", "playlist_count": 3, "entries": [entry(0)]}
    rows = service.playlist_choice_rows(payload, URL)
    assert [row["id"] for row in rows] == [IDS[0], "", ""]
    with pytest.raises(ValueError, match="limit"):
        service.playlist_choice_rows(dict(payload, playlist_count=5001), URL)


def test_destination_is_short_only_within_the_home_directory(monkeypatch, tmp_path):
    from pathlib import Path

    home = tmp_path / "Sample"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    label = metadata_preview.playlist_destination_label
    assert label(home / "Music") == str(Path("~") / "Music")
    assert label(tmp_path / "Sample two") == str(tmp_path / "Sample two")
    assert label(home / ".." / "External") == str(home / ".." / "External")
