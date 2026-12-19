"""Real recovery controls and a redacted, bound choice from provider evidence."""

from dataclasses import replace

import pytest
from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled
from tests.test_audio_tracks import URL, multitrack
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_scene_port import visual_item
from tests.test_run_identity import make_job
from tests.worker_fixtures import _worker_test_app
from yt_downloader import download_service as service
from yt_downloader.download_error_presentation import (
    download_error_message,
    recovery_hint,
    saved_retry_hint,
)
from yt_downloader.failure_diagnostics import (
    FailureDiagnostic,
    SourceSelectionError,
)
from yt_downloader.models import ExportMode, OutputType
from yt_downloader.run_identity import job_attempt_signature


@pytest.fixture
def recovery(tmp_path, monkeypatch):
    (tmp_path / "Downloads").mkdir()
    _app, b, engine, window = _launch(tmp_path, monkeypatch, [])
    window.resize(820, window.minimumHeight())
    monkeypatch.setattr(
        b._runtime, "_make_worker", lambda job: setattr(b._runtime, "active_job", job)
    )
    try:
        yield b, window, lambda name: window.findChild(QObject, name)
    finally:
        b._runtime.active_job = None
        _close(b, engine, window)


def original(tmp_path):
    return replace(
        make_job(tmp_path),
        url=URL,
        urls=[URL],
        quality_label="1080p Full HD",
        export_mode=ExportMode.EDITING,
        translated_subtitle_language="es",
        tags=["saved tag"],
        preview_info={
            "id": "abcdefghijk",
            "title": "Into the mountains",
            "uploader": "Field Notes",
        },
    )


def fail(b, job, why):
    b._runtime.recovery.begin(job)
    b._runtime.active_job = job
    b._runtime._finish("error", why)
    assert b.selectRunRecord("terminal:" + job.run_id)
    until_settled(b._window)


def test_same_settings_ignores_later_default_changes_and_restores_the_failed_request(
    recovery, tmp_path
):
    b, _w, item = recovery
    job = original(tmp_path)
    job.audio_track = "es:original"
    fail(b, job, "Network unavailable")
    b.setQuality("360p")
    b.setOutputFormat("MP3")
    b.setExportMode("Everyday")
    item("forgeFailedRetry").activated.emit()
    until(
        lambda: item("forgeRetryPopup").property("opened"),
        "the retry choices to open",
    )
    assert item("forgeRetryPopup").property("visible")
    item("forgeRetrySameSettings").activated.emit()
    retry = b._runtime.active_job
    assert retry.run_id != job.run_id
    assert retry.audio_track == "es:original"
    assert retry.translated_subtitle_language == "es"
    assert retry.export_mode == ExportMode.EDITING
    assert retry.output_type == OutputType.MP4
    assert retry.quality_label == "1080p Full HD"
    assert retry.output_dir == tmp_path
    assert retry.tags == job.tags
    assert not retry.use_cookies
    assert job_attempt_signature(retry) == job_attempt_signature(job)
    assert b.outputFormat == "MP3" and b.quality == "360p"


@pytest.mark.parametrize("mode", ["same", "original", "none"])
def test_forge_retry_uses_only_the_chosen_captions_for_a_saved_limit(
    recovery, tmp_path, mode
):
    b, window, item = recovery
    job = original(tmp_path)
    job.audio_track = "es:original"
    why = (
        "The site rate-limited the selected subtitles. No output was committed. "
        "Wait before retrying, or choose Retry without captions in Issues & Recovery."
    )
    fail(b, job, why)
    b.setTranslatedSubtitleLanguage("ru")
    b.setOutputFormat("MP3")
    assert "No video was saved" in b.forgeActivity["friendly"]
    assert b._runtime.recovered[0].terminal_message == why
    item("forgeFailedRetry").activated.emit()
    until(
        lambda: item("forgeRetryPopup").property("opened"),
        "the retry choices to open",
    )
    until_settled(window)
    assert item("forgeRetryPopup").property("visible")
    assert "Spanish" in item("forgeRetryContext").property("text")
    buttons = {
        "same": item("forgeRetrySameSettings"),
        "original": item("forgeRetryOriginalCaptions"),
        "none": item("forgeRetryWithoutCaptions"),
    }
    for action in buttons.values():
        assert action.isVisible() and action.isEnabled()
        center = action.mapToScene(action.boundingRect().center())
        assert 0 < center.x() < window.width() and 0 < center.y() < window.height()
    action = buttons[mode]
    QTest.mouseClick(
        window,
        Qt.LeftButton,
        Qt.NoModifier,
        action.mapToScene(action.boundingRect().center()).toPoint(),
    )
    retry = b._runtime.active_job
    assert retry is not None and retry.retry_of_run_id == job.run_id
    assert retry.include_captions is (mode != "none")
    expected = "es" if mode == "same" else None
    assert retry.translated_subtitle_language == expected
    stored = b._runtime.recovery.store.load()["job"]
    assert stored["include_captions"] is retry.include_captions
    assert stored["translated_subtitle_language"] == expected
    assert retry.audio_track == job.audio_track and retry.tags == job.tags
    assert retry.output_type is OutputType.MP4 and retry.output_dir == job.output_dir
    assert retry.quality_label == job.quality_label
    assert b.translatedSubtitleLanguage == "ru" and b.outputFormat == "MP3"
    assert not b.retryCaptions(job.run_id, "none")
    assert not b._runtime.queued


