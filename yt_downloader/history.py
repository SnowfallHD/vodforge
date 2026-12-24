from __future__ import annotations

import hashlib
import json
import math
import ntpath
import os
import re
import stat
import sys
import threading
import urllib.parse
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, cast

from .archive_paths import ArchivePath
from .playlist_selection import youtube_link
from .private_files import (
    private_document_lock,
    read_text,
    replace_text_durably,
    write_private_bytes,
)
from .safe_output import is_macos_companion

APP_NAME = "VODForge"
HISTORY_SCHEMA_VERSION = 1
MAX_HISTORY_ITEMS = 5000
MAX_DESCRIPTION_CHARS = 20_000
MAX_HISTORY_FILE_BYTES = 128 * 1024 * 1024
MAX_RUN_ACTIVITY_LINES = 500
MAX_RUN_ACTIVITY_LINE_CHARS = 2_000
MAX_RUN_ACTIVITY_CHARS = 100_000
HISTORY_MEDIA_PRESENT = "present"
HISTORY_MEDIA_MISSING = "missing"
HISTORY_MEDIA_UNAVAILABLE = "unavailable"
RETRY_JOB_METADATA_KEY = "vodforge_retry_job"


def history_is_local_media(info: Mapping[str, Any]) -> bool:
    """Recognize the import/local-creation identity namespace, not a web ID."""
    return (
        re.fullmatch(r"local[-_][0-9a-f]{16,64}", str(info.get("id") or "")) is not None
    )


HISTORY_METADATA_KEYS = (
    "id",
    "title",
    "webpage_url",
    "original_url",
    "description",
    "duration",
    "uploader",
    "channel",
    "channel_id",
    "channel_url",
    "uploader_url",
    "tags",
    "extra_tags",
    "categories",
    "chapters",
    "heatmap",
    "thumbnail",
    "best_thumbnail",
    "playlist_title",
    "playlist_id",
    "playlist_index",
    "vodforge_output_type",
    "vodforge_encoding_summary",
    "vodforge_output_path",
    "vodforge_output_integrity",
    "vodforge_attempt_signature",
    "vodforge_output_variant",
    "vodforge_output_profile",
    "vodforge_output_profile_details",
    "vodforge_run_id",
    "vodforge_run_activity",
    "vodforge_archive_id",
    "vodforge_archive_annotation_owner",
    "vodforge_progress_key",
    "vodforge_relinked",
    "vodforge_archive_root",
    RETRY_JOB_METADATA_KEY,
    "vodforge_output_config_display",
    "vodforge_caption_summary",
    "vodforge_subtitle_tracks",
)

MAX_CHAPTERS = 500
MAX_HEATMAP_POINTS = 5000


def _finite_nonnegative(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def sanitize_chapters(value: Any) -> list[dict[str, Any]]:
    """Retain bounded, display-only chapter timing from provider metadata."""

    if not isinstance(value, list):
        return []
    result: list[dict[str, Any]] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        start = _finite_nonnegative(raw.get("start_time"))
        end = _finite_nonnegative(raw.get("end_time"))
        title = str(raw.get("title") or "").strip()[:300]
        if start is None or end is None or end < start:
            continue
        result.append({"start_time": start, "end_time": end, "title": title})
        if len(result) >= MAX_CHAPTERS:
            break
    return result


def sanitize_heatmap(value: Any) -> list[dict[str, float]]:
    """Retain bounded YouTube engagement samples without provider URLs."""

    if not isinstance(value, list):
        return []
    result: list[dict[str, float]] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        start = _finite_nonnegative(raw.get("start_time"))
        end = _finite_nonnegative(raw.get("end_time"))
        raw_value = raw.get("value")
        if raw_value is None:
            continue
        try:
            value_number = float(raw_value)
        except (TypeError, ValueError, OverflowError):
            continue
        if (
            start is None
            or end is None
            or end < start
            or not math.isfinite(value_number)
        ):
            continue
        result.append(
            {
                "start_time": start,
                "end_time": end,
                "value": min(1.0, max(0.0, value_number)),
            }
        )
        if len(result) >= MAX_HEATMAP_POINTS:
            break
    return result


class HistoryError(RuntimeError):
    """Local message plus observed, closed-vocabulary history failure facts."""

    def __init__(
        self,
        message: str,
        *,
        document: str = "unknown",
        phase: str = "unknown",
        cause: str = "unknown",
    ) -> None:
        super().__init__(message)
        self.document = document if document in {"main", "pending"} else "unknown"
        self.phase = (
            phase
            if phase in {"read", "parse", "validate", "write", "retire"}
            else "unknown"
        )
        self.cause = (
            cause
            if cause
            in {
                "malformed_json",
                "unsupported_schema",
                "invalid_structure",
                "limit_exceeded",
                "invalid_encoding",
            }
            else "unknown"
        )


def application_data_dir(
    *,
    platform_name: str | None = None,
    home: Path | None = None,
    local_app_data: str | None = None,
    xdg_data_home: str | None = None,
) -> Path:
    """Return the conventional per-user application-data directory."""
    from .telemetry_policy import preview_telemetry_allowed

    if preview_telemetry_allowed():
        return Path(os.environ["VODFORGE_QA_PROFILE"])
    platform_name = sys.platform if platform_name is None else platform_name
    home = Path.home() if home is None else home
    if platform_name.startswith("win"):
        base = (
            local_app_data
            if local_app_data is not None
            else os.environ.get("LOCALAPPDATA")
        )
        if base:
            return Path(base) / APP_NAME
        return home / "AppData" / "Local" / APP_NAME
    if platform_name == "darwin":
        return home / "Library" / "Application Support" / APP_NAME
    base = (
        xdg_data_home if xdg_data_home is not None else os.environ.get("XDG_DATA_HOME")
    )
    return (
        Path(base).expanduser() if base else home / ".local" / "share"
    ) / APP_NAME.lower()


def history_file_path(**kwargs: Any) -> Path:
    return application_data_dir(**kwargs) / "download-history.json"


def _clean_string_list(value: Any, *, limit: int = 500) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item).strip()
        if not text or text in seen:
            continue
        result.append(text)
        seen.add(text)
        if len(result) >= limit:
            break
    return result


