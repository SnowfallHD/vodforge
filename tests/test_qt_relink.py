"""Qt relink handoff keeps the shared preview, verification and commit gates."""

from __future__ import annotations

import time

import pytest
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication

from yt_downloader.history import (
    RETRY_JOB_METADATA_KEY,
    history_archive_owner,
    history_identity,
    load_history,
    save_history,
)
from yt_downloader.qt_quick import main as qt_main
from yt_downloader.qt_quick.relink import QtRelinkSession
from yt_downloader.run_state import serialize_download_job


def _settle(session: QtRelinkSession) -> None:
    for _ in range(200):
        if session.poll():
            return
        time.sleep(0.01)
    raise AssertionError("Relink worker did not settle")


def test_qt_relink_requires_review_and_preserves_failed_or_stale_history(tmp_path):
    original = tmp_path / "old" / "movie.mp4"
    original.parent.mkdir()
    candidate = tmp_path / "new" / "movie.mp4"
    candidate.parent.mkdir()
    candidate.write_bytes(b"saved media fixture")
    history_path = tmp_path / "history.json"
    rows = [
        {
            "id": "movie",
            "title": "Movie",
            "vodforge_output_type": "MP4",
            "vodforge_output_dir": str(original.parent),
            "vodforge_output_path": str(original),
        }
    ]
    save_history(history_path, rows)
    rows = load_history(history_path)
    session = QtRelinkSession(history_path)
    try:
        from yt_downloader.history import history_archive_owner

        owner = history_archive_owner(rows[0])
        assert session.begin(owner, candidate, rows)
        assert not session.accept(rows)
        _settle(session)
        assert session.phase == "preview"
        assert session.eligible and "no saved checksum" in session.status
        assert not session.accept([{**rows[0], "title": "Changed"}])
        assert session.phase == "stale"
        # Telemetry gets the cause; relink failures used to read "unknown".
        assert (session.failure_detail.reason, session.failure_detail.stage) == (
            "validation",
            "commit",
        )
        assert load_history(history_path)[0]["vodforge_output_path"] == str(original)

        assert session.begin(owner, candidate, rows)
        _settle(session)
        assert session.accept(rows)
        _settle(session)
        assert session.phase == "done"
        assert load_history(history_path)[0]["vodforge_output_path"] == str(candidate)
        assert session.updated_history[0]["vodforge_relinked"] is True
    finally:
        session.close()


def test_qt_relink_rejects_wrong_file_and_never_writes(tmp_path):
    original = tmp_path / "old" / "movie.mp4"
    original.parent.mkdir()
    candidate = tmp_path / "new" / "movie.mp3"
    candidate.parent.mkdir()
    candidate.write_bytes(b"other media")
    history_path = tmp_path / "history.json"
    rows = [
        {
            "id": "movie",
            "vodforge_output_type": "MP4",
            "vodforge_output_dir": str(original.parent),
            "vodforge_output_path": str(original),
        }
    ]
    save_history(history_path, rows)
    rows = load_history(history_path)
    session = QtRelinkSession(history_path)
    try:
        from yt_downloader.history import history_archive_owner

        assert session.begin(history_archive_owner(rows[0]), candidate, rows)
        _settle(session)
        assert session.phase == "error"
        assert session.failure_detail is not None
        assert session.failure_detail.reason == "invalid_input"  # nothing matched
        assert not session.eligible
        assert not session.accept(rows)
        assert load_history(history_path)[0]["vodforge_output_path"] == str(original)
    finally:
        session.close()


