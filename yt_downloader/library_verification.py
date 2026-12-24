"""An on-demand, exportable view of files already known to the Library.

A report describes this check alone. Only a matching export receipt
establishes verification. A manual baseline can demonstrate later changes.
"""

from __future__ import annotations

import json
import os
import re
import stat
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .archive_relink import record_fingerprint
from .history import (
    HISTORY_MEDIA_MISSING,
    file_baseline,
    history_archive_owner,
    history_media_file_state,
    history_output_path,
    history_output_type,
    library_file_reference,
    save_history,
)
from .library_import import SUPPORTED_IMPORTS
from .output_validation import (
    OutputIntegrityError,
    current_output_digest,
    matches_saved_output,
    saved_output_integrity,
)
from .safe_output import (
    is_regular_file_beneath,
    is_symlink_or_reparse,
    write_file_beneath,
)

_PLAYABLE = SUPPORTED_IMPORTS | {".webm", ".mkv", ".mka", ".mov"}
_LABELS = {
    "verified": "Verified",
    "measured": "First checksum",
    "unchanged": "Unchanged",
    "missing": "Missing",
    "offline": "Inaccessible",
    "unverified": "Unverified",
    "unavailable": "Unavailable",
    "new": "New",
    "changed": "Changed",
}
_STATS = tuple[int, int, int, int, int]


def saved_file_state(
    record: dict[str, Any],
    *,
    check: Callable[[], None] | None = None,
    compare_baseline: bool = False,
) -> str:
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
        if (
            not proof
            and compare_baseline
            and (baseline := library_file_reference(record))
        ):
            return (
                "unchanged"
                if matches_saved_output(path, baseline, check=check)
                else "changed"
            )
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


def _identity(path: Path) -> _STATS:
    st = path.lstat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _media_facts(record: dict[str, Any]) -> dict[str, str]:
    """Allow only bounded codec, size and language fields, never arbitrary metadata."""
    summary = record.get("vodforge_encoding_summary")
    if not isinstance(summary, dict):
        return {}
    result = {}
    for group, key, label, pattern in (
        ("output", "Output resolution", "resolution", r"[1-9]\d{0,4}x[1-9]\d{0,4}"),
        ("output", "Output video codec", "videoCodec", r"[a-zA-Z0-9_.-]{1,24}"),
        ("output", "Output audio codec", "audioCodec", r"[a-zA-Z0-9_.-]{1,24}"),
        (
            "source",
            "Audio track",
            "audioTrack",
            r"Marked original|Dubbed|Audio description",
        ),
        (
            "source",
            "Audio language",
            "audioLanguage",
            r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8}){0,3}",
        ),
    ):
        group_values = summary.get(group)
        if isinstance(group_values, dict):
            value = str(group_values.get(key) or "")
            if re.fullmatch(pattern, value) and value.lower() not in {
                "unknown",
                "none",
            }:
                result[label] = value
    return result


@dataclass(frozen=True)
class CheckedFile:
    owner: str
    path: Path | None
    identity: _STATS | None
    state: str
    title: str
    details: dict[str, Any]
    # Private binding for locating moved files, never part of a public report.
    expected_digest: str = ""
    measured_record: str = ""

    @property
    def playable(self) -> bool:
        return bool(
            self.path is not None
            and self.state in {"verified", "measured", "unchanged"}
            and self.path.suffix.lower() in _PLAYABLE
        )

    def display_row(self) -> dict[str, Any]:
        return {
            "owner": self.owner,
            "title": self.title,
            "filename": self.details.get("filename", ""),
            "previousPosition": self.details.get("previousPosition", 0),
            "repeatedFrom": self.details.get("repeatedFrom", 0),
            "state": self.state,
            "label": _LABELS[self.state],
            "baselineAt": self.details.get("baselineAt", ""),
            "sha256": self.details.get("sha256", ""),
            "format": self.details.get("format", ""),
        }


