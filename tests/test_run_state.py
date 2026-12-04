from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

import yt_downloader.run_state as run_state_module
from yt_downloader.models import (
    DownloadJob,
    ExportMode,
    ManualExportSettings,
    Mp3ExportSettings,
    OutputType,
)
from yt_downloader.process_lifecycle import (
    ProcessOwnershipError,
    terminate_recorded_children,
)
from yt_downloader.run_state import (
    INTERRUPTED_FAILURE_MESSAGE,
    ActiveRunStore,
    RunRecoveryOwner,
    RunStateError,
    deserialize_download_job,
    serialize_download_job,
)


def _job(tmp_path: Path) -> DownloadJob:
    return DownloadJob(
        url="https://user:password@www.youtube.com/watch?v=abc123&token=secret#private",
        urls=["https://www.youtube.com/watch?v=abc123&list=playlist"],
        output_dir=tmp_path,
        output_type=OutputType.MP4,
        quality_label="1080p Full HD",
        export_mode=ExportMode.AUTO_CBR,
        manual_settings=ManualExportSettings(),
        mp3_settings=Mp3ExportSettings(),
        single_video_only=True,
        use_nvenc=False,
        embed_thumbnail=False,
        write_thumbnail=True,
        embed_metadata=False,
        write_info_json=True,
        tags=["safe", "https://example.test/?token=secret#fragment"],
        use_cookies=True,
        cookie_file=tmp_path / "cookies.txt",
        cookie_browser="chrome:Default",
        preview_info={"id": "abc123", "title": "A title", "uploader": "Creator"},
        run_id="run-1",
    )


def test_job_recovery_contract_excludes_secrets_and_cookie_authority(
    tmp_path: Path,
) -> None:
    payload = serialize_download_job(_job(tmp_path))
    text = repr(payload)

    assert "password" not in text
    assert "secret" not in text
    assert "fragment" not in text
    assert "cookies.txt" not in text
    assert "chrome:Default" not in text

    recovered = deserialize_download_job(payload)
    assert recovered.url == "https://www.youtube.com/watch?v=abc123"
    assert recovered.use_cookies is False
    assert recovered.cookie_file is None
    assert recovered.cookie_browser is None


def test_issue_retry_origin_survives_recovery_without_marking_ordinary_runs(
    tmp_path: Path,
) -> None:
    ordinary = _job(tmp_path)
    assert (
        "vodforge_issue_retry" not in serialize_download_job(ordinary)["preview_info"]
    )
    ordinary.preview_info = {**ordinary.preview_info, "vodforge_issue_retry": True}
    restored = deserialize_download_job(serialize_download_job(ordinary))
    assert restored.preview_info["vodforge_issue_retry"] is True


def test_job_recovery_preserves_output_profile_origin_and_local_cover_art(
    tmp_path: Path,
) -> None:
    cover = tmp_path / "cover.jpg"
    job = _job(tmp_path)
    job.origin_run_id = "previous-run"
    job.mp3_settings = Mp3ExportSettings(
        bitrate_kbps=256,
        sample_rate="48000",
        channels="2",
        embed_metadata=True,
        embed_cover_art=True,
        custom_cover_art_path=cover,
    )

    recovered = deserialize_download_job(serialize_download_job(job))

    assert recovered.origin_run_id == "previous-run"
    assert recovered.mp3_settings.custom_cover_art_path == cover


def test_active_run_store_is_private_and_failed_state_survives_restart(
    tmp_path: Path,
) -> None:
    path = tmp_path / "state" / "active-run.json"
    store = ActiveRunStore(path)
    store.begin(_job(tmp_path))
    failed = store.mark_terminal("Failed", INTERRUPTED_FAILURE_MESSAGE)

    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert failed.terminal_status == "Failed"
    assert failed.terminal_message == INTERRUPTED_FAILURE_MESSAGE
    assert "Review the run in Issues & Recovery" in failed.terminal_message
    assert "staging" not in failed.terminal_message.lower()
    assert [j.run_id for j in ActiveRunStore(path).load_terminal_jobs()] == ["run-1"]


