"""Actual worker sink callbacks belong to a job object, not a reused run ID."""

from dataclasses import replace

import pytest

from tests.test_run_identity import make_job
from yt_downloader.models import CookieSource
from yt_downloader.qt_quick import runtime as runtime_module


class DormantThread:
    def __init__(self, **kwargs):
        self.target = kwargs["target"]
        self.args = kwargs.get("args", ())

    def start(self):
        pass

    def is_alive(self):
        return False


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(runtime_module.threading, "Thread", DormantThread)
    owner = runtime_module.DownloadRuntime()
    try:
        yield owner
    finally:
        owner.close()


def launch(runtime, job):
    runtime.recovery.begin(job, [])
    runtime._make_worker(job)
    return runtime._worker_app.events


def test_single_run_retains_redacted_failure_in_technical_view_after_restart(
    runtime, tmp_path, monkeypatch
):
    from yt_downloader import download_service as service
    from yt_downloader.run_state import ActiveRunStore

    job = make_job(tmp_path)
    launch(runtime, job)
    monkeypatch.setattr(service, "load_yt_dlp", lambda: object())

    def fail(*args, **kwargs):
        raise RuntimeError(
            "FFprobe is required to verify downloaded captions.\n"
            "Authorization: Bearer private-test-value"
        )

    monkeypatch.setattr(runtime._worker_app, "_expand_download_source", fail)
    runtime._worker_app._download_worker_single(job)
    events = runtime.poll()
    current = [text for kind, text in events if kind == "run_technical"]
    saved = ActiveRunStore(runtime.recovery.store.path).load_terminal_jobs()[0]
    assert len(current) == 1
    assert "Failure details: RuntimeError: FFprobe is required" in current[0]
    saved_text = "\n".join(saved.activity_lines)
    assert "Failure details: RuntimeError: FFprobe is required" in saved_text
    assert saved_text.count("FFprobe is unavailable") == 1
    assert "private-test-value" not in str(events) + str(saved.activity_lines)
    assert "FFprobe is unavailable" in saved.terminal_message


@pytest.mark.parametrize("terminal", ["done", "partial", "stopped", "error"])
def test_late_worker_callbacks_cannot_mutate_successor_with_same_run_id(
    runtime, tmp_path, terminal
):
    old = make_job(tmp_path)
    old_sink = launch(runtime, old)
    successor = replace(old, preview_info={"title": "Successor"}, activity_lines=[])
    assert successor is not old and successor.run_id == old.run_id
    runtime.recovery.finished(old.run_id, application_closing=False)
    sink = launch(runtime, successor)
    sink.put(("status", "Successor downloading"))
    sink.put(("progress", 23))
    runtime.poll()
    old_sink.put(("status", "Old run failed"))
    old_sink.put(("progress", 99))
    old_sink.put(("job_metadata", {"job": old, "info": {"title": "Stale"}}))
    old_sink.put(("job_log", {"job": old, "line": "Old log"}))
    old_sink.put(
        (
            "history_record",
            {"job": old, "info": {"id": "stale"}, "output_dir": str(tmp_path)},
        )
    )
    old_sink.put((terminal, "Old terminal result"))
    assert runtime.poll() == []
    assert runtime.active_job is successor
    assert runtime.active_status == "Successor downloading"
    assert runtime.active_progress == 23
    assert successor.preview_info == {"title": "Successor"}
    assert successor.activity_lines == []
    assert not runtime._history_error
    assert runtime.history == []
    assert runtime.recovered == []


def test_worker_promotion_resets_canonical_status_and_rejects_finished_sink(
    runtime, tmp_path
):
    first = make_job(tmp_path)
    first_sink = launch(runtime, first)
    next_job = replace(first, run_id="next-job", urls=["https://youtu.be/next"])
    runtime.recovery.queue_changed([next_job])
    runtime.queued = [next_job]
    first_sink.put(("status", "First finalizing"))
    first_sink.put(("progress", 100))
    first_sink.put(("done", "First completed"))
    assert runtime.poll()[-1] == ("done", "First completed")
    assert runtime.active_job is next_job
    assert runtime.active_status == "Preparing download"
    assert runtime.active_progress == 0
    first_sink.put(("status", "Late finalizing"))
    first_sink.put(("error", "Late failure"))
    assert runtime.poll() == []
    assert runtime.active_job is next_job


