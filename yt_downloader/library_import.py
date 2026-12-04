"""Read selected local media without copying, transcoding or modifying it."""

from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import subprocess  # nosec B404 - fixed ffprobe arguments
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .failure_diagnostics import FailureDiagnostic, capture_failure
from .history import HistoryError
from .platform_services import find_runtime_executable, hidden_window_subprocess_kwargs

SUPPORTED_IMPORTS = frozenset(
    {".mp4", ".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus"}
)


class MediaImportError(ValueError):
    """A bounded user-facing validation explanation owned by this module."""


class MediaInspectionUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class ImportFailure:
    name: str
    message: str
    # Closed facts about the cause, for telemetry (no file name or message).
    detail: FailureDiagnostic | None = None


def import_failure(
    path: Path | None, error: BaseException, *, publication: bool = False
) -> ImportFailure:
    name = " ".join(path.name.split())[:80] if path is not None else "Library"
    if isinstance(error, FileNotFoundError):
        message = (
            "This file is no longer available. Locate or restore it, then import again."
        )
    elif isinstance(error, PermissionError):
        message = "File access was denied. Check folder access, then import again."
    elif isinstance(error, OSError) and error.errno == errno.ENOSPC:
        message = "There is not enough disk space. Free space, then import again."
    elif isinstance(error, MediaInspectionUnavailable):
        message = "The media inspection component is unavailable. Repair or reinstall VODForge before importing."
    elif isinstance(error, HistoryError) and error.cause == "limit_exceeded":
        message = (
            "The Library is full. Remove items from the Library, then import again."
        )
    elif isinstance(error, MediaImportError):
        message = str(error)[:240]
    elif publication:
        message = "Library changes could not be saved safely. Check app data folder access and available space, then import again. The media files were left unchanged."
    else:
        message = "Media inspection did not complete. Check that the file is supported and playable, then import again."
    return ImportFailure(
        name,
        message,
        capture_failure(error, stage="history" if publication else "preparation"),
    )


def import_failure_summary(failures: list[ImportFailure]) -> str:
    shown = [f"{f.name}: {f.message}" for f in failures[:2]]
    if len(failures) > 2:
        shown.append(f"{len(failures) - 2} more files could not be added.")
    return " ".join(shown)


def _file_fingerprint(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


def inspect_local_media(path: Path, cancelled: threading.Event) -> dict[str, Any]:
    if cancelled.is_set():
        raise InterruptedError("Import cancelled.")
    path = path.expanduser().resolve(strict=True)
    if path.suffix.casefold() not in SUPPORTED_IMPORTS or not path.is_file():
        raise MediaImportError("Choose an MP4 video or supported audio file.")
    before = path.stat()
    executable = find_runtime_executable("ffprobe")
    if not executable:
        raise MediaInspectionUnavailable("Media inspection is unavailable.")
    result = subprocess.run(  # nosec B603 - runtime tool and selected path are separate argv
        [
            executable,
            "-v",
            "error",
            "-show_entries",
            "format=duration,format_name,size:stream=index,codec_type,codec_name,width,height,sample_rate,channels:stream_disposition=attached_pic",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        timeout=15,
        check=False,
        **hidden_window_subprocess_kwargs(),
    )
    if result.returncode or len(result.stdout) > 1024 * 1024:
        raise MediaImportError("This file could not be read as media.")
    data = json.loads(result.stdout)
    streams = [s for s in data.get("streams", [])[:128] if isinstance(s, dict)]
    # Album covers are artwork carried in an audio container, not motion video.
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and str((s.get("disposition") or {}).get("attached_pic", 0)) != "1"
        ),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video and path.suffix.casefold() != ".mp4":
        raise MediaImportError("Choose an MP4 file for motion video.")
    if not video and not audio:
        raise MediaImportError("No playable video or audio was found.")
    duration = float((data.get("format") or {}).get("duration") or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise MediaImportError("The media duration is unavailable.")
    after = path.stat()
    if _file_fingerprint(before) != _file_fingerprint(after):
        raise MediaImportError(
            "The file changed while it was being inspected. Try again."
        )
    if cancelled.is_set():
        raise InterruptedError("Import cancelled.")
    identity = hashlib.sha256(os.path.normcase(str(path)).encode()).hexdigest()
    output_type = (
        "MP4"
        if video
        else "MP3"
        if path.suffix.casefold() == ".mp3"
        else "Original audio"
    )
    output = {
        "Output file path": str(path),
        "Output container": path.suffix[1:],
        "File size": str(after.st_size) + " bytes",
        "Duration": f"{duration:g} seconds",
    }
    if video:
        output.update(
            {
                "Output resolution": f"{video.get('width', 0)}x{video.get('height', 0)}",
                "Output video codec": str(video.get("codec_name") or "Unknown"),
            }
        )
    if audio:
        output.update(
            {
                "Output audio codec": str(audio.get("codec_name") or "Unknown"),
                "Audio sample rate": str(audio.get("sample_rate") or "Unknown"),
                "Audio channels": str(audio.get("channels") or "Unknown"),
            }
        )
    return {
        "_import_fingerprint": _file_fingerprint(after),
        "id": "local-" + identity,
        "title": path.stem,
        "channel": "Local media",
        "duration": duration,
        "vodforge_run_id": "import-" + identity[:32],
        "vodforge_output_type": output_type,
        "vodforge_output_path": str(path),
        "vodforge_encoding_summary": {
            "source": {"Source": "Imported from this computer"},
            "output": output,
            "warnings": [],
        },
    }


def commit_imports(history, records, path, *, save=None):
    """Publish a prospective history only after the complete batch is durable."""
    from .history import save_history, upsert_history

    prospective = list(history)
    records = list(records)
    for record in records:
        # A worker result may wait in the UI queue before publication. This
        # internal token is checked again there and never becomes Library data.
        metadata = {
            key: value for key, value in record.items() if key != "_import_fingerprint"
        }
        prospective = upsert_history(
            prospective,
            metadata,
            Path(record["vodforge_output_path"]).parent,
            replace_missing_media=True,
        )
    for record in records:
        expected = record.get("_import_fingerprint")
        if expected is not None and tuple(expected) != _file_fingerprint(
            Path(record["vodforge_output_path"]).stat()
        ):
            raise MediaImportError(
                "The file changed after inspection. Try importing it again."
            )
    if save is not None:
        save(path, prospective)
        return prospective
    return save_history(path, prospective, history)