def test_stopped_terminal_state_survives_restart_until_library_removal(
    tmp_path: Path,
) -> None:
    path = tmp_path / "state" / "active-run.json"
    store = ActiveRunStore(path)
    store.begin(_job(tmp_path))

    stopped = store.mark_terminal("Stopped", "Cancelled before analysis")

    assert stopped.terminal_status == "Stopped"
    restarted = ActiveRunStore(path)
    recovered = restarted.load_terminal_jobs()
    assert [job.run_id for job in recovered] == ["run-1"]
    assert recovered[0].terminal_status == "Stopped"
    assert recovered[0].terminal_message == "Cancelled before analysis"

    restarted.clear("run-1")
    assert restarted.load() is None


@pytest.mark.parametrize("identity", ["bound", "unrelated", "unreadable"])
def test_recovery_preserves_partial_bytes_and_only_stops_verified_children(
    tmp_path, monkeypatch, identity
):
    stage = tmp_path / ".vfstage" / "deadbeef"
    stage.mkdir(parents=True)
    partial = stage / "source.mp4"
    partial.write_bytes(b"private unfinished media")
    owner = RunRecoveryOwner(tmp_path / "active-run.json")
    job = _job(tmp_path)
    owner.store.begin(job)
    owner.store.add_staging_dir(job.run_id, stage)
    argv = ["/bundle/ffmpeg", "-i", str(partial)]
    owner.store.child_started(4321, argv, birth_time=123)
    terminated = []

    def command(_pid):
        if identity == "unreadable":
            raise ProcessOwnershipError("private child identity error")
        return " ".join(argv) if identity == "bound" else "unrelated process"

    monkeypatch.setattr(
        run_state_module,
        "terminate_recorded_children",
        lambda children, paths: terminate_recorded_children(
            children,
            paths,
            command_reader=command,
            pid_terminator=lambda pid: terminated.append(pid) is None,
            birth_reader=lambda _pid: 123,
        ),
    )
    recovered, queued = owner.prepare_startup()
    assert [j.run_id for j in recovered] == [job.run_id] and not queued
    token = owner.store.claim_recovery(job.run_id)
    before = owner.store.path.read_bytes()
    owner.attempt_resources(job, "expired-claim", lambda: False)
    assert owner.store.path.read_bytes() == before and not terminated
    events = []
    owner.bind_observer(
        lambda feature, action, **kw: events.append((action, kw)), report_startup=True
    )
    owner.attempt_resources(job, token, lambda: False)
    (row,) = owner.store.recovery_records()
    assert partial.read_bytes() == b"private unfinished media"
    if identity == "bound":
        assert terminated == [4321] and row["recovery_state"] == "ready"
        assert not row["ownership"]["children"] and not events
        assert owner.store.clear(job.run_id, terminal_only=True)
        assert not stage.exists()
    else:
        assert not terminated and row["recovery_state"] == "failed"
        assert row["ownership"]["children"][0]["pid"] == 4321
        assert not owner.store.clear(job.run_id, terminal_only=True)
        assert partial.read_bytes() == b"private unfinished media"
        action, details = events[0]
        assert (
            action == "failed"
            and details["dimensions"]["recovery_cause"] == "child_ownership"
        )
        assert details["dimensions"]["recovery_stage"] == "child_cleanup"


@pytest.mark.parametrize("unreadable", [False, True])
def test_uncertain_or_live_owner_preserves_the_journal_and_stage(
    tmp_path, monkeypatch, unreadable
):
    stage = tmp_path / ".vfstage" / "deadbeef"
    stage.mkdir(parents=True)
    owner = RunRecoveryOwner(tmp_path / "active-run.json")
    owner.store.begin(_job(tmp_path))
    owner.store.add_staging_dir("run-1", stage)
    payload = owner.store.load()
    payload.update(owner_pid=99123, owner_birth=100)
    owner.store.path.write_text(json.dumps(payload))
    original = owner.store.path.read_bytes()

    def command(_pid):
        if unreadable:
            raise ProcessOwnershipError("unavailable identity")
        return "another running VODForge"

    monkeypatch.setattr(run_state_module, "process_command", command)
    monkeypatch.setattr(run_state_module, "process_birth_time", lambda _pid: 100)
    assert owner.prepare_startup() == ([], [])
    with pytest.raises(RunStateError) as blocked:
        owner.begin(_job(tmp_path))
    assert blocked.value.cause == ("read_failed" if unreadable else "live_owner")
    assert blocked.value.stage == "owner_check"
    assert owner.store.path.read_bytes() == original and stage.is_dir()


