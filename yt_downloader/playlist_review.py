"""Read-only comparison of a provider snapshot and the existing Library."""

from __future__ import annotations

import re
import stat
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from typing import Any

from .archive_browser import media_source_identity
from .history import (
    HISTORY_MEDIA_MISSING,
    history_media_file_state,
    history_output_path,
)
from .models import DownloadJob
from .output_validation import (
    OutputIntegrityError,
    matches_saved_output,
    saved_output_integrity,
)
from .playlist_selection import YouTubeLink, youtube_link
from .run_identity import (
    job_attempt_signature,
    job_output_variant,
    metadata_attempt_signature,
    metadata_output_variant,
)
from .safe_output import is_symlink_or_reparse

Row = dict[str, Any]


def saved_file_state(record: Row, *, check: Callable[[], None] | None = None) -> str:
    """A positive verification always means the exact previously validated bytes."""
    path = history_output_path(record)
    if path is None:
        return "unverified"
    try:
        try:
            info = path.lstat()
        except FileNotFoundError:
            # A disconnected volume is never permission to replace a file.
            return (
                "missing"
                if history_media_file_state(record) == HISTORY_MEDIA_MISSING
                else "offline"
            )
        if (
            is_symlink_or_reparse(info)
            or not stat.S_ISREG(info.st_mode)
            or not info.st_size
        ):
            return "changed"
        proof = saved_output_integrity(record.get("vodforge_output_integrity"))
        if not proof:
            return "unverified"
        return (
            "verified" if matches_saved_output(path, proof, check=check) else "changed"
        )
    except InterruptedError:
        raise
    except OSError:
        return "offline"
    except OutputIntegrityError:
        return "changed"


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


def _matching_copy(
    matches: Sequence[Row],
    job: DownloadJob,
    variant: str,
    check: Callable[[], None] | None,
) -> str:
    if not matches:
        return "new"
    states: set[str] = set()
    for record in matches:
        if check:
            check()
        path = history_output_path(record)
        saved_variant = metadata_output_variant(record)
        if not saved_variant or path is None:
            states.add("unverified")
        elif saved_variant != variant:
            states.add("variant")
        elif not path.is_relative_to(job.output_dir):
            states.add("elsewhere")
        else:
            state = saved_file_state(record, check=check)
            if state == "verified":
                return state
            states.add(state)
    # If any matching version might be an edit or reside on an offline disk,
    # leave it to the user. A different output variant cannot satisfy this one.
    return next(
        s
        for s in ("changed", "offline", "unverified", "missing", "elsewhere", "variant")
        if s in states
    )


def review_playlist_rows(
    rows: list[Row],
    playlist: str,
    history: Sequence[Row],
    job: DownloadJob | None,
    *,
    check: Callable[[], None] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> tuple[list[Row], dict[str, int]]:
    """Preserve every position. Recommend at most one transfer per source ID."""
    saved: dict[str, list[Row]] = defaultdict(list)
    for record in history:
        if record.get("playlist_id") != playlist or not record.get(
            "vodforge_output_dir"
        ):
            continue
        provider, identifier = media_source_identity(record)
        if provider == "youtube" and re.fullmatch(r"[A-Za-z0-9_-]{11}", identifier):
            saved[identifier].append(record)
    variant = job_output_variant(job) if job else ""
    counts: Counter[str] = Counter()
    states: dict[str, str] = {}
    result = []
    for index, row in enumerate(rows):
        if check:
            check()
        if progress:
            progress(index, len(rows))
        identifier = row["id"]
        repeated = bool(identifier and identifier in states)
        matches = saved.get(identifier, [])
        if identifier and not repeated:
            states[identifier] = (
                _matching_copy(matches, job, variant, check) if job else "new"
            )
        state = states.get(identifier, "unavailable")
        counts[state] += 1
        previous = matches[0].get("playlist_index") if matches else None
        moved = (
            type(previous) is int
            and previous > 0
            and not repeated
            and previous != row["position"]
        )
        if moved:
            counts["reordered"] += 1
        suggested = not repeated and state in {"new", "missing"}
        result.append(
            {
                **row,
                "state": state,
                "previous": previous if moved else 0,
                "suggested": suggested,
                "repeated": repeated,
            }
        )
    counts["notListed"] = len(saved.keys() - states.keys())
    return result, dict(counts)


def selection_retry_candidates(
    job: DownloadJob, history: Sequence[Row]
) -> dict[tuple[int, str], list[Row]]:
    """Index only exports from the same frozen source, destination and profile.

    A row is a candidate until the worker checks its bytes at the time of use.
    An ordinary new download still analyzes the source and current formats.
    """
    selection = job.playlist_selection
    result: dict[tuple[int, str], list[Row]] = {}
    if not selection or not job.retry_of_run_id:
        return result
    signature = job_attempt_signature(job)
    variant = job_output_variant(job)
    wanted = set(selection.items)
    for record in history:
        if not isinstance(record, dict):
            continue
        position = record.get("playlist_index")
        provider, video_id = media_source_identity(record)
        if (
            type(position) is int
            and (position, video_id) in wanted
            and provider == "youtube"
            and record.get("playlist_id") == selection.playlist_id
            and record.get("vodforge_output_type") == job.output_type.value
            and metadata_attempt_signature(record) == signature
            and metadata_output_variant(record) == variant
            and saved_output_integrity(record.get("vodforge_output_integrity"))
        ):
            result.setdefault((position, video_id), []).append(record)
    return result