def test_owned_worker_events_preserve_payload_and_current_batch_child_log(
    runtime, tmp_path
):
    job = make_job(tmp_path)
    job.batch_mode = True
    sink = launch(runtime, job)
    child = replace(job, urls=[job.url])
    metadata = {"job": job, "info": {"title": "Current media"}}
    sink.put_nowait(("job_metadata", metadata))
    sink.put(("job_log", {"job": child, "line": "Current batch child"}))
    sink.put(("progress_determinate", None))
    sink.put(("status", "Transcoding"))
    sink.put(("progress", 41.5))
    events = runtime.poll()
    assert events == [
        ("job_metadata", metadata),
        ("log", "Current batch child"),
        ("progress_determinate", None),
        ("status", "Transcoding"),
        ("progress", 41.5),
    ]
    assert events[0][1] is metadata
    assert job.activity_lines == ["Current batch child"]
    assert job.preview_info == {"title": "Current media"}
    assert runtime.active_status == "Transcoding"
    assert runtime.active_progress == 41.5


def test_current_error_object_retains_action_and_durable_terminal(runtime, tmp_path):
    class FolderError(Exception):
        action = "choose_output_folder"

    job = make_job(tmp_path)
    sink = launch(runtime, job)
    error = FolderError("Choose another output folder")
    sink.put(("error", error))
    events = runtime.poll()
    assert events == [("error", error)]
    assert events[0][1] is error
    assert runtime.active_job is None
    assert runtime.active_status == ""
    assert runtime.active_progress == 0
    assert runtime.recovered[0].terminal_status == "Failed"
    assert runtime.recovered[0].terminal_message == str(error)
    sink.put(("status", "Late after terminal"))
    assert runtime.poll() == []


def test_manual_active_job_and_trusted_direct_events_remain_supported(
    runtime, tmp_path
):
    job = make_job(tmp_path)
    runtime.active_job = job
    assert runtime.active_status == "Preparing download"
    assert runtime.active_progress == 0
    runtime.events.put(("status", "Direct fixture status"))
    runtime.events.put(("progress", 18))
    assert runtime.poll() == [("status", "Direct fixture status"), ("progress", 18)]
    assert runtime.active_status == "Direct fixture status"
    assert runtime.active_progress == 18
    runtime.active_job = replace(job)
    assert runtime.active_status == "Preparing download"
    assert runtime.active_progress == 0


def test_owned_batch_history_and_item_terminal_keep_existing_identity_guards(
    runtime, tmp_path
):
    job = make_job(tmp_path)
    job.batch_mode = True
    job.urls = [job.url]
    sink = launch(runtime, job)
    batch_child = replace(job, urls=[job.url], activity_lines=["Saved batch child"])
    info = {"id": "abc123", "title": "Owned batch media"}
    sink.put(
        (
            "history_record",
            {"job": batch_child, "info": info, "output_dir": str(tmp_path)},
        )
    )
    terminal_child = replace(
        job,
        run_id="terminal-child",
        origin_run_id=job.run_id,
        execution_run_id=job.run_id,
        terminal_status="Skipped",
        terminal_message="Skipped child",
    )
    sink.put(
        (
            "item_terminal",
            {"job": terminal_child, "info": {"title": "Owned skipped child"}},
        )
    )
    sink.put(("log", "Plain worker log"))
    events = runtime.poll()
    assert [kind for kind, _ in events] == ["history_record", "item_terminal", "log"]
    assert runtime.active_job is job
    assert len(runtime.history) == 1
    assert runtime.history[0]["title"] == "Owned batch media"
    assert runtime.history[0]["vodforge_run_activity"] == ["Saved batch child"]
    assert runtime.recovered[0].run_id == terminal_child.run_id
    assert runtime.recovered[0].terminal_status == "Skipped"