def test_recovery_rejects_staging_outside_the_recorded_output_root(tmp_path):
    owner = RunRecoveryOwner(tmp_path / "active-run.json")
    owner.store.begin(_job(tmp_path))
    owner.store.add_staging_dir("run-1", tmp_path.parent / ".vfstage" / "outside")
    original = owner.store.path.read_bytes()
    assert owner.prepare_startup() == ([], [])
    with pytest.raises(RunStateError) as blocked:
        owner.begin(_job(tmp_path))
    assert (
        blocked.value.cause == "invalid_staging"
        and owner.store.path.read_bytes() == original
    )


def test_library_removal_or_retry_can_clear_recovered_failure(tmp_path: Path) -> None:
    store = ActiveRunStore(tmp_path / "active-run.json")
    store.begin(_job(tmp_path))
    store.mark_terminal("Failed", INTERRUPTED_FAILURE_MESSAGE)

    store.clear("run-1")

    assert store.load() is None


def test_recovered_failure_survives_a_later_active_run(tmp_path: Path) -> None:
    store = ActiveRunStore(tmp_path / "active-run.json")
    first = _job(tmp_path)
    store.begin(first)
    store.mark_terminal("Failed", INTERRUPTED_FAILURE_MESSAGE)
    second = _job(tmp_path)
    second.run_id = "run-2"

    store.begin(second)
    store.clear("run-2")

    recovered = store.load_terminal_jobs()
    assert [job.run_id for job in recovered] == ["run-1"]
    assert recovered[0].terminal_status == "Failed"


def test_ordered_queue_survives_restart_and_active_failure(tmp_path: Path) -> None:
    path = tmp_path / "active-run.json"
    store = ActiveRunStore(path)
    active = _job(tmp_path)
    first = _job(tmp_path)
    first.run_id = "queued-1"
    first.url = "https://www.youtube.com/watch?v=queued1"
    first.urls = [first.url]
    second = _job(tmp_path)
    second.run_id = "queued-2"
    second.url = "https://www.youtube.com/watch?v=queued2"
    second.urls = [second.url]

    store.begin(active, [first, second])
    store.mark_terminal("Failed", INTERRUPTED_FAILURE_MESSAGE)

    restarted = ActiveRunStore(path)
    assert [job.run_id for job in restarted.load_queued_jobs()] == [
        "queued-1",
        "queued-2",
    ]
    assert [j.run_id for j in restarted.load_terminal_jobs()] == ["run-1"]


def test_queue_promotion_is_one_durable_transition(tmp_path: Path) -> None:
    path = tmp_path / "active-run.json"
    store = ActiveRunStore(path)
    first = _job(tmp_path)
    first.run_id = "queued-1"
    second = _job(tmp_path)
    second.run_id = "queued-2"
    store.replace_queue([first, second])

    store.begin(first, [second])

    payload = store.load()
    assert payload is not None
    assert payload["state"] == "active"
    assert payload["job"]["run_id"] == "queued-1"
    assert [record["run_id"] for record in payload["queued_jobs"]] == ["queued-2"]


def test_queue_supersession_atomically_removes_recovered_failure(
    tmp_path: Path,
) -> None:
    path = tmp_path / "active-run.json"
    store = ActiveRunStore(path)
    failed = _job(tmp_path)
    failed.run_id = "failed-old"
    store.begin(failed)
    store.mark_terminal("Failed", "injected interrupted run")
    replacement = _job(tmp_path)
    replacement.run_id = "queued-new"

    store.replace_queue(
        [replacement],
        superseded_run_id=failed.run_id,
    )

    assert store.load_terminal_jobs() == []
    assert [job.run_id for job in store.load_queued_jobs()] == ["queued-new"]


