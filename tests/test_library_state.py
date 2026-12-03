from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pytest

from yt_downloader.history import history_identity, upsert_history
from yt_downloader.library_state import (
    ACTIVE_METADATA_RUN_ID_KEY,
    PROJECTION_OWNER_KIND_KEY,
    QUEUED_METADATA_RUN_ID_KEY,
    RUN_STATUS_KEY,
    LibraryProjectionOwner,
    is_metadata_preview,
    persisted_run_deck_records,
)
from yt_downloader.models import (
    DownloadJob,
    ExportMode,
    ManualExportSettings,
    Mp3ExportSettings,
    OutputType,
)
from yt_downloader.run_state import ActiveRunStore


def _job(
    tmp_path: Path, *, video_id: str, output_type: OutputType = OutputType.MP4
) -> DownloadJob:
    return DownloadJob(
        url=f"https://www.youtube.com/watch?v={video_id}",
        output_dir=tmp_path,
        output_type=output_type,
        quality_label="1080p Full HD",
        export_mode=ExportMode.AUTO_CBR,
        manual_settings=ManualExportSettings(),
        mp3_settings=Mp3ExportSettings(),
        single_video_only=True,
        use_nvenc=False,
        embed_thumbnail=False,
        write_thumbnail=False,
        embed_metadata=False,
        write_info_json=False,
        tags=[],
    )


def _projection(
    owner: LibraryProjectionOwner,
    *,
    history: list[dict[str, Any]] | None = None,
    active: DownloadJob | None = None,
    queued: list[DownloadJob] | None = None,
    terminal: list[DownloadJob] | None = None,
):
    return owner.reconcile(
        history_items=history or [],
        active_job=active,
        queued_jobs=queued or [],
        terminal_jobs=terminal or [],
    )


def test_projection_rows_are_deeply_immutable_and_snapshot_is_atomic(
    tmp_path: Path,
) -> None:
    owner = LibraryProjectionOwner()
    job = _job(tmp_path, video_id="immutable")
    job.preview_info = {"id": "immutable", "tags": ["one"], "nested": {"x": 1}}

    first = _projection(owner, active=job)
    with pytest.raises(TypeError):
        first.rows[0][RUN_STATUS_KEY] = "Stopped"
    with pytest.raises(TypeError):
        first.rows[0]["tags"].append("two")
    with pytest.raises(TypeError):
        first.rows[0]["nested"]["x"] = 2

    owner.observe_phase(job.run_id, "Downloading")
    second = _projection(owner, active=job)
    assert first is not second
    assert first.rows[0][RUN_STATUS_KEY] == "Preparing"
    assert second.rows[0][RUN_STATUS_KEY] == "Downloading"


def test_queued_preparing_and_terminal_replace_one_run_projection(
    tmp_path: Path,
) -> None:
    owner = LibraryProjectionOwner()
    job = _job(tmp_path, video_id="")

    queued = _projection(owner, queued=[job])
    assert len(queued.rows) == 1
    assert queued.rows[0][QUEUED_METADATA_RUN_ID_KEY] == job.run_id
    assert queued.rows[0][RUN_STATUS_KEY] == "Queued"

    preparing = _projection(owner, active=job)
    assert len(preparing.rows) == 1
    assert preparing.rows[0][ACTIVE_METADATA_RUN_ID_KEY] == job.run_id
    assert preparing.rows[0][RUN_STATUS_KEY] == "Preparing"

    job.terminal_status = "Stopped"
    job.terminal_message = "Download cancelled."
    stopped = _projection(owner, active=job, terminal=[job])
    assert len(stopped.rows) == 1
    assert stopped.rows[0]["vodforge_terminal_run_id"] == job.run_id
    assert stopped.rows[0]["vodforge_terminal_status"] == "Stopped"
    assert stopped.violations == ()
    assert stopped == _projection(owner, active=job, terminal=[job])


def test_same_video_distinct_runs_remain_distinct(tmp_path: Path) -> None:
    owner = LibraryProjectionOwner()
    first = _job(tmp_path, video_id="same")
    second = _job(tmp_path, video_id="same")
    first.preview_info = {"id": "same", "title": "First"}
    second.preview_info = {"id": "same", "title": "Second"}
    first.terminal_status = "Stopped"

    projection = _projection(owner, queued=[second], terminal=[first])
    assert len(projection.rows) == 2
    assert {
        row.get(QUEUED_METADATA_RUN_ID_KEY) or row.get("vodforge_terminal_run_id")
        for row in projection.rows
    } == {first.run_id, second.run_id}


