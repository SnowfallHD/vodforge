"""File checks run through the real Library controls and export owner."""

from __future__ import annotations

import json
import time
from pathlib import Path
from threading import Event

import pytest
from PySide6.QtCore import QObject, QPointF, Qt, QUrl
from PySide6.QtTest import QTest

from tests.test_playlist_review import fixture_job, save_file
from tests.test_qt_scene_port import polish_scene, qt_app, visual_item
from yt_downloader.history import history_archive_owner
from yt_downloader.qt_quick import file_review
from yt_downloader.qt_quick import main as qt_main


@pytest.mark.parametrize("width,height", [(820, 584), (1340, 820)])
def test_check_from_playlist_view_keeps_order_and_exports_files(
    tmp_path, monkeypatch, width, height
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = qt_main.Bridge(None)
    job = fixture_job(tmp_path)
    history = [save_file(job, n) for n in range(14, 0, -1)]
    Path(history[0]["vodforge_output_path"]).unlink()
    Path(history[1]["vodforge_output_path"]).write_bytes(b"An edited file")
    history[2].pop("vodforge_output_integrity")
    bridge._runtime.history = history
    engine = qt_main.create_engine(bridge)
    window = engine.rootObjects()[0]
    root = window.contentItem()
    window.resize(width, height)
    window.show()

    def item(name):
        return window.findChild(QObject, name)

    def wait():
        for _ in range(200):
            app.processEvents()
            bridge._pump()
            if bridge.fileReview.phase == "ready":
                break
            QTest.qWait(10)
        assert bridge.fileReview.phase == "ready"
        QTest.qWait(70)
        polish_scene(root)

    def click(target):
        center = target.mapToItem(
            root, QPointF(target.width() / 2, target.height() / 2)
        )
        assert 0 < center.x() < width and 0 < center.y() < height
        QTest.mouseClick(window, Qt.LeftButton, pos=center.toPoint())
        app.processEvents()

    try:
        bridge.select("Library")
        bridge.navigateLibrary("playlists")
        [playlist] = bridge.libraryScene["groups"]
        bridge.navigateLibraryGroup("playlist", playlist["key"])
        assert bridge.librarySort == "playlist"
        assert bridge.libraryScene["media"][0]["title"] == "Recording 1"
        QTest.qWait(100)
        item("libraryVerifyFiles").activated.emit()
        wait()
        assert item("fileReviewDialog").property("visible")
        assert bridge.fileReview.playlistCount == 12
        assert "11 verified" in item("fileReviewSummary").property("text")
        assert bridge.fileReview.files[0]["filename"] == "rec00000001.mp4"
        assert item("fileReviewList").property("count") == 14
        click(item("fileReviewIssues"))
        assert item("fileReviewList").property("count") == 2
        for name in (
            "fileReviewSaveManifest",
            "fileReviewSavePlaylist",
            "closeFileReview",
        ):
            target = item(name)
            point = target.mapToItem(root, QPointF(0, 0))
            assert 0 <= point.x() < width - target.width()
            assert 0 <= point.y() < height - target.height()
        target = tmp_path / "checked.json"
        bridge.fileReview.save(QUrl.fromLocalFile(str(target)), "json")
        wait()
        assert "Saved" in bridge.fileReview.message
        # Filtering for review deliberately keeps the complete report.
        assert len(json.loads(target.read_text(encoding="utf-8"))["files"]) == 14
        playlist_path = tmp_path / "library.m3u8"
        bridge.fileReview.save(QUrl.fromLocalFile(str(playlist_path)), "m3u8")
        wait()
        assert playlist_path.read_text(encoding="utf-8").splitlines()[1:] == [
            f"./Series/rec{n:08d}.mp4" for n in range(1, 13)
        ]
        recovery = []
        bridge.missingMediaRequested.connect(lambda: recovery.append(True))
        click(visual_item(root, "fileReviewOpen_1"))
        QTest.qWait(100)
        assert recovery and bridge.missingMedia["owner"] == history_archive_owner(
            history[0]
        )
        assert not item("fileReviewDialog").property("visible")
        assert not bridge.fileReview.files
    finally:
        bridge.close()
        window.close()
        engine.deleteLater()
        app.processEvents()


def test_cancelled_file_check_retires_result_and_cannot_publish(tmp_path, monkeypatch):
    qt_app()
    rows = [save_file(fixture_job(tmp_path), 2)]
    dialog = file_review.FileReview(lambda: rows)
    started, release, ended = Event(), Event(), Event()

    def delay(_records, check, _progress):
        started.set()
        release.wait(2)
        try:
            check()
        finally:
            ended.set()

    monkeypatch.setattr(file_review, "verify_files", delay)
    try:
        owner = history_archive_owner(rows[0])
        dialog.begin([owner, owner])
        assert dialog.phase == "error"
        dialog.begin([owner])
        assert started.wait(2)
        dialog.reset()
        release.set()
        assert ended.wait(2)
        for _ in range(3):
            dialog.poll()
            time.sleep(0.005)
        assert not dialog.files and not dialog.phase
        target = tmp_path / "data.json"
        dialog.save(QUrl.fromLocalFile(str(target)), "json")
        assert not target.exists()
    finally:
        release.set()
        dialog.close()