def inspect_file(
    record: dict[str, Any], check: Callable[[], None] | None, *, measure_unknown: bool
) -> CheckedFile:
    """Tie the evidence to this exact file. Discovery never establishes a new digest."""
    path = history_output_path(record)
    proof = saved_output_integrity(record.get("vodforge_output_integrity"))
    baseline = file_baseline(record) if measure_unknown else None
    if baseline:
        proof = saved_output_integrity(baseline)
    expected_digest = proof["sha256"] if proof else ""
    facts: dict[str, Any] = {
        "filename": path.name if path is not None else "",
        "format": history_output_type(record),
        **_media_facts(record),
    }
    if baseline:
        facts["baselineAt"] = baseline["checked_at"]
    position = record.get("playlist_index")
    if type(position) is int and 0 < position < 10**8:
        facts["position"] = position
    before: _STATS | None = None
    if path is not None:
        try:
            before = _identity(path)
        except OSError:
            pass
    state = saved_file_state(record, check=check, compare_baseline=measure_unknown)
    if path is not None and (
        state in {"verified", "unchanged"}
        or (measure_unknown and state == "unverified")
    ):
        try:
            if not proof:
                proof = current_output_digest(path, check=check)
                state = "measured"
            now = _identity(path)
            # The last field also moves when another program tags or syncs the
            # file. The checksum above already covers its bytes.
            if before is None or before[:-1] != now[:-1]:
                state = "changed"
            else:
                before = now
                facts.update(proof)
        except InterruptedError:
            raise
        except OSError:
            state = "offline"
        except OutputIntegrityError:
            state = "changed"
    return CheckedFile(
        history_archive_owner(record),
        path,
        before,
        state,
        str(record.get("title") or facts["filename"] or "Saved media")[:500],
        facts,
        expected_digest,
        record_fingerprint(record) if state == "measured" else "",
    )