def _json_safe(value: Any) -> Any:
    try:
        encoded = json.dumps(value)
    except (TypeError, ValueError):
        return None
    if len(encoded.encode("utf-8")) > 200_000:
        return None
    return value


def sanitize_durable_url(value: Any, *, preserve_youtube_context: bool) -> str | None:
    """Retain useful URL identity without credentials, fragments, or untrusted query data."""
    text = str(value or "").strip()
    if (
        not text
        or len(text) > 8192
        or any(ord(character) < 32 or ord(character) == 127 for character in text)
    ):
        return None
    try:
        parsed = urllib.parse.urlsplit(text)
        port = parsed.port
    except ValueError:
        return None
    scheme = parsed.scheme.casefold()
    if scheme not in {"http", "https"} or not parsed.hostname:
        return None

    if preserve_youtube_context:
        identity = youtube_link(text, strip_credentials=True)
        if identity.invalid:
            return None
        if canonical := identity.public_url():
            return canonical

    safe_host = parsed.hostname
    if ":" in safe_host and not safe_host.startswith("["):
        safe_host = f"[{safe_host}]"
    default_port = (scheme == "http" and port == 80) or (
        scheme == "https" and port == 443
    )
    netloc = safe_host if port is None or default_port else f"{safe_host}:{port}"
    return urllib.parse.urlunsplit((parsed.scheme, netloc, parsed.path or "/", "", ""))


_DURABLE_URL_PATTERN = re.compile(r"https?://[^\s<>'\"]+", re.IGNORECASE)
_TRAILING_URL_PUNCTUATION = ".,;:!?)]}"


def sanitize_durable_text(value: Any) -> str:
    """Sanitize every embedded HTTP(S) URL while preserving surrounding diagnostic text."""
    text = str(value or "")

    def replace_url(match: re.Match[str]) -> str:
        candidate = match.group(0)
        trailing = ""
        while candidate and candidate[-1] in _TRAILING_URL_PUNCTUATION:
            trailing = candidate[-1] + trailing
            candidate = candidate[:-1]
        safe = sanitize_durable_url(candidate, preserve_youtube_context=True)
        return (safe or "[redacted invalid URL]") + trailing

    return _DURABLE_URL_PATTERN.sub(replace_url, text)