def test_restart_pauses_active_and_queued_without_starting_workers(runtime, tmp_path):
    from yt_downloader.run_state import RunRecoveryOwner

    job = make_job(tmp_path)
    job.urls = ["https://example.com/one", "https://example.com/two"]
    job.url = job.urls[0]
    queued = replace(job, run_id="waiting", completed_batch_items=0)
    runtime.recovery.begin(job, [queued])
    job.completed_batch_items = 1
    runtime.recovery.store.checkpoint_batch(job)
    reopened = RunRecoveryOwner(runtime.recovery.store.path)
    restored, waiting = reopened.prepare_startup()
    assert waiting == []
    assert [entry.terminal_status for entry in restored] == ["Paused", "Paused"]
    assert restored[0].completed_batch_items == 1
    assert runtime.worker is None
    (pending,) = reopened.store.pending_recovery_jobs()
    assert pending.run_id == job.run_id
    reopened.attempt_resources(
        pending, reopened.store.claim_recovery(job.run_id), lambda: False
    )
    assert reopened.store.recovery_records()[0]["recovery_state"] == "ready"
    runtime.recovered = restored
    resumed = runtime.retry_terminal(job.run_id)
    assert resumed.urls == job.urls
    assert resumed.completed_batch_items == 1
    assert resumed.output_dir == job.output_dir
    assert runtime.active_job is resumed
    assert [entry.run_id for entry in runtime.recovered] == ["waiting"]


def test_clean_quit_cancel_becomes_paused_but_explicit_stop_does_not(runtime, tmp_path):
    job = make_job(tmp_path)
    launch(runtime, job)
    runtime._closing = True
    runtime._finish("stopped", "Cancelled")
    assert runtime.recovered[0].terminal_status == "Paused"
    runtime._closing = False
    resumed = runtime.retry_terminal(job.run_id)
    runtime._finish("stopped", "Cancelled by user")
    assert runtime.recovered[0].run_id == resumed.run_id
    assert runtime.recovered[0].terminal_status == "Stopped"


def test_batch_resume_worker_skips_durable_finished_prefix(
    runtime, tmp_path, monkeypatch
):
    from yt_downloader.download_service import DownloadWorkerCore
    from yt_downloader.models import DownloadOutcome
    from yt_downloader.qt_quick.runtime import _WorkerEventQueue

    job = make_job(tmp_path)
    job.urls = [
        "https://example.com/one",
        "https://example.com/two",
        "https://example.com/three",
    ]
    job.completed_batch_items = 1
    runtime.recovery.begin(job, [])
    worker = DownloadWorkerCore()
    runtime.active_job = job
    worker.events = _WorkerEventQueue(runtime.events, job)
    worker.cancel_requested = False
    worker.run_recovery = runtime.recovery
    monkeypatch.setattr(worker, "_emit_job_log", lambda *args: None)
    visited = []

    def download(child, **kwargs):
        visited.append(child.url)
        return DownloadOutcome(success_count=1)

    monkeypatch.setattr(worker, "_download_worker_single", download)
    worker._coordinate_download_batch(job, job.urls)
    runtime.poll()
    assert visited == job.urls[1:]
    assert runtime.recovery.store.load()["job"]["completed_batch_items"] == 3


@pytest.mark.parametrize("status", ["Partial", "Paused", "Stopped", "Skipped"])
def test_retry_rechecks_current_access_before_replacing_the_saved_attempt(
    runtime, tmp_path, status
):
    url = "https://www.youtube.com/watch?v=example0001"
    job = replace(make_job(tmp_path), url=url, urls=[url])
    runtime.recovery.terminal_attempt(job, status, "Interrupted")
    runtime.recovered = runtime.recovery.store.load_terminal_jobs()
    with pytest.raises(ValueError, match="existing YouTube"):
        runtime.retry_terminal(
            job.run_id,
            cookie_source=CookieSource.FILE,
            cookie_file=tmp_path / "gone.txt",
        )
    assert runtime.active_job is None
    assert [j.run_id for j in runtime.recovery.store.load_terminal_jobs()] == [
        job.run_id
    ]
    resumed = runtime.retry_terminal(
        job.run_id,
        cookie_source=CookieSource.BROWSER,
        cookie_file=tmp_path / "inactive.txt",
        cookie_browser="firefox",
    )
    assert resumed.use_cookies and resumed.cookie_browser == "firefox"
    assert resumed.cookie_file is None
    journal = runtime.recovery.store.path.read_text(encoding="utf-8")
    assert "firefox" not in journal and "inactive.txt" not in journal