@dataclass(frozen=True)
class FileReport:
    files: tuple[CheckedFile, ...]
    checked_at: str
    # A listing accounts for every position, even rows with no local file.
    not_listed: int | None = None

    @classmethod
    def completed(
        cls, files: Sequence[CheckedFile], *, not_listed: int | None = None
    ) -> FileReport:
        return cls(
            tuple(files),
            datetime.now(UTC).isoformat(timespec="seconds"),
            not_listed,
        )

    @property
    def summary(self) -> str:
        counts = Counter(item.state for item in self.files)
        return "  ·  ".join(
            f"{counts[key]:,} {label}"
            for key, label in (
                ("verified", "verified"),
                ("unchanged", "unchanged"),
                ("measured", "measured"),
                ("changed", "changed"),
                ("missing", "missing"),
                ("offline", "inaccessible"),
                (
                    "unverified",
                    "unverified" if self.not_listed is not None else "without a path",
                ),
                ("new", "new"),
                ("unavailable", "unavailable"),
            )
            if counts[key]
        )

    @property
    def measured(self) -> tuple[CheckedFile, ...]:
        if self.not_listed is not None:
            return ()
        return tuple(item for item in self.files if item.state == "measured")

    @property
    def to_locate(self) -> tuple[CheckedFile, ...]:
        if self.not_listed is not None:
            return ()
        return tuple(
            file
            for file in self.files
            if file.state in {"missing", "offline", "changed"}
            and file.expected_digest
            and file.owner
            and file.path
            and file.path.is_absolute()
            and ".." not in file.path.parts
        )

    @property
    def previous_folder(self) -> Path | None:
        """One explicitly reviewed tree. Don't combine independent drives."""
        from .archive_paths import ArchivePath

        parents = [item.path.parent for item in self.to_locate if item.path]
        if not parents:
            return None
        try:
            root = Path(os.path.commonpath(parents))
            if (
                root.parent == root
                or len({ArchivePath.parse(str(path)).storage for path in parents}) != 1
            ):
                return None
        except ValueError:
            return None
        return root

    @property
    def playlist_folder(self) -> Path | None:
        folders = [
            item.path.parent for item in self.files if item.path and item.playable
        ]
        if not folders:
            return None
        try:
            common = Path(os.path.commonpath(folders))
        except ValueError:
            return None
        return common if common.is_absolute() and common != common.parent else None

    def manifest(self) -> str:
        return (
            json.dumps(
                {
                    **(
                        {
                            "schema": "vodforge.playlist-check.v1",
                            "notListed": self.not_listed,
                        }
                        if self.not_listed is not None
                        else {"schema": "vodforge.file-check.v1"}
                    ),
                    "checkedAt": self.checked_at,
                    "files": [
                        {"order": index, "status": item.state, **item.details}
                        for index, item in enumerate(self.files, 1)
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )

    def checked_paths(
        self, check: Callable[[], None], *, folder: Path | None = None
    ) -> tuple[Path, ...]:
        """Recheck the exact reviewed files before passing paths to another app."""
        paths: list[Path] = []
        for item in self.files:
            check()
            path = item.path
            if path is None or not item.playable:
                continue
            if folder is not None and not path.is_relative_to(folder):
                raise ValueError(
                    "Save the playlist in a folder containing all the checked files."
                )
            root = folder if folder is not None else path.parent
            if (
                not path.is_absolute()
                or ".." in path.parts
                or not is_regular_file_beneath(root, path)
                or _identity(path) != item.identity
            ):
                raise ValueError(
                    "A file moved or changed. Check the files again before exporting."
                )
            paths.append(path)
        if not paths:
            raise ValueError("No accessible files were found.")
        return tuple(paths)

    def playlist(self, folder: Path, check: Callable[[], None]) -> str:
        """A local, relative M3U8. No directives or remote entries from filenames."""
        lines = ["#EXTM3U"]
        for path in self.checked_paths(check, folder=folder):
            relative = path.relative_to(folder).as_posix()
            if (
                any(ch in relative for ch in ("\\", ":", "?", "%", "#"))
                or len(relative.splitlines()) != 1
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in relative)
            ):
                raise ValueError(
                    "A file name cannot be represented safely in a relative playlist. Use a JSON report instead."
                )
            lines.append("./" + relative)
        return "\n".join(lines) + "\n"

    def save(self, destination: Path, kind: str, check: Callable[[], None]) -> None:
        if (
            not destination.is_absolute()
            or kind not in {"json", "m3u8"}
            or destination.suffix.lower() != "." + kind
        ):
            raise ValueError("Choose a local file with the selected extension.")
        check()
        content = (
            self.manifest()
            if kind == "json"
            else self.playlist(destination.parent, check)
        )
        write_file_beneath(
            destination.parent,
            destination,
            lambda staged: staged.write_bytes(content.encode("utf-8")),
            replace_existing=False,
            control_check=check,
        )


def verify_files(
    records: Sequence[dict[str, Any]],
    check: Callable[[], None],
    progress: Callable[[int, int], None],
) -> FileReport:
    results = []
    for index, row in enumerate(records, 1):
        check()
        progress(index, len(records))
        results.append(inspect_file(row, check, measure_unknown=True))
    check()
    return FileReport.completed(results)


def remember_measurements(
    report: FileReport,
    history_path: Path,
    records: list[dict[str, Any]],
    check: Callable[[], None],
    progress: Callable[[int, int], None],
) -> tuple[list[dict[str, Any]], FileReport]:
    """Accept only a first measurement on a reviewed Library row.

    The whole batch is rechecked after confirmation. A different file or
    history snapshot aborts the write. No data comes from a manifest on disk.
    """
    measured = report.measured
    wanted = {item.owner: item for item in measured}
    if not wanted or len(wanted) != len(measured):
        raise ValueError("Check the files again before saving checksums.")
    updated = list(records)
    accepted: dict[str, CheckedFile] = {}
    for index, record in enumerate(records):
        check()
        owner = history_archive_owner(record)
        if owner not in wanted:
            continue
        item = wanted[owner]
        digest = saved_output_integrity(item.details)
        if (
            owner in accepted
            or not digest
            or item.path is None
            or history_output_path(record) != item.path
            or library_file_reference(record)
            or item.measured_record != record_fingerprint(record)
        ):
            raise ValueError("Your Library changed. Check the files again.")
        progress(len(accepted) + 1, len(measured))
        if _identity(item.path) != item.identity or not matches_saved_output(
            item.path, digest, check=check
        ):
            raise ValueError("A file changed. Check the files again.")
        candidate = {
            **record,
            "vodforge_file_baseline": {**digest, "checked_at": report.checked_at},
        }
        if not file_baseline(candidate):
            raise ValueError("Check the files again before saving checksums.")
        updated[index] = candidate
        accepted[owner] = replace(
            item,
            state="unchanged",
            expected_digest=digest["sha256"],
            details={**item.details, "baselineAt": report.checked_at},
            measured_record="",
        )
    if accepted.keys() != wanted.keys():
        raise ValueError("Your Library changed. Check the files again.")
    for item in measured:
        check()
        if item.path is None or _identity(item.path) != item.identity:
            raise ValueError("A file changed. Check the files again.")
    new_report = replace(
        report, files=tuple(accepted.get(item.owner, item) for item in report.files)
    )
    check()
    actual = save_history(history_path, updated, records, require_unchanged=True)
    return actual, new_report