def sanitize_durable_thumbnail_record(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    url = sanitize_durable_url(value.get("url"), preserve_youtube_context=False)
    if not url:
        return None
    result: dict[str, Any] = {"url": url}
    for key in ("width", "height", "filesize", "filesize_approx"):
        metric = value.get(key)
        if (
            isinstance(metric, (int, float))
            and not isinstance(metric, bool)
            and metric >= 0
        ):
            result[key] = metric
    return result


def sanitize_run_activity(value: Any) -> list[str]:
    """Bound app-owned, user-visible run activity before durable storage."""
    if not isinstance(value, list):
        return []
    from .forge_activity import _activity_stage_tags

    retained: list[tuple[int, str]] = []
    witnesses: list[tuple[int, str]] = []
    reached: set[str] = set()
    total_chars = 0
    for index, item in enumerate(value):
        line = str(item).replace("\x00", "").replace("\r", "").rstrip()
        if not line:
            continue
        line = sanitize_durable_text(line)[:MAX_RUN_ACTIVITY_LINE_CHARS]
        newly_reached = _activity_stage_tags(line) - reached
        if newly_reached:
            witnesses.append((index, line))
            reached.update(newly_reached)
        remaining = MAX_RUN_ACTIVITY_CHARS - total_chars
        if remaining > 0 and len(retained) < MAX_RUN_ACTIVITY_LINES:
            bounded = line[:remaining]
            retained.append((index, bounded))
            total_chars += len(bounded)
    # Reserve actual stage witnesses even when a long progress dump fills the
    # prefix budget. Keep original order and the existing line/character limits.
    required_indices = {index for index, _ in witnesses}
    ordinary = [row for row in retained if row[0] not in required_indices]
    remaining = MAX_RUN_ACTIVITY_CHARS - sum(len(line) for _, line in witnesses)
    selected = list(witnesses)
    for index, line in ordinary:
        if len(selected) >= MAX_RUN_ACTIVITY_LINES or remaining <= 0:
            break
        line = line[:remaining]
        selected.append((index, line))
        remaining -= len(line)
    return [line for _, line in sorted(selected)]


def history_output_dir(record: dict[str, Any]) -> Path | None:
    value = str(record.get("vodforge_output_dir") or "").strip()
    return Path(value).expanduser() if value else None


def _stored_artifact_path(record: dict[str, Any]) -> ArchivePath | None:
    value = str(record.get("vodforge_output_path") or "").strip()
    if not value:
        summary = record.get("vodforge_encoding_summary")
        if isinstance(summary, dict):
            output = summary.get("output")
            if isinstance(output, dict):
                value = str(output.get("Output file path") or "").strip()
    try:
        candidate = ArchivePath.parse(value)
        directory = str(record.get("vodforge_output_dir") or "").strip()
        if directory and candidate.parent.key != ArchivePath.parse(directory).key:
            return None
        return candidate
    except ValueError:
        return None


def history_output_path(record: dict[str, Any]) -> Path | None:
    """Return a native exact path without filesystem access or foreign coercion."""
    candidate = _stored_artifact_path(record)
    if candidate is None or (candidate.style == "windows") != (os.name == "nt"):
        return None
    return Path(str(candidate))


def history_output_type(record: dict[str, Any]) -> str:
    raw = str(record.get("vodforge_output_type") or "").strip().upper()
    if raw == "ORIGINAL AUDIO":
        return "Original audio"
    if raw in {"MP4", "MP3"}:
        return raw
    summary = record.get("vodforge_encoding_summary")
    if not isinstance(summary, dict):
        summary = {}
    output = summary.get("output")
    if not isinstance(output, dict):
        output = {}
    output_path = str(output.get("Output file path") or "").strip().lower()
    container = str(output.get("Output container") or "").strip().lower()
    return "MP3" if output_path.endswith(".mp3") or container == "mp3" else "MP4"


def _history_source_key(record: dict[str, Any]) -> str:
    return str(record.get("id") or "").strip() or str(record.get("title") or "").strip()


def history_identity(record: dict[str, Any]) -> tuple[str, str, str]:
    location = _stored_artifact_path(record)
    if location is None:
        try:
            location = ArchivePath.parse(str(record.get("vodforge_output_dir") or ""))
        except ValueError:
            location = None
    normalized = str(location) if location else ""
    if location is not None and location.style == "windows":
        normalized = normalized.casefold()
    return (
        _history_source_key(record),
        normalized,
        history_output_type(record),
    )


def history_archive_owner(record: dict[str, Any]) -> str:
    archive_id = str(record.get("vodforge_archive_id") or "")
    if re.fullmatch(r"[0-9a-f]{64}", archive_id):
        return f"archive:{archive_id}"
    output_path = str(record.get("vodforge_output_path") or "").strip()
    if output_path:
        return f"history-path:{output_path}"
    digest = hashlib.sha256(
        "\0".join(history_identity(record)).encode("utf-8")
    ).hexdigest()[:24]
    return f"history:{digest}"


def history_activity_owner_keys(owners: set[str]) -> set[str]:
    """Exact accepted owners plus their existing stable relink lineage."""
    return owners | {
        "archive:" + hashlib.sha256(owner.encode("utf-8")).hexdigest()
        for owner in owners
    }


def history_annotation_owner(record: dict[str, Any]) -> str:
    preserved = str(record.get("vodforge_archive_annotation_owner") or "")
    if preserved:
        return preserved[:512]
    run_id = str(record.get("vodforge_run_id") or "").strip()
    return f"run:{run_id}" if run_id else history_archive_owner(record)


def history_media_identity(record: dict[str, Any]) -> tuple[str, str, str]:
    """Identify the provider item and playlist context independently of location."""
    playlist_id = str(record.get("playlist_id") or "").strip()
    return _history_source_key(record), playlist_id, history_output_type(record)


def _external_storage_root(
    path: Path, *, platform_name: str | None = None
) -> str | None:
    """Return a removable/network storage root whose absence is inconclusive."""
    platform_name = sys.platform if platform_name is None else platform_name
    raw_path = str(path)
    if platform_name.startswith("win"):
        windows_path = PureWindowsPath(raw_path)
        drive, _tail = ntpath.splitdrive(raw_path)
        if drive:
            return windows_path.anchor or f"{drive}\\"
        return None

    parts = PurePosixPath(raw_path).parts
    if platform_name == "darwin" and len(parts) >= 3 and parts[:2] == ("/", "Volumes"):
        return str(PurePosixPath(*parts[:3]))
    if platform_name.startswith("linux"):
        if len(parts) >= 3 and parts[:2] in {("/", "mnt"), ("/", "media")}:
            return str(PurePosixPath(*parts[:3]))
        if len(parts) >= 4 and parts[:3] == ("/", "run", "media"):
            return str(PurePosixPath(*parts[:4]))
    return None


def history_media_file_state(record: dict[str, Any]) -> str:
    """Return present, missing, or unavailable for a recorded media artifact."""
    output_dir = history_output_dir(record)
    if output_dir is None:
        return HISTORY_MEDIA_MISSING
    try:
        lexical = ArchivePath.parse(str(output_dir))
    except ValueError:
        return HISTORY_MEDIA_UNAVAILABLE
    if (lexical.style == "windows") != (os.name == "nt"):
        return HISTORY_MEDIA_UNAVAILABLE
    output_path = history_output_path(record)
    if output_path is not None:
        try:
            output_stat = output_path.stat()
        except FileNotFoundError:
            storage_root = _external_storage_root(output_path)
            if storage_root and not Path(storage_root).exists():
                return HISTORY_MEDIA_UNAVAILABLE
            return HISTORY_MEDIA_MISSING
        except OSError:
            return HISTORY_MEDIA_UNAVAILABLE
        return (
            HISTORY_MEDIA_PRESENT
            if stat.S_ISREG(output_stat.st_mode) and output_stat.st_size > 0
            else HISTORY_MEDIA_MISSING
        )
    if history_output_type(record) == "Original audio":
        return HISTORY_MEDIA_MISSING  # New audio records require their exact committed path.
    extension = ".mp3" if history_output_type(record) == "MP3" else ".mp4"
    try:
        directory_stat = output_dir.stat()
    except FileNotFoundError:
        storage_root = _external_storage_root(output_dir)
        if storage_root and not Path(storage_root).exists():
            return HISTORY_MEDIA_UNAVAILABLE
        return HISTORY_MEDIA_MISSING
    except OSError:
        return HISTORY_MEDIA_UNAVAILABLE
    if not stat.S_ISDIR(directory_stat.st_mode):
        return HISTORY_MEDIA_MISSING

    try:
        for path in output_dir.iterdir():
            if path.suffix.casefold() != extension or is_macos_companion(path.name):
                continue
            try:
                if path.is_file() and path.stat().st_size > 0:
                    return HISTORY_MEDIA_PRESENT
            except FileNotFoundError:
                continue
            except OSError:
                return HISTORY_MEDIA_UNAVAILABLE
    except OSError:
        return HISTORY_MEDIA_UNAVAILABLE
    return HISTORY_MEDIA_MISSING


def sanitize_history_record(
    info: dict[str, Any],
    output_dir: Path | str,
    *,
    recorded_at: str | None = None,
) -> dict[str, Any]:
    """Keep only metadata needed by the browser and the exact saved location."""
    record: dict[str, Any] = {}
    for key in HISTORY_METADATA_KEYS:
        value = info.get(key)
        if key in {"tags", "extra_tags", "categories"}:
            value = _clean_string_list(value)
        elif key == "chapters":
            value = sanitize_chapters(value)
        elif key == "heatmap":
            value = sanitize_heatmap(value)
        elif key == "description":
            value = str(value or "")[:MAX_DESCRIPTION_CHARS]
        elif key == "vodforge_run_activity":
            value = sanitize_run_activity(value)
        elif key == "vodforge_run_id":
            value = str(value or "").strip()[:128]
        elif key == "vodforge_progress_key":
            value = (
                value
                if (isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value))
                else None
            )
        elif key == "vodforge_output_config_display":
            from .output_config_snapshot import sanitize_output_config_display

            value = sanitize_output_config_display(value)
        elif key == "vodforge_subtitle_tracks":
            from .subtitle_cues import sanitize_subtitle_tracks

            # An explicitly checked empty list differs from old or imported
            # files whose captions have never been measured.
            if value == []:
                record[key] = []
                continue
            value = sanitize_subtitle_tracks(value)
        elif key == "vodforge_caption_summary":
            from .subtitle_cues import sanitize_caption_summary

            value = sanitize_caption_summary(value)
        elif key == "vodforge_output_integrity":
            from .output_validation import saved_output_integrity

            value = saved_output_integrity(value)
        elif key == "vodforge_archive_root":
            try:
                value = (
                    str(ArchivePath.parse(value)) if isinstance(value, str) else None
                )
            except ValueError:
                value = None
        elif key == RETRY_JOB_METADATA_KEY:
            value = _json_safe(dict(value)) if isinstance(value, dict) else None
        elif key in {"webpage_url", "original_url"}:
            value = sanitize_durable_url(value, preserve_youtube_context=True)
        elif key in {"channel_url", "uploader_url"}:
            value = sanitize_durable_url(value, preserve_youtube_context=False)
        elif key == "channel_id":
            value = str(value or "").strip()[:256]
            if any(ord(character) < 32 or ord(character) == 127 for character in value):
                value = None
        elif key == "thumbnail":
            value = sanitize_durable_url(value, preserve_youtube_context=False)
        elif key == "best_thumbnail":
            value = sanitize_durable_thumbnail_record(value)
        else:
            value = _json_safe(value)
        if value not in (None, "", [], {}):
            record[key] = value

    raw_directory = str(output_dir)
    try:
        directory = ArchivePath.parse(raw_directory)
    except ValueError:
        directory = ArchivePath.parse(
            os.path.abspath(os.path.expanduser(raw_directory))
        )
    record["vodforge_output_dir"] = str(directory)
    record["vodforge_output_type"] = history_output_type(record or info)
    exact_output = _stored_artifact_path(record)
    if exact_output is not None:
        record["vodforge_output_path"] = str(exact_output)
    else:
        record.pop("vodforge_output_path", None)
    record["vodforge_recorded_at"] = recorded_at or datetime.now(UTC).isoformat()
    return record


