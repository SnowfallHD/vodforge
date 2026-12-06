"""Actual Qt Quick image-status producers for the local telemetry Worker gate."""

from __future__ import annotations

import os
import time
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QCoreApplication, QEvent, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle

from yt_downloader.distribution import GITHUB_REPOSITORY
from yt_downloader.qt_quick.main import Bridge, create_engine
from yt_downloader.qt_quick.presentation import QtPresentationProbe

from .diagnostic_expectations import QT_COVERAGE_FEATURES, QT_PRESENTATION_CASES


def _visual_children(item):
    yield item
    for child in item.childItems():
        yield from _visual_children(child)


def _image(window, *, name: str = "", role: str = "", source_part: str = ""):
    for item in _visual_children(window.contentItem()):
        if name and item.objectName() != name:
            continue
        if role and item.property("presentationRole") != role:
            continue
        source = item.property("source")
        if (
            source is not None
            and source_part in source.toString()
            and bool(item.property("visible"))
        ):
            return item
    raise AssertionError("Required visible Qt image was not rendered")


def qt_presentation_case(directory: Path, telemetry, case: str):
    assert case in QT_PRESENTATION_CASES
    directory.mkdir(parents=True, exist_ok=True)
    thumbnail = directory / "PRIVATE-thumbnail.jpg"
    Image.new("RGB", (640, 360), "#7197b8").save(thumbnail)
    record = {
        "id": "PRIVATE-video",
        "title": "PRIVATE title",
        "channel": "PRIVATE channel",
        "playlist_id": "PRIVATE playlist",
        "vodforge_output_dir": str(directory),
        "vodforge_output_path": str(directory / "PRIVATE-video.mp4"),
        "vodforge_output_type": "MP4",
        "preview_thumbnail_path": str(thumbnail),
    }
    app = None
    bridge = engine = window = probe = None
    with patch.dict(
        os.environ,
        {
            "HOME": str(directory),
            "LOCALAPPDATA": str(directory),
            "QT_QPA_PLATFORM": "offscreen",
            "VODFORGE_DISABLE_TELEMETRY": "1",
        },
    ):
        try:
            app = QGuiApplication.instance()
            if app is None:
                QQuickStyle.setStyle("Basic")
                app = QGuiApplication([])
            bridge = Bridge(None)
            bridge._runtime.history = [record]
            engine = create_engine(bridge)
            window = engine.rootObjects()[0]
            window.show()
            bridge.select("Library")
            bridge.navigateLibrary("all")
            probe = QtPresentationProbe(bridge, window, telemetry)
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                if bridge._artwork.poll():
                    bridge.historyChanged.emit()
                app.processEvents()
                try:
                    artwork = _image(
                        window, name="libraryMediaArtworkImage", source_part="file:"
                    )
                    if artwork.property("source").toLocalFile():
                        break
                except AssertionError:
                    pass
                time.sleep(0.005)
            else:
                raise AssertionError("Qt Library artwork did not become visible")

            def wait_for_painted_artwork() -> dict:
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    app.processEvents()
                    probe.sample()
                    current = window.property(
                        "presentationDiagnosticSnapshot"
                    ).toVariant()
                    if (
                        current["artworkExpected"] >= 1
                        and current["artworkDisplayed"] >= 1
                    ):
                        return current
                    time.sleep(0.005)
                raise AssertionError("Qt Library artwork did not finish painting")

            wait_for_painted_artwork()
            if case == "qt_control_fault":
                target = _image(window, role="control", source_part="/button/")
            elif case == "qt_artwork_fault":
                target = artwork
            elif case == "qt_surface_fault":
                target = _image(window, role="surface", source_part="/backdrop/")
            else:
                target = None
            if target is not None:
                original = target.property("source")
                target.setProperty("source", "file:///PRIVATE-missing-qt-image.png")
                # The provider's Image.Error arrives asynchronously. Do not
                # restore the source before QML has actually observed the fault.
                deadline = time.monotonic() + 2
                role = case.removeprefix("qt_").removesuffix("_fault")
                while time.monotonic() < deadline:
                    app.processEvents()
                    probe.sample()
                    failed = window.property(
                        "presentationDiagnosticSnapshot"
                    ).toVariant()
                    if role in failed.get("missingRoles", []) and failed.get(
                        "missing", 0
                    ):
                        break
                    time.sleep(0.005)
                else:
                    raise AssertionError(
                        "Qt Image.Error did not reach the actual scene"
                    )
                target.setProperty("source", original)
                app.processEvents()
                wait_for_painted_artwork()
            if case == "qt_resize":
                window.setWidth(930)
                app.processEvents()
            snapshot = wait_for_painted_artwork()
            assert snapshot["visible"] is True
            assert snapshot["artworkExpected"] >= 1
            assert snapshot["artworkDisplayed"] >= 1
            return {
                "case": case,
                "renderer": "qt",
                "visible_artwork": True,
                "geometry_changed": case == "qt_resize" and window.width() == 930,
            }
        finally:
            if probe is not None:
                probe.close()
            if window is not None:
                window.close()
            if engine is not None:
                engine.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                app.processEvents()
            if bridge is not None:
                bridge.close()


