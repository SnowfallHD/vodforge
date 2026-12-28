"""Read-only comparison of a provider snapshot and the existing Library."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

from .archive_browser import media_source_identity
from .history import RETRY_JOB_METADATA_KEY
from .library_verification import CheckedFile, FileReport, inspect_file
from .models import DownloadJob, DownloadOutcome
from .output_validation import saved_output_integrity
from .playlist_selection import YouTubeLink, youtube_link
from .run_identity import (
    job_attempt_signature,
    job_output_variant,
    metadata_attempt_signature,
    metadata_output_variant,
)

Row = dict[str, Any]


def saved_playlist_source(records: Sequence[Row]) -> str:
    """Only expose a refresh action for one provider-backed playlist."""
    playlist = ""
    seed = ""
    for row in records:
        current = str(row.get("playlist_id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", current) or (
            playlist and playlist != current
        ):
            return ""
        provider, identifier = media_source_identity(row)
        if provider != "youtube" or not re.fullmatch(r"[A-Za-z0-9_-]{11}", identifier):
            return ""
        playlist = current
        if current.startswith("RD"):
            link = youtube_link(str(row.get("original_url") or ""))
            if link.playlist == current and len(link.video) == 11:
                seed = link.video
            elif current == "RD" + identifier:
                seed = identifier
    return YouTubeLink(seed, playlist).public_url()


def _checked_copy(
    matches: Sequence[Row],
    check: Callable[[], None] | None,
) -> tuple[str, CheckedFile | None]:
    """Check newest first in Library order, against each copy's own export."""
    if not matches:
        return "new", None
    states: set[str] = set()
    for record in matches:
        if check:
            check()
        checked = inspect_file(record, check, measure_unknown=False)
        if checked.state == "verified":
            return checked.state, checked
        states.add(checked.state)
    # Suggest a replacement only when every saved path is known to be missing.
    return next(
        s for s in ("changed", "offline", "unverified", "missing") if s in states
    ), None


def _playlist_position(
    row: Row,
    state: str,
    verified: CheckedFile | None,
    repeated_from: int,
    previous: int,
) -> CheckedFile:
    """Keep public order and status. Only a verified copy lends its file and facts."""
    details = dict(verified.details) if verified else {}
    details["position"] = row["position"]
    if repeated_from:
        details["repeatedFrom"] = repeated_from
    if previous:
        details["previousPosition"] = previous
    return CheckedFile(
        "",
        verified.path if verified else None,
        verified.identity if verified else None,
        state,
        f"{row['position']}. {row.get('title') or 'Unavailable'}",
        details,
    )


