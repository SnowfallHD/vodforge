"""An owner-confirmed checksum can detect edits but cannot qualify an export."""

import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

from tests.test_library_verification import verify
from tests.test_playlist_review import compare, fixture_job, save_file
from yt_downloader.archive_relink import commit_relink, preview_relink, verify_relink
from yt_downloader.history import (
    HistoryError,
    file_baseline,
    history_output_path,
    load_history,
    sanitize_history_record,
    save_history,
    upsert_history_records,
)
from yt_downloader.library_verification import remember_measurements, saved_file_state


def setup_records(root):
    path = root / "history.json"
    job = fixture_job(root)
    rows = [save_file(job, n) for n in range(1, 4)]
    for row in rows[:2]:
        row.pop("vodforge_output_integrity")
    save_history(path, rows)
    return job, path, load_history(path)


def remember(report, path, rows, check=lambda: None, progress=lambda *_: None):
    return remember_measurements(report, path, rows, check, progress)


def test_known_vs_measured_vs_changed_across_save_reload_and_reimport(tmp_path):
    job, path, rows = setup_records(tmp_path)
    before = path.read_bytes()
    report = verify(rows)
    assert path.read_bytes() == before
    assert [f.state for f in report.files] == ["measured", "measured", "verified"]
    progress = []
    actual, updated = remember(
        report, path, rows, progress=lambda i, n: progress.append((i, n))
    )
    assert progress == [(1, 2), (2, 2)]
    assert not any(file_baseline(row) for row in rows)
    assert updated.measured == ()
    assert [f.state for f in updated.files] == ["unchanged", "unchanged", "verified"]
    loaded = load_history(path)
    assert actual == loaded and loaded[2] == rows[2]
    assert not loaded[0].get("vodforge_output_integrity")
    assert verify(loaded).summary == "1 verified  ·  2 unchanged"
    assert saved_file_state(loaded[0]) == "unverified"
    reviewed, counts = compare(job, [1, 2, 3], loaded)
    assert [item["state"] for item in reviewed] == [
        "unverified",
        "unverified",
        "verified",
    ]
    assert counts["verified"] == 1 and not any(item["suggested"] for item in reviewed)
    serialized = updated.manifest()
    assert str(tmp_path) not in serialized
    saved = json.loads(serialized)["files"]
    assert saved[0]["baselineAt"] == report.checked_at
    assert saved[0]["sha256"] == report.files[0].details["sha256"]
    assert "baselineAt" not in saved[2]
    assert len(updated.playlist(tmp_path, lambda: None).splitlines()) == 4
    first = history_output_path(rows[0])
    first.write_bytes(b"my own edit")
    result = verify(loaded)
    assert result.files[0].state == "changed"
    assert len(result.to_locate) == 1 and not result.measured
    with pytest.raises(ValueError):
        remember(result, path, loaded)
    again = upsert_history_records(loaded, [rows[0]], replace_missing_media=True)
    assert file_baseline(again[0]) == file_baseline(loaded[0])
    assert verify(again).files[0].state == "changed"
    assert first.read_bytes() == b"my own edit"


@pytest.mark.parametrize(
    "failure",
    [
        "changed",
        "removed",
        "last",
        "disk",
        "row",
        "cancelled",
        "ambiguous",
        "playlist",
        "stale",
    ],
)
def test_confirmed_batch_never_updates_part_of_a_stale_selection(tmp_path, failure):
    _, path, rows = setup_records(tmp_path)
    report = verify(rows)
    first = history_output_path(rows[0])
    if failure == "changed":
        original = first.stat()
        first.write_bytes(b"x" * original.st_size)
        os.utime(first, ns=(original.st_atime_ns, original.st_mtime_ns))
    elif failure == "removed":
        first.unlink()
    elif failure == "row":
        rows[1]["title"] = "Changed in another view"
    elif failure == "disk":
        save_history(path, [*rows[:2]])
    elif failure == "ambiguous":
        rows.append(rows[0])
    elif failure == "playlist":
        report = replace(report, not_listed=0)
    elif failure == "stale":
        rows.pop(0)

    def progress(index, total):
        if index == total:
            if failure == "cancelled":
                raise InterruptedError
            if failure == "last":
                first.write_bytes(b"other")

    before = path.read_bytes()
    with pytest.raises((ValueError, HistoryError, OSError)):
        remember(report, path, rows, progress=progress)
    assert path.read_bytes() == before


def test_only_saved_history_can_supply_a_valid_reference(tmp_path):
    _, path, rows = setup_records(tmp_path)
    actual, _ = remember(verify(rows), path, rows)
    item = actual[0]
    directory = Path(item["vodforge_output_path"]).parent
    assert not file_baseline(sanitize_history_record(item, directory))
    baseline = file_baseline(item)
    for values in [
        {"bytes": True},
        {"bytes": 0},
        {"sha256": "z" * 64},
        {"checked_at": "not a date"},
        {"checked_at": "2026-01-01 25:61:61+00:00"},
        {"checked_at": "2026-01-01T00:00:00+01:00"},
    ]:
        assert not file_baseline({"vodforge_file_baseline": {**baseline, **values}})
    assert not file_baseline({**actual[2], "vodforge_file_baseline": baseline})


def test_move_baseline_files_and_reject_different_copy_without_changing_its_bytes(
    tmp_path,
):
    _, path, rows = setup_records(tmp_path)
    actual, _ = remember(verify(rows), path, rows)
    old = history_output_path(rows[0]).parent
    moved = tmp_path / "Moved collection"
    old.rename(moved)
    modified = moved / history_output_path(rows[1]).name
    modified.write_bytes(b"a new edit")
    report = verify(actual)
    assert len(report.to_locate) == 3 and report.previous_folder == old
    exact = {
        i: str(moved / history_output_path(row).name) for i, row in enumerate(rows)
    }
    preview = preview_relink(actual, exact_files=exact, chosen_folder=moved)
    checked = verify_relink(preview, actual)
    assert [e.state for e in checked.entries] == ["ready", "identity_mismatch", "ready"]
    commit_relink(checked, actual, path, accepted=[0, 2])
    reopened = load_history(path)
    assert file_baseline(reopened[0]) == file_baseline(actual[0])
    assert not reopened[0].get("vodforge_output_integrity")
    assert [e.state for e in verify(reopened).files] == [
        "unchanged",
        "missing",
        "verified",
    ]
    assert modified.read_bytes() == b"a new edit"