QT_COVERAGE_CASES = tuple(QT_COVERAGE_FEATURES)


def _exercise_file_move(bridge, record: dict, destination: Path) -> None:
    from yt_downloader import archive_file_operations as files
    from yt_downloader.history import history_archive_owner, load_history, save_history

    history = bridge._runtime.history_path
    save_history(history, [record])
    bridge._runtime.history = load_history(history)
    key = history_archive_owner(bridge._runtime.history[0])
    source = Path(record["vodforge_output_path"])
    content = source.read_bytes()
    original_history = history.read_bytes()
    destination.mkdir()
    target = QUrl.fromLocalFile(str(destination))

    def settle():
        bridge._files.worker.join(10)
        assert not bridge._files.busy
        bridge._pump()

    assert bridge.startFileAction("move", key, target)
    settle()
    assert bridge.fileActionEligible
    bridge.dismissFileActionReview()
    assert not bridge.confirmFileAction()
    assert source.read_bytes() == content and history.read_bytes() == original_history
    assert not any(destination.iterdir())

    assert bridge.startFileAction("move", key, target)
    settle()
    with patch.object(
        files,
        "_finish_move_cleanup",
        side_effect=PermissionError("PRIVATE file in use"),
    ):
        assert bridge.confirmFileAction()
        settle()
    assert bridge.fileActionRecovery and bridge.fileActionCanFinish
    saved = Path(load_history(history)[0]["vodforge_output_path"])
    assert (
        saved.is_relative_to(destination)
        and saved.read_bytes() == source.read_bytes() == content
    )
    assert bridge.recoverFileAction(True)
    settle()
    assert bridge._files.phase == "done" and not files.pending_file_operations(
        bridge._files.journal_directory
    )
    assert not source.exists() and saved.read_bytes() == content


