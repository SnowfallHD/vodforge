from __future__ import annotations

import json
import math
import os
import threading
import urllib.parse
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .audio_tracks import validate_audio_track
from .caption_languages import translated_subtitle_language
from .download_error_presentation import saved_retry_hint
from .forge_activity import terminal_activity_evidence
from .history import (
    application_data_dir,
    sanitize_durable_text,
    sanitize_durable_thumbnail_record,
    sanitize_durable_url,
    sanitize_run_activity,
)
from .models import (
    DownloadJob,
    DownloadOutcome,
    ExportMode,
    ManualAudioCodec,
    ManualExportSettings,
    Mp3ExportSettings,
    OutputType,
)
from .playlist_selection import PlaylistSelection, youtube_link
from .private_files import write_private_bytes
from .process_lifecycle import (
    ProcessOwnershipError,
    process_birth_time,
    process_command,
    terminate_recorded_children,
)
from .safe_output import (
    UnsafeOutputPathError,
    cleanup_abandoned_staging_transactions,
    discard_unfinished_copy,
)

RUN_STATE_SCHEMA_VERSION = 2
MAX_RUN_STATE_BYTES = 2 * 1024 * 1024
INTERRUPTED_FAILURE_MESSAGE = (
    "VODForge closed before this run finished. Review the run in Issues & Recovery."
)
PERSISTED_TERMINAL_STATUSES = frozenset(
    {"Failed", "Stopped", "Skipped", "Paused", "Partial"}
)


class RunStateError(RuntimeError):
    """Raised when durable active-run ownership cannot be maintained safely."""

    def __init__(
        self,
        message: str,
        *,
        cause: str = "invalid_record",
        stage: str = "journal_validation",
        attempt_key: str | None = None,
    ) -> None:
        super().__init__(message)
        self.cause = cause
        self.stage = stage
        self.attempt_key = attempt_key


class RunRecoveryBlocked(RunStateError):
    """New work was refused because startup recovery could not finish."""


def _recovery_guidance(cause: str) -> str:
    if cause == "live_owner":
        return (
            "Another process may still own a previous download. Close other "
            "VODForge windows, then reopen VODForge and try again."
        )
    if cause in {"read_failed", "write_failed"}:
        return (
            "VODForge cannot read or save its download recovery data. Check "
            "available disk space and access to the app data folder, then reopen VODForge."
        )
    return (
        "VODForge could not safely restore a previous download. Open Help → "
        "Support to report the problem. You can include diagnostics there."
    )


def run_admission_failure_message(
    error: RunStateError, *, history_recovery_required: bool = False
) -> str:
    """Explain the admission refusal using only its known cause."""
    if history_recovery_required:
        return (
            "Library recovery must finish before new downloads. "
            "Restore compatible Library data and its pending updates from a backup, "
            "then restart VODForge. The existing files were left untouched. "
            "No download was started."
        )
    if isinstance(error, RunRecoveryBlocked):
        return _recovery_guidance(error.cause) + " No download was started."
    if error.cause == "missing_retry_url":
        return (
            "VODForge could not save this source link. Paste a valid web link "
            "and try again. No download was started."
        )
    if error.cause == "protected_output":
        return (
            "That output location is protected by an interrupted run. "
            "Choose a different output folder, or review the run in Issues & Recovery. "
            "Protected partial files were left untouched. No download was started."
        )
    return (
        "VODForge could not save the recovery data needed to start this download. "
        "Check available disk space and app data folder access, then try again. "
        "No download was started."
    )


def run_state_file_path(**kwargs: Any) -> Path:
    return application_data_dir(**kwargs) / "active-run.json"


