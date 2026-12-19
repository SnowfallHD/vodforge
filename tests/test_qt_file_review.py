"""File checks run through the real Library controls and export owner."""

from __future__ import annotations

import json
from pathlib import Path
from threading import Event

import pytest
from PySide6.QtCore import QObject, QPointF, Qt, QUrl
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled, watch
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
        def ready():
            bridge._pump()
            return bridge.fileReview.phase == "ready"

        until(ready, "the file check to be ready")
        assert bridge.fileReview.phase == "ready"
        until_settled(window)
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
        until_settled(window)
        until(lambda: item("libraryVerifyFiles"), "the Check files button to exist")
        item("libraryVerifyFiles").activated.emit()
        wait()
        assert item("fileReviewDialog").property("visible")
        assert bridge.fileReview.playlistCount == 12
        assert "11 verified" in item("fileReviewSummary").property("text")
        assert bridge.fileReview.files[0]["filename"] == "rec00000001.mp4"
        assert item("fileReviewList").property("count") == 14
        # Intercept the native boundary so the ordinary clipboard stays intact.
        offered = []

        def receive(data, drag):
            assert data.formats() == ["text/uri-list"]
            offered.append(
                (drag, [Path(url.toLocalFile()).name for url in data.urls()])
            )
            return ""

        monkeypatch.setattr(file_review, "_offer_files", receive)
        handoff = item("fileReviewOfferFiles")
        assert handoff.property("label") == "Copy 12 files"
        click(handoff)
        wait()
        until(lambda: offered, "the copy to offer the files")
        expected = [f"rec{index:08d}.mp4" for index in range(1, 13)]
        assert offered == [(False, expected)]
        start = handoff.mapToItem(
            root, QPointF(handoff.width() / 2, handoff.height() / 2)
        ).toPoint()
        QTest.mousePress(window, Qt.LeftButton, pos=start)
        try:
            for step in (6, 24, 45):
                QTest.mouseMove(
                    window, start + QPointF(step, -step).toPoint(), delay=10
                )
                app.processEvents()
            wait()
        finally:
            QTest.mouseRelease(
                window, Qt.LeftButton, pos=start + QPointF(45, -45).toPoint()
            )
        wait()
        until(lambda: len(offered) == 2, "the drag to offer the files")
        assert offered == [(False, expected), (True, expected)]
        click(item("fileReviewIssues"))
        assert item("fileReviewList").property("count") == 2
        assert not handoff.isVisible()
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
        until(
            lambda: recovery and not item("fileReviewDialog").property("visible"),
            "recovery to be requested and the review to close",
        )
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
            watch(5, "the cancelled check publishes nothing")
        assert not dialog.files and not dialog.phase
        target = tmp_path / "data.json"
        dialog.save(QUrl.fromLocalFile(str(target)), "json")
        assert not target.exists()
    finally:
        release.set()
        dialog.close()


@pytest.mark.parametrize(
    "change",
    ["removed", "edited", "reassigned", "cancelled", "moved", "ambiguous", "added"],
)
def test_handoff_retains_reviewed_owners_and_cancels_safely(
    tmp_path, monkeypatch, change
):
    app = qt_app()
    rows = [save_file(fixture_job(tmp_path), i) for i in (3, 1)]
    dialog = file_review.FileReview(lambda: rows)
    offered = []

    def wait():
        def finished():
            dialog.poll()
            app.processEvents()
            return dialog.phase in ("", "ready", "error")

        until(finished, "the file review to finish its work")

    def receive(data, drag):
        offered.append((drag, [Path(url.toLocalFile()).name for url in data.urls()]))
        # Simulate a close in the native drag's event loop.
        dialog.reset()
        return "obsolete"

    monkeypatch.setattr(file_review, "_offer_files", receive)
    try:
        dialog.begin([history_archive_owner(row) for row in rows])
        wait()
        assert dialog.phase == "ready"
        path = Path(rows[0]["vodforge_output_path"])
        if change == "edited":
            path.write_bytes(b"changed after checking")
        if change == "removed":
            path.unlink()
        if change == "moved":
            rows[0]["vodforge_output_path"] = str(tmp_path / "replacement.mp4")
        if change == "reassigned":
            rows[0]["vodforge_archive_id"] = "d" * 64
        if change == "ambiguous":
            rows.append(rows[0].copy())
        if change == "added":
            rows.append(save_file(fixture_job(tmp_path), 2))
        dialog.offerFiles(True)
        if change == "cancelled":
            dialog.cancelDrag()
        wait()
        if change == "added":
            assert offered == [(True, ["rec00000003.mp4", "rec00000001.mp4"])]
            assert not dialog.message and not dialog.phase
        else:
            assert not offered and dialog.phase == "ready"
            if change != "cancelled":
                assert "changed" in dialog.message
    finally:
        dialog.close()


def test_file_handoff_preserves_local_special_characters():
    qt_app()
    paths = (Path.cwd() / "Une minute #1 %3F.mp4", Path.cwd() / "冬 · 2.mp3")
    urls = file_review._file_links(paths).urls()
    assert [Path(url.toLocalFile()) for url in urls] == list(paths)
    assert all(
        not url.hasQuery() and not url.hasFragment() and not url.host() for url in urls
    )
    with pytest.raises(ValueError):
        file_review._file_links((Path("relative.mp4"),))


def test_drag_advertises_copy_only_and_does_not_start_after_release(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    calls = []
    app = qt_app()
    fake = SimpleNamespace(
        focusWindow=lambda: app, mouseButtons=lambda: Qt.MouseButton.NoButton
    )
    monkeypatch.setattr(file_review, "QGuiApplication", fake)

    class Transfer:
        def __init__(self, window):
            assert window is app

        def setMimeData(self, data):
            calls.append(Path(data.urls()[0].toLocalFile()))

        def exec(self, mode):
            calls.append(mode)

        def deleteLater(self):
            calls.append("cleaned")

    monkeypatch.setattr(file_review, "QDrag", Transfer)
    path = tmp_path / "filmed here.mp4"
    data = file_review._file_links((path,))
    assert "Hold" in file_review._offer_files(data, True)
    assert not calls
    fake.mouseButtons = lambda: Qt.MouseButton.LeftButton
    file_review._offer_files(data, True)
    assert calls == [path, Qt.DropAction.CopyAction, "cleaned"]


def test_local_file_clipboard_round_trip_offscreen_only(tmp_path):
    app = qt_app()
    if app.platformName() != "offscreen":
        pytest.skip("Never alter the system clipboard")
    paths = (tmp_path / "1 & 2.mp4", tmp_path / "another #3.mp4")
    try:
        message = file_review._offer_files(file_review._file_links(paths), False)
        assert "copied" in message
        assert (
            tuple(Path(url.toLocalFile()) for url in app.clipboard().mimeData().urls())
            == paths
        )
    finally:
        app.clipboard().clear()
