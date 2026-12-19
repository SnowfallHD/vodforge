"""The checked scope, media receipts and saved Library survive a folder change."""

from __future__ import annotations

import os
from dataclasses import replace
from threading import Event

import pytest
from PySide6.QtCore import QObject, QPointF, Qt, QUrl
from PySide6.QtTest import QTest

from tests import qt_waits
from tests.test_playlist_review import fixture_job, save_file
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_relink import _settle
from yt_downloader.history import (
    history_annotation_owner,
    history_archive_owner,
    history_output_path,
    load_history,
    save_history,
)
from yt_downloader.library_verification import verify_files
from yt_downloader.playback_progress import progress_key
from yt_downloader.qt_quick import file_review
from yt_downloader.qt_quick.relink import QtRelinkSession


def removed_folder(root, history_path):
    job = fixture_job(root)
    rows = [save_file(job, n) for n in range(1, 7)]
    rows[4].pop("vodforge_output_integrity")
    save_history(history_path, rows)
    source = root / "Series"
    moved = root / "Spring session"
    source.rename(moved)
    # An exact copy, a damaged copy, an absent file, an edited original, a file
    # without a receipt and a file whose owner never asked to move it.
    (moved / "rec00000002.mp4").write_bytes(b"x" * len(b"recording 2"))
    (moved / "rec00000003.mp4").unlink()
    source.mkdir()
    (source / "rec00000004.mp4").write_bytes(b"my own edit")
    return load_history(history_path), source, moved


def checked(rows):
    return verify_files(rows, lambda: None, lambda *_: None)


def test_folder_review_requires_saved_receipts_and_only_changes_approved_locations(
    tmp_path,
):
    history = tmp_path / "history.json"
    rows, old, new = removed_folder(tmp_path, history)
    before = history.read_bytes()
    report = checked(rows[:5])
    assert report.previous_folder == old
    assert {f.path.name for f in report.to_locate} == {
        f"rec{n:08d}.mp4" for n in range(1, 5)
    }
    assert not replace(report, not_listed=0).to_locate
    assert not checked(rows[4:5]).previous_folder
    assert str(old) not in report.manifest()
    review = QtRelinkSession(history)
    try:
        assert not review.begin_folder(report, old, rows)
        assert not review.begin_folder(report, old / ".." / new.name, rows)
        assert not review.begin_folder(report, new, rows[1:])
        assert not review.begin_folder(report, new, rows + [rows[0]])
        assert not review.begin_folder(
            report,
            new,
            [
                dict(
                    rows[0],
                    vodforge_output_integrity=rows[-1]["vodforge_output_integrity"],
                ),
                *rows[1:],
            ],
        )
        for _ in range(2):
            assert review.begin_folder(report, new, rows)
            _settle(review)
            assert review.eligible and review.ready_indices == (0, 3)
            assert len(review.file_rows()) == 4
            assert review.file_rows()[1]["label"] == "Different file"
            assert sum(row["matched"] for row in review.file_rows()) == 2
            assert not review.begin_folder(report, new, rows)
            assert history.read_bytes() == before
            if not _:
                review.cancel()
                assert not review.eligible and not review.accept(rows)
        assert review.accept(rows)
        _settle(review)
        assert review.phase == "done"
        actual = load_history(history)
        assert len(actual) == len(rows)
        for index, (original, current) in enumerate(zip(rows, actual, strict=True)):
            if index in (0, 3):
                assert (
                    history_output_path(current)
                    == new / history_output_path(original).name
                )
                assert history_annotation_owner(current) == history_annotation_owner(
                    original
                )
                assert progress_key(current) == progress_key(original)
            else:
                assert current == original
        assert (old / "rec00000004.mp4").read_bytes() == b"my own edit"
        assert not review.begin_folder(report, new, actual)
    finally:
        review.close()