def test_redownload_origin_replaces_stale_history_projection_without_flicker(
    tmp_path: Path,
) -> None:
    owner = LibraryProjectionOwner()
    completed_run_id = "completed-missing"
    history = [
        {
            "id": "same",
            "title": "Missing saved media",
            "vodforge_output_type": "MP4",
            "vodforge_output_dir": str(tmp_path),
            "vodforge_output_path": str(tmp_path / "missing.mp4"),
            "vodforge_run_id": completed_run_id,
        }
    ]
    redownload = _job(tmp_path, video_id="same")
    redownload.origin_run_id = completed_run_id

    projection = _projection(owner, history=history, queued=[redownload])

    assert len(projection.rows) == 1
    assert projection.rows[0][QUEUED_METADATA_RUN_ID_KEY] == redownload.run_id
    assert projection.rows[0][RUN_STATUS_KEY] == "Queued"
    assert projection.violations == ()


def test_metadata_arriving_after_terminalization_cannot_resurrect_transient(
    tmp_path: Path,
) -> None:
    owner = LibraryProjectionOwner()
    job = _job(tmp_path, video_id="late")
    job.terminal_status = "Stopped"
    terminal = _projection(owner, terminal=[job])
    job.preview_info = {"id": "late", "title": "Late metadata"}
    owner.observe_phase(job.run_id, "Downloading")
    after_late_event = _projection(owner, terminal=[job])

    assert len(terminal.rows) == len(after_late_event.rows) == 1
    assert after_late_event.rows[0]["vodforge_terminal_status"] == "Stopped"
    assert RUN_STATUS_KEY not in after_late_event.rows[0]


def test_preview_owner_is_explicit_and_removable() -> None:
    owner = LibraryProjectionOwner()
    source = {"id": "preview", "title": "Preview", "vodforge_output_type": "MP3"}
    owner.record_preview("preview:request-7", [source])
    projection = _projection(owner)

    assert projection.rows[0]["vodforge_preview_run_id"] == "preview:request-7"
    assert is_metadata_preview(projection.rows[0])
    assert projection.rows[0][PROJECTION_OWNER_KIND_KEY] == "preview"
    subject = owner.preview_subject(projection.rows[0])
    assert subject is not None and owner.consume_preview_subject(subject)
    assert _projection(owner).rows == ()


def test_seeded_transition_sequences_preserve_projection_invariants(
    tmp_path: Path,
) -> None:
    randomizer = random.Random(381996)
    for _case in range(50):
        owner = LibraryProjectionOwner()
        jobs = [_job(tmp_path, video_id="same") for _ in range(3)]
        queued = list(jobs)
        active: DownloadJob | None = None
        terminal: list[DownloadJob] = []
        for _step in range(30):
            action = randomizer.choice(("start", "phase", "stop", "fail", "complete"))
            if action == "start" and active is None and queued:
                active = queued.pop(0)
            elif action == "phase" and active is not None:
                owner.observe_phase(
                    active.run_id,
                    randomizer.choice(("Preparing", "Downloading", "Transcoding")),
                )
            elif action in {"stop", "fail"} and active is not None:
                active.terminal_status = "Stopped" if action == "stop" else "Failed"
                terminal.append(active)
                active = None
            elif action == "complete" and active is not None:
                active.terminal_status = "Completed"
                terminal.append(active)
                active = None
            projection = _projection(
                owner, active=active, queued=queued, terminal=terminal
            )
            run_ids = [
                str(
                    row.get(ACTIVE_METADATA_RUN_ID_KEY)
                    or row.get(QUEUED_METADATA_RUN_ID_KEY)
                    or row.get("vodforge_terminal_run_id")
                )
                for row in projection.rows
            ]
            assert len(run_ids) == len(set(run_ids))
            assert set(run_ids) == {
                *(job.run_id for job in queued),
                *(job.run_id for job in terminal),
                *((active.run_id,) if active is not None else ()),
            }
            assert projection.violations == ()
            assert projection == _projection(
                owner, active=active, queued=queued, terminal=terminal
            )