@pytest.mark.parametrize(
    ("description", "can_omit"),
    [
        ("The site is limiting requests for original captions.", True),
        ("Network unavailable", False),
    ],
)
def test_caption_retry_rejects_unrelated_and_unchanged_choices(
    recovery, tmp_path, description, can_omit
):
    b, _, item = recovery
    job = original(tmp_path)
    fail(b, job, description)
    item("forgeFailedRetry").activated.emit()
    until(
        lambda: item("forgeRetryPopup").property("opened"),
        "the retry choices to open",
    )
    assert not item("forgeRetryOriginalCaptions").isVisible()
    assert item("forgeRetryWithoutCaptions").isVisible() is can_omit
    assert not b.retryCaptions(job.run_id, "invented")
    assert not b.retryCaptions(job.run_id, "original")
    if not can_omit:
        assert not b.retryCaptions(job.run_id, "none")
    assert b._runtime.active_job is None and not b._runtime.queued
    assert b._runtime.recovered[0].run_id == job.run_id


def test_retry_of_an_active_identical_request_is_refused(recovery, tmp_path):
    b, _, _ = recovery
    job = original(tmp_path)
    fail(b, job, "Network unavailable")
    other = original(tmp_path)
    b._runtime.recovery.begin(other)
    b._runtime.active_job = other
    assert not b.retryTerminal(job.run_id)
    assert not b._runtime.queued
    assert b._runtime.active_job is other
    assert "already active" in b.status
    assert [row.run_id for row in b._runtime.recovered] == [job.run_id]


def test_failed_list_keeps_the_entire_frozen_input_in_order(recovery, tmp_path):
    b, _, _ = recovery
    job = original(tmp_path)
    job.batch_mode = True
    job.urls.append("https://www.youtube.com/watch?v=seconditem1")
    job.batch_list_path = str(tmp_path / "unplugged/list.txt")
    job.preview_info = {"id": "seconditem1", "playlist_id": "PLunrelated"}
    fail(b, job, "All entries failed.")
    assert b.retryTerminal(job.run_id)
    retry = b._runtime.active_job
    assert retry.batch_mode and retry.urls == job.urls
    assert retry.url == URL
    assert retry.completed_batch_items == 0
    assert not (tmp_path / "unplugged").exists()


def test_saved_destination_never_recreated_by_retry(recovery, tmp_path):
    b, _, _ = recovery
    job = original(tmp_path)
    job.output_dir = tmp_path / "unplugged" / "exports"
    fail(b, job, "Drive unavailable")
    assert not b.retryTerminal(job.run_id)
    assert not b._runtime.active_job
    assert not job.output_dir.parent.exists()
    assert "Reconnect" in b.status
    job.output_dir.mkdir(parents=True)
    assert b.retryTerminal(job.run_id)
    assert b._runtime.active_job.output_dir == job.output_dir