def test_retried_list_only_gives_youtube_links_current_youtube_access(
    runtime, tmp_path, monkeypatch
):
    from yt_downloader.models import DownloadOutcome

    sources = [
        "https://example.com/one",
        "https://www.youtube.com/watch?v=example0001",
        "https://youtube.com.example.com/watch?v=example0001",
    ]
    job = replace(make_job(tmp_path), url=sources[0], urls=sources, batch_mode=True)
    runtime.recovery.terminal_attempt(job, "Partial", "Interrupted")
    runtime.recovered = runtime.recovery.store.load_terminal_jobs()
    session = tmp_path / "session-only.txt"
    session.touch()
    resumed = runtime.retry_terminal(
        job.run_id, cookie_source=CookieSource.FILE, cookie_file=session
    )
    seen = []

    def download(child, **kwargs):
        seen.append((child.use_cookies, child.cookie_file, child.cookie_browser))
        return DownloadOutcome(success_count=1)

    worker = runtime._worker_app
    monkeypatch.setattr(worker, "_download_worker_single", download)
    worker._coordinate_download_batch(resumed, resumed.urls)
    assert seen == [(False, None, None), (True, session, None), (False, None, None)]
    assert "session-only.txt" not in runtime.recovery.store.path.read_text(
        encoding="utf-8"
    )


def test_repeated_playlist_issue_replaces_only_the_same_child(runtime, tmp_path):
    url = "https://www.youtube.com/watch?v=example0001&list=PLexample"
    metadata = {"id": "example0001", "playlist_id": "PLexample", "playlist_index": 2}
    active = replace(make_job(tmp_path), retry_of_run_id="earlier")
    launch(runtime, active)
    child = replace(
        active,
        url=url,
        urls=[url],
        origin_run_id="earlier",
        execution_run_id="earlier",
        preview_info=metadata,
        run_id="same",
        exact_item_retry=True,
        retry_of_run_id=None,
        terminal_status="Failed",
    )
    for issue in (
        child,
        replace(
            child,
            run_id="other-list",
            execution_run_id="another",
            origin_run_id="another",
        ),
        replace(
            child,
            run_id="another-position",
            preview_info={**metadata, "playlist_index": 8},
        ),
    ):
        runtime.recovery.terminal_attempt(issue, "Failed", "Previous error")
    replacement = replace(
        child,
        run_id="new-failure",
        origin_run_id=active.run_id,
        execution_run_id=active.run_id,
        terminal_message="Still unavailable",
    )
    assert runtime._record_item_terminal({"job": replacement, "info": metadata})
    assert {item.run_id for item in runtime.recovery.store.load_terminal_jobs()} == {
        "other-list",
        "another-position",
        "new-failure",
    }


@pytest.mark.parametrize("batch", [False, True])
def test_resume_uses_immutable_saved_settings_not_current_composer(
    runtime, tmp_path, batch
):
    job = make_job(tmp_path)
    job.batch_mode = batch
    job.batch_list_path = str(tmp_path / "deleted-list.txt") if batch else ""
    if batch:
        job.urls = [job.url, "https://example.com/two"]
    runtime.recovery.terminal_attempt(job, "Paused", "Closed")
    runtime.recovered = runtime.recovery.store.load_terminal_jobs()
    original = runtime.recovered[0]
    changed = replace(job, output_dir=tmp_path / "different", quality_label="360p")
    resumed = runtime.retry_terminal(job.run_id, current_job=changed)
    assert resumed.output_dir == original.output_dir
    assert resumed.quality_label == original.quality_label
    assert resumed.urls == original.urls
    assert resumed.batch_list_path == original.batch_list_path


@pytest.mark.parametrize("cursor", [-1, 999, 1.5, True, "1"])
def test_invalid_resume_cursor_is_rejected(tmp_path, cursor):
    from yt_downloader.run_state import (
        RunStateError,
        deserialize_download_job,
        serialize_download_job,
    )

    payload = serialize_download_job(make_job(tmp_path))
    payload["completed_batch_items"] = cursor
    with pytest.raises(RunStateError):
        deserialize_download_job(payload)


@pytest.mark.parametrize("next_id", ["one", "two"])
def test_pause_keeps_batch_artwork_only_for_the_same_item(runtime, tmp_path, next_id):
    """A later preview without artwork keeps the item's own artwork, never the
    previous video's (9b7e621: items do not borrow each other's thumbnails)."""
    from yt_downloader.run_state import RunRecoveryOwner

    job = make_job(tmp_path)
    job.batch_mode = True
    runtime.recovery.begin(job, [])
    runtime.recovery.store.update_preview(
        job.run_id,
        {"id": "one", "title": "First", "thumbnail": "https://example.com/one.jpg"},
    )
    runtime.recovery.store.update_preview(job.run_id, {"id": next_id, "title": "Next"})
    restored, _ = RunRecoveryOwner(runtime.recovery.store.path).prepare_startup()
    expected = "https://example.com/one.jpg" if next_id == "one" else None
    assert restored[0].preview_info.get("thumbnail") == expected
    assert restored[0].terminal_status == "Paused"