@pytest.mark.parametrize(
    "change", ["altered", "metadata", "disk", "removed", "link", "unselected", "alias"]
)
def test_folder_rejects_changes_and_aliases(tmp_path, change):
    history = tmp_path / "history.json"
    rows, old, new = removed_folder(tmp_path, history)
    report = checked(rows[:5])
    target = new / "rec00000001.mp4"
    if change == "link":
        elsewhere = tmp_path / "elsewhere.mp4"
        target.rename(elsewhere)
        try:
            target.symlink_to(elsewhere)
        except OSError as error:
            pytest.skip(f"Cannot create a link here: {error}")
    if change == "unselected":
        (old / "rec00000006.mp4").hardlink_to(target)
    if change == "alias":
        peer = new / "rec00000004.mp4"
        peer.unlink()
        peer.hardlink_to(target)
        rows[3]["vodforge_output_integrity"] = rows[0]["vodforge_output_integrity"]
        save_history(history, rows)
        rows = load_history(history)
        report = checked(rows[:5])
    before = history.read_bytes()
    review = QtRelinkSession(history)
    try:
        assert review.begin_folder(report, new, rows)
        _settle(review)
        if change in {"link", "unselected", "alias"}:
            assert 0 not in review.ready_indices
            assert review.ready_indices == (() if change == "alias" else (3,))
            return
        assert review.ready_indices == (0, 3)
        if change == "altered":
            file_stat = target.stat()
            target.write_bytes(b"y" * file_stat.st_size)
            os.utime(target, ns=(file_stat.st_atime_ns, file_stat.st_mtime_ns))
        elif change == "metadata":
            (new / "metadata.json").write_text('{"id":"unrelated"}')
        elif change == "disk":
            history.write_bytes(before + b"\n")
            before = history.read_bytes()
        elif change == "removed":
            target.unlink()
        assert review.accept(rows)
        _settle(review)
        assert review.phase == "error" and review.updated_history is None
    finally:
        review.close()
        assert history.read_bytes() == before


def review_controls(window, bridge, width, height):
    def item(name):
        return window.findChild(QObject, name)

    def click(name):
        button = item(name)
        qt_waits.until(
            lambda: button.isVisible() and button.isEnabled(),
            f"{name} to be ready for a click",
        )
        qt_waits.until_settled(window)
        assert button.isVisible() and button.isEnabled()
        center = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
        assert 0 < center.x() < width and 0 < center.y() < height
        QTest.mouseClick(window, Qt.LeftButton, pos=center.toPoint())
        # Lets a popup the click opened or closed finish its transition.
        qt_waits.until_settled(window)

    def until(condition):
        def reached():
            bridge._pump()
            return condition()

        try:
            qt_waits.until(reached, "the file review to reach the expected state")
        except AssertionError as error:
            raise AssertionError(
                (bridge.relinkInfo, bridge.fileReview.phase)
            ) from error

    return item, click, until


@pytest.mark.parametrize("width,height", [(820, 584), (1400, 900)])
def test_checked_folder_handoff_and_commit(tmp_path, monkeypatch, width, height):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    window.resize(width, height)
    path = bridge._runtime.history_path
    rows, old, new = removed_folder(tmp_path, path)
    before = path.read_bytes()
    bridge._runtime.history = rows
    bridge.select("Library")
    accepted = QUrl.fromLocalFile(str(new))

    item, click, until = review_controls(window, bridge, width, height)

    try:
        assert not bridge.locateCheckedFolder(accepted)
        bridge.navigateLibrary("playlists")
        [playlist] = bridge.libraryScene["groups"]
        bridge.navigateLibraryGroup("playlist", playlist["key"])
        click("libraryVerifyFiles")
        until(lambda: bridge.fileReview.phase == "ready")
        assert item("locateReviewedFolder").isVisible()
        assert bridge.fileReview.previousFolder == str(old)
        assert bridge.fileReview.locateCount == 5
        assert not bridge.locateCheckedFolder(QUrl("https://example.invalid/path"))
        assert not bridge.locateCheckedFolder(QUrl(accepted.toString() + "?query"))
        item("fileReviewDialog").locate(QUrl.fromLocalFile(str(old)))
        qt_waits.until(
            lambda: item("fileReviewMessage").isVisible(),
            "the review to explain the refused folder",
        )
        assert item("fileReviewMessage").isVisible()
        assert not item("relinkPopup").property("visible")
        item("fileReviewDialog").locate(accepted)
        until(lambda: bridge.relinkInfo["phase"] == "preview")
        qt_waits.until(
            lambda: (
                not item("fileReviewDialog").property("visible")
                and item("relinkPopup").property("opened")
            ),
            "the review to hand over to the relink preview",
        )
        assert not item("fileReviewDialog").property("visible")
        assert item("relinkPopup").property("visible")
        assert item("relinkFiles").property("count") == 5
        assert item("acceptRelink").property("label") == "Update 3 locations"
        assert not bridge.prepareLibraryRemoval(history_archive_owner(rows[0]))
        assert path.read_bytes() == before
        click("acceptRelink")
        until(lambda: bridge.relinkInfo["phase"] == "done")
        assert not item("acceptRelink").isVisible()
        assert bridge._runtime.history == load_history(path)
        assert (
            sum(f.state == "verified" for f in checked(bridge._runtime.history).files)
            == 3
        )
        click("closeRelink")
        assert not item("relinkPopup").property("visible")
        click("libraryVerifyFiles")
        until(lambda: bridge.fileReview.phase == "ready")
        assert bridge.fileReview.locateCount == 2
    finally:
        _close(bridge, engine, window)