def test_only_offer_a_real_lower_tier_on_the_requested_language(recovery, tmp_path):
    b, _, item = recovery
    job = original(tmp_path)
    info = multitrack()
    info["formats"] = info["formats"][::4]
    with pytest.raises(SourceSelectionError) as problem:
        service._build_download_item_plan(job, info, max_height=1080)
    assert problem.value.alternative_quality == "720p HD"
    worker = _worker_test_app()
    worker._finish_download_source_failure(
        job,
        service._DownloadItemResult(outcome=service.DownloadOutcome()),
        problem.value,
        re_raise=False,
    )
    message = download_error_message(problem.value)
    assert "720p" in message
    assert job.retry_hint == "720p HD"
    fail(b, job, message)
    assert b.forgeSelection["reviewLabel"] == "Review 720p"
    item("forgeFailedIssues").activated.emit()
    until(
        lambda: (
            b.selection == "Library"
            and item("libraryCompactIssuePopup").property("opened")
        ),
        "the issue to open in Library",
    )
    until_settled(b._window)
    assert b.selection == "Library"
    assert item("libraryIssueReason").property("text") == message
    assert b.libraryFolderInspector["settings"]["quality"] == "1080p Full HD"
    popup = item("libraryCompactIssuePopup")
    assert popup.property("visible")
    content = popup.property("contentItem")
    suggestion = visual_item(content, "libraryIssueSuggestedQuality")
    assert suggestion.isVisible()
    QTest.mouseClick(
        b._window,
        Qt.LeftButton,
        pos=suggestion.mapToScene(
            QPointF(suggestion.width() / 2, suggestion.height() / 2)
        ).toPoint(),
    )
    until(
        lambda: b.libraryFolderInspector["settings"]["quality"] == "720p HD",
        "the suggested quality to be applied to the issue",
    )
    assert not b._runtime.active_job
    assert b.libraryFolderInspector["settings"]["quality"] == "720p HD"
    button = visual_item(content, "libraryIssueDownload")
    assert button.isVisible()
    QTest.mouseClick(
        b._window,
        Qt.LeftButton,
        pos=button.mapToScene(
            QPointF(button.width() / 2, button.height() / 2)
        ).toPoint(),
    )
    assert (
        b._runtime.active_job.quality_label == "720p HD"
        and b.quality == "1080p Full HD"
    )
    assert b._runtime.active_job.retry_hint == ""
    assert b._runtime.active_job.translated_subtitle_language == "es"


@pytest.mark.parametrize("case", ["video_only", "mismatched", "drm", "challenge"])
def test_no_unproven_quality_advice(tmp_path, case):
    info = multitrack()
    job = original(tmp_path)
    info["formats"] = info["formats"][::4]
    if case == "video_only":
        info["formats"].pop()
    elif case == "drm":
        info["formats"][-1]["has_drm"] = True
    elif case == "mismatched":
        job.audio_track = "en:dubbed"
    else:
        job.extractor_warnings.add("challenge_solving_failed")
    with pytest.raises(SourceSelectionError) as failure:
        service._build_download_item_plan(job, info, max_height=1080)
    assert not failure.value.alternative_quality
    assert "lower quality" not in download_error_message(failure.value)


@pytest.mark.parametrize(
    ("diagnostic", "hint"),
    [
        (
            FailureDiagnostic(failure_code="cookies_unavailable", reason="filesystem"),
            "access",
        ),
        (
            FailureDiagnostic(
                extractor_warning="challenge_solving_failed",
                failure_code="no_video_stream",
            ),
            "update",
        ),
        (FailureDiagnostic(extractor_warning="rate_limited", format_count=0), ""),
        (FailureDiagnostic(reason="disk_full"), "folder"),
        (FailureDiagnostic(reason="source_restricted"), "source"),
        (FailureDiagnostic(reason="network"), ""),
    ],
)
def test_suggestions_match_closed_evidence_only(diagnostic, hint):
    assert recovery_hint(RuntimeError("private"), diagnostic) == hint
    assert not saved_retry_hint("https://example.invalid")
    assert not saved_retry_hint({"unexpected": 1})


def test_browser_problem_reopens_access_with_no_retry_or_update(recovery, tmp_path):
    b, _, item = recovery
    job = original(tmp_path)
    job.retry_hint = "access"
    fail(b, job, "The saved profile is unavailable.")
    item("forgeFailedIssues").activated.emit()
    until(
        lambda: item("youtubeAccessPopup").property("opened"),
        "YouTube access to open",
    )
    assert item("youtubeAccessPopup").property("visible")
    assert b.cookieSource == "Public"
    assert not b._runtime.active_job