def test_launch_supersession_atomically_replaces_recovered_failure(
    tmp_path: Path,
) -> None:
    path = tmp_path / "active-run.json"
    store = ActiveRunStore(path)
    failed = _job(tmp_path)
    failed.run_id = "failed-old"
    store.begin(failed)
    store.mark_terminal("Failed", "injected interrupted run")
    replacement = _job(tmp_path)
    replacement.run_id = "active-new"

    store.begin(replacement, superseded_run_id=failed.run_id)

    payload = store.load()
    assert payload is not None
    assert payload["state"] == "active"
    assert payload["job"]["run_id"] == "active-new"
    assert store.load_terminal_jobs() == []


def test_finishing_active_run_preserves_queued_jobs(tmp_path: Path) -> None:
    path = tmp_path / "active-run.json"
    store = ActiveRunStore(path)
    active = _job(tmp_path)
    queued = _job(tmp_path)
    queued.run_id = "queued-1"
    store.begin(active, [queued])

    store.clear(active.run_id)

    payload = store.load()
    assert payload is not None
    assert payload["state"] == "idle"
    assert [job.run_id for job in store.load_queued_jobs()] == ["queued-1"]


def test_removing_queued_run_does_not_disturb_active_owner(tmp_path: Path) -> None:
    path = tmp_path / "active-run.json"
    store = ActiveRunStore(path)
    active = _job(tmp_path)
    queued = _job(tmp_path)
    queued.run_id = "queued-1"
    store.begin(active, [queued])

    store.clear(queued.run_id)

    payload = store.load()
    assert payload is not None
    assert payload["state"] == "active"
    assert payload["job"]["run_id"] == active.run_id
    assert store.load_queued_jobs() == []


@pytest.mark.parametrize("child", [False, True])
def test_terminal_cause_and_next_step_survive_reopen(tmp_path, child):
    from yt_downloader.download_error_presentation import (
        download_error_message,
        technical_download_error,
    )

    store = ActiveRunStore(tmp_path / "active-run.json")
    job = _job(tmp_path)
    store.begin(job)
    error = RuntimeError("No space left on device")
    message = download_error_message(error)
    job.activity_lines = ["old progress" * 1000, technical_download_error(error)]
    if child:
        job.run_id = "failed-child"
        store.record_terminal_attempt(job, "Failed", message)
        assert store.load()["state"] == "active"
    else:
        store.mark_terminal("Failed", message, activity_lines=job.activity_lines)
    restored = ActiveRunStore(store.path).load_terminal_jobs()[0]
    assert restored.run_id == job.run_id
    assert restored.terminal_message == message
    assert "No space left on device" in "\n".join(restored.activity_lines)
    assert "Free space" in "\n".join(restored.activity_lines)
    assert "old progress" not in "\n".join(restored.activity_lines)


@pytest.mark.parametrize("child", [False, True])
@pytest.mark.parametrize("status", ["Failed", "Stopped", "Skipped"])
def test_terminal_runs_retain_reached_steps_after_reopen(tmp_path, child, status):
    from yt_downloader.forge_activity import friendly_saved_activity

    store = ActiveRunStore(tmp_path / "active-run.json")
    job = _job(tmp_path)
    store.begin(job)
    lines = [
        "Video 1 of 1: selected format 231+251",
        "Video 1 of 1: downloading",
        *(f"Downloading progress {index}%" for index in range(100)),
        "Video 1 of 1: downloading",
        "Video 1 of 1: FFmpeg command started (1/1) using CPU libx264",
    ]
    message = f"Download {status.lower()}"
    job.activity_lines = lines
    if child:
        job.run_id = "terminal-child"
        store.record_terminal_attempt(job, status, message)
    else:
        store.mark_terminal(status, message, activity_lines=lines)
    restored = ActiveRunStore(store.path).load_terminal_jobs()[0]
    activity = friendly_saved_activity(status, restored.activity_lines).splitlines()
    assert activity[:3] == [
        "Getting video information",
        "Downloading media",
        "Converting media",
    ]
    assert "Checking the output" not in activity
    assert "Finishing the download" not in activity
    assert len(restored.activity_lines) == 4
    assert not any("progress" in line for line in restored.activity_lines)
