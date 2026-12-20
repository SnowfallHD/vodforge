"""A saved result must settle even when reading the list back fails once."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.test_run_state import _job
from yt_downloader.qt_quick.runtime import DownloadRuntime
from yt_downloader.run_state import ActiveRunStore, RunStateError


@pytest.fixture
def running(tmp_path, monkeypatch):
    """One active download with another waiting, and no real worker."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    runtime = DownloadRuntime()
    job = replace(_job(tmp_path), run_id="active")
    waiting = replace(_job(tmp_path), run_id="waiting")
    runtime.recovery.begin(job, [waiting])
    runtime.active_job, runtime.queued = job, [waiting]
    promoted = []
    monkeypatch.setattr(runtime, "resume_queued", lambda: promoted.append(1))
    yield runtime, job, promoted


def fail_next_read(monkeypatch, error):
    """Fail the first list read after a successful save, then recover."""
    load, calls = ActiveRunStore.load_terminal_jobs, []

    def flaky(self):
        calls.append(1)
        if len(calls) == 1:
            raise error
        return load(self)

    monkeypatch.setattr(ActiveRunStore, "load_terminal_jobs", flaky)
    return calls


READ_ERRORS = [OSError("busy"), RunStateError("unreadable")]


@pytest.mark.parametrize("error", READ_ERRORS, ids=["os", "state"])
@pytest.mark.parametrize("kind", ["error", "stopped", "partial", "done"])
def test_a_finished_run_settles_after_one_failed_read(
    running, monkeypatch, kind, error
):
    runtime, _, promoted = running
    calls = fail_next_read(monkeypatch, error)
    runtime.events.put((kind, "The site refused this download."))

    events = runtime.poll()
    assert (kind in [name for name, _ in events]) and calls
    assert runtime.active_job is None and promoted  # The queue moves on.

    runtime.poll()
    saved = [] if kind == "done" else ["active"]
    assert [item.run_id for item in runtime.recovered] == saved
    stored = runtime.recovery.store.load_terminal_jobs()
    assert [item.run_id for item in stored] == saved


@pytest.mark.parametrize("error", READ_ERRORS, ids=["os", "state"])
def test_a_playlist_item_failure_survives_one_failed_read(running, monkeypatch, error):
    runtime, job, promoted = running
    child = replace(
        job,
        run_id="item",
        origin_run_id="active",
        execution_run_id="active",
        terminal_status="Failed",
        terminal_message="The site refused this video.",
    )
    fail_next_read(monkeypatch, error)
    payload = {"job": child, "info": {"id": "abc123", "title": "A title"}}
    runtime.events.put(("item_terminal", payload))
    runtime.events.put(("log", "next item"))

    names = [name for name, _ in runtime.poll()]
    assert "item_terminal" in names and "log" in names
    assert runtime.active_job is job and not promoted  # The playlist continues.
    runtime.poll()
    assert [item.run_id for item in runtime.recovered] == ["item"]


def test_a_failed_save_is_still_reported(running, monkeypatch):
    runtime, _, _ = running

    def refuse(*_args, **_kwargs):
        raise RunStateError("The active-run record could not be saved.")

    monkeypatch.setattr(ActiveRunStore, "mark_terminal", refuse)
    runtime.events.put(("error", "The site refused this download."))
    with pytest.raises(RunStateError, match="could not be saved"):
        runtime.poll()


def test_queued_work_waits_until_held_files_can_be_read(running, monkeypatch):
    """Starting blind could reuse a folder that still needs recovery."""
    runtime, _, promoted = running
    records, calls = ActiveRunStore.recovery_records, []

    def flaky(self):
        calls.append(1)
        if len(calls) == 1:
            raise RunStateError("unreadable")
        return records(self)

    monkeypatch.setattr(ActiveRunStore, "recovery_records", flaky)
    runtime.events.put(("error", "The site refused this download."))
    assert "error" in [name for name, _ in runtime.poll()]
    assert runtime.active_job is None and not promoted
    runtime.poll()
    assert promoted and len(calls) >= 2