def upsert_history(
    existing: list[dict[str, Any]],
    info: dict[str, Any],
    output_dir: Path | str,
    *,
    recorded_at: str | None = None,
    replace_missing_media: bool = False,
) -> list[dict[str, Any]]:
    record = sanitize_history_record(info, output_dir, recorded_at=recorded_at)
    return upsert_history_records(
        existing, [record], replace_missing_media=replace_missing_media
    )


def file_baseline(record: Mapping[str, Any]) -> dict[str, Any] | None:
    """Local first measurement, distinct from an export receipt and never a reuse key."""
    from .output_validation import saved_output_integrity

    value = record.get("vodforge_file_baseline")
    if not isinstance(value, dict) or record.get("vodforge_output_integrity"):
        return None
    digest = saved_output_integrity(value)
    date = value.get("checked_at")
    if not digest or not isinstance(date, str) or len(date) != 25:
        return None
    try:
        moment = datetime.fromisoformat(date)
    except ValueError:
        return None
    if moment.tzinfo != UTC or moment.isoformat(timespec="seconds") != date:
        return None
    return {**digest, "checked_at": date}


def library_file_reference(record: Mapping[str, Any]) -> dict[str, Any] | None:
    """Either type of evidence permits recognizing a file at a new path."""
    from .output_validation import saved_output_integrity

    return saved_output_integrity(
        record.get("vodforge_output_integrity")
    ) or saved_output_integrity(file_baseline(record))


