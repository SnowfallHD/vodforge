"""The Qt Library projection must retain the source record for Play."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QSignalSpy

from yt_downloader.playback_progress import PlaybackProgressOwner
from yt_downloader.qt_quick import main as qt_main
from yt_downloader.qt_quick import runtime as qt_runtime
from yt_downloader.run_state import RunRecoveryOwner
from yt_downloader.settings_store import load_settings


def test_search_and_type_filter_keep_play_bound_to_original_history(
    tmp_path: Path, monkeypatch: Any
) -> None:
    application = QGuiApplication.instance() or QGuiApplication([])
    first = tmp_path / "first.mp4"
    second = tmp_path / "second.mp3"
    first.write_bytes(b"one")
    second.write_bytes(b"two")
    records = [
        {
            "title": "Studio video",
            "vodforge_output_type": "MP4",
            "vodforge_output_dir": str(tmp_path),
            "vodforge_output_path": str(first),
        },
        {
            "title": "Research audio",
            "vodforge_output_type": "MP3",
            "vodforge_output_dir": str(tmp_path),
            "vodforge_output_path": str(second),
        },
    ]

    class Runtime:
        def __init__(self, *, product_telemetry: Any) -> None:
            self.recovery = Mock(spec=RunRecoveryOwner)
            self.recovery_notice = None
            self.history_repair_notice = ""
            self.history_path = tmp_path / "download-history.json"
            self.history = records
            self.activity: list[dict[str, str]] = []
            self.active_job = None
            self.recovered = []
            self.submitted: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

        def start(self, *arguments: Any, **options: Any) -> object:
            self.submitted.append((arguments, options))
            self.active_job = SimpleNamespace(run_id="accepted-batch")
            return self.active_job

        def close(self) -> None:
            pass

        def resume_queued(self) -> None:
            pass

    class LocalRuntime:
        def poll(self) -> list[Any]:
            return []

        def close(self) -> bool:
            return True

    monkeypatch.setattr(qt_main, "DownloadRuntime", Runtime)
    monkeypatch.setattr(qt_main, "LocalConversionRuntime", LocalRuntime)
    monkeypatch.setattr(
        qt_main, "settings_file_path", lambda: tmp_path / "settings.json"
    )
    bridge = qt_main.Bridge(None)
    try:
        assert bridge.downloadOptions["write_thumbnail"] is True
        assert bridge.downloadOptions["write_info_json"] is True
        assert bridge.downloadOptions["embed_metadata"] is False
        bridge.setDownloadOption("single_video_only", False)
        assert bridge.downloadOptions["single_video_only"] is False
        bridge._save_preferences()
        assert load_settings(tmp_path / "settings.json")["single_video_only"] is False
        playback_requests = QSignalSpy(bridge.playbackRequested)
        bridge.setLibrarySearch("research")
        assert [(item["sourceIndex"], item["title"]) for item in bridge.history] == [
            (1, "Research audio")
        ]
        bridge.setLibraryType("MP4")
        assert bridge.history == []
        bridge.setLibraryType("MP3")
        assert bridge.history[0]["sourceIndex"] == 1
        bridge.openLibraryItem(bridge.history[0]["sourceIndex"])
        assert Path(bridge.playbackUrl.toLocalFile()) == second
        assert bridge.selection == "Watch"
        bridge.openLibraryItem(bridge.history[0]["sourceIndex"])
        assert playback_requests.count() == 2
        bridge.observePlayback(2.0, 6.0, "Playing")
        bridge.setExportMode("Auto CBR")
        assert bridge.exportMode == "Auto CBR"
        bridge.setExportMode("Strict Compliance")
        assert bridge.exportMode == "Strict Compliance"
        bridge.setExportMode("Manual Override")
        bridge._settings_writable = True
        source_list = tmp_path / "sources.txt"
        source_list.write_text("https://example.com/one\nhttps://example.com/two\n")
        bridge.loadBatchUrl(QUrl.fromLocalFile(str(source_list)))
        assert "2 URL(s)" in bridge.batchSummary
        accepted = QSignalSpy(bridge.sourceAccepted)
        bridge.submit("https://example.com/watch?v=example", "MP4")
        assert bridge.status == "Preparing download…"
        assert bridge._selected_run_key == "active:accepted-batch"
        assert bridge._runtime.submitted[0][0][6].video_bitrate_kbps == 10000
        assert bridge._runtime.submitted[0][1]["urls"] == [
            "https://example.com/one",
            "https://example.com/two",
        ]
        assert bridge._runtime.submitted[0][1]["batch_mode"] is True
        assert bridge.batchSummary == "No URL list loaded"
        assert accepted.count() == 1
        bridge._runtime.active_job = None
        assert bridge.openAnnotation(1)
        assert bridge.saveAnnotation("Private note", "serendipity, audio", "Saved")
        assert "vodforge_user_note" not in records[1]
        bridge.setLibrarySearch("serendipity")
        bridge.setLibraryCategory("Saved")
        assert bridge.history[0]["sourceIndex"] == 1
    finally:
        bridge.close()
        application.processEvents()
    ledger = PlaybackProgressOwner(tmp_path / "watch-progress.json")
    ledger.load()
    assert ledger.for_record(records[1]).position == 2.0
    reopened = qt_main.Bridge(None)
    try:
        assert "Saved" in reopened.libraryCategories
        assert reopened.openAnnotation(1)
        assert reopened.annotationValues == {
            "title": "Research audio",
            "note": "Private note",
            "tags": "serendipity, audio",
            "category": "Saved",
            "sourceTags": [],
        }
        seeks = QSignalSpy(reopened.playbackSeekRequested)
        reopened.openLibraryItem(1)
        reopened.observePlayback(0.0, 6.0, "Playing")
        assert seeks.count() == 1
        assert seeks.at(0)[0] == 2.0
        saved_owner = next(
            row["archiveOwner"] for row in reopened.history if row["sourceIndex"] == 1
        )
        reopened.copyLibraryPath(saved_owner)
        assert application.clipboard().text() == str(second)
        records.pop(1)
        reopened.openLibraryOwner(saved_owner)
        assert reopened.status == "That Library item changed. Select it again."
        assert seeks.count() == 1
        reopened.copyLibraryPath(saved_owner)
        assert reopened.status == "The saved media file is unavailable."
    finally:
        reopened.close()


@pytest.mark.parametrize("corrupt_after_open", [False, True])
def test_qt_annotation_editor_preserves_malformed_private_ledger(
    tmp_path: Path, monkeypatch: Any, corrupt_after_open: bool
) -> None:
    application = QGuiApplication.instance() or QGuiApplication([])
    ledger = tmp_path / "library-annotations.json"
    damaged = b"{malformed private data"
    if not corrupt_after_open:
        ledger.write_bytes(damaged)

    class Runtime:
        def __init__(self, *, product_telemetry: Any) -> None:
            self.recovery = Mock(spec=RunRecoveryOwner)
            self.recovery_notice = None
            self.history_repair_notice = ""
            self.history_path = tmp_path / "download-history.json"
            self.history = [{"title": "Saved item", "vodforge_output_type": "MP4"}]
            self.activity: list[dict[str, str]] = []
            self.active_job = None
            self.recovered: list[Any] = []

        def close(self) -> None:
            pass

        def resume_queued(self) -> None:
            pass

    class LocalRuntime:
        def poll(self) -> list[Any]:
            return []

        def close(self) -> bool:
            return True

    monkeypatch.setattr(qt_main, "DownloadRuntime", Runtime)
    monkeypatch.setattr(qt_main, "LocalConversionRuntime", LocalRuntime)
    monkeypatch.setattr(
        qt_main, "settings_file_path", lambda: tmp_path / "settings.json"
    )
    bridge = qt_main.Bridge(None)
    try:
        assert bridge.openAnnotation(0) is corrupt_after_open
        if corrupt_after_open:
            ledger.write_bytes(damaged)
        else:
            assert "need attention" in bridge.status
        assert not bridge.saveAnnotation("new note", "tag", "Group")
        assert ledger.read_bytes() == damaged
    finally:
        bridge.close()
        application.processEvents()


def test_qt_library_uses_shared_projection_for_active_queued_and_terminal_rows(
    tmp_path: Path, monkeypatch: Any
) -> None:
    application = QGuiApplication.instance() or QGuiApplication([])
    output = tmp_path / "output"
    output.mkdir()
    # A real runtime over an empty isolated profile only builds the jobs; a
    # hand-built one drifted each time admission gained a check.
    home = tmp_path / "maker-home"
    home.mkdir()
    for name in ("HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / "data"))
    maker = qt_runtime.DownloadRuntime()
    maker._launch = lambda _job: None
    active, queued, terminal = [
        maker.start(f"https://example.com/{name}", output, "MP4", "Everyday")
        for name in ("active", "queued", "terminal")
    ]
    terminal.terminal_status = "Failed"
    terminal.terminal_message = "Source unavailable"

    class Runtime:
        def __init__(self, *, product_telemetry: Any) -> None:
            self.recovery = Mock(spec=RunRecoveryOwner)
            self.recovery_notice = None
            self.history_repair_notice = ""
            self.history_path = tmp_path / "history.json"
            self.history = [
                {"id": "saved", "title": "Saved", "vodforge_output_type": "MP4"}
            ]
            self.active_job = active
            self.queued = [queued]
            self.recovered = [terminal]
            self.activity: list[dict[str, str]] = []

        def close(self) -> None:
            pass

        def resume_queued(self) -> None:
            pass

    class LocalRuntime:
        def poll(self) -> list[Any]:
            return []

        def close(self) -> bool:
            return True

    monkeypatch.setattr(qt_main, "DownloadRuntime", Runtime)
    monkeypatch.setattr(qt_main, "LocalConversionRuntime", LocalRuntime)
    monkeypatch.setattr(
        qt_main, "settings_file_path", lambda: tmp_path / "settings.json"
    )
    bridge = qt_main.Bridge(None)
    try:
        rows = bridge.history
        assert [row["status"] for row in rows] == ["Preparing", "Queued", "Failed", ""]
        assert [row["sourceIndex"] for row in rows] == [-1, -1, -1, 0]
        assert bridge.savedCount == 1
        assert bridge.openAnnotation(rows[1]["projectionIndex"])
        assert bridge.saveAnnotation("queued note", "later", "Queue")
        assert bridge.history[1]["category"] == "Queue"
    finally:
        bridge.close()
        application.processEvents()