def review_playlist_rows(
    rows: list[Row],
    playlist: str,
    history: Sequence[Row],
    job: DownloadJob | None = None,
    *,
    check: Callable[[], None] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> tuple[list[Row], dict[str, int], FileReport]:
    """Preserve every position. The draft only informs the saved format hint."""
    saved: dict[str, list[Row]] = defaultdict(list)
    for record in history:
        if record.get("playlist_id") != playlist or not record.get(
            "vodforge_output_dir"
        ):
            continue
        provider, identifier = media_source_identity(record)
        if provider == "youtube" and re.fullmatch(r"[A-Za-z0-9_-]{11}", identifier):
            saved[identifier].append(record)
    counts: Counter[str] = Counter()
    copies: dict[str, tuple[str, CheckedFile | None]] = {}
    first: dict[str, int] = {}
    files: list[CheckedFile] = []
    result = []
    for index, row in enumerate(rows):
        if check:
            check()
        if progress:
            progress(index, len(rows))
        identifier = row["id"]
        repeated_from = first.get(identifier, 0)
        matches = saved.get(identifier, [])
        if identifier and not repeated_from:
            first[identifier] = row["position"]
            copies[identifier] = _checked_copy(matches, check)
        state, verified = copies.get(identifier, ("unavailable", None))
        counts[state] += 1
        previous = (
            verified.details.get("position")
            if verified
            else (matches[0].get("playlist_index") if matches else None)
        )
        moved_from = 0
        if (
            type(previous) is int
            and 0 < previous < 10**8
            and not repeated_from
            and previous != row["position"]
        ):
            counts["reordered"] += 1
            moved_from = previous
        files.append(
            _playlist_position(row, state, verified, repeated_from, moved_from)
        )
        suggested = not repeated_from and state in {"new", "missing"}
        saved_format = verified.details["format"] if verified else ""
        result.append(
            {
                **row,
                "state": state,
                "otherFormat": saved_format
                if job and saved_format != job.output_type.value
                else "",
                "previous": moved_from,
                "suggested": suggested,
                "repeated": bool(repeated_from),
            }
        )
    counts["notListed"] = len(saved.keys() - copies.keys())
    return (
        result,
        dict(counts),
        FileReport.completed(files, not_listed=counts["notListed"]),
    )


def selection_result_text(
    requested: int, saved: int, reused: int, outcome: DownloadOutcome
) -> str:
    """Count requested positions, independent of how many files each one wrote."""
    ready = saved + reused
    noun = "item" if requested == 1 else "items"
    parts = [f"{ready:,} of {requested:,} selected {noun} ready"]
    for count, label in (
        (saved, "new"),
        (reused, "reused"),
        (outcome.failure_count, "failed"),
        (outcome.skipped_count, "skipped"),
        (
            requested - ready - outcome.failure_count - outcome.skipped_count,
            "unfinished",
        ),
        (
            outcome.sidecar_failure_count,
            "extra failed" if outcome.sidecar_failure_count == 1 else "extras failed",
        ),
    ):
        if count > 0:
            parts.append(f"{count:,} {label}")
    return "  ·  ".join(parts)


def selection_retry_candidates(
    job: DownloadJob, history: Sequence[Row]
) -> dict[tuple[int, str], list[Row]]:
    """Index only exports from the same frozen source, destination and profile.

    A row is a candidate until the worker checks its bytes at the time of use.
    An ordinary new download still analyzes the source and current formats.
    """
    selection = job.playlist_selection
    result: dict[tuple[int, str], list[Row]] = {}
    if not job.retry_of_run_id or job.exact_item_retry:
        return result
    link = youtube_link(job.url)
    if not selection and not (
        link.playlist or (job.batch_mode and len(link.video) == 11)
    ):
        return result
    # A watch link in a URL list is one video, even when it carries playlist
    # context. Its enclosing list position is not a position in that playlist.
    single = bool(not selection and job.single_video_only and link.video)
    playlist_id = selection.playlist_id if selection else link.playlist
    signature = job_attempt_signature(job)
    variant = job_output_variant(job)
    wanted = set(selection.items) if selection else None
    for record in history:
        if not isinstance(record, dict):
            continue
        saved_signature = metadata_attempt_signature(record)
        item_retry = record.get(RETRY_JOB_METADATA_KEY)
        recovered_separately = (
            selection is not None
            and isinstance(item_retry, dict)
            and item_retry.get("exact_item_retry") is True
        )
        if saved_signature != signature and not recovered_separately:
            continue
        position = 1 if single else record.get("playlist_index")
        provider, video_id = media_source_identity(record)
        if (
            type(position) is int
            and position > 0
            and (wanted is None or (position, video_id) in wanted)
            and provider == "youtube"
            and (not single or video_id == link.video)
            and (record.get("playlist_id") or "") == playlist_id
            and record.get("vodforge_output_type") == job.output_type.value
            and saved_output_integrity(record.get("vodforge_output_integrity"))
        ):
            expected_variant = variant
            if recovered_separately:
                # Retrying one failed item changes only its source scope. Derive
                # that exact request from the list, never from the saved settings.
                url = YouTubeLink(video_id, playlist_id).public_url()
                item_job = replace(
                    job,
                    url=url,
                    urls=[url],
                    playlist_selection=None,
                    batch_mode=False,
                    single_video_only=True,
                )
                if saved_signature != job_attempt_signature(item_job):
                    continue
                expected_variant = job_output_variant(item_job)
            if metadata_output_variant(record) == expected_variant:
                result.setdefault((position, video_id), []).append(record)
    return result


def paused_playlist_progress(
    jobs: Sequence[DownloadJob], history: Sequence[Row]
) -> dict[str, Row]:
    """Show recorded positions under a paused selection without touching disk.

    A Library row is a progress marker. Only the resume worker can verify
    bytes and decide whether to skip a transfer.
    """
    by_run: dict[str, set[str]] = defaultdict(set)
    recorded: dict[tuple[str, str, str], set[tuple[int, str]]] = defaultdict(set)
    selections = [
        (job, selection)
        for job in jobs
        if job.terminal_status == "Paused"
        and (selection := job.playlist_selection) is not None
        and not job.exact_item_retry
    ]
    if not selections:
        return {}
    for record in history:
        run_id = record.get("vodforge_run_id")
        signature = metadata_attempt_signature(record)
        pos = record.get("playlist_index")
        video_id = record.get("id")
        if (
            isinstance(run_id, str)
            and run_id
            and signature
            and type(pos) is int
            and isinstance(video_id, str)
            and saved_output_integrity(record.get("vodforge_output_integrity"))
        ):
            by_run[run_id].add(signature)
            recorded[
                (
                    signature,
                    str(record.get("playlist_id")),
                    str(record.get("vodforge_output_type")),
                )
            ].add((pos, video_id))
    summaries = {}
    for job, selected in selections:
        # Repeated interruptions can leave files under several previous run IDs.
        # Only include matching receipts anchored to this selection's lineage.
        signatures: set[str] = set()
        for key in {
            job.run_id,
            job.retry_of_run_id,
            job.execution_run_id,
            job.list_origin_run_id,
        }:
            if key:
                signatures.update(by_run.get(key, ()))
        positions = {
            pos
            for pos, video_id in selected.items
            if any(
                (pos, video_id)
                in recorded[(sig, selected.playlist_id, job.output_type.value)]
                for sig in signatures
            )
        }
        total = len(selected.items)
        count = len(positions)
        summaries[job.run_id] = {
            "title": selected.title or "Playlist selection",
            "detail": f"{count:,} of {total:,} selected in Library",
            "progress": 100 * count / max(1, total),
            "duration": "",
            "pausedSelection": True,
        }
    return summaries