def qt_coverage_case(
    directory: Path, telemetry, case: str, *, preview_collection=False
):
    """Qt route/worker/progress owners; provider callbacks are controlled fixtures."""
    from yt_downloader.models import CookieSource, OutputType
    from yt_downloader.playback_backend import PlaybackSnapshot
    from yt_downloader.qt_quick import metadata_preview

    assert case in QT_COVERAGE_CASES
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    media = directory / "PRIVATE-folder"
    media.mkdir()
    path = media / "PRIVATE-video.mp4"
    path.write_bytes(b"controlled provider input, not a decode fixture")
    record = {
        "id": "PRIVATE-video",
        "title": "PRIVATE title",
        "channel": "PRIVATE channel",
        "vodforge_output_dir": str(media),
        "vodforge_output_path": str(path),
        "vodforge_output_type": "MP4",
        "vodforge_retry_job": {"output_dir": str(directory)},
    }
    with patch.dict(
        os.environ,
        {
            "HOME": str(directory),
            "LOCALAPPDATA": str(directory),
            "QT_QPA_PLATFORM": "offscreen",
            "VODFORGE_DISABLE_TELEMETRY": "1",
        },
    ):
        QGuiApplication.instance() or QGuiApplication([])
        bridge = Bridge(None)
        bridge._analytics.telemetry = telemetry
        bridge._metadata.product_telemetry = telemetry
        bridge._runtime.history = [record]
        if preview_collection:
            os.environ.pop("VODFORGE_DISABLE_TELEMETRY", None)
            from yt_downloader.telemetry_policy import preview_telemetry_allowed

            assert preview_telemetry_allowed(), (
                "Explicit isolated preview policy required"
            )
        try:
            if case == "qt_file_navigation":
                bridge.navigateLibrary("folders")
                folder = next(
                    row
                    for row in bridge.libraryFolders["components"]
                    if row["kind"] == "folder"
                )
                assert bridge.openLibraryFolderComponent(folder["key"])
                bridge.navigateLibraryFolders("all")
                bridge.navigateLibraryFolders("issues")
                assert bridge.libraryFolders["mode"] == "issues"
                outcome = "issues"
            elif case == "qt_file_move_recovery":
                _exercise_file_move(bridge, record, directory / "PRIVATE-destination")
                outcome = "recovered"
            elif case in {"qt_update_choice", "qt_update_failure"}:
                from yt_downloader.qt_quick import update_session as updates
                from yt_downloader.updates import ReleaseInfo

                session = bridge._updates
                session.telemetry = telemetry
                release = ReleaseInfo(
                    "0.2.3",
                    "v0.2.3",
                    "VODForge",
                    f"https://github.com/{GITHUB_REPOSITORY}/releases/latest",
                    "",
                    (),
                )
                with (
                    patch.object(session, "_start", return_value=True),
                    patch.object(
                        updates, "release_asset_for_platform", return_value=object()
                    ),
                ):
                    assert session.check(automatic=True)
                    if case == "qt_update_failure":
                        with patch.object(
                            updates,
                            "fetch_latest_release",
                            side_effect=TimeoutError("PRIVATE provider"),
                        ):
                            session._check_worker()
                        # A failed check is not a repair case (since Oct 13).
                        assert session.poll() and session.check_failed
                        assert not session.recovery
                        outcome = "failed"
                    else:
                        session.events.put(("checked", release))
                        assert session.poll() and session.available
                        bridge.updateOfferShown()
                        bridge.updateOfferShown()
                        bridge.updateOfferClosed(True)
                        outcome = "deferred"
            elif case == "qt_relink_identity_refusal":
                from yt_downloader.history import (
                    history_archive_owner,
                    load_history,
                    save_history,
                )

                path.unlink()
                wrong = directory / "PRIVATE-wrong.mp3"
                wrong.write_bytes(b"private mismatched candidate")
                history_path = bridge._runtime.history_path
                save_history(history_path, [record])
                bridge._runtime.history = load_history(history_path)
                original_history = history_path.read_bytes()
                owner = history_archive_owner(bridge._runtime.history[0])
                assert bridge.beginRelink(owner, QUrl.fromLocalFile(str(wrong)))
                deadline = time.monotonic() + 5
                while bridge.relinkInfo["phase"] == "checking":
                    bridge._pump()
                    assert time.monotonic() < deadline, (
                        "Relink verification did not finish"
                    )
                    time.sleep(0.005)
                assert bridge.relinkInfo["phase"] == "error"
                assert not bridge.relinkInfo["eligible"] and not bridge.acceptRelink()
                assert history_path.read_bytes() == original_history
                assert (
                    not path.exists()
                    and wrong.read_bytes() == b"private mismatched candidate"
                )
                outcome = "identity_mismatch"
            elif case in {"qt_watch_queue_ordered", "qt_watch_queue_missing"}:
                second = media / "PRIVATE-second.mp4"
                second.write_bytes(b"second controlled provider input")
                record.update(
                    playlist_id="PRIVATE-list",
                    playlist_title="PRIVATE list",
                    playlist_index=1,
                )
                rows = [
                    record,
                    dict(
                        record,
                        id="PRIVATE-second",
                        playlist_index=2,
                        vodforge_output_path=str(second),
                    ),
                ]
                bridge._runtime.history = rows
                (group,) = bridge.watchScene["playlists"]
                bridge.navigateWatchGroup("playlist", group["key"])
                keys = bridge.watchScene["queueKeys"]
                assert len(keys) == 2 and bridge.startWatchQueue(
                    keys, "playlist", False
                )
                previous_generation = None
                for expected_path in (path, second):
                    assert bridge.playbackUrl.toLocalFile() == str(expected_path)
                    generation = bridge._playback_generation
                    if previous_generation is not None:
                        assert generation != previous_generation
                        bridge.observePlayback(5, 5, "Ended", previous_generation)
                        assert bridge._watch_queue.token is not None
                    bridge.observePlayback(1, 5, "Playing", generation)
                    if case == "qt_watch_queue_missing":
                        second.unlink()
                    bridge.observePlayback(5, 5, "Ended", generation)
                    QCoreApplication.processEvents()
                    if case == "qt_watch_queue_missing":
                        from yt_downloader.history import history_archive_owner

                        assert bridge.missingMedia["owner"] == history_archive_owner(
                            rows[1]
                        )
                        assert path.is_file() and not second.exists()
                        break
                    previous_generation = generation
                assert bridge._watch_queue.token is None
                outcome = (
                    "saved_output_missing"
                    if case == "qt_watch_queue_missing"
                    else "completed"
                )
            elif case == "qt_player_native_error":
                assert bridge.openLibraryItem(0)
                generation = bridge._playback_generation
                bridge.observePlayback(0, 0, "Failed", generation, 2)
                bridge.observePlayback(0, 0, "Failed", generation, 2)
                bridge.observePlayback(100, 100, "Ended", generation - 1)
                bridge.closePlayback()
                outcome = "format"
            elif case == "qt_metadata_failure":
                with patch.object(
                    metadata_preview,
                    "fetch_metadata_preview",
                    side_effect=TimeoutError("PRIVATE source and cookie text"),
                ):
                    assert bridge._metadata.begin(
                        "https://example.com/PRIVATE",
                        OutputType.MP4,
                        ignore_playlists=True,
                        cookie_source=CookieSource.PUBLIC,
                        cookie_file=None,
                        cookie_browser=None,
                        ffmpeg=None,
                        deno=None,
                    )
                    deadline = time.monotonic() + 2
                    while not bridge._metadata.poll():
                        assert time.monotonic() < deadline, "Preview did not settle"
                        time.sleep(0.005)
                    assert bridge._metadata.phase == "failed"
                    assert not bridge._metadata.poll()
                outcome = "failed"
            else:
                token = bridge._playback_progress.begin(record)
                bridge._playback_progress.observe(
                    token, PlaybackSnapshot(path, "Playing", 40, 100)
                )
                bridge._playback_progress.retire(token)
                assert bridge.openLibraryItem(0)
                generation = bridge._playback_generation
                bridge.observePlayback(0, 100, "Playing", generation)
                if case.endswith("timeout"):
                    bridge._playback_binding._requested_at -= 6
                    bridge.observePlayback(0, 100, "Playing", generation)
                    outcome = "seek_timeout"
                else:
                    bridge.observePlayback(40, 100, "Playing", generation)
                    outcome = "resume_applied"
                bridge.observePlayback(100, 100, "Ended", generation - 1)
                bridge.closePlayback()
                bridge.closePlayback()
            return {
                "case": case,
                "renderer": "qt",
                "outcome": outcome,
                "provider_evidence": "controlled callbacks, no native decode",
            }
        finally:
            bridge.close()