@pytest.mark.parametrize("width,height", [(820, 584), (1240, 760)])
def test_first_checksum_review_cancel_and_commit(tmp_path, monkeypatch, width, height):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    job = fixture_job(tmp_path)
    rows = [save_file(job, i) for i in range(1, 11)]
    for row in rows[1:9]:
        row.pop("vodforge_output_integrity")
    history_output_path(rows[9]).unlink()
    _, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    item, click, until = review_controls(window, bridge, width, height)
    path = bridge._runtime.history_path
    save_history(path, rows)
    before = path.read_bytes()
    bridge._runtime.history = load_history(path)
    window.resize(width, height)
    entered, release = Event(), Event()
    remember = file_review.remember_measurements

    def delay(report, history, records, check, progress):
        entered.set()
        if not release.wait(8):
            raise RuntimeError("Stalled checksum review")
        check()
        return remember(report, history, records, check, progress)

    monkeypatch.setattr(file_review, "remember_measurements", delay)
    report = bridge.fileReview
    try:
        bridge.select("Library")
        bridge.navigateLibrary("all")
        click("libraryVerifyFiles")
        until(lambda: report.phase == "ready")
        assert report.summary == "1 verified  ·  8 measured  ·  1 missing"
        assert report.measuredCount == 8 and report.playlistCount == 9
        assert item("fileReviewList").property("count") == 10
        assert (
            item("closeFileReview")
            .mapToScene(QPointF(item("closeFileReview").width(), 0))
            .x()
            < width
        )
        click("fileReviewIssues")
        assert not item("fileReviewRemember").isVisible()
        click("fileReviewIssues")
        click("fileReviewRemember")
        assert item("fileReviewList").property("count") == 8
        assert not item("locateReviewedFolder").isVisible()
        assert (
            item("fileReviewConfirmBaseline").property("label")
            == "Remember 8 checksums"
        )
        click("fileReviewCancelBaseline")
        assert item("fileReviewList").property("count") == 10
        assert path.read_bytes() == before
        click("fileReviewRemember")
        click("fileReviewConfirmBaseline")
        until(entered.is_set)
        assert report.phase == "remembering"
        assert not bridge.rememberCheckedFiles()
        assert not bridge.prepareLibraryRemoval(history_archive_owner(rows[0]))
        assert item("fileReviewCancelBaseline").property("label") == "Stop check"
        click("fileReviewCancelBaseline")
        assert report.phase == "stopping"
        release.set()
        until(lambda: report.phase == "ready")
        assert report.message == "Cancelled. No checksums saved."
        assert path.read_bytes() == before
        click("fileReviewConfirmBaseline")
        until(lambda: report.phase == "ready")
        assert report.summary == "1 verified  ·  8 unchanged  ·  1 missing"
        assert not item("fileReviewRemember").isVisible() and not report.measuredCount
        assert item("fileReviewList").property("count") == 10
        assert bridge._runtime.history == load_history(path)
        click("closeFileReview")
        click("libraryVerifyFiles")
        until(lambda: report.phase == "ready")
        assert report.summary == "1 verified  ·  8 unchanged  ·  1 missing"
    finally:
        release.set()
        _close(bridge, engine, window)
