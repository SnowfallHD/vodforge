"""Many failed playlist items must never stop later downloads from starting."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from tests.test_run_state import _job
from yt_downloader import run_state
from yt_downloader.qt_quick.runtime import DownloadRuntime
from yt_downloader.run_state import ActiveRunStore, RunRecoveryOwner, RunStateError

LIMIT = 96 * 1024


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(run_state, "MAX_RUN_STATE_BYTES", LIMIT)
    return ActiveRunStore(tmp_path / "active-run.json")


def failed_item(run, number, status="Failed"):
    video = f"v{number:010d}"
    url = f"https://www.youtube.com/watch?v={video}"
    item = replace(
        run,
        run_id=f"item-{number}",
        origin_run_id=run.run_id,
        execution_run_id=run.run_id,
        url=url,
        urls=[url],
        preview_info={
            "id": video,
            "title": f"Video {number}",
            "description": "d" * 900,
        },
    )
    return item, status, "The site refused this download."


def fill(store, run, count=200):
    for number in range(count):
        store.record_terminal_attempt(*failed_item(run, number))
        assert store.path.stat().st_size <= LIMIT


def test_a_long_playlist_of_failures_keeps_running_and_restarting(store, tmp_path):
    run = replace(_job(tmp_path), run_id="playlist")
    store.begin(run, [replace(run, run_id="queued")])
    fill(store, run)

    # The next item still registers its processes and folder.
    store.child_started(4242, ["ffmpeg", "x" * 2000], run_id="playlist")
    store.child_exited(4242, run_id="playlist")
    store.add_staging_dir("playlist", tmp_path / ".vfstage" / "one")
    payload = store.load()
    assert payload["job"]["run_id"] == "playlist"
    assert [job["run_id"] for job in payload["queued_jobs"]] == ["queued"]

    items = store.load_terminal_jobs()
    assert items[-1].run_id == "item-199" and items[-1].url.endswith("v0000000199")
    assert items[-1].preview_info["title"] == "Video 199"
    kept = [int(item.run_id.removeprefix("item-")) for item in items]
    assert kept == list(range(kept[0], 200))  # Only the oldest were dropped.

    store.mark_terminal("Failed", "No valid output was produced.")
    owner = RunRecoveryOwner(store.path)
    owner.prepare_startup()
    assert owner.recovery_notice is None
    owner.begin(replace(run, run_id="next"))
    assert store.load()["job"]["run_id"] == "next"


def test_an_interrupted_run_with_a_full_record_recovers_at_startup(store, tmp_path):
    run = replace(_job(tmp_path), run_id="playlist")
    store.begin(run, [replace(run, run_id="queued")])
    fill(store, run)
    payload = store.load()
    # The last write before the app closed left almost no room.
    padding = LIMIT - store.path.stat().st_size - 60
    payload["recovered_failures"][-1]["terminal_message"] += "x" * padding
    payload["owner_pid"], payload["owner_birth"] = 2**30, 1.0
    store.path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    assert LIMIT - 200 < store.path.stat().st_size <= LIMIT

    owner = RunRecoveryOwner(store.path)
    terminal, _queued = owner.prepare_startup()
    assert owner.recovery_notice is None
    assert {"playlist", "queued"} <= {job.run_id for job in terminal}
    saved = {job.run_id: job.terminal_status for job in store.load_terminal_jobs()}
    assert saved["playlist"] == saved["queued"] == "Paused"


def test_paused_downloads_and_held_partial_files_are_never_dropped(store, tmp_path):
    run = replace(_job(tmp_path), run_id="playlist")
    store.begin(run)
    store.record_terminal_attempt(*failed_item(run, 9001, "Paused"))
    store.record_terminal_attempt(*failed_item(run, 9002))
    payload = store.load()
    payload["recovered_failures"][1]["ownership"] = {"children": [], "staging_dirs": []}
    store._write_unlocked(payload)
    fill(store, run)
    records = {r["job"]["run_id"]: r for r in store.load()["recovered_failures"]}
    assert "item-0" not in records
    assert "ownership" in records["item-9002"]
    for name in ("item-9001", "item-9002"):
        assert records[name]["job"]["preview_info"]["description"]


def test_a_record_that_cannot_be_trimmed_is_still_refused_whole(store, tmp_path):
    run = replace(_job(tmp_path), run_id="playlist")
    store.begin(run)
    before = store.path.read_bytes()
    huge = [replace(run, run_id=f"q{n}", tags=["t" * 500] * 100) for n in range(3)]
    with pytest.raises(RunStateError, match="safe size limit"):
        store.replace_queue(huge)
    assert store.path.read_bytes() == before


def identities(jobs):
    return [(job.run_id, job.terminal_status, job.preview_info) for job in jobs]


@pytest.mark.parametrize("limit", [16 * 1024, run_state.MAX_RUN_STATE_BYTES])
def test_startup_returns_exactly_what_it_saved(tmp_path, monkeypatch, limit):
    """Recovering an interrupted run can itself push a nearly full file over."""
    monkeypatch.setattr(run_state, "MAX_RUN_STATE_BYTES", limit)
    store = ActiveRunStore(tmp_path / "active-run.json")
    run = replace(_job(tmp_path), run_id="playlist")
    store.begin(run, [replace(run, run_id="queued")])
    store.record_terminal_attempt(*failed_item(run, 0))
    payload = store.load()
    template = json.dumps(payload["recovered_failures"][0])
    payload["owner_pid"], payload["owner_birth"] = 2**30, 1.0

    def encoded():
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"

    room = limit - len(encoded().encode()) - 60
    size = len(json.dumps(json.loads(template), separators=(",", ":"))) + 32
    for number in range(1, room // size + 1):
        payload["recovered_failures"].append(
            json.loads(template.replace("item-0", f"item-{number}"))
        )
    last = payload["recovered_failures"][-1]
    last["terminal_message"] += "x" * (limit - len(encoded().encode()) - 60)
    before = len(payload["recovered_failures"])
    store.path.write_text(encoded(), encoding="utf-8")
    assert limit - 200 < store.path.stat().st_size <= limit

    owner = RunRecoveryOwner(store.path)
    returned, queued = owner.prepare_startup()
    assert owner.recovery_notice is None and queued == []
    saved = ActiveRunStore(store.path).load_terminal_jobs()
    assert identities(returned) == identities(saved)
    kept = [job for job in saved if job.run_id.startswith("item-")]
    assert 0 < len(kept) <= before
    assert not any(job.preview_info.get("description") for job in kept)
    assert {"playlist", "queued"} <= {job.run_id for job in saved}
    assert owner.store.reload_trimmed_failures() is None


@pytest.fixture
def stale_runtime(tmp_path, monkeypatch):
    """A running download whose start dropped items the app still lists."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(run_state, "MAX_RUN_STATE_BYTES", LIMIT)
    runtime = DownloadRuntime()

    def activate(job):
        runtime.active_job = job

    monkeypatch.setattr(runtime, "_make_worker", activate)
    store = runtime.recovery.store
    run = replace(_job(tmp_path / "out"), run_id="playlist")
    store.begin(run)
    fill(store, run, 60)
    store.mark_terminal("Failed", "No valid output was produced.")
    runtime.poll()
    assert identities(runtime.recovered) == identities(store.load_terminal_jobs())

    room = LIMIT - store.path.stat().st_size
    following = replace(run, run_id="next", tags=["t" * 500] * (room // 500 + 2))
    shown = {job.run_id for job in runtime.recovered}
    runtime.start_job(following)
    saved = {job.run_id for job in store.load_terminal_jobs()}
    assert saved < shown  # Starting this run dropped the oldest items.
    return runtime, saved


def test_the_app_list_follows_a_save_that_drops_items(stale_runtime):
    """A listed item whose record is gone could not be removed."""
    runtime, saved = stale_runtime
    assert ("recovery_changed", None) in runtime.poll()
    assert {job.run_id for job in runtime.recovered} == saved
    assert ("recovery_changed", None) not in runtime.poll()
    for job in list(runtime.recovered):
        assert runtime.dismiss_terminal(job.run_id)
    assert runtime.recovered == [] == runtime.recovery.store.load_terminal_jobs()


@pytest.mark.parametrize(
    "error", [OSError("temporary"), RunStateError("temporary", cause="read_failed")]
)
def test_a_failed_list_refresh_is_retried_without_stopping_the_download(
    stale_runtime, monkeypatch, error
):
    runtime, saved = stale_runtime
    store = runtime.recovery.store
    stale = runtime.recovered

    def refuse():
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(store, "load_terminal_jobs", refuse)
        for progress in (12.0, 34.0):
            runtime.events.put(
                (
                    "worker_event",
                    {"job": runtime.active_job, "event": ("progress", progress)},
                )
            )
            events = runtime.poll()
            # The running download's own updates still arrive.
            assert ("progress", progress) in events
            assert ("recovery_changed", None) not in events
            assert runtime.recovered is stale

    assert ("recovery_changed", None) in runtime.poll()
    assert {job.run_id for job in runtime.recovered} == saved
    assert ("recovery_changed", None) not in runtime.poll()


def test_runs_completed_with_issues_cannot_block_new_downloads(store, tmp_path):
    """They pile up one per download, so they need a limit as failures do."""
    run = replace(_job(tmp_path), run_id="playlist")
    for number in range(200):
        store.record_terminal_attempt(*failed_item(run, number, "Partial"))
        assert store.path.stat().st_size <= LIMIT
    kept = [int(job.run_id.removeprefix("item-")) for job in store.load_terminal_jobs()]
    assert kept and kept == list(range(kept[0], 200))  # Only the oldest went.

    owner = RunRecoveryOwner(store.path)
    owner.prepare_startup()
    assert owner.recovery_notice is None
    owner.begin(replace(run, run_id="next"))
    assert store.load()["job"]["run_id"] == "next"


def test_plain_failures_are_dropped_before_runs_that_saved_files(store, tmp_path):
    run = replace(_job(tmp_path), run_id="playlist")
    store.begin(run)
    store.record_terminal_attempt(*failed_item(run, 9001, "Partial"))
    fill(store, run)
    names = [job.run_id for job in store.load_terminal_jobs()]
    assert "item-9001" in names and "item-0" not in names and "item-199" in names


def test_a_nearly_full_record_of_protected_work_still_takes_new_runs(store, tmp_path):
    """Paused downloads and the queue fill most of it; failures make way."""
    run = replace(_job(tmp_path), run_id="playlist")
    store.begin(run)
    paused = 0
    while store.path.stat().st_size <= LIMIT * 9 // 10:
        store.record_terminal_attempt(*failed_item(run, 8000 + paused, "Paused"))
        paused += 1
    # Add failures until a save has to trim, then look right after that save.
    listed = 0
    for number in range(200):
        store.record_terminal_attempt(*failed_item(run, number))
        kept = store.load_terminal_jobs()
        failed = [job.run_id for job in kept if job.terminal_status == "Failed"]
        if len(failed) <= listed:
            break
        listed = len(failed)
    else:
        pytest.fail("No save needed trimming")
    assert sum(job.terminal_status == "Paused" for job in kept) == paused
    # Only the oldest went; the newest failure is still listed.
    assert failed and failed[-1] == f"item-{number}"
    store.mark_terminal("Failed", "No valid output was produced.")
    owner = RunRecoveryOwner(store.path)
    owner.prepare_startup()
    owner.begin(replace(run, run_id="next"))
    assert store.load()["job"]["run_id"] == "next"


def test_a_save_that_fails_midway_keeps_the_previous_record(
    store, tmp_path, monkeypatch
):
    import errno

    run = replace(_job(tmp_path), run_id="playlist")
    store.begin(run)
    fill(store, run, 20)
    before = store.path.read_bytes()

    def full(path, data, *args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device", str(path))

    monkeypatch.setattr(run_state, "write_private_bytes", full)
    with pytest.raises(RunStateError, match="could not be saved"):
        store.record_terminal_attempt(*failed_item(run, 999))
    assert store.path.read_bytes() == before
    assert store.reload_trimmed_failures() is None