def test_qt_relink_rejects_concurrent_disk_history_change(tmp_path):
    original = tmp_path / "old" / "movie.mp4"
    original.parent.mkdir()
    candidate = tmp_path / "new" / "movie.mp4"
    candidate.parent.mkdir()
    candidate.write_bytes(b"saved media")
    history_path = tmp_path / "history.json"
    save_history(
        history_path,
        [
            {
                "id": "movie",
                "title": "Before",
                "vodforge_output_type": "MP4",
                "vodforge_output_dir": str(original.parent),
                "vodforge_output_path": str(original),
            }
        ],
    )
    rows = load_history(history_path)
    session = QtRelinkSession(history_path)
    try:
        assert session.begin(history_archive_owner(rows[0]), candidate, rows)
        _settle(session)
        changed = [{**rows[0], "title": "Other writer"}]
        save_history(history_path, changed)
        assert session.accept(rows)
        _settle(session)
        assert session.phase == "error"
        assert load_history(history_path)[0]["title"] == "Other writer"
        assert load_history(history_path)[0]["vodforge_output_path"] == str(original)
    finally:
        session.close()


def test_qt_missing_media_opens_review_and_serializes_history_writers(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = QGuiApplication.instance() or QGuiApplication([])
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    original = tmp_path / "old" / "movie.mp4"
    candidate = tmp_path / "new" / "movie.mp4"
    original.parent.mkdir()
    candidate.parent.mkdir()
    candidate.write_bytes(b"saved media fixture")
    rows = [
        {
            "id": "movie",
            "title": "Movie",
            "vodforge_output_type": "MP4",
            "vodforge_output_dir": str(original.parent),
            "vodforge_output_path": str(original),
        }
    ]
    save_history(bridge._runtime.history_path, rows)
    bridge._runtime.history = load_history(bridge._runtime.history_path)
    owner = history_archive_owner(bridge._runtime.history[0])
    requested = []
    bridge.missingMediaRequested.connect(lambda: requested.append(True))
    try:
        assert not bridge.openLibraryItem(0)
        assert requested == [True]
        assert bridge.missingMedia["owner"] == owner
        app.processEvents()
        assert (
            engine.rootObjects()[0]
            .findChild(QObject, "missingMediaPopup")
            .property("visible")
        )
        assert bridge.openLibraryDetails(owner)
        assert bridge.beginRelink(owner, QUrl.fromLocalFile(str(candidate)))
        for _ in range(200):
            bridge._pump()
            app.processEvents()
            if bridge.relinkInfo["phase"] == "preview":
                break
            time.sleep(0.01)
        assert bridge.relinkInfo["eligible"]
        assert not bridge.importMedia([QUrl.fromLocalFile(str(candidate))])
        assert not bridge.prepareLibraryRemoval(owner)
        assert bridge.acceptRelink()
        for _ in range(200):
            bridge._pump()
            app.processEvents()
            if bridge.relinkInfo["phase"] == "done":
                break
            time.sleep(0.01)
        assert bridge.relinkInfo["phase"] == "done"
        assert bridge._runtime.history[0]["vodforge_output_path"] == str(candidate)
        assert bridge.libraryDetail["owner"] == history_archive_owner(
            bridge._runtime.history[0]
        )
    finally:
        engine.rootObjects()[0].close()
        bridge.close()


def test_qt_missing_media_can_prepare_forge_without_changing_default(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    QGuiApplication.instance() or QGuiApplication([])
    bridge = qt_main.Bridge(None)
    output_default = bridge._output_path
    old = tmp_path / "archive" / "missing.mp4"
    old.parent.mkdir()
    rows = [
        {
            "id": "abcdefghijk",
            "title": "Missing",
            "vodforge_output_type": "MP4",
            "vodforge_output_dir": str(old.parent),
            "vodforge_output_path": str(old),
        }
    ]
    save_history(bridge._runtime.history_path, rows)
    bridge._runtime.history = load_history(bridge._runtime.history_path)
    prepared = []
    bridge.sourcePrepared.connect(prepared.append)
    try:
        assert not bridge.openLibraryItem(0)
        assert bridge.missingMedia["primaryAction"] == "open_forge"
        assert bridge.openMissingInForge(QUrl.fromLocalFile(str(tmp_path)))
        assert prepared == ["https://www.youtube.com/watch?v=abcdefghijk"]
        assert bridge.outputPath == str(tmp_path)
        assert bridge._output_path == output_default
    finally:
        bridge.close()


@pytest.mark.parametrize(
    "case",
    [
        "standalone",
        "playlist",
        "same_scope",
        "changed_settings",
        "reappeared",
        "other_owner",
        "other_item",
    ],
)
def test_selected_redownload_retires_only_the_missing_copy_at_commit(
    tmp_path, monkeypatch, case
):
    from dataclasses import replace

    from yt_downloader.history import history_annotation_owner
    from yt_downloader.library_media_recovery import LibraryMediaRecoveryOwner
    from yt_downloader.qt_quick.runtime import DownloadPreferences, DownloadRuntime
    from yt_downloader.run_identity import annotate_job_metadata

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    root = tmp_path / "exports"
    root.mkdir()
    original_path = root / "prior.mp4"
    source = (
        "https://www.youtube.com/playlist?list=PL-saved"
        if case == "playlist"
        else "https://example.com/Waterfall.m3u8"
    )
    runtime = DownloadRuntime()
    try:
        saved = runtime.prepare_job(
            source,
            root,
            "MP4",
            "Everyday",
            preferences=DownloadPreferences(single_video_only=case == "same_scope"),
        )
        item = {
            "id": "abcdefghijk",
            "title": "Waterfall",
            "original_url": source,
            "webpage_url": source,
            "vodforge_output_type": "MP4",
            "vodforge_output_dir": str(root),
            "vodforge_output_path": str(original_path),
        }
        if case == "playlist":
            item.update(playlist_id="PL-saved", playlist_title="Rivers")
        saved.preview_info = dict(item)
        row = annotate_job_metadata(saved, item)
        row.update(
            vodforge_run_id=saved.run_id,
            vodforge_retry_job=serialize_download_job(saved),
        )
        # A second copy with the same settings belongs to another run.
        sibling = {
            **row,
            "vodforge_run_id": "other",
            "vodforge_output_path": str(root / "other.mp4"),
        }
        runtime.history = save_history(runtime.history_path, [row, sibling])
        existing = load_history(runtime.history_path)
        plan = LibraryMediaRecoveryOwner().plan(existing[0])
        assert plan.job is not None
        job = replace(
            plan.job,
            recovery_reason="missing_media",
            annotation_source_owner=plan.previous_annotation_owner,
        )
        if case == "changed_settings":
            job.write_thumbnail = not job.write_thumbnail
        elif case == "other_owner":
            job.annotation_source_owner = "run:unrelated"
        elif case == "other_item":
            item["id"] = "different"
        elif case == "reappeared":
            original_path.write_bytes(b"restored before completion")
        runtime.active_job = job
        fresh = root / "replacement.mp4"
        fresh.write_bytes(b"replacement")
        info = annotate_job_metadata(job, {**item, "vodforge_output_path": str(fresh)})
        assert load_history(runtime.history_path) == existing
        runtime._record_history({"job": job, "info": info, "output_dir": root})
        after = load_history(runtime.history_path)
        assert after == runtime.history
        assert after[0]["vodforge_run_id"] == job.run_id
        assert after[-1] == existing[1]
        if case in {"standalone", "playlist", "same_scope"}:
            assert after[1:] == existing[1:]
            assert history_annotation_owner(after[0]) == history_annotation_owner(
                existing[0]
            )
        else:
            assert after[1:] == existing
    finally:
        runtime.active_job = None
        runtime.close()


@pytest.mark.parametrize("queued", [False, True])
def test_qt_missing_media_redownload_keeps_card_until_replacement_commits(
    tmp_path, monkeypatch, queued
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    QGuiApplication.instance() or QGuiApplication([])
    bridge = qt_main.Bridge(None)
    root = tmp_path / "downloads"
    root.mkdir()
    missing = root / "channel" / "missing.mp4"
    missing.parent.mkdir()
    source = "https://example.com/video-page"
    job = bridge._runtime.prepare_job(source, root, "MP4", "Everyday")
    job.preview_info = {"id": "abcdefghijk"}
    rows = [
        {
            "id": "abcdefghijk",
            "title": "Missing",
            "original_url": source,
            "webpage_url": source,
            "vodforge_output_type": "MP4",
            "vodforge_output_dir": str(missing.parent),
            "vodforge_output_path": str(missing),
            RETRY_JOB_METADATA_KEY: serialize_download_job(job),
        }
    ]
    save_history(bridge._runtime.history_path, rows)
    bridge._runtime.history = load_history(bridge._runtime.history_path)
    baseline = bridge._runtime.history
    prepared = []
    bridge.sourcePrepared.connect(prepared.append)
    runtime = bridge._runtime
    # Only the worker is replaced. Keep the real admission and deck projection.
    monkeypatch.setattr(
        runtime, "_make_worker", lambda j: setattr(runtime, "active_job", j)
    )
    if queued:
        runtime.active_job = runtime.prepare_job(
            "https://example.com/earlier", root, "MP4", "Everyday"
        )
    shown = []
    bridge.runDeckChanged.connect(lambda: shown.append(bridge.forgeSelection))
    try:
        assert bridge.selectRunRecord("saved:" + history_archive_owner(baseline[0]))
        assert not bridge.openLibraryItem(0)
        assert bridge.missingMedia["title"] == "Missing"
        assert bridge.missingMedia["primaryAction"] == "redownload"
        assert bridge.openMissingInForge()
        assert prepared == [source]
        assert not bridge.openLibraryItem(0)
        shown.clear()
        assert bridge.redownloadMissingTo()
        admitted = runtime.queued[0] if queued else runtime.active_job
        assert admitted.recovery_reason == "missing_media"
        assert admitted.urls == [source]
        assert shown and shown[-1]["runId"] == admitted.run_id
        assert shown[-1]["kind"] == ("queued" if queued else "active")
        if queued:
            runtime.active_job = runtime.queued.pop()
            assert bridge.forgeSelection["selectionKey"] == "active:" + admitted.run_id
        assert bridge.selection == "Forge"
        assert bridge._runtime.history == baseline
        persisted = load_history(bridge._runtime.history_path)
        assert len(persisted) == 1
        assert history_identity(persisted[0]) == history_identity(baseline[0])
    finally:
        runtime.active_job = None
        runtime.queued.clear()
        bridge.close()


def test_relink_with_a_saved_receipt_requires_matching_bytes_twice(tmp_path):
    import os
    from pathlib import Path

    from tests.test_playlist_review import fixture_job, save_file

    row = save_file(fixture_job(tmp_path / "previous"), 1, body=b"original")
    source = Path(row["vodforge_output_path"])
    candidate = tmp_path / "returned" / source.name
    candidate.parent.mkdir()
    source.rename(candidate)
    history = tmp_path / "history.json"
    rows = save_history(history, [row])
    before = history.read_bytes()
    owner = history_archive_owner(rows[0])
    session = QtRelinkSession(history)
    try:
        candidate.write_bytes(b"replaced")
        assert session.begin(owner, candidate, rows)
        _settle(session)
        assert session.phase == "error" and not session.eligible
        assert "does not match" in session.status and not session.accept(rows)
        assert history.read_bytes() == before
        candidate.write_bytes(b"original")
        assert session.begin(owner, candidate, rows)
        _settle(session)
        assert session.eligible and "SHA-256" in session.status
        seen = candidate.stat()
        candidate.write_bytes(b"replaced")
        os.utime(candidate, ns=(seen.st_atime_ns, seen.st_mtime_ns))
        assert session.accept(rows)
        _settle(session)
        assert session.phase == "error" and history.read_bytes() == before
        assert candidate.read_bytes() == b"replaced"
        candidate.write_bytes(b"original")
        assert session.begin(owner, candidate, rows)
        _settle(session)
        assert session.accept(rows)
        _settle(session)
        assert session.phase == "done"
        assert load_history(history)[0]["vodforge_output_path"] == str(candidate)
        assert candidate.read_bytes() == b"original"
    finally:
        session.close()