def test_persisted_records_preserve_library_membership_and_order(
    tmp_path: Path,
) -> None:
    active_preview = {
        "id": "active",
        "title": "Active metadata",
        "vodforge_output_type": "MP4",
        "vodforge_preview_complete": True,
    }
    terminal_preview = {
        "id": "terminal",
        "title": "Terminal metadata",
        "vodforge_output_type": "MP3",
        "vodforge_preview_complete": True,
    }
    saved = upsert_history(
        [],
        {"id": "active", "title": "Saved MP4", "vodforge_output_type": "MP4"},
        tmp_path,
    )[0]
    independent_preview = {
        "id": "independent",
        "title": "Independent MP3",
        "vodforge_output_type": "MP3",
        "vodforge_preview_complete": True,
        "vodforge_preview_run_id": "preview:independent",
    }

    records = persisted_run_deck_records(
        [active_preview, terminal_preview, saved, independent_preview],
        completed_jobs=[],
    )

    assert [
        (record["kind"], record["title"], record["output_type"]) for record in records
    ] == [
        ("preview", "Active metadata", "MP4"),
        ("preview", "Terminal metadata", "MP3"),
        ("completed", "Saved MP4", "MP4"),
        ("preview", "Independent MP3", "MP3"),
    ]
    assert records[3]["run_id"] == "preview:independent"


def test_persisted_record_uses_newest_completed_owner(tmp_path: Path) -> None:
    saved = upsert_history(
        [],
        {"id": "same", "title": "Same item", "vodforge_output_type": "MP4"},
        tmp_path,
    )[0]
    identity = history_identity(saved)
    newest = _job(tmp_path, video_id="same")
    oldest = _job(tmp_path, video_id="same")
    newest.history_identities.add(identity)
    oldest.history_identities.add(identity)

    records = persisted_run_deck_records(
        [saved],
        completed_jobs=[newest, oldest],
    )

    assert len(records) == 1
    assert records[0]["job"] is newest
    without_jobs = persisted_run_deck_records([saved], completed_jobs=[])
    assert records[0]["run_id"] == without_jobs[0]["run_id"]


def test_committed_item_remains_visible_while_parent_is_active(tmp_path: Path) -> None:
    saved = upsert_history(
        [],
        {"id": "active", "title": "Committed", "vodforge_output_type": "MP4"},
        tmp_path,
    )[0]

    records = persisted_run_deck_records(
        [saved],
        completed_jobs=[],
    )

    assert len(records) == 1
    assert records[0]["kind"] == "completed"


def test_skipped_playlist_child_does_not_supersede_completed_siblings(
    tmp_path: Path,
) -> None:
    parent = _job(tmp_path, video_id="next")
    child = _job(tmp_path, video_id="skipped")
    child.origin_run_id = parent.run_id
    child.execution_run_id = parent.run_id
    child.item_terminal_emitted = True
    child.terminal_status = "Skipped"
    history = [
        upsert_history(
            [],
            {
                "id": video_id,
                "title": video_id,
                "vodforge_run_id": parent.run_id,
                "vodforge_output_type": "MP4",
            },
            tmp_path / video_id,
        )[0]
        for video_id in ("first", "second")
    ]
    journal = tmp_path / "active-run.json"
    store = ActiveRunStore(journal)
    store.record_terminal_attempt(child, "Skipped", "Skipped this item")
    for terminal in (
        [child],
        store.load_terminal_jobs(),
        ActiveRunStore(journal).load_terminal_jobs(),
    ):
        projection = _projection(
            LibraryProjectionOwner(), history=history, active=parent, terminal=terminal
        )
        assert {
            row.get("id")
            for row in projection.rows
            if row.get(PROJECTION_OWNER_KIND_KEY) == "history"
        } == {"first", "second"}
        assert any(
            row.get("vodforge_terminal_run_id") == child.run_id
            for row in projection.rows
        )
    records = persisted_run_deck_records(
        history,
        completed_jobs=[parent],
    )
    assert len(records) == 2
    assert len({record["run_id"] for record in records}) == 2


def test_redownload_from_shared_run_replaces_only_the_selected_export(
    tmp_path: Path,
) -> None:
    retry = _job(tmp_path, video_id="same")
    retry.origin_run_id = retry.retry_of_run_id = "original-list"
    saved = [
        {
            "id": video_id,
            "vodforge_run_id": retry.origin_run_id,
            "vodforge_output_type": "MP4",
            "vodforge_output_dir": str(tmp_path),
            "vodforge_output_path": str(tmp_path / name),
        }
        for video_id, name in [("same", "a.mp4"), ("same", "b.mp4"), ("other", "c.mp4")]
    ]
    for preview, replaced in [
        (saved[0], [saved[0]]),
        ({"id": "other"}, [saved[2]]),
        ({"id": "same"}, []),
        ({"id": "unknown"}, []),
        ({}, []),
    ]:
        retry.preview_info = preview
        projection = _projection(
            LibraryProjectionOwner(), history=saved, queued=[retry]
        )
        assert {
            row["vodforge_output_path"]
            for row in projection.rows
            if row.get(PROJECTION_OWNER_KIND_KEY) == "history"
        } == {row["vodforge_output_path"] for row in saved if row not in replaced}
        assert projection.violations == ()
