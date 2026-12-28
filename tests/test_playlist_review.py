"""The Library is compared with one immutable provider listing, on demand."""

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from tests.test_run_identity import make_job
from yt_downloader import library_verification as verification
from yt_downloader import playlist_review as review
from yt_downloader.history import sanitize_history_record, upsert_history_records
from yt_downloader.models import OutputType
from yt_downloader.playlist_selection import YouTubeLink
from yt_downloader.run_identity import annotate_job_metadata

URL = "https://www.youtube.com/playlist?list=PLreview"


def fixture_job(root):
    return replace(make_job(root), single_video_only=False, url=URL, urls=[URL])


def video(n):
    return f"rec{n:08d}"


def listing(indices):
    return [
        {
            "position": i,
            "title": f"Part {n}",
            "id": video(n) if n else "",
            "duration": 30,
        }
        for i, n in enumerate(indices, 1)
    ]


def save_file(job, n, *, body=None, position=None):
    data = body if body is not None else f"recording {n}".encode()
    dest = job.output_dir / "Series" / f"{video(n)}.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    info = annotate_job_metadata(
        job,
        {
            "title": f"Recording {n}",
            "id": video(n),
            "playlist_id": "PLreview",
            "webpage_url": YouTubeLink(video(n)).public_url(),
            "playlist_index": position or n,
            "vodforge_output_path": str(dest),
            "vodforge_output_type": "MP4",
        },
    )
    info["vodforge_output_integrity"] = {
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    return sanitize_history_record(info, dest.parent)


def compare(job, ids, history):
    return review.review_playlist_rows(listing(ids), "PLreview", history, job)[:2]


def test_one_hundred_positions_only_two_retries_preserve_verified_files(tmp_path):
    job = fixture_job(tmp_path)
    source = [*range(1, 97), 0, 0, 0, 0]
    history = [save_file(job, n) for n in range(1, 13)]
    rows, counts = compare(job, source, history)
    assert counts["verified"] == 12
    assert counts["unavailable"] == 4
    assert sum(row["suggested"] for row in rows) == 84
    history.extend(save_file(job, n) for n in range(13, 97))
    for r in history[-2:]:
        Path(r["vodforge_output_path"]).unlink()
    rows, counts = compare(job, source, history)
    assert counts["verified"] == 94 and counts["missing"] == 2
    assert [r["position"] for r in rows if r["suggested"]] == [95, 96]
    for n in [95, 96]:
        history[n - 1] = save_file(job, n)
    before = [Path(r["vodforge_output_path"]).stat().st_mtime_ns for r in history]
    rows, counts = compare(job, source, history)
    assert counts["verified"] == 96 and not any(r["suggested"] for r in rows)
    assert counts["unavailable"] == 4
    assert before == [
        Path(r["vodforge_output_path"]).stat().st_mtime_ns for r in history
    ]
    changed, summary = compare(job, [3, 2, 1, 97, 3, 0], history)
    assert summary["notListed"] == 93 and summary["reordered"] == 2
    assert [r["position"] for r in changed if r["suggested"]] == [4]
    assert (
        changed[4]["repeated"]
        and changed[0]["state"] == changed[4]["state"] == "verified"
    )


def test_different_edits_locations_providers_variants_and_uncertainty(tmp_path):
    job = fixture_job(tmp_path / "here")
    rows = [save_file(job, n) for n in range(1, 10)]
    Path(rows[0]["vodforge_output_path"]).write_bytes(b"RECORDING 1")
    Path(rows[1]["vodforge_output_path"]).write_bytes(b"")
    rows[2].pop("vodforge_output_integrity")
    rows[3]["vodforge_output_variant"] = "MP4 HEVC [1234567812345678]"
    rows[4]["webpage_url"] = "https://example.com/video"
    rows[5]["playlist_id"] = "other"
    rows[6] = save_file(fixture_job(tmp_path / "away"), 7)
    rows[7]["vodforge_output_integrity"] = {"bytes": True, "sha256": "f" * 64}
    rows[8]["vodforge_output_path"] = str(tmp_path / "different" / "missing.mp4")
    checked, counts = compare(job, range(1, 10), rows)
    assert [r["state"] for r in checked] == [
        "changed",
        "changed",
        "unverified",
        "verified",
        "new",
        "new",
        "verified",
        "unverified",
        "unverified",
    ]
    assert [r["position"] for r in checked if r["suggested"]] == [5, 6]
    assert counts["changed"] == 2
    assert counts["verified"] == 2
    assert Path(rows[0]["vodforge_output_path"]).read_bytes() == b"RECORDING 1"


def test_saved_copies_are_checked_independently_of_the_download_draft(tmp_path):
    import json

    job = fixture_job(tmp_path / "current")
    original = replace(job, single_video_only=True)
    verified = save_file(original, 1, position=7)
    legacy = save_file(fixture_job(tmp_path / "old"), 1, body=b"other copy")
    missing = save_file(job, 2)
    Path(missing["vodforge_output_path"]).unlink()
    for record in (legacy, missing):
        record.pop("vodforge_output_variant")
        record.pop("vodforge_output_integrity")
    for draft in (
        job,
        replace(job, quality_label="720p HD", translated_subtitle_language="ru"),
        replace(job, output_type=OutputType.MP3, output_dir=tmp_path / "music"),
        None,
    ):
        for copies in ([legacy, verified], [verified, legacy]):
            rows, counts, report = review.review_playlist_rows(
                listing([3, 1, 2, 1]), "PLreview", [*copies, missing], draft
            )
            assert [r["state"] for r in rows] == [
                "new",
                "verified",
                "missing",
                "verified",
            ]
            assert [r["position"] for r in rows if r["suggested"]] == [1, 3]
            assert rows[1]["otherFormat"] == (
                "MP4" if draft and draft.output_type == OutputType.MP3 else ""
            )
            assert counts["verified"] == 2
            files = json.loads(report.manifest())["files"]
            assert files[1]["previousPosition"] == 7
            assert files[1]["sha256"] == verified["vodforge_output_integrity"]["sha256"]
            assert files[3]["repeatedFrom"] == 2
            assert report.playlist(tmp_path, lambda: None).splitlines() == [
                "#EXTM3U",
                f"./current/Series/{video(1)}.mp4",
                f"./current/Series/{video(1)}.mp4",
            ]
    assert not (tmp_path / "music").exists()


def test_newest_verified_copy_wins_and_a_missing_copy_cannot_mask_a_local_edit(
    tmp_path,
):
    old_job = fixture_job(tmp_path / "old")
    old = save_file(old_job, 1)
    newer = save_file(fixture_job(tmp_path / "new"), 1, body=b"new version")
    newer.pop("vodforge_output_variant")
    history = [newer, old]

    def check():
        rows, _, report = review.review_playlist_rows(
            listing([1]), "PLreview", history, old_job
        )
        assert not rows[0]["suggested"]
        return report.files[0]

    assert check().path == Path(newer["vodforge_output_path"])
    Path(newer["vodforge_output_path"]).write_bytes(b"local edit")
    assert check().path == Path(old["vodforge_output_path"])
    Path(old["vodforge_output_path"]).unlink()
    assert check().state == "changed"
    newer.pop("vodforge_output_integrity")
    assert check().state == "unverified"
    assert check().path is None


def test_absent_volume_and_symlink_are_protected(tmp_path, monkeypatch):
    from yt_downloader import history

    job = fixture_job(tmp_path)
    row = save_file(job, 1)
    dest = Path(row["vodforge_output_path"])
    dest.unlink()
    monkeypatch.setattr(
        history, "_external_storage_root", lambda *_: str(tmp_path / "disconnected")
    )
    assert verification.saved_file_state(row) == "offline"
    try:
        dest.symlink_to(tmp_path / "absent")
    except OSError:
        pytest.skip("Symlinks unsupported")
    assert verification.saved_file_state(row) == "changed"


def test_deduplicates_read_work_without_equating_different_hashes(
    tmp_path, monkeypatch
):
    job = fixture_job(tmp_path)
    row = save_file(job, 1)
    calls = []
    real = verification.matches_saved_output

    def check(*args, **kwargs):
        calls.append(args[0])
        return real(*args, **kwargs)

    monkeypatch.setattr(verification, "matches_saved_output", check)
    rows, _ = compare(job, [1, 1, 1, 2, 2], [row])
    assert len(calls) == 1
    assert [r["position"] for r in rows if r["suggested"]] == [4]
    assert [r["state"] for r in rows] == ["verified"] * 3 + ["new"] * 2


def test_large_verification_cancels_between_blocks(tmp_path):
    row = save_file(fixture_job(tmp_path), 1, body=b"0" * 3_000_000)
    checks = []

    def check():
        checks.append(None)
        if len(checks) == 2:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        verification.saved_file_state(row, check=check)
    assert len(checks) == 2


def test_new_download_never_discards_a_missing_alternative_version(tmp_path):
    old = save_file(fixture_job(tmp_path / "a"), 1)
    Path(old["vodforge_output_path"]).unlink()
    other = save_file(replace(fixture_job(tmp_path / "b"), quality_label="720p HD"), 1)
    updated = upsert_history_records([old], [other], replace_missing_media=True)
    assert updated == [other, old]


def test_review_does_not_write_to_destination_and_full_library_stops_before_launch(
    tmp_path, monkeypatch
):
    from yt_downloader.playlist_selection import PlaylistSelection
    from yt_downloader.qt_quick import runtime as module

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    owner = module.DownloadRuntime()
    out = tmp_path / "no-files"
    try:
        job = owner.prepare_job(URL, out, "MP4", "Everyday", for_playlist_review=True)
        assert not out.exists() and not job.single_video_only
        monkeypatch.setattr(module, "MAX_HISTORY_ITEMS", 1)
        out.mkdir()
        selection = PlaylistSelection(
            "PLreview", "Session", ((1, video(1)), (2, video(2)))
        )
        with pytest.raises(ValueError, match="at least 2"):
            owner.start_job(replace(job, playlist_selection=selection))
        assert owner.active_job is None and not owner.queued
    finally:
        owner.close()


def test_retry_is_scoped_by_position_destination_format_and_integrity(tmp_path):
    from yt_downloader.playlist_selection import PlaylistSelection

    job = fixture_job(tmp_path)
    selection = PlaylistSelection("PLreview", "Session", ((1, video(1)), (2, video(2))))
    job.playlist_selection = selection
    row = save_file(job, 1)
    assert not review.selection_retry_candidates(job, [row])
    job.retry_of_run_id = "previous"
    assert review.selection_retry_candidates(job, [row]) == {(1, video(1)): [row]}
    for invalid in [
        dict(row, playlist_id="different"),
        dict(row, playlist_index=2),
        dict(row, playlist_index=True),
        dict(row, vodforge_output_integrity=None),
        dict(row, vodforge_attempt_signature="x"),
        dict(row, vodforge_output_variant="x"),
        dict(row, webpage_url="https://example.com/watch"),
    ]:
        assert not review.selection_retry_candidates(job, [invalid])
    for other in [
        replace(job, quality_label="720p HD"),
        replace(job, output_dir=tmp_path / "elsewhere"),
        replace(job, tags=["new"]),
    ]:
        assert not review.selection_retry_candidates(other, [row])


def test_separate_item_recovery_must_match_the_list_export(tmp_path):
    from yt_downloader.history import RETRY_JOB_METADATA_KEY
    from yt_downloader.playlist_selection import PlaylistSelection

    job = fixture_job(tmp_path)
    job.retry_of_run_id = "previous"
    job.playlist_selection = PlaylistSelection("PLreview", "Series", ((1, video(1)),))
    url = YouTubeLink(video(1), "PLreview").public_url()
    child = replace(
        job,
        url=url,
        urls=[url],
        playlist_selection=None,
        exact_item_retry=True,
        single_video_only=True,
    )
    row = save_file(child, 1)
    assert not review.selection_retry_candidates(job, [row])
    row[RETRY_JOB_METADATA_KEY] = {"exact_item_retry": True}
    assert review.selection_retry_candidates(job, [row]) == {(1, video(1)): [row]}
    for other in (
        replace(job, output_dir=tmp_path / "other"),
        replace(job, quality_label="720p HD"),
        replace(job, tags=[]),
    ):
        assert not review.selection_retry_candidates(other, [row])
    for invalid in (
        dict(row, playlist_index=2),
        dict(row, playlist_id="another"),
        dict(row, vodforge_output_type="MP3"),
        dict(row, vodforge_output_integrity=None),
    ):
        assert not review.selection_retry_candidates(job, [invalid])


def test_resume_reuses_only_untouched_bytes_and_repairs_just_absent_metadata(
    tmp_path, monkeypatch
):
    from queue import Queue

    from yt_downloader import download_service as service
    from yt_downloader.models import DownloadOutcome
    from yt_downloader.playlist_selection import PlaylistSelection

    job = fixture_job(tmp_path)
    job.playlist_selection = PlaylistSelection("PLreview", "Session", ((1, video(1)),))
    job.retry_of_run_id = "previous"
    row = save_file(job, 1)
    media = Path(row["vodforge_output_path"])
    saved = media.read_bytes()
    source = service._DownloadSourceContext(
        None,
        service.ProviderNetworkCoordinator(),
        {},
        1080,
        review.selection_retry_candidates(job, [row]),
    )
    worker = service.DownloadWorkerCore()
    worker.events = Queue()
    worker.cancel_requested = worker.skip_url_requested = (
        worker.skip_video_requested
    ) = False
    item = service._DownloadItemContext(row, 1, 1, row["webpage_url"], "First")

    def resume():
        return worker._resume_verified_selection_item(
            job, source, item, service._DownloadItemResult(DownloadOutcome())
        )

    result = resume()
    assert result.outcome == DownloadOutcome(success_count=1)
    metadata = media.parent / "metadata.json"
    assert video(1) in metadata.read_text(encoding="utf-8")
    metadata.write_bytes(b"User changes")
    assert (
        resume().outcome == result.outcome and metadata.read_bytes() == b"User changes"
    )
    assert media.read_bytes() == saved

    # A file that appears while metadata is being staged wins the race.
    from yt_downloader import safe_output

    actual_commit = safe_output.commit_file_beneath
    metadata.unlink()

    def race(source, root, destination, **kwargs):
        metadata.write_bytes(b"Unrelated file")
        return actual_commit(source, root, destination, **kwargs)

    monkeypatch.setattr(safe_output, "commit_file_beneath", race)
    assert resume().outcome == DownloadOutcome(success_count=1, sidecar_failure_count=1)
    assert metadata.read_bytes() == b"Unrelated file" and media.read_bytes() == saved
    media.write_bytes(saved.upper())
    assert resume() is None
    media.write_bytes(saved)
    worker.cancel_requested = True
    with pytest.raises(service._DownloadControlRequestError):
        resume()


def test_resume_restores_just_missing_cover_from_cache(tmp_path, monkeypatch):
    from queue import Queue

    from PIL import Image

    from yt_downloader import download_service as service

    job = replace(fixture_job(tmp_path), write_thumbnail=True, write_info_json=False)
    row = save_file(job, 1)
    row["thumbnail"] = "https://i.ytimg.com/vi/rec00000001/default.jpg"
    path = Path(row["vodforge_output_path"])
    thumb = path.parent / "thumbnail.jpeg"
    cached = tmp_path / "cover.jpeg"
    Image.new("RGB", (48, 48), "#431d39").save(cached)
    calls = []

    def cached_image(*args, **kwargs):
        calls.append(True)
        return cached

    monkeypatch.setattr(service, "save_cached_thumbnail_image", cached_image)
    worker = service.DownloadWorkerCore()
    worker.events = Queue()
    worker.cancel_requested = worker.skip_url_requested = (
        worker.skip_video_requested
    ) = False
    assert not worker._resume_requested_extras(job, row, path)
    assert thumb.read_bytes() == cached.read_bytes()
    thumb.write_bytes(b"My own cover")
    assert not worker._resume_requested_extras(job, row, path)
    assert calls == [True] and thumb.read_bytes() == b"My own cover"


def test_paused_playlist_uses_recorded_positions_not_last_child_or_foreign_attempt(
    tmp_path,
):
    from yt_downloader.playlist_selection import PlaylistSelection

    job = fixture_job(tmp_path)
    job.playlist_selection = PlaylistSelection(
        "PLreview", "Field notes", tuple((i, video(i)) for i in range(1, 5))
    )
    job.preview_info = {"title": "Already saved"}
    job.terminal_status = "Paused"
    job.retry_of_run_id = "earlier"
    rows = [
        dict(save_file(job, i), vodforge_run_id=owner)
        for i, owner in enumerate(("oldest", "earlier", job.run_id, "other"), 1)
    ]
    rows[-1]["vodforge_attempt_signature"] = "unrelated"
    rows.extend(
        [
            rows[0],
            dict(rows[0], playlist_index=4),
            dict(
                rows[-1],
                playlist_id="PLother",
                vodforge_attempt_signature=rows[0]["vodforge_attempt_signature"],
            ),
        ]
    )
    assert not review.paused_playlist_progress(
        [replace(job, terminal_status="Queued")], rows
    )
    assert not review.paused_playlist_progress(
        [replace(job, exact_item_retry=True)], rows
    )
    details = review.paused_playlist_progress([job], rows)[job.run_id]
    assert details["title"] == "Field notes"
    assert details["progress"] == 75
    assert details["detail"] == "3 of 4 selected in Library"
    assert details["duration"] == ""
    assert (
        review.paused_playlist_progress([job], [rows[0]])[job.run_id]["progress"] == 0
    )


def test_playlist_report_counts_all_positions_once_without_exposing_provider_text(
    tmp_path, monkeypatch
):
    import json

    job = fixture_job(tmp_path)
    history = [save_file(job, i) for i in (1, 2, 3, 4, 5)]
    history[0]["vodforge_user_tags"] = ["personally identifying"]
    history[0]["description"] = "https://example.com/?token=secret"
    history[2].pop("vodforge_output_integrity")
    Path(history[3]["vodforge_output_path"]).write_bytes(b"my edit")
    lines = listing([2, 1, 0, 2, 3, 4, 6])
    for item in lines:
        item["title"] = "secret title"
    calls = []
    original = verification.matches_saved_output

    def counted(path, *args, **kwargs):
        calls.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(verification, "matches_saved_output", counted)
    monkeypatch.setattr(
        verification,
        "current_output_digest",
        lambda *a, **kw: pytest.fail("lookup must not measure unproven files"),
    )
    rows, summary, report = review.review_playlist_rows(lines, "PLreview", history, job)
    assert len(calls) == len(set(calls)) == 3
    assert summary["verified"] == 3
    raw = report.manifest()
    assert not any(
        s in raw
        for s in (
            str(tmp_path),
            "secret",
            "https:",
            "personally",
            "history",
            "owner",
            "PLreview",
        )
    )
    data = json.loads(raw)
    assert data["notListed"] == 1
    assert [f["status"] for f in data["files"]] == [r["state"] for r in rows]
    assert data["files"][3]["repeatedFrom"] == 1
    assert data["files"][0]["previousPosition"] == 2
    assert data["files"][1]["previousPosition"] == 1
    assert data["files"][3]["sha256"] == data["files"][0]["sha256"]
    assert [f["position"] for f in data["files"]] == list(range(1, 8))
    assert [f["status"] for f in data["files"]] == [
        "verified",
        "verified",
        "unavailable",
        "verified",
        "unverified",
        "changed",
        "new",
    ]
    assert ["filename" in f for f in data["files"]] == [
        True,
        True,
        False,
        True,
        False,
        False,
        False,
    ]
    assert report.playlist(tmp_path, lambda: None).splitlines()[1:] == [
        f"./Series/{video(i)}.mp4" for i in (2, 1, 2)
    ]
    Path(history[1]["vodforge_output_path"]).write_bytes(b"manually changed")
    with pytest.raises(ValueError, match="changed"):
        report.save(tmp_path / "list.m3u8", "m3u8", lambda: None)
    assert not (tmp_path / "list.m3u8").exists()
    assert report.manifest() == raw and len(calls) == 3


def test_selection_result_counts_positions_and_keeps_extras_separate():
    from yt_downloader.models import DownloadOutcome

    assert review.selection_result_text(
        9,
        3,
        1,
        DownloadOutcome(
            success_count=5, failure_count=2, skipped_count=1, sidecar_failure_count=2
        ),
    ) == (
        "4 of 9 selected items ready  ·  3 new  ·  1 reused  ·  2 failed  ·  "
        "1 skipped  ·  2 unfinished  ·  2 extras failed"
    )
    assert (
        review.selection_result_text(
            1, 0, 1, DownloadOutcome(success_count=1, sidecar_failure_count=1)
        )
        == "1 of 1 selected item ready  ·  1 reused  ·  1 extra failed"
    )


def test_selection_result_only_follows_this_attempt(tmp_path):
    from queue import Queue

    from yt_downloader import download_service as service
    from yt_downloader.models import DownloadOutcome
    from yt_downloader.playlist_selection import PlaylistSelection
    from yt_downloader.run_state import serialize_download_job

    worker = service.DownloadWorkerCore()
    worker.events = Queue()
    job = fixture_job(tmp_path)
    job.playlist_selection = PlaylistSelection(
        "PLreview", "Long day", ((3, video(1)), (6, video(2)))
    )
    current = service._DownloadItemResult(
        outcome=DownloadOutcome(success_count=1),
        saved_items=1,
    )
    worker._describe_selection_result(job, current)
    worker._describe_selection_result(job, current)
    assert (
        job.selection_result == "1 of 2 selected items ready  ·  1 new  ·  1 unfinished"
    )
    assert worker.events.qsize() == 1
    assert not replace(job).selection_result
    assert "selection_result" not in serialize_download_job(job)