def upsert_history_records(
    existing: list[dict[str, Any]],
    records: list[dict[str, Any]],
    *,
    replace_missing_media: bool,
) -> list[dict[str, Any]]:
    """Insert sanitized records in arrival order, with the newest visible first."""
    if len(records) > 1:
        # Both kinds of replacement require the same source key. A batch of
        # unrelated new imports can be prepended after a single Library scan.
        sources = {_history_source_key(record) for record in records}
        if len(sources) == len(records) and not any(
            _history_source_key(item) in sources for item in existing
        ):
            _check_history_count(len(existing) + len(records))
            return [*reversed(records), *existing]
    result = list(existing)
    for record in records:
        identity = history_identity(record)
        media_identity = history_media_identity(record)
        if not record.get("vodforge_output_integrity"):
            # A second import of the same file must still reveal edits.
            for item in result:
                if (
                    "vodforge_file_baseline" in item
                    and history_identity(item) == identity
                    and (baseline := file_baseline(item))
                ):
                    record = {**record, "vodforge_file_baseline": baseline}
                    break
        remaining = [
            item
            for item in result
            if history_identity(item) != identity
            and not (
                replace_missing_media
                and history_media_identity(item) == media_identity
                # A different format or quality is a separate Library item
                # even when the old copy is missing from its recorded path.
                and item.get("vodforge_output_variant")
                == record.get("vodforge_output_variant")
                and history_media_file_state(item) == HISTORY_MEDIA_MISSING
            )
        ]
        _check_history_count(len(remaining) + 1)
        result = [record, *remaining]
    return result


def _check_history_count(count: int) -> None:
    if count > MAX_HISTORY_ITEMS:
        raise HistoryError(
            f"The Library can hold {MAX_HISTORY_ITEMS:,} items. Remove an item before adding another.",
            document="main",
            phase="validate",
            cause="limit_exceeded",
        )


_FILE_OPERATION_WRITE = threading.local()


def file_operations_pending(path: Path) -> bool:
    from .archive_file_operations import pending_file_operations

    return bool(pending_file_operations(path.parent / "file-operations"))


@contextmanager
def file_operation_history_write(
    journal: Path,
    records: Sequence[Mapping[str, Any]],
    previous_records: Sequence[Mapping[str, Any]] | None = None,
):
    """Permit only the active operation worker to cross its history boundary."""
    previous = getattr(_FILE_OPERATION_WRITE, "journal", None)
    from .archive_relink import record_fingerprint

    _FILE_OPERATION_WRITE.journal = (
        journal,
        tuple(record_fingerprint(record) for record in records),
        list(previous_records if previous_records is not None else records),
    )
    try:
        yield
    finally:
        _FILE_OPERATION_WRITE.journal = previous


def _guard_file_operation_history(path: Path, records: list[dict[str, Any]]) -> None:
    from .archive_file_operations import pending_file_operations

    try:
        pending = pending_file_operations(path.parent / "file-operations")
    except (OSError, ValueError) as exc:
        raise HistoryError(
            "File recovery needs attention before Library changes.",
            document="main",
            phase="write",
        ) from exc
    lease = getattr(_FILE_OPERATION_WRITE, "journal", None)
    from .archive_relink import record_fingerprint

    if pending and not (
        len(pending) == 1
        and lease is not None
        and pending[0].path == lease[0]
        and tuple(record_fingerprint(record) for record in records) == lease[1]
    ):
        raise HistoryError(
            "Review the interrupted file operation before Library changes.",
            document="main",
            phase="write",
        )


def _as_loaded_record(item: dict[str, Any]) -> dict[str, Any] | None:
    output_dir = history_output_dir(item)
    if output_dir is None:
        return None
    recorded_at = str(item.get("vodforge_recorded_at") or "").strip() or None
    record = sanitize_history_record(item, output_dir, recorded_at=recorded_at)
    # Read this private measurement only from the saved Library. Never import
    # a reference checksum from a source listing or a downloaded sidecar.
    if baseline := file_baseline(item):
        record["vodforge_file_baseline"] = baseline
    if recorded_at is None:
        record.pop("vodforge_recorded_at", None)
    return record