def _safe_preview(info: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(info, Mapping):
        return {}
    result: dict[str, Any] = {}
    for key in (
        "id",
        "title",
        "uploader",
        "channel",
        "description",
        "playlist_title",
        "playlist_id",
        "playlist_uploader",
    ):
        value = sanitize_durable_text(info.get(key))[:20_000]
        if value:
            result[key] = value
    duration = info.get("duration")
    if (
        isinstance(duration, (int, float))
        and not isinstance(duration, bool)
        and 0 <= float(duration) < 10**9
    ):
        result["duration"] = duration
    playlist_index = info.get("playlist_index")
    if type(playlist_index) is int and 1 <= playlist_index <= 1_000_000:
        result["playlist_index"] = playlist_index
    tags = info.get("tags")
    if isinstance(tags, list):
        result["tags"] = [
            sanitize_durable_text(value)[:500]
            for value in tags[:500]
            if sanitize_durable_text(value).strip()
        ]
    thumbnail = sanitize_durable_url(
        info.get("thumbnail"), preserve_youtube_context=False
    )
    if thumbnail:
        result["thumbnail"] = thumbnail
    best_thumbnail = sanitize_durable_thumbnail_record(info.get("best_thumbnail"))
    if best_thumbnail:
        result["best_thumbnail"] = best_thumbnail
    if info.get("vodforge_issue_retry") is True:
        result["vodforge_issue_retry"] = True
    result["vodforge_output_type"] = str(
        info.get("vodforge_output_type") or OutputType.MP4.value
    )
    return result


def _required_int(values: Mapping[str, Any], key: str) -> int:
    value = values.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise TypeError(f"invalid {key}")
    return int(value)


def _required_bool(values: Mapping[str, Any], key: str) -> bool:
    value = values.get(key)
    if not isinstance(value, bool):
        raise TypeError(f"invalid {key}")
    return value


RETRY_SOURCE_STATES = frozenset(
    {
        "retained",
        "sanitized",
        "missing_original",
        "unsupported_scheme",
        "invalid_source",
        "legacy_unknown",
    }
)


def retry_source_state(value: Any) -> str:
    """Explain durable source handling without retaining rejected input."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return "missing_original"
    text = str(value).strip()
    safe = sanitize_durable_url(value, preserve_youtube_context=True)
    if safe:
        return "retained" if safe == text else "sanitized"
    try:
        scheme = urllib.parse.urlsplit(text).scheme.casefold()
    except ValueError:
        return "invalid_source"
    if scheme and scheme not in {"http", "https"}:
        return "unsupported_scheme"
    return "invalid_source"


def saved_retry_source_state(payload: Mapping[str, Any]) -> str:
    """Older records cannot establish why a source was absent."""
    value = payload.get("retry_source_state")
    return (
        value
        if isinstance(value, str) and value in RETRY_SOURCE_STATES
        else "legacy_unknown"
    )


def serialize_download_job(job: DownloadJob) -> dict[str, Any]:
    """Persist retry authority without cookie files, browser profiles, or secrets."""

    safe_url = sanitize_durable_url(job.url, preserve_youtube_context=True)
    safe_urls = [
        safe
        for value in (job.urls or [job.url])
        if (safe := sanitize_durable_url(value, preserve_youtube_context=True))
    ]
    return {
        "url": safe_url or "",
        "urls": safe_urls,
        **(
            {"playlist_selection": asdict(job.playlist_selection)}
            if job.playlist_selection
            else {}
        ),
        "retry_source_state": retry_source_state(job.url),
        "retry_source_states": [
            retry_source_state(value) for value in (job.urls or [job.url])
        ],
        "output_dir": str(job.output_dir),
        "output_type": job.output_type.value,
        "quality_label": job.quality_label,
        "export_mode": job.export_mode.value,
        "manual_settings": {
            "video_bitrate_kbps": job.manual_settings.video_bitrate_kbps,
            "audio_bitrate_kbps": job.manual_settings.audio_bitrate_kbps,
            "audio_sample_rate": job.manual_settings.audio_sample_rate,
            "audio_channels": job.manual_settings.audio_channels,
            "audio_codec": job.manual_settings.audio_codec.value,
            "x264_preset": job.manual_settings.x264_preset,
            "video_crf": job.manual_settings.video_crf,
        },
        "mp3_settings": {
            "bitrate_kbps": job.mp3_settings.bitrate_kbps,
            "sample_rate": job.mp3_settings.sample_rate,
            "channels": job.mp3_settings.channels,
            "embed_metadata": job.mp3_settings.embed_metadata,
            "embed_cover_art": job.mp3_settings.embed_cover_art,
            "custom_cover_art_path": (
                str(job.mp3_settings.custom_cover_art_path)
                if job.mp3_settings.custom_cover_art_path is not None
                else None
            ),
        },
        "single_video_only": job.single_video_only,
        **(
            {"audio_track": validate_audio_track(job.audio_track)}
            if job.audio_track
            else {}
        ),
        "use_nvenc": job.use_nvenc,
        "embed_thumbnail": job.embed_thumbnail,
        "write_thumbnail": job.write_thumbnail,
        "embed_metadata": job.embed_metadata,
        "write_info_json": job.write_info_json,
        "include_captions": job.include_captions,
        "translated_subtitle_language": job.translated_subtitle_language
        if job.include_captions
        else None,
        "tags": [sanitize_durable_text(value)[:500] for value in job.tags[:500]],
        "batch_mode": job.batch_mode,
        "completed_batch_items": job.completed_batch_items,
        "batch_outcome": asdict(job.batch_outcome),
        "batch_list_path": job.batch_list_path,
        "preview_info": _safe_preview(job.preview_info),
        "exact_item_retry": job.exact_item_retry,
        "run_id": job.run_id,
        "origin_run_id": job.origin_run_id,
        "recovery_reason": job.recovery_reason,
        "execution_run_id": job.execution_run_id,
        "retry_of_run_id": job.retry_of_run_id,
        **(
            {"list_origin_run_id": job.list_origin_run_id}
            if job.list_origin_run_id
            else {}
        ),
        "annotation_source_owner": (job.annotation_source_owner or "").strip()[:512]
        or None,
    }


def _saved_batch_outcome(value: Any) -> DownloadOutcome:
    if not isinstance(value, dict):
        raise RunStateError("The saved batch outcome is invalid.")
    counts = {}
    for name in (
        "success_count",
        "failure_count",
        "skipped_count",
        "sidecar_failure_count",
    ):
        count = value.get(name, 0)
        if type(count) is not int or not 0 <= count <= 1_000_000:
            raise RunStateError("The saved batch outcome count is invalid.")
        counts[name] = count
    return DownloadOutcome(**counts)


def deserialize_download_job(
    payload: Mapping[str, Any], *, allow_missing_retry_url: bool = False
) -> DownloadJob:
    try:
        manual = payload.get("manual_settings")
        mp3 = payload.get("mp3_settings")
        if not isinstance(manual, Mapping) or not isinstance(mp3, Mapping):
            raise TypeError("missing export settings")
        url = sanitize_durable_url(payload.get("url"), preserve_youtube_context=True)
        if not url and not allow_missing_retry_url:
            raise RunStateError(
                "The interrupted run record is invalid: missing safe retry URL",
                cause="missing_retry_url",
            )
        url = url or ""
        output_dir_value = payload.get("output_dir")
        if not isinstance(output_dir_value, str) or not output_dir_value.strip():
            raise ValueError("invalid output directory")
        output_dir = Path(output_dir_value).expanduser()
        if "\x00" in str(output_dir):
            raise ValueError("invalid output directory")
        job = DownloadJob(
            url=url,
            urls=[
                safe
                for value in payload.get("urls", [])
                if (safe := sanitize_durable_url(value, preserve_youtube_context=True))
            ]
            or ([url] if url else []),
            output_dir=output_dir,
            output_type=OutputType(str(payload.get("output_type"))),
            quality_label=str(payload.get("quality_label") or "1080p Full HD"),
            export_mode=ExportMode(str(payload.get("export_mode"))),
            manual_settings=ManualExportSettings(
                video_bitrate_kbps=_required_int(manual, "video_bitrate_kbps"),
                audio_bitrate_kbps=_required_int(manual, "audio_bitrate_kbps"),
                audio_sample_rate=str(manual.get("audio_sample_rate")),
                audio_channels=str(manual.get("audio_channels")),
                audio_codec=ManualAudioCodec(str(manual.get("audio_codec"))),
                x264_preset=str(manual.get("x264_preset")),
                video_crf=_required_int(manual, "video_crf")
                if manual.get("video_crf") is not None
                else None,
            ),
            mp3_settings=Mp3ExportSettings(
                bitrate_kbps=_required_int(mp3, "bitrate_kbps"),
                sample_rate=(
                    str(mp3["sample_rate"]) if mp3.get("sample_rate") else None
                ),
                channels=str(mp3["channels"]) if mp3.get("channels") else None,
                embed_metadata=_required_bool(mp3, "embed_metadata"),
                embed_cover_art=_required_bool(mp3, "embed_cover_art"),
                custom_cover_art_path=(
                    Path(str(mp3["custom_cover_art_path"])).expanduser()
                    if mp3.get("custom_cover_art_path")
                    and "\x00" not in str(mp3["custom_cover_art_path"])
                    and len(str(mp3["custom_cover_art_path"])) <= 4096
                    else None
                ),
            ),
            playlist_selection=PlaylistSelection.from_record(
                payload["playlist_selection"], str(payload.get("url") or "")
            )
            if "playlist_selection" in payload
            else None,
            single_video_only=_required_bool(payload, "single_video_only"),
            audio_track=validate_audio_track(payload.get("audio_track", "")),
            use_nvenc=_required_bool(payload, "use_nvenc"),
            embed_thumbnail=_required_bool(payload, "embed_thumbnail"),
            write_thumbnail=_required_bool(payload, "write_thumbnail"),
            embed_metadata=_required_bool(payload, "embed_metadata"),
            write_info_json=_required_bool(payload, "write_info_json"),
            include_captions=_required_bool(payload, "include_captions")
            if "include_captions" in payload
            else True,
            translated_subtitle_language=translated_subtitle_language(
                payload.get("translated_subtitle_language")
            )
            if payload.get("include_captions", True) is True
            else None,
            tags=[str(value)[:500] for value in payload.get("tags", [])[:500]],
            batch_mode=_required_bool(payload, "batch_mode"),
            completed_batch_items=payload.get("completed_batch_items", 0),
            batch_outcome=_saved_batch_outcome(payload.get("batch_outcome", {})),
            batch_list_path=str(payload.get("batch_list_path") or "")[:4096],
            preview_info=_safe_preview(payload.get("preview_info")),
            exact_item_retry=_required_bool(payload, "exact_item_retry")
            if "exact_item_retry" in payload
            else False,
            run_id=str(payload.get("run_id") or "")[:128],
            execution_run_id=str(payload.get("execution_run_id") or "")[:128] or None,
            retry_of_run_id=str(payload.get("retry_of_run_id") or "")[:128] or None,
            list_origin_run_id=str(payload.get("list_origin_run_id") or "")[:128]
            or None,
            annotation_source_owner=(
                str(payload.get("annotation_source_owner") or "").strip()[:512] or None
            ),
            recovery_reason="missing_media"
            if payload.get("recovery_reason") == "missing_media"
            else None,
            origin_run_id=(
                str(payload.get("origin_run_id") or "").strip()[:128] or None
            ),
        )
    except (TypeError, ValueError) as exc:
        raise RunStateError(f"The interrupted run record is invalid: {exc}") from exc
    if type(
        job.completed_batch_items
    ) is not int or not 0 <= job.completed_batch_items <= len(job.urls):
        raise RunStateError("The batch checkpoint is outside the saved URL list.")
    if job.audio_track and (
        not job.single_video_only
        or job.batch_mode
        or job.urls != [job.url]
        or len(youtube_link(job.url).video) != 11
    ):
        raise RunStateError(
            "The selected audio track requires its original video link."
        )
    if job.playlist_selection is not None and (
        job.single_video_only
        or job.batch_mode
        or job.exact_item_retry
        or job.urls != [job.url]
    ):
        raise RunStateError("The selected playlist has ambiguous sources.")
    if not job.run_id:
        raise RunStateError("The interrupted run record has no run identity.")
    return job


def _terminal_activity(activity_lines: list[str] | None, message: str) -> list[str]:
    """Keep reached steps and the latest bounded cause with the terminal summary."""
    lines = list(activity_lines or [])
    details = [
        line
        for line in lines
        if line.startswith(("Failure category:", "Failure details:"))
    ]
    evidence = terminal_activity_evidence(lines)
    if details:
        evidence.append(details[-1].removesuffix("\nNext step: " + message))
    return sanitize_run_activity(evidence + [message])


def _serialize_executable_job(job: DownloadJob) -> dict[str, Any]:
    payload = serialize_download_job(job)
    original_sources = job.urls or [job.url]
    if not payload["url"] or len(payload["urls"]) != len(original_sources):
        raise RunStateError(
            "The source link cannot be saved safely for this download. Paste a valid web link.",
            cause="missing_retry_url",
            stage="journal_validation",
            attempt_key=job.run_id,
        )
    # Admission and the next cold reader share a class contract; terminal/history
    # serialization deliberately remains tolerant for old nonretryable attempts.
    deserialize_download_job(payload)
    return payload


def _encode_run_state(payload: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(
            {**payload, "schema_version": RUN_STATE_SCHEMA_VERSION},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")


# Dropped oldest first, in this order. A "Partial" run saved its files; its
# record only offers to finish what is missing, so it outlives plain failures.
_TRIM_ORDER = (frozenset({"Failed", "Stopped", "Skipped"}), frozenset({"Partial"}))


def _finished_run(
    record: Any, statuses: frozenset[str] = _TRIM_ORDER[0] | _TRIM_ORDER[1]
) -> bool:
    """A finished run kept only so it can be retried; it holds no partial files."""
    return (
        isinstance(record, dict)
        and not record.get("ownership")
        and not record.get("superseded_by")
        and record.get("terminal_status") in statuses
    )


def _fit_run_state(payload: Mapping[str, Any]) -> tuple[bytes, bool]:
    """Keep many finished runs from blocking every later download.

    Bulky text goes first, then the oldest failed items, then the oldest runs
    that completed with issues. The active run, queue,
    paused downloads and anything holding partial files are never dropped.
    Also reports whether the saved failed items differ from the given ones.
    """
    encoded = _encode_run_state(payload)
    records = payload.get("recovered_failures")
    if len(encoded) <= MAX_RUN_STATE_BYTES or not isinstance(records, list):
        return encoded, False
    trimmed = []
    for record in records:
        if _finished_run(record) and isinstance(record.get("job"), dict):
            job = dict(record["job"])
            if isinstance(job.get("preview_info"), dict):
                job["preview_info"] = {
                    key: value
                    for key, value in job["preview_info"].items()
                    if key not in {"description", "tags"}
                }
            record = {**record, "job": job}
        trimmed.append(record)
    # Leave room for the next run instead of trimming again on every write. When
    # protected work alone is past that point, aim for the limit instead, so the
    # newest finished runs stay listed rather than every one being dropped.
    target = MAX_RUN_STATE_BYTES * 9 // 10
    protected = [record for record in trimmed if not _finished_run(record)]
    if len(_encode_run_state({**payload, "recovered_failures": protected})) > target:
        target = MAX_RUN_STATE_BYTES
    encoded = _encode_run_state({**payload, "recovered_failures": trimmed})
    for statuses in _TRIM_ORDER:
        while len(encoded) > target:
            excess = len(encoded) - target
            kept = []
            for record in trimmed:
                if excess > 0 and _finished_run(record, statuses):
                    excess -= len(_encode_run_state(record))
                else:
                    kept.append(record)
            if len(kept) == len(trimmed):
                break
            trimmed = kept
            encoded = _encode_run_state({**payload, "recovered_failures": trimmed})
    return encoded, True


class ActiveRunStore:
    """One sequential-run journal shared by UI, staging, and child ownership."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._preparation_done = False
        self._failures_stale = False

    def _read_unlocked(self) -> dict[str, Any] | None:
        try:
            if not self.path.exists():
                return None
            if self.path.stat().st_size > MAX_RUN_STATE_BYTES:
                raise RunStateError(
                    "The active-run record is unexpectedly large.",
                    cause="size_limit",
                    stage="journal_read",
                )
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise RunStateError(
                f"The active-run record could not be loaded: {exc}",
                cause="malformed_json"
                if isinstance(exc, json.JSONDecodeError)
                else "invalid_encoding"
                if isinstance(exc, UnicodeError)
                else "read_failed",
                stage="journal_read",
            ) from exc
        if not isinstance(payload, dict) or payload.get("schema_version") not in {
            1,
            RUN_STATE_SCHEMA_VERSION,
        }:
            raise RunStateError(
                "The active-run record has an unsupported schema.",
                cause="unsupported_schema",
            )
        return payload

    def load(self) -> dict[str, Any] | None:
        with self._lock:
            return self._read_unlocked()

    def _write_unlocked(self, payload: Mapping[str, Any]) -> None:
        encoded, trimmed = _fit_run_state(payload)
        if len(encoded) > MAX_RUN_STATE_BYTES:
            raise RunStateError(
                "The active-run record exceeds the safe size limit.",
                cause="size_limit",
                stage="journal_write",
            )
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            write_private_bytes(self.path, encoded)
        except OSError as exc:
            raise RunStateError(
                f"The active-run record could not be saved: {exc}",
                cause="write_failed",
                stage="journal_write",
            ) from exc
        self._failures_stale = self._failures_stale or trimmed

    def mark_failures_stale(self) -> None:
        """A save succeeded but reading it back did not; try again later."""
        with self._lock:
            self._failures_stale = True

    def reload_trimmed_failures(self) -> list[DownloadJob] | None:
        """The saved failed items, when a list loaded earlier may not match them.

        Any save can drop or shorten some, including one made by a worker.
        A failed read leaves the reload due; None means nothing changed.
        """
        with self._lock:
            if not self._failures_stale:
                return None
            jobs = self.load_terminal_jobs()
            self._failures_stale = False
            return jobs

    def _unlink_unlocked(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError as exc:
            raise RunStateError(
                f"The active-run record could not be removed: {exc}"
            ) from exc

    @staticmethod
    def _queued_records(payload: Mapping[str, Any] | None) -> list[dict[str, Any]]:
        if payload is None:
            return []
        records = payload.get("queued_jobs", [])
        if not isinstance(records, list) or not all(
            isinstance(record, dict) for record in records
        ):
            raise RunStateError("The queued-run records are invalid.")
        run_ids: set[str] = set()
        result: list[dict[str, Any]] = []
        for record in records:
            run_id = str(record.get("run_id") or "")
            if not run_id:
                raise RunStateError("A queued-run record has no run identity.")
            if run_id in run_ids:
                raise RunStateError("The queued-run records contain a duplicate run.")
            run_ids.add(run_id)
            result.append(dict(record))
        return result

    def recovery_records(self) -> list[dict[str, Any]]:
        """Retained resource owners survive independently of the admitted slot."""
        with self._lock:
            records = [
                r
                for r in self._failure_records(self._read_unlocked())
                if isinstance(r.get("ownership"), dict)
            ]
            for record in records:
                if record.get("recovery_state") not in {
                    "pending",
                    "attempting",
                    "failed",
                    "cancelled",
                    "ready",
                }:
                    raise RunStateError("The resource recovery state is invalid.")
            return records

    def assert_output_available(self, destination: Path) -> None:
        selected = Path(os.path.abspath(destination)).resolve(strict=False)
        for record in self.recovery_records():
            for value in record["ownership"].get("staging_dirs", []):
                protected = Path(value)
                if selected == protected.parent or selected.is_relative_to(
                    protected.parent
                ):
                    raise RunStateError(
                        "This destination is protected by an interrupted run.",
                        cause="protected_output",
                        stage="admission",
                    )

    def prepare_recovery(self) -> tuple[list[DownloadJob], list[DownloadJob]]:
        """Atomically detach once; a crash during an attempt requires explicit Retry."""
        with self._lock:
            if self._preparation_done:
                return self.load_terminal_jobs(), self.load_queued_jobs()
            payload = self._read_unlocked()
            if payload is None:
                self._preparation_done = True
                return [], []
            if payload.get("state") not in {"active", "failed", "idle"}:
                raise RunStateError("The active-run record has an unknown state.")
            original = payload
            payload = dict(original)
            failures = self._failure_records(payload)
            for row in failures:
                if row.get("recovery_state") == "attempting" or row.get(
                    "recovery_inflight"
                ):
                    if row.get("recovery_state") == "cancelled":
                        row["recovery_inflight"] = False
                        continue
                    row.update(
                        recovery_inflight=False,
                        recovery_state="failed",
                        terminal_status="Failed",
                        terminal_message="Recovery was interrupted. Partial files are preserved. Retry recovery in Issues & Recovery.",
                    )
            if payload.get("state") == "active":
                raw = payload.get("job")
                if not isinstance(raw, dict):
                    raise RunStateError("The active-run record has no job.")
                job = deserialize_download_job(raw, allow_missing_retry_url=True)
                paths = payload.get("staging_dirs", [])
                _recovery_staging_paths(job, paths)
                failures.append(
                    {
                        "job": dict(raw),
                        "ownership": {
                            "owner_pid": payload.get("owner_pid"),
                            "owner_birth": payload.get("owner_birth"),
                            "execution_token": payload.get("execution_token"),
                            "children": payload.get("children", []),
                            "staging_dirs": paths,
                        },
                        "recovery_state": "pending",
                        "terminal_status": "Paused",
                        "terminal_message": "Waiting for startup recovery. Partial files are preserved.",
                    }
                )
                payload = {
                    "schema_version": RUN_STATE_SCHEMA_VERSION,
                    "state": "idle",
                    "queue_waiting_for_recovery": payload.get(
                        "queue_waiting_for_recovery", False
                    ),
                }
            waiting = payload.get("queue_waiting_for_recovery") is True
            queued: list[DownloadJob] = []
            retained: list[dict[str, Any]] = []
            try:
                for record in self._queued_records(original):
                    job = deserialize_download_job(record, allow_missing_retry_url=True)
                    if job.url and waiting:
                        queued.append(job)
                        retained.append(record)
                    elif job.url:
                        failures.append(
                            {
                                "job": record,
                                "terminal_status": "Paused",
                                "terminal_message": "Paused while VODForge was closed. Resume when ready.",
                            }
                        )
                    else:
                        failures.append(
                            {
                                "job": record,
                                "terminal_status": "Failed",
                                "terminal_message": "The queued download has no saved source link. Paste the link to start it again.",
                            }
                        )
            except RunStateError as exc:
                raise RunStateError(
                    "The saved download queue could not be restored.",
                    cause=exc.cause,
                    stage="queue_loading",
                ) from exc
            payload["queued_jobs"] = retained
            payload["recovered_failures"] = failures
            terminal = self._terminal_jobs(self._failure_records(payload))
            if payload != original:
                self._write_unlocked(payload)
                trimmed = self.reload_trimmed_failures()
                if trimmed is not None:
                    terminal = trimmed
            self._preparation_done = True
            return terminal, queued

    def pending_recovery_jobs(self) -> list[DownloadJob]:
        ids = {
            r["job"]["run_id"]
            for r in self.recovery_records()
            if r["recovery_state"] == "pending"
        }
        return [job for job in self.load_terminal_jobs() if job.run_id in ids]

    def _change_recovery(
        self,
        run_id: str,
        update: Mapping[str, Any],
        *,
        expected: str | None = None,
        token: str | None = None,
        children_settled: bool = False,
    ) -> bool:
        with self._lock:
            payload = self._read_unlocked()
            if payload is None:
                return False
            rows = self._failure_records(payload)
            matches = [
                r
                for r in rows
                if r["job"].get("run_id") == run_id and r.get("ownership")
            ]
            if len(matches) != 1:
                return False
            row = matches[0]
            if expected is not None and row.get("recovery_state") != expected:
                return False
            if token is not None and row.get("recovery_token") != token:
                return False
            row.update(update)
            if children_settled:
                row["ownership"] = {**row["ownership"], "children": []}
            payload["recovered_failures"] = rows
            self._write_unlocked(payload)
            return True

    def claim_recovery(self, run_id: str) -> str:
        token = uuid.uuid4().hex
        if not self._change_recovery(
            run_id,
            {
                "recovery_state": "attempting",
                "recovery_token": token,
                "recovery_inflight": True,
                "recovery_owner_pid": os.getpid(),
                "recovery_owner_birth": process_birth_time(os.getpid()),
                "terminal_message": "Recovering interrupted download; partial files preserved.",
            },
            expected="pending",
        ):
            raise RunStateError("Recovery is no longer waiting.")
        return token

    def finish_recovery(
        self, run_id: str, state: str, message: str, *, token: str | None = None
    ) -> bool:
        if state not in {"ready", "failed"}:
            raise RunStateError("Invalid recovery result.")
        return self._change_recovery(
            run_id,
            {
                "recovery_state": state,
                "recovery_inflight": False,
                "terminal_status": "Paused" if state == "ready" else "Failed",
                "terminal_message": message,
            },
            expected="attempting",
            token=token,
            # "ready" follows a recovery that stopped or proved gone every
            # recorded child; keeping them listed would block Resume and Remove.
            children_settled=state == "ready",
        )

    def release_recovery_claim(self, run_id: str, token: str) -> bool:
        return self._change_recovery(run_id, {"recovery_inflight": False}, token=token)

    def cancel_recovery(self, run_id: str) -> bool:
        return self._change_recovery(
            run_id,
            {
                "recovery_state": "cancelled",
                "terminal_status": "Stopped",
                "terminal_message": "Recovery cancelled. Partial files and uncertain process ownership are preserved in Issues & Recovery.",
            },
        )

    def retry_recovery(self, run_id: str) -> None:
        row = next(
            (r for r in self.recovery_records() if r["job"]["run_id"] == run_id), None
        )
        if (
            row is None
            or row.get("recovery_inflight")
            or row["recovery_state"] in {"pending", "attempting"}
        ):
            raise RunStateError("Recovery is already pending or unavailable.")
        if not self._change_recovery(
            run_id,
            {
                "recovery_state": "pending",
                "terminal_status": "Paused",
                "terminal_message": "Waiting to retry resource recovery; partial files preserved.",
            },
        ):
            raise RunStateError("Recovery is no longer available.")

    def begin(
        self,
        job: DownloadJob,
        queued_jobs: Sequence[DownloadJob] = (),
        *,
        superseded_run_id: str | None = None,
    ) -> None:
        with self._lock:
            existing = self._read_unlocked()
            if existing and existing.get("state") == "active":
                raise RunStateError("An active execution still owns this slot.")
            if any(
                r.get("recovery_state") in {"pending", "attempting"}
                or r.get("recovery_inflight")
                for r in self.recovery_records()
            ):
                raise RunStateError(
                    "Resource recovery must settle before admitting an active execution."
                )
            self.assert_output_available(job.output_dir)
            if any(
                row["job"]["run_id"] == job.run_id for row in self.recovery_records()
            ):
                raise RunStateError("A preserved recovery owns this run identity.")
            failures = self._failure_records(existing)
            if superseded_run_id:
                failures = self._supersede(failures, superseded_run_id, job.run_id)
            self._write_unlocked(
                {
                    "schema_version": RUN_STATE_SCHEMA_VERSION,
                    "state": "active",
                    "owner_pid": os.getpid(),
                    "owner_birth": process_birth_time(os.getpid()),
                    "execution_token": uuid.uuid4().hex,
                    "job": _serialize_executable_job(job),
                    "staging_dirs": [],
                    "children": [],
                    "recovered_failures": failures,
                    "queued_jobs": [
                        _serialize_executable_job(queued_job)
                        for queued_job in queued_jobs
                    ],
                }
            )

    def replace_queue(
        self,
        jobs: Sequence[DownloadJob],
        *,
        superseded_run_id: str | None = None,
        successor_run_id: str | None = None,
    ) -> bool:
        """Replace the queue and report whether a removed retry returned to Paused."""

        with self._lock:
            payload = self._read_unlocked()
            failures = self._failure_records(payload)
            if superseded_run_id:
                failures = self._supersede(
                    failures, superseded_run_id, successor_run_id
                )
            queued_ids = {job.run_id for job in jobs}
            parked = False
            for previous in self._queued_records(payload):
                run_id = previous["run_id"]
                if (
                    run_id in queued_ids
                    or self._removal_resources(failures, run_id)[0] == "none"
                ):
                    continue
                # Starting a queued job uses begin(). Here it was only unscheduled.
                # Keep its existing settings and partial-file lineage in the same write.
                message = "Removed from the queue. Resume to continue the unfinished download."
                failures.append(
                    {
                        "job": previous,
                        "terminal_status": "Paused",
                        "terminal_message": message,
                    }
                )
                parked = True
            if payload is None:
                payload = {
                    "schema_version": RUN_STATE_SCHEMA_VERSION,
                    "state": "idle",
                }
            payload["queued_jobs"] = [_serialize_executable_job(job) for job in jobs]
            if any(
                r.get("recovery_state") in {"pending", "attempting"} for r in failures
            ):
                payload["queue_waiting_for_recovery"] = bool(jobs)
            if failures:
                payload["recovered_failures"] = failures
            else:
                payload.pop("recovered_failures", None)
            if not jobs and payload.get("state") == "idle" and not failures:
                self._unlink_unlocked()
                return False
            self._write_unlocked(payload)
            return parked

    def load_queued_jobs(self) -> list[DownloadJob]:
        with self._lock:
            return [
                deserialize_download_job(record)
                for record in self._queued_records(self._read_unlocked())
            ]

    @staticmethod
    def _supersede(
        failures: list[dict[str, Any]],
        superseded_run_id: str,
        successor_run_id: str | None,
    ) -> list[dict[str, Any]]:
        """Hand an attempt's lineage to the retry that replaces it.

        A record without resources is dropped. A settled record that still holds
        partial files (recovery "ready", no process records) is kept for its
        files but linked to the successor with ``superseded_by``, which hides it
        from the run list; ``release_superseded`` frees the files once that
        lineage ends. Records with unresolved processes or a recovery in
        progress stay exactly as they were.
        """
        kept = []
        for record in failures:
            if successor_run_id and record.get("superseded_by") == superseded_run_id:
                # The successor itself was retried: follow the lineage.
                record = {**record, "superseded_by": successor_run_id}
            if str(record["job"].get("run_id") or "") != superseded_run_id:
                kept.append(record)
                continue
            ownership = record.get("ownership")
            if not ownership:
                continue
            if (
                successor_run_id
                and record.get("recovery_state") == "ready"
                and not record.get("recovery_inflight")
                and not ownership.get("children")
            ):
                record = {**record, "superseded_by": successor_run_id}
            kept.append(record)
        return kept

    def _release_superseded_unlocked(self, payload: dict[str, Any]) -> bool:
        """Free the held partial files of attempts whose successor has finished.

        The successor's lineage has ended when it is no longer active, queued or
        listed as a terminal run (it completed or the user removed it). Its
        predecessor's partial files are then useless, since every attempt stages
        separately. Cleanup goes through the safe staging owner; a record whose
        files can't be removed safely stays protected for the next pass.
        """
        failures = self._failure_records(payload)
        live = {
            str(record["job"].get("run_id") or "")
            for record in failures
            if not record.get("superseded_by")
        }
        live.update(
            str(record.get("run_id") or "") for record in self._queued_records(payload)
        )
        if payload.get("state") == "active" and isinstance(payload.get("job"), dict):
            live.add(str(payload["job"].get("run_id") or ""))
        kept, changed = [], False
        for record in failures:
            successor = record.get("superseded_by")
            if not successor or successor in live:
                kept.append(record)
                continue
            if not self._settled_ownership(record) or not self._cleanup_held_staging(
                record
            ):
                kept.append(record)
                continue
            changed = True
        if changed:
            payload["recovered_failures"] = kept
        return changed

    @staticmethod
    def _cleanup_held_staging(record: Mapping[str, Any]) -> bool:
        """Remove a record's held partial files through the safe staging owner."""
        staging = [Path(v) for v in record["ownership"].get("staging_dirs", [])]
        root = (
            Path(os.path.abspath(str(record["job"].get("output_dir") or ""))).resolve(
                strict=False
            )
            / ".vfstage"
        )
        try:
            if any(path.parent != root for path in staging):
                raise UnsafeOutputPathError("Held staging is outside its output root.")
            cleanup_abandoned_staging_transactions(staging)
        except (UnsafeOutputPathError, OSError):
            return False
        return True

    @staticmethod
    def _settled_ownership(record: Mapping[str, Any]) -> bool:
        """Whether recovery has finished and the recorded processes are gone."""
        ownership = record.get("ownership") or {}
        return bool(
            record.get("recovery_state") == "ready"
            and not record.get("recovery_inflight")
            and not ownership.get("children")
        )

    def fragment_resume_ownership(
        self, job: DownloadJob, stage: Path
    ) -> tuple[str, tuple[tuple[Path, str], ...]] | None:
        """Authenticate receipts with the private journal's existing execution token."""
        with self._lock:
            payload = self._read_unlocked()
            root = job.output_dir.resolve() / ".vfstage"
            if (
                not payload
                or payload.get("state") != "active"
                or payload["job"].get("run_id") != job.run_id
                or str(stage) not in payload.get("staging_dirs", [])
                or stage.parent != root
                or not isinstance(token := payload.get("execution_token"), str)
                or not token
            ):
                return None
            predecessors: list[tuple[Path, str]] = []
            for row in self._failure_records(payload) if job.retry_of_run_id else ():
                owned = row.get("ownership") or {}
                old_token = owned.get("execution_token")
                if (
                    row.get("superseded_by") == job.run_id
                    and row.get("terminal_status") == "Paused"
                    and row.get("recovery_state") == "ready"
                    and not row.get("recovery_inflight")
                    and not owned.get("children")
                    and row["job"].get("output_dir") == payload["job"].get("output_dir")
                    and isinstance(old_token, str)
                    and old_token
                ):
                    predecessors.extend(
                        (Path(v), old_token)
                        for v in owned.get("staging_dirs", [])
                        if Path(v).parent == root
                    )
            return token, tuple(predecessors)

    @classmethod
    def _removal_resources(
        cls, records: list[dict[str, Any]], run_id: str
    ) -> tuple[str, list[dict[str, Any]]]:
        held = [
            record
            for record in records
            if record.get("ownership")
            and (
                record["job"].get("run_id") == run_id
                or record.get("superseded_by") == run_id
            )
        ]
        if any(
            not cls._settled_ownership(record)
            or record.get("superseded_by") not in (None, run_id)
            for record in held
        ):
            return "protected", held
        return (
            "partial"
            if any(r["ownership"].get("staging_dirs") for r in held)
            else "none"
        ), held

    def removal_state(self, run_id: str) -> str:
        """Account for every held file that removing this run would release."""
        with self._lock:
            return self._removal_resources(
                self._failure_records(self._read_unlocked()), run_id
            )[0]

    def holds_settled_partial(self, run_id: str) -> bool:
        """Whether removing this paused run also deletes its kept partial files."""
        return self.removal_state(run_id) == "partial"

    def release_superseded(self) -> bool:
        with self._lock:
            payload = self._read_unlocked()
            if payload is None or not self._release_superseded_unlocked(payload):
                return False
            if (
                payload.get("state") != "active"
                and not payload.get("recovered_failures")
                and not self._queued_records(payload)
            ):
                self._unlink_unlocked()
            else:
                self._write_unlocked(payload)
            return True

    @staticmethod
    def _failure_records(payload: Mapping[str, Any] | None) -> list[dict[str, Any]]:
        if payload is None:
            return []
        records = payload.get("recovered_failures", [])
        if not isinstance(records, list) or not all(
            isinstance(record, dict) and isinstance(record.get("job"), dict)
            for record in records
        ):
            raise RunStateError("The recovered-run failure records are invalid.")
        result = [dict(record) for record in records]
        if payload.get("state") == "failed" and isinstance(payload.get("job"), dict):
            result.append(
                {
                    "job": dict(payload["job"]),
                    "failure_message": str(
                        payload.get("failure_message") or INTERRUPTED_FAILURE_MESSAGE
                    ),
                }
            )
        unique: dict[str, dict[str, Any]] = {}
        for record in result:
            job = record["job"]
            run_id = str(job.get("run_id") or "")
            if not run_id:
                raise RunStateError("A recovered-run failure has no run identity.")
            unique[run_id] = record
        return list(unique.values())

    def update_preview(self, run_id: str, info: Mapping[str, Any]) -> None:
        with self._lock:
            payload = self._read_unlocked()
            if payload is None or payload.get("state") != "active":
                return
            job = payload.get("job")
            if not isinstance(job, dict) or job.get("run_id") != run_id:
                return
            preview = _safe_preview(info)
            previous = job.get("preview_info") or {}
            for key in ("playlist_title", "playlist_id", "playlist_uploader"):
                if not preview.get(key) and previous.get(key):
                    preview[key] = previous[key]
            if (
                job.get("batch_mode")
                and previous.get("id")
                and previous.get("id") == preview.get("id")
                and not (preview.get("thumbnail") or preview.get("best_thumbnail"))
            ):
                for key in ("thumbnail", "best_thumbnail"):
                    if previous.get(key):
                        preview[key] = previous[key]
            if (job.get("preview_info") or {}).get("vodforge_issue_retry") is True:
                preview["vodforge_issue_retry"] = True
            job["preview_info"] = preview
            self._write_unlocked(payload)

    def checkpoint_batch(self, job: DownloadJob) -> None:
        """Commit each finished URL before the worker proceeds to the next one."""
        with self._lock:
            payload = self._read_unlocked()
            if not payload or payload.get("state") != "active":
                raise RunStateError("The batch checkpoint has no active owner.")
            saved = payload.get("job", {})
            if saved.get("run_id") != job.run_id:
                raise RunStateError("The batch checkpoint owner changed.")
            saved["completed_batch_items"] = job.completed_batch_items
            saved["batch_outcome"] = asdict(job.batch_outcome)
            self._write_unlocked(payload)

    def add_staging_dir(self, run_id: str, path: Path) -> None:
        with self._lock:
            payload = self._read_unlocked()
            if payload is None or payload.get("state") != "active":
                return
            job = payload.get("job")
            if not isinstance(job, dict) or job.get("run_id") != run_id:
                return
            paths = payload.setdefault("staging_dirs", [])
            value = str(path)
            if isinstance(paths, list) and value not in paths:
                paths.append(value)
            self._write_unlocked(payload)

    def retain_completed_staging_dir(self, run_id: str, path: Path) -> None:
        """Detach validated retained media from abandoned-transaction cleanup."""
        with self._lock:
            payload = self._read_unlocked()
            if payload is None or payload.get("state") != "active":
                raise RunStateError(
                    "No active run owns the retained staging directory."
                )
            job = payload.get("job")
            paths = payload.get("staging_dirs")
            if (
                not isinstance(job, dict)
                or job.get("run_id") != run_id
                or not isinstance(paths, list)
                or str(path) not in paths
            ):
                raise RunStateError(
                    "The retained staging directory is not owned by this run."
                )
            if payload.get("children"):
                raise RunStateError(
                    "Live child ownership must settle before retaining media."
                )
            paths.remove(str(path))
            self._write_unlocked(payload)

    def child_started(
        self,
        pid: int,
        args: Any,
        *,
        run_id: str | None = None,
        token: str | None = None,
        birth_time: float | None = None,
    ) -> None:
        with self._lock:
            payload = self._read_unlocked()
            if payload is None or payload.get("state") != "active":
                return
            if (run_id is not None and payload["job"]["run_id"] != run_id) or (
                token is not None and payload.get("execution_token") != token
            ):
                return
            argv = (
                [str(value) for value in args]
                if isinstance(args, (list, tuple))
                else [str(args)]
            )
            children = payload.setdefault("children", [])
            if isinstance(children, list):
                children[:] = [item for item in children if item.get("pid") != pid]
                children.append(
                    {
                        "pid": int(pid),
                        "argv": argv,
                        **(
                            {"birth_time": birth_time} if birth_time is not None else {}
                        ),
                    }
                )
            self._write_unlocked(payload)

    def child_exited(
        self, pid: int, *, run_id: str | None = None, token: str | None = None
    ) -> None:
        with self._lock:
            payload = self._read_unlocked()
            if payload is None or payload.get("state") != "active":
                return
            if (run_id is not None and payload["job"]["run_id"] != run_id) or (
                token is not None and payload.get("execution_token") != token
            ):
                return
            children = payload.get("children")
            if isinstance(children, list):
                payload["children"] = [
                    item for item in children if item.get("pid") != pid
                ]
            self._write_unlocked(payload)

    def mark_terminal(
        self,
        status: str,
        message: str,
        *,
        activity_lines: list[str] | None = None,
        paused_stage: Path | None = None,
        retry_hint: str = "",
    ) -> DownloadJob:
        if status not in PERSISTED_TERMINAL_STATUSES:
            raise RunStateError(f"Unsupported durable terminal status: {status}")
        with self._lock:
            payload = self._read_unlocked()
            if payload is None or not isinstance(payload.get("job"), dict):
                raise RunStateError("No active run is available to terminalize.")
            job = deserialize_download_job(payload["job"], allow_missing_retry_url=True)
            job.terminal_status = status
            job.terminal_message = message
            job.activity_lines = _terminal_activity(activity_lines, message)
            failures = self._failure_records(payload)
            failures = [
                record
                for record in failures
                if str(record["job"].get("run_id") or "") != job.run_id
            ]
            terminal = {
                "job": dict(payload["job"]),
                "terminal_status": status,
                "terminal_message": message,
                "failure_message": message,
                "activity_lines": _terminal_activity(job.activity_lines, message),
            }
            if status == "Failed" and saved_retry_hint(retry_hint):
                terminal["retry_hint"] = retry_hint
            ownership = self._remaining_ownership(payload)
            if (
                status == "Paused"
                and paused_stage is not None
                and ownership is not None
                and not ownership["children"]
                and ownership["staging_dirs"] == [str(paused_stage)]
            ):
                terminal.update(ownership=ownership, recovery_state="ready")
            elif ownership is not None:
                terminal.update(
                    ownership=ownership,
                    recovery_state="failed",
                    terminal_message=message
                    + " Partial files or unresolved process ownership remain protected. Retry recovery in Issues & Recovery.",
                )
            failures.append(terminal)
            self._write_unlocked(
                {
                    "schema_version": RUN_STATE_SCHEMA_VERSION,
                    "state": "idle",
                    "recovered_failures": failures,
                    "queued_jobs": self._queued_records(payload),
                }
            )
            return job

    @staticmethod
    def _remaining_ownership(payload: Mapping[str, Any]) -> dict[str, Any] | None:
        """Only conclusive absence permits dropping a completed execution's resources."""
        paths = []
        for value in payload.get("staging_dirs", []):
            try:
                Path(value).lstat()
            except FileNotFoundError:
                continue
            except OSError:
                pass  # unreadable is still protected
            paths.append(value)
        children = payload.get("children", [])
        if not paths and not children:
            return None
        return {
            "owner_pid": payload.get("owner_pid"),
            "execution_token": payload.get("execution_token"),
            "owner_birth": payload.get("owner_birth"),
            "children": children,
            "staging_dirs": paths,
        }

    def record_terminal_attempt(
        self, job: DownloadJob, status: str, message: str
    ) -> None:
        """Durably upsert a terminal child/item attempt without changing active ownership."""

        if status not in PERSISTED_TERMINAL_STATUSES:
            raise RunStateError(f"Unsupported durable terminal status: {status}")
        with self._lock:
            payload = self._read_unlocked()
            if payload is None:
                payload = {
                    "schema_version": RUN_STATE_SCHEMA_VERSION,
                    "state": "idle",
                    "queued_jobs": [],
                }
            existing = self._failure_records(payload)
            protected = next(
                (
                    record
                    for record in existing
                    if record["job"].get("run_id") == job.run_id
                    and record.get("ownership")
                ),
                None,
            )
            if protected is not None:
                return  # A late item result cannot retire a preserved resource owner.
            failures = [
                record
                for record in existing
                if str(record["job"].get("run_id") or "") != job.run_id
            ]
            failures.append(
                {
                    "job": serialize_download_job(job),
                    **(
                        {"retry_hint": job.retry_hint}
                        if status == "Failed" and saved_retry_hint(job.retry_hint)
                        else {}
                    ),
                    "terminal_status": status,
                    "terminal_message": message,
                    "failure_message": message,
                    "activity_lines": _terminal_activity(job.activity_lines, message),
                }
            )
            payload["recovered_failures"] = failures
            self._write_unlocked(payload)

    def load_terminal_jobs(self) -> list[DownloadJob]:
        with self._lock:
            return self._terminal_jobs(self._failure_records(self._read_unlocked()))

    @staticmethod
    def _terminal_jobs(records: list[dict[str, Any]]) -> list[DownloadJob]:
        jobs: list[DownloadJob] = []
        for record in records:
            if record.get("superseded_by"):
                continue  # Replaced by a retry; only its held files remain.
            job = deserialize_download_job(record["job"], allow_missing_retry_url=True)
            status = str(record.get("terminal_status") or "Failed")
            if status not in PERSISTED_TERMINAL_STATUSES:
                raise RunStateError(f"Unsupported recovered terminal status: {status}")
            message = str(
                record.get("terminal_message")
                or record.get("failure_message")
                or INTERRUPTED_FAILURE_MESSAGE
            )
            job.terminal_status = status
            if status == "Failed" and not record.get("ownership"):
                job.retry_hint = saved_retry_hint(record.get("retry_hint"))
            if not job.url:
                message += (
                    "\nVODForge could not confirm this item's link. To try again, "
                    "paste the individual video's link into Forge."
                    if job.exact_item_retry
                    else "\nThe saved source link is unavailable. Paste the source link to start a new download."
                )
            job.terminal_message = message
            job.activity_lines = sanitize_run_activity(
                record.get("activity_lines")
            ) or [
                message,
                "No additional technical detail was saved for this older run.",
            ]
            jobs.append(job)
        return jobs

    def clear(self, run_id: str, *, terminal_only: bool = False) -> bool:
        with self._lock:
            payload = self._read_unlocked()
            if payload is None:
                return False
            active_job = (
                payload.get("job") if payload.get("state") == "active" else None
            )
            active_matches = (
                isinstance(active_job, dict) and active_job.get("run_id") == run_id
            )
            existing_failures = self._failure_records(payload)
            failures = [
                record
                for record in existing_failures
                if str(record["job"].get("run_id") or "") != run_id
            ]
            existing_queue = self._queued_records(payload)
            queued = [
                record
                for record in existing_queue
                if str(record.get("run_id") or "") != run_id
            ]
            if terminal_only and (
                active_matches
                or len(queued) != len(existing_queue)
                or len(failures) != len(existing_failures) - 1
            ):
                return False
            if (
                not active_matches
                and len(failures) == len(existing_failures)
                and len(queued) == len(existing_queue)
            ):
                return False
            # Explicit removal includes inherited files. Normal worker completion
            # leaves predecessors for release_superseded after the run ends.
            resources = (
                existing_failures
                if terminal_only
                else [r for r in existing_failures if r["job"].get("run_id") == run_id]
            )
            state, held = self._removal_resources(resources, run_id)
            if state == "protected" or not all(
                self._cleanup_held_staging(r) for r in held
            ):
                return False
            if terminal_only:
                failures = [r for r in failures if r.get("superseded_by") != run_id]
            if not active_matches:
                if payload.get("state") == "active":
                    payload["recovered_failures"] = failures
                    payload["queued_jobs"] = queued
                    self._write_unlocked(payload)
                    return True
                if not failures and not queued:
                    self._unlink_unlocked()
                    return True
                payload["recovered_failures"] = failures
                payload["queued_jobs"] = queued
                self._write_unlocked(payload)
                return True
            if self._remaining_ownership(payload) is not None:
                self.mark_terminal(
                    "Failed", "The finished execution still has protected resources."
                )
                return True
            if failures or queued:
                self._write_unlocked(
                    {
                        "schema_version": RUN_STATE_SCHEMA_VERSION,
                        "state": "idle",
                        "recovered_failures": failures,
                        "queued_jobs": queued,
                    }
                )
                return True
            self._unlink_unlocked()
            return True


def _recovery_staging_paths(job: DownloadJob, values: Any) -> list[Path]:
    root = Path(os.path.abspath(job.output_dir)).resolve(strict=False) / ".vfstage"
    if not isinstance(values, list) or any(
        not isinstance(value, str)
        or not Path(value).is_absolute()
        or Path(value).parent != root
        for value in values
    ):
        raise RunStateError(
            "The recorded staging directory is outside its selected output root.",
            cause="invalid_staging",
            stage="staging_validation",
            attempt_key=job.run_id,
        )
    return [Path(value) for value in values]


class RunRecoveryOwner:
    """Own durable run state while delegating process and staging operations."""

    def __init__(self, path: Path, *, diagnostic: Any = None) -> None:
        self.store = ActiveRunStore(path)
        self._diagnostic = diagnostic or (lambda _message: None)
        self._available = True
        self._failure: RunStateError | None = None
        self._failure_facts: Any = None
        self._failure_dimensions: dict[str, str] = {}
        self._operation_key = str(uuid.uuid4())
        self._observer: Any = None
        self._startup_pending = False
        self._startup_action = "failed"

    def _failed_startup(self, exc: RunStateError) -> None:
        from .failure_diagnostics import capture_failure

        self._available = False
        self._startup_action = "failed"
        # Retain bounded typed facts, not exception text/traceback, for telemetry.
        self._failure = RunStateError(
            "Recovery needs attention.",
            cause=exc.cause,
            stage=exc.stage,
            attempt_key=exc.attempt_key,
        )
        self._failure_facts = capture_failure(
            exc, stage="preparation", inspect_text=False
        )
        self._failure_dimensions = {
            "recovery_cause": exc.cause,
            "recovery_entry": "startup",
            "recovery_stage": exc.stage,
            "recovery_schema": str(RUN_STATE_SCHEMA_VERSION),
            "recovery_disposition": "blocked_preserved",
        }
        self._startup_pending = True

    @property
    def unreadable(self) -> bool:
        """The saved run list can't be read, so nothing was resumed from it."""
        return (
            not self._available
            and self._failure is not None
            and self._failure.cause
            in {"malformed_json", "unsupported_schema", "size_limit", "invalid_record"}
        )

    @property
    def recovery_notice(self) -> str | None:
        if self._available or self._failure is None:
            return None
        return "Downloads need attention. " + _recovery_guidance(self._failure.cause)

    def bind_observer(self, observer: Any, *, report_startup: bool) -> None:
        self._observer = observer
        pending, self._startup_pending = self._startup_pending, False
        if pending and report_startup:
            self._observe(self._startup_action)

    def _observe(self, action: str, attempt_key: str | None = None) -> None:
        if self._observer is None or self._failure is None:
            return
        try:
            self._observer(
                "run_recovery_operation",
                action,
                operation_key=self._operation_key,
                attempt_key=self._failure.attempt_key
                if action == "failed"
                else attempt_key,
                dimensions=dict(self._failure_dimensions),
                failure_detail=self._failure_facts if action == "failed" else None,
            )
        except Exception:  # noqa: BLE001 - optional diagnostics never change recovery
            self._observation_failed()

    def _observation_failed(self) -> None:
        try:
            self._diagnostic("Recovery observation could not be recorded.")
        except Exception:  # noqa: BLE001 - a broken optional log cannot replace the original refusal
            return

    def _observe_write_failure(
        self, exc: RunStateError, attempt_key: str | None = None, *, entry: str
    ) -> None:
        """Observe a refused intent without turning it into a startup lockout."""
        if self._observer is None:
            return
        try:
            from .failure_diagnostics import capture_failure

            self._observer(
                "run_recovery_operation",
                "failed",
                operation_key=str(uuid.uuid4()),
                attempt_key=exc.attempt_key or attempt_key,
                dimensions={
                    "recovery_cause": exc.cause,
                    "recovery_entry": entry,
                    "recovery_stage": exc.stage,
                    "recovery_schema": str(RUN_STATE_SCHEMA_VERSION),
                    "recovery_disposition": "blocked_preserved",
                },
                failure_detail=capture_failure(
                    exc, stage="preparation", inspect_text=False
                ),
            )
        except Exception:  # noqa: BLE001 - optional observation cannot replace the refusal
            self._observation_failed()

    @staticmethod
    def _other_live_owner(pid: Any, birth: Any) -> bool:
        if (
            type(pid) is not int
            or pid <= 1
            or (
                birth is not None
                and (
                    type(birth) not in {int, float}
                    or not math.isfinite(birth)
                    or birth <= 0
                )
            )
        ):
            raise RunStateError(
                "The execution owner identity is invalid.", stage="owner_check"
            )
        if pid == os.getpid() or process_command(pid) is None:
            return False
        return birth is None or process_birth_time(pid) == birth

    def prepare_startup(self) -> tuple[list[DownloadJob], list[DownloadJob]]:
        """Prepare durable recovery before child inspection runs on its worker."""
        try:
            payload = self.store.load()
            for record in self.store.recovery_records():
                if not record.get("recovery_inflight"):
                    continue
                if self._other_live_owner(
                    record.get("recovery_owner_pid"), record.get("recovery_owner_birth")
                ):
                    raise RunStateError(
                        "Another live execution still owns resource recovery.",
                        cause="live_owner",
                        stage="owner_check",
                    )
            if (
                payload
                and payload.get("state") == "active"
                and self._other_live_owner(
                    payload.get("owner_pid"), payload.get("owner_birth")
                )
            ):
                raise RunStateError(
                    "Another live owner still owns this journal.",
                    cause="live_owner",
                    stage="owner_check",
                )
            terminal, queued = self.store.prepare_recovery()
            # Release a finished retry's held files only after validating the journal.
            self.store.release_superseded()
        except (RunStateError, ProcessOwnershipError, OSError) as exc:
            failure = (
                exc
                if isinstance(exc, RunStateError)
                else RunStateError(
                    "The previous owner could not be verified.",
                    cause="read_failed",
                    stage="owner_check",
                )
            )
            self._failed_startup(failure)
            return [], []

        missing = sum(not job.url for job in terminal)
        if missing:
            self._failure = RunStateError(
                "Retained without retry authority.", cause="missing_retry_url"
            )
            self._failure_facts = None
            self._failure_dimensions = {
                "recovery_cause": "missing_retry_url",
                "recovery_entry": "startup",
                "recovery_stage": "terminal_restore",
                "recovery_schema": str(RUN_STATE_SCHEMA_VERSION),
                "recovery_disposition": "restored_without_retry",
                "item_count_bucket": (
                    "1"
                    if missing == 1
                    else "2_5"
                    if missing <= 5
                    else "6_20"
                    if missing <= 20
                    else "21_100"
                    if missing <= 100
                    else "101_plus"
                ),
            }
            self._startup_action = "restored_without_retry"
            self._startup_pending = True
        return terminal, queued

    def attempt_resources(
        self, job: DownloadJob, token: str, cancelled: Callable[[], bool]
    ) -> None:
        record = next(
            (
                row
                for row in self.store.recovery_records()
                if row["job"]["run_id"] == job.run_id
                and row.get("recovery_token") == token
                and row.get("recovery_state") == "attempting"
                and row.get("recovery_inflight")
            ),
            None,
        )
        if record is None or cancelled():
            return
        try:
            durable_job = deserialize_download_job(
                record["job"], allow_missing_retry_url=True
            )
            ownership = record["ownership"]
            if (
                type(ownership.get("owner_pid")) is not int
                or ownership["owner_pid"] <= 1
            ):
                raise RunStateError(
                    "The interrupted download owner is invalid.", stage="owner_check"
                )
            staging = _recovery_staging_paths(
                durable_job, ownership.get("staging_dirs", [])
            )
            children = ownership.get("children", [])
            if not isinstance(children, list) or not all(
                isinstance(child, dict) for child in children
            ):
                raise RunStateError(
                    "The interrupted download has an invalid child record.",
                    stage="child_cleanup",
                )
            for child in children:
                if cancelled():
                    return
                try:
                    terminate_recorded_children([child], staging)
                except (ProcessOwnershipError, OSError) as exc:
                    raise RunStateError(
                        "The recorded child could not be verified or stopped.",
                        cause="child_ownership",
                        stage="child_cleanup",
                        attempt_key=job.run_id,
                    ) from exc
        except Exception as exc:  # noqa: BLE001 - inspection failure settles only this recovery; durable settlement below may still fail closed
            if cancelled():
                return
            self.store.finish_recovery(
                job.run_id,
                "failed",
                "Resource recovery could not verify ownership. Partial files and process records were preserved. Retry recovery in Issues & Recovery.",
                token=token,
            )
            failure = (
                exc
                if isinstance(exc, RunStateError)
                else RunStateError(
                    "Recovery resource inspection failed; ownership preserved.",
                    cause="read_failed",
                    stage="staging_validation",
                    attempt_key=job.run_id,
                )
            )
            self._observe_write_failure(failure, job.run_id, entry="startup")
        else:
            for stage in staging:
                if cancelled():
                    return
                # Keep the partial files for Resume, but not a broken video that
                # a crash left under its final name in the user's folder.
                discard_unfinished_copy(stage)
            if not cancelled():
                self.store.finish_recovery(
                    job.run_id,
                    "ready",
                    "Resource recovery settled. Partial files were preserved; Resume starts a separate attempt.",
                    token=token,
                )

    def require_available(self, attempt_key: str | None = None) -> None:
        if not self._available and self._failure is not None:
            self._observe("start_blocked", attempt_key)
            raise RunRecoveryBlocked(
                _recovery_guidance(self._failure.cause),
                cause=self._failure.cause,
                stage=self._failure.stage,
            )

    def begin(
        self,
        job: DownloadJob,
        queued_jobs: Sequence[DownloadJob] = (),
        *,
        superseded_run_id: str | None = None,
    ) -> None:
        self.require_available(job.run_id)
        try:
            self.store.begin(
                job,
                queued_jobs,
                superseded_run_id=superseded_run_id,
            )
        except RunStateError as exc:
            self._observe_write_failure(exc, job.run_id, entry="run_admission")
            raise

    def queue_changed(
        self,
        jobs: Sequence[DownloadJob],
        *,
        superseded_run_id: str | None = None,
        successor_run_id: str | None = None,
    ) -> bool:
        if not self._available:
            raise RunStateError(
                "The durable run queue is unavailable because recovery failed safely."
            )
        try:
            return self.store.replace_queue(
                jobs,
                superseded_run_id=superseded_run_id,
                successor_run_id=successor_run_id,
            )
        except RunStateError as exc:
            self._observe_write_failure(
                exc, jobs[0].run_id if len(jobs) == 1 else None, entry="queue_update"
            )
            raise

    def staging_started(self, job: DownloadJob, path: Path) -> None:
        self.store.add_staging_dir(job.run_id, path)

    def completed_staging_retained(self, job: DownloadJob, path: Path) -> None:
        self.store.retain_completed_staging_dir(job.run_id, path)

    def metadata_observed(self, job: DownloadJob, info: Mapping[str, Any]) -> None:
        self.store.update_preview(job.run_id, info)

    def child_observer(self, job: DownloadJob) -> Callable[[str, Any], None]:
        payload = self.store.load()
        if (
            not payload
            or payload.get("state") != "active"
            or payload["job"]["run_id"] != job.run_id
        ):
            raise RunStateError("No admitted execution owns child callbacks.")
        token = payload["execution_token"]
        return lambda event, process: self.child_event(
            event, process, run_id=job.run_id, token=token
        )

    def child_event(
        self,
        event: str,
        process: Any,
        *,
        run_id: str | None = None,
        token: str | None = None,
    ) -> None:
        pid = int(getattr(process, "pid", 0) or 0)
        if pid <= 1:
            raise RunStateError("A child process started without a valid PID.")
        if event == "started":
            try:
                birth = process_birth_time(pid)
            except ProcessOwnershipError:
                birth = None  # retain PID/argv but never infer death or later signal without birth
            self.store.child_started(
                pid,
                getattr(process, "args", []),
                run_id=run_id,
                token=token,
                birth_time=birth,
            )
        elif event == "exited":
            self.store.child_exited(pid, run_id=run_id, token=token)

    def terminal(
        self,
        status: str,
        message: str,
        *,
        activity_lines: list[str] | None = None,
        paused_stage: Path | None = None,
        retry_hint: str = "",
    ) -> None:
        self.store.mark_terminal(
            status,
            message,
            activity_lines=activity_lines,
            paused_stage=paused_stage,
            retry_hint=retry_hint,
        )

    def terminal_attempt(self, job: DownloadJob, status: str, message: str) -> None:
        self.store.record_terminal_attempt(job, status, message)

    def finished(self, run_id: str, *, application_closing: bool) -> None:
        if not application_closing:
            self.store.clear(run_id)
            self.store.release_superseded()
