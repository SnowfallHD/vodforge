"""Many failed playlist items must never stop later downloads from starting."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from tests.test_run_state import _job
from yt_downloader import run_state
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