def _merge_history_changes(
    current: list[dict[str, Any]],
    previous: list[dict[str, Any]],
    proposed: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Apply just this window's changes and retain newer unrelated records."""
    if current == previous:
        return proposed
    before = {history_identity(row): row for row in previous}
    after = {history_identity(row): row for row in proposed}
    present = {history_identity(row): row for row in current}
    changed = {
        key for key in before.keys() | after.keys() if before.get(key) != after.get(key)
    }
    for key in changed:
        saved = present.get(key)
        old, new = before.get(key), after.get(key)
        if saved == old or saved == new:
            continue
        if old is not None and saved == _as_loaded_record(old):
            continue
        raise HistoryError(
            "This Library item changed in another window. Reopen the Library and try again.",
            document="main",
            phase="write",
        )
    # Upserts normally place newly saved items first. Keep the current order
    # of all unaffected rows, including entries added by another window.
    return [row for key, row in after.items() if key in changed] + [
        row for key, row in present.items() if key not in changed
    ]


@contextmanager
def _locked_history(path: Path):
    try:
        with private_document_lock(path):
            yield
    except OSError as exc:
        raise HistoryError(
            "The Library change could not be saved. Try again.",
            document="main",
            phase="write",
        ) from exc


def _require_history_snapshot(
    current: list[dict[str, Any]], reviewed: Sequence[Mapping[str, Any]]
) -> None:
    if current != list(reviewed) and current != [
        _as_loaded_record(dict(row)) for row in reviewed
    ]:
        raise HistoryError(
            "The Library changed in another window. Review the file operation again.",
            document="main",
            phase="write",
        )


@contextmanager
def claim_file_operation_history(path: Path, reviewed: Sequence[Mapping[str, Any]]):
    """Verify the reviewed Library and publish its journal under the same lock."""
    with _locked_history(path):
        _require_history_snapshot(_load_history_records(path), reviewed)
        yield


def save_history(
    path: Path,
    records: list[dict[str, Any]],
    previous: list[dict[str, Any]] | None = None,
    *,
    require_unchanged: bool = False,
) -> list[dict[str, Any]]:
    with _locked_history(path):
        current = _load_history_records(path)
        lease = getattr(_FILE_OPERATION_WRITE, "journal", None)
        expected = (
            lease[2] if lease is not None else previous if require_unchanged else None
        )
        if expected is not None:
            _require_history_snapshot(current, expected)
        if previous is not None and expected is None:
            records = _merge_history_changes(current, previous, records)
        _write_history(path, records)
        return records


def _write_history(path: Path, records: list[dict[str, Any]]) -> None:
    _guard_file_operation_history(path, records)
    _check_history_count(len(records))
    payload = {"schema_version": HISTORY_SCHEMA_VERSION, "items": records}
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        if len(serialized.encode("utf-8")) > MAX_HISTORY_FILE_BYTES:
            raise HistoryError(
                "The Library has reached its storage limit. Remove an item before adding more data.",
                document="main",
                phase="validate",
                cause="limit_exceeded",
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        replace_text_durably(temporary, path, serialized)
    except (OSError, TypeError, ValueError) as exc:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise HistoryError(
            f"VODForge could not save download history: {exc}",
            document="main",
            phase="write",
            cause="unknown" if isinstance(exc, OSError) else "invalid_structure",
        ) from exc


_HISTORY_ABSENT = object()


def _read_history_document(path: Path, *, document: str) -> Any:
    # A failed stat is not evidence that a ledger is absent. Only ENOENT permits
    # an empty history; retain denied/unavailable files and report typed facts.
    try:
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            return _HISTORY_ABSENT
        if size > MAX_HISTORY_FILE_BYTES:
            raise HistoryError(
                "History exceeds the supported size.",
                document=document,
                phase="validate",
                cause="limit_exceeded",
            )
        raw = read_text(path)
    except UnicodeError as exc:
        raise HistoryError(
            "History text could not be decoded.",
            document=document,
            phase="parse",
            cause="invalid_encoding",
        ) from exc
    except OSError as exc:
        raise HistoryError(
            "VODForge could not read history.", document=document, phase="read"
        ) from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HistoryError(
            "VODForge could not read history JSON.",
            document=document,
            phase="parse",
            cause="malformed_json",
        ) from exc


def _load_history_records(path: Path) -> list[dict[str, Any]]:
    payload = _read_history_document(path, document="main")
    if payload is _HISTORY_ABSENT:
        return []
    if not isinstance(payload, dict):
        raise HistoryError(
            "VODForge found an invalid download-history file.",
            document="main",
            phase="validate",
            cause="invalid_structure",
        )
    if payload.get("schema_version") != HISTORY_SCHEMA_VERSION:
        raise HistoryError(
            "VODForge found an unsupported download-history file.",
            document="main",
            phase="validate",
            cause="unsupported_schema",
        )
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raise HistoryError(
            "VODForge found an invalid download-history file.",
            document="main",
            phase="validate",
            cause="invalid_structure",
        )

    _check_history_count(len(raw_items))
    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        record = _as_loaded_record(item)
        if record is None:
            continue
        identity = history_identity(record)
        if identity in seen:
            continue
        records.append(record)
        seen.add(identity)
    return records


# A power cut can leave the Library file empty, zero-filled or cut short. Other
# causes (a newer version's file, a denied read) keep the file and block work.
_REPAIRABLE_CAUSES = frozenset({"malformed_json", "invalid_encoding"})


@dataclass(frozen=True)
class HistoryRepair:
    """A damaged Library file was kept as `kept` and its readable items reused."""

    items: int
    kept: Path


def _readable_history_items(raw: bytes) -> list[dict[str, Any]]:
    """Every complete item in a damaged file, in order."""
    text = raw.decode("utf-8", errors="replace")
    header = re.search(r'"schema_version"\s*:\s*(\d+)', text[:200])
    start = re.search(r'"items"\s*:\s*\[', text[:400])
    if header is None or start is None:
        return []
    if int(header.group(1)) != HISTORY_SCHEMA_VERSION:
        raise HistoryError(
            "VODForge found an unsupported download-history file.",
            document="main",
            phase="validate",
            cause="unsupported_schema",
        )
    decoder = json.JSONDecoder()
    items: list[dict[str, Any]] = []
    # Only whole items are indented by four spaces, never the objects inside one.
    before_item = "\n    {"
    position = start.end()
    while len(items) < MAX_HISTORY_ITEMS:
        opening = text.find(before_item, position)
        if opening < 0:
            break
        opening += len(before_item) - 1
        try:
            item, position = decoder.raw_decode(text, opening)
        except (json.JSONDecodeError, RecursionError):
            position = opening
            continue
        # A replaced character may sit inside a file path.
        if isinstance(item, dict) and "\ufffd" not in text[opening:position]:
            items.append(item)
    return items


def _repair_history(path: Path, error: HistoryError) -> HistoryRepair | None:
    """Keep the damaged file, then save the items that can still be read."""
    with _locked_history(path):
        try:
            _load_history_records(path)
        except HistoryError as current:
            error = current
        else:
            return None  # Another window repaired it first.
        if error.document != "main" or error.cause not in _REPAIRABLE_CAUSES:
            raise error
        try:
            if file_operations_pending(path):
                raise error
            raw = path.read_bytes()
            items = _readable_history_items(raw)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            kept = path.with_name(
                f"{path.stem}.damaged-{stamp}-{uuid.uuid4().hex[:6]}{path.suffix}"
            )
            write_private_bytes(kept, raw)
            if kept.read_bytes() != raw:
                raise error
            _write_history(path, items)
            count = len(_load_history_records(path))
        except (OSError, ValueError) as exc:
            raise error from exc
    return HistoryRepair(count, kept)


_NAMESPACE_SCAN_LIMIT = 128
_NAMESPACE_PEER_LIMIT = 32
_OBSERVED_MEDIA_SUFFIXES = frozenset(
    {".mp4", ".mp3", ".m4a", ".opus", ".ogg", ".webm", ".mkv", ".mov", ".wav", ".flac"}
)


def _observed_namespace_files(output_path: Path) -> dict[str, str]:
    """Count recognized regular media in one directory, with an explicit cap."""
    count = 0
    state = "complete"
    try:
        if not output_path.is_file():
            return {"namespace_scan_state": "missing"}
        with os.scandir(output_path.parent) as entries:
            for index, entry in enumerate(entries):
                if index == _NAMESPACE_SCAN_LIMIT:
                    state = "capped"
                    break
                if Path(
                    entry.name
                ).suffix.lower() in _OBSERVED_MEDIA_SUFFIXES and not is_macos_companion(
                    entry.name
                ):
                    if entry.is_symlink():
                        state = "unknown"
                    elif entry.is_file(follow_symlinks=False):
                        count += 1
    except FileNotFoundError:
        return {"namespace_scan_state": "missing"}
    except OSError:
        return {"namespace_scan_state": "unreadable"}
    return {"namespace_scan_state": state, "namespace_media_file_count": str(count)}


def _namespace_source(info: Any) -> tuple[str, str, str] | None:
    if not isinstance(info, dict):
        return None
    signature, identifier = info.get("vodforge_attempt_signature"), info.get("id")
    raw_url = info.get("webpage_url")
    if not all(
        isinstance(value, str) and value for value in (signature, identifier, raw_url)
    ):
        return None
    signature, identifier, raw_url = cast(
        tuple[str, str, str], (signature, identifier, raw_url)
    )
    if not re.fullmatch(r"[0-9a-f]{64}", signature):
        return None
    url = sanitize_durable_url(raw_url, preserve_youtube_context=True)
    return (identifier, url, signature) if url else None


def _namespace_peer_eligibility(record: Any, source: tuple[str, str, str]) -> str:
    if not isinstance(record, dict):
        return "unknown"
    identifier, url, signature = source
    if record.get("id") != identifier:
        return "skip"
    peer_source = _namespace_source(record)
    if peer_source is None:
        return "unknown"
    if peer_source[1] != url or peer_source[2] == signature:
        return "skip"
    return "candidate"


def _compare_namespace_peer(output_path: Path, record: dict[str, Any]) -> str:
    try:
        peer = history_output_path(record)
        if peer is None:
            return "unknown"
        if not peer.is_file() or not output_path.is_file():
            return "missing"
        if output_path.parent.samefile(peer.parent):
            return "shared_directory"
        if output_path.samefile(peer):
            return "shared_artifact"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"
    return "distinct"


def _observed_namespace_peers(
    output_path: Path, info: Any, history: Any
) -> dict[str, str]:
    """Compare only retained same-source other intents; races are not excluded."""
    if info is None:
        return {"peer_namespace_state": "not_applicable"}
    source = _namespace_source(info)
    if source is None or not isinstance(history, (list, tuple)):
        return {"peer_namespace_state": "unknown", "peer_comparison_count": "0"}
    return _observe_retained_peers(output_path, source, history)


def _observe_retained_peers(
    output_path: Path, source: tuple[str, str, str], history: list | tuple
) -> dict[str, str]:
    compared = 0
    candidates = 0
    uncertain: str | None = "capped" if len(history) > MAX_HISTORY_ITEMS else None
    state = "no_comparable"
    for record in history[:MAX_HISTORY_ITEMS]:
        eligibility = _namespace_peer_eligibility(record, source)
        if eligibility != "candidate":
            if eligibility == "unknown":
                uncertain = uncertain or "unknown"
            continue
        candidates += 1
        if candidates > _NAMESPACE_PEER_LIMIT:
            uncertain = "capped"
            break
        result = _compare_namespace_peer(output_path, record)
        if result not in {"distinct", "shared_directory", "shared_artifact"}:
            uncertain = uncertain or result
            continue
        compared += 1
        state = result
        if result != "distinct":
            # A positively observed shared identity remains useful even if some
            # other rows were unavailable or the history scan was capped.
            uncertain = None
            break
    return {
        "peer_namespace_state": uncertain or state,
        "peer_comparison_count": str(compared),
    }


def observed_output_namespace(
    output_path: Path, info: Any = None, history: Any = None
) -> dict[str, str]:
    """Observation only: a malformed row or filesystem race never owns an export."""
    facts = {"namespace_scan_state": "unknown", "peer_namespace_state": "unknown"}
    try:
        facts.update(_observed_namespace_files(output_path))
    except Exception:  # noqa: BLE001, S110  # nosec B110 - optional observation must not control committed media
        pass
    try:
        facts.update(_observed_namespace_peers(output_path, info, history))
    except Exception:  # noqa: BLE001, S110  # nosec B110 - legacy/mutating history cannot break an export
        pass
    return facts


def pending_history_path(path: Path) -> Path:
    """Private recovery journal owned by the same history persistence boundary."""
    return path.with_name(f".{path.name}.pending")


def _read_pending_history(path: Path) -> list[dict[str, Any]]:
    payload = _read_history_document(pending_history_path(path), document="pending")
    if payload is _HISTORY_ABSENT:
        return []
    try:
        if not isinstance(payload, dict):
            raise TypeError("Invalid pending history structure")
        if payload.get("schema_version") != 1:
            raise HistoryError(
                "Unsupported pending history schema",
                document="pending",
                phase="validate",
                cause="unsupported_schema",
            )
        operations = payload["operations"]
        if not isinstance(operations, list):
            raise TypeError("Invalid pending history operations")
        if len(operations) > MAX_HISTORY_ITEMS:
            raise HistoryError(
                "Too many pending history operations",
                document="pending",
                phase="validate",
                cause="limit_exceeded",
            )
        for operation in operations:
            if not isinstance(operation, dict) or operation.get("kind") not in {
                "record",
                "activity",
            }:
                raise ValueError("Invalid pending history operation")
            if operation["kind"] == "record":
                record = operation.get("record")
                if not isinstance(record, dict) or history_output_dir(record) is None:
                    raise ValueError("Invalid pending history record")
            elif (
                not isinstance(operation.get("owners"), list)
                or len(operation["owners"]) > MAX_HISTORY_ITEMS
                or not all(
                    isinstance(owner, str) and len(owner) <= 16384
                    for owner in operation["owners"]
                )
                or not isinstance(operation.get("activity"), list)
                or not isinstance(operation.get("run_id", ""), str)
                or len(operation.get("run_id", "")) > 512
            ):
                raise ValueError("Invalid pending activity update")
        return operations
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as exc:
        raise HistoryError(
            "VODForge could not recover pending history updates.",
            document="pending",
            phase="validate",
            cause="invalid_structure",
        ) from exc


def recover_pending_history(
    path: Path, current: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    """Merge durable deltas with actual history, never an old whole-file snapshot.

    Replay is idempotent across a crash after save but before journal retirement.
    Activity deltas follow a relink's recorded lineage without replacing its path.
    No media filesystem observations or media writes occur here.
    """
    operations = _read_pending_history(path)
    if not operations:
        return current, 0
    result = [dict(record) for record in current]
    for operation in operations:
        if operation["kind"] == "record":
            from .archive_file_operations import reconcile_file_record_delta

            try:
                record = reconcile_file_record_delta(
                    operation["record"], result, path.parent / "file-operations"
                )
            except (OSError, ValueError) as exc:
                raise HistoryError(
                    "File recovery needs attention before pending updates.",
                    document="pending",
                    phase="read",
                ) from exc
            if record is None:
                continue
            result = upsert_history(
                result,
                record,
                record["vodforge_output_dir"],
                recorded_at=record.get("vodforge_recorded_at"),
                replace_missing_media=False,
            )
        else:
            owners = set(operation["owners"])
            run_id = operation.get("run_id", "")
            # Include only records durably accepted in this same journal. A
            # matching run alone cannot claim unrelated existing export variants.
            if run_id:
                owners.update(
                    history_archive_owner(pending["record"])
                    for pending in operations
                    if pending["kind"] == "record"
                    and pending["record"].get("vodforge_run_id") == run_id
                )
            owner_keys = history_activity_owner_keys(owners)
            result = [
                {
                    **record,
                    "vodforge_run_activity": sanitize_run_activity(
                        operation["activity"]
                    ),
                }
                if (
                    history_archive_owner(record) in owner_keys
                    and (
                        not run_id
                        or not record.get("vodforge_run_id")
                        or record.get("vodforge_run_id") == run_id
                    )
                )
                else record
                for record in result
            ]
    save_history(path, result)
    try:
        pending_history_path(path).unlink()
    except OSError as exc:
        # Fail closed before accepting further history edits. Retaining this
        # idempotent journal permits a retry without losing either update.
        raise HistoryError(
            "Pending history was saved but recovery cleanup failed.",
            document="pending",
            phase="retire",
        ) from exc
    return result, len(operations)


def load_history(
    path: Path,
    *,
    on_recovered: Callable[[int], None] | None = None,
    on_repaired: Callable[[HistoryRepair, HistoryError], None] | None = None,
) -> list[dict[str, Any]]:
    try:
        records = _load_history_records(path)
    except HistoryError as error:
        # Only a caller that can tell the user about it may repair the file.
        if on_repaired is None or error.cause not in _REPAIRABLE_CAUSES:
            raise
        repair = _repair_history(path, error)
        records = _load_history_records(path)
        if repair is not None:
            on_repaired(repair, error)
    try:
        pending_file_work = file_operations_pending(path)
    except (OSError, ValueError) as exc:
        raise HistoryError(
            "File recovery needs attention before Library changes.",
            document="main",
            phase="read",
        ) from exc
    # Browsing/playback can use the actual committed ledger while recovery is
    # pending. Durable incoming deltas remain staged until file work is settled.
    if pending_file_work:
        return records
    try:
        pending_history_path(path).stat()
    except FileNotFoundError:
        return records
    except OSError as exc:
        raise HistoryError(
            "VODForge could not read pending history.", document="pending", phase="read"
        ) from exc
    with _locked_history(path):
        # Another window may have updated the Library or replayed this journal
        # between the initial read and acquiring the document lock.
        records = _load_history_records(path)
        if file_operations_pending(path):
            return records
        records, count = recover_pending_history(path, records)
    if count and on_recovered is not None:
        try:
            on_recovered(count)
        except Exception:  # noqa: BLE001, S110  # nosec B110 - optional observation cannot prevent durable recovery
            pass
    return records