def test_batch_checkpoint_does_not_skip_output_when_history_save_fails(
    runtime, tmp_path, monkeypatch
):
    job = make_job(tmp_path)
    job.urls = [job.url, "https://example.com/next"]
    sink = launch(runtime, job)
    child = replace(job, urls=[job.url])

    def refuse_history(payload):
        raise OSError("Synthetic disk write failure")

    monkeypatch.setattr(runtime, "_record_history", refuse_history)
    sink.put(
        (
            "history_record",
            {"job": child, "info": {"id": "one"}, "output_dir": str(tmp_path)},
        )
    )
    sink.put(
        (
            "batch_item",
            {"job": job, "child": child, "index": 1, "total": 2, "finished": True},
        )
    )
    runtime.poll()
    assert runtime.recovery.store.load()["job"]["completed_batch_items"] == 0
    runtime._closing = True
    runtime._finish("stopped", "Closing")
    assert runtime.recovered[0].completed_batch_items == 0
    assert runtime.recovered[0].terminal_status == "Paused"


def test_batch_outcome_checkpoint_reopens_and_resumes_prior_issues(runtime, tmp_path):
    from yt_downloader.models import DownloadOutcome

    job = make_job(tmp_path)
    job.urls = [job.url, "https://example.com/remaining"]
    sink = launch(runtime, job)
    sink.put(
        (
            "batch_item",
            {
                "job": job,
                "child": replace(job, urls=[job.url]),
                "index": 1,
                "total": 2,
                "finished": True,
                "outcome": DownloadOutcome(failure_count=1),
            },
        )
    )
    runtime.poll()
    persisted = runtime.recovery.store.load()
    assert persisted["job"]["completed_batch_items"] == 1
    assert persisted["job"]["batch_outcome"]["failure_count"] == 1
    runtime.begin_shutdown()
    sink.put(("stopped", "Synthetic interruption"))
    runtime.poll()
    reopened = runtime_module.DownloadRuntime()
    try:
        paused = reopened.recovered[0]
        assert paused.terminal_status == "Paused"
        assert paused.batch_outcome == DownloadOutcome(failure_count=1)
        resumed = reopened.retry_terminal(paused.run_id)
        assert resumed.completed_batch_items == 1
        assert resumed.batch_outcome == paused.batch_outcome
    finally:
        reopened.close()


def test_card_title_is_the_link_until_the_video_title_is_known(tmp_path):
    from yt_downloader.qt_quick.runtime import job_display_title, link_label

    job = make_job(tmp_path)
    job.preview_info = {}
    # A download that never started (waiting when VODForge closed) has no title.
    assert job_display_title(job) == "youtube.com/watch?v=abc123"
    job.urls = [job.url, "https://www.youtube.com/watch?v=def456"]
    assert job_display_title(job) == "2 links"
    job.preview_info = {"title": "  Real title  "}
    assert job_display_title(job) == "  Real title  "
    assert link_label("https://youtu.be/xyz?si=tracking") == "youtube.com/watch?v=xyz"
    assert link_label("https://www.example.com/some/video/") == "example.com/some/video"
    assert link_label("not a link") == ""
    job.preview_info, job.urls, job.url = {}, [], ""
    assert job_display_title(job) == "MP4 download"


def test_frozen_playlist_run_keeps_its_name_while_the_video_changes(tmp_path):
    from yt_downloader.playlist_selection import PlaylistSelection
    from yt_downloader.qt_quick.runtime import job_display_title

    job = make_job(tmp_path)
    items = ((1, "abc12345678"), (4, "def12345678"))
    job.playlist_selection = PlaylistSelection("PLnotes", "Field notes", items)
    for entry in [{}, {"title": "River"}, {"title": "Waterfall"}]:
        job.preview_info = entry
        assert job_display_title(job) == "Field notes"
    job.playlist_selection = PlaylistSelection("PLnotes", "", items)
    assert job_display_title(job) == "Playlist · 2 selected"
