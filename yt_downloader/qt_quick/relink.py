"""Qt event handoff for the existing verified Archive relink transaction."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

from yt_downloader.archive_relink import (
    RelinkPreview,
    commit_relink,
    preview_relink,
    record_fingerprint,
    verify_relink,
)
from yt_downloader.archive_work import ArchiveWorkOwner
from yt_downloader.failure_diagnostics import FailureDiagnostic
from yt_downloader.history import (
    history_archive_owner,
    history_output_path,
    load_history,
)
from yt_downloader.library_verification import FileReport
from yt_downloader.output_validation import saved_output_integrity


def _content_fingerprints(rows: list[dict[str, Any]]) -> tuple[str, ...]:
    # Legacy history can synthesize recorded_at on each load until the next
    # durable save. Bind the raw document separately to detect every disk edit.
    return tuple(
        record_fingerprint(
            {key: value for key, value in row.items() if key != "vodforge_recorded_at"}
        )
        for row in rows
    )


class QtRelinkSession:
    """Keep the proposed saved locations separate from canonical history."""

    def __init__(self, history_path: Path) -> None:
        self.history_path = history_path
        self.work = ArchiveWorkOwner()
        self.phase = "idle"
        self.status = ""
        self.owner = ""
        self.destination = ""
        self.from_folder = ""
        self.count = 0
        self.preview: RelinkPreview | None = None
        # Closed cause of the last failure, for telemetry.
        self.failure_detail: FailureDiagnostic | None = None
        self.records: list[dict[str, Any]] = []
        self.updated_history: list[dict[str, Any]] | None = None
        self._document_hash: bytes | None = None
        self._cancel_requested = False
        self._started = 0.0

    @property
    def active(self) -> bool:
        return self.phase in {"checking", "preview", "working"} or self.work.busy

    @property
    def cancel_requested(self) -> bool:
        return self._cancel_requested

    @property
    def eligible(self) -> bool:
        return (
            self.phase == "preview"
            and self.preview is not None
            and bool(self.ready_indices)
        )

    @property
    def ready_indices(self) -> tuple[int, ...]:
        return (
            tuple(
                entry.index for entry in self.preview.entries if entry.state == "ready"
            )
            if self.preview is not None
            else ()
        )

    def begin(
        self, owner: str, destination: Path, records: list[dict[str, Any]]
    ) -> bool:
        if self.active or not destination.is_absolute():
            return False
        indices = [
            index
            for index, row in enumerate(records)
            if history_archive_owner(row) == owner
        ]
        if len(indices) != 1:
            return False
        return self._begin(owner, destination, records, {indices[0]: str(destination)})

    def begin_folder(
        self, report: FileReport, destination: Path, records: list[dict[str, Any]]
    ) -> bool:
        """Map only reviewed, unresolved files under a single chosen folder."""
        root = report.previous_folder
        if (
            self.active
            or root is None
            or not destination.is_absolute()
            or ".." in destination.parts
            or root == destination
        ):
            return False
        wanted = {item.owner: item for item in report.to_locate}
        if len(wanted) != len(report.to_locate):
            return False
        exact: dict[int, str] = {}
        seen: set[str] = set()
        for index, record in enumerate(records):
            owner = history_archive_owner(record)
            if owner not in wanted:
                continue
            item = wanted[owner]
            proof = saved_output_integrity(record.get("vodforge_output_integrity"))
            if (
                owner in seen
                or item.path is None
                or history_output_path(record) != item.path
                or not proof
                or proof["sha256"] != item.expected_digest
            ):
                return False
            seen.add(owner)
            exact[index] = str(destination / item.path.relative_to(root))
        if seen != wanted.keys() or not exact:
            return False
        return self._begin("", destination, records, exact, from_folder=str(root))

    def _begin(
        self,
        owner: str,
        destination: Path,
        records: list[dict[str, Any]],
        exact: dict[int, str],
        *,
        from_folder: str = "",
    ) -> bool:
        snapshot = [dict(row) for row in records]

        def mark_read() -> None:
            self._started = time.monotonic()

        def verify(cancelled: Any) -> tuple[RelinkPreview, bytes]:
            proposal = preview_relink(
                snapshot,
                selected=list(exact),
                exact_files=exact,
                chosen_folder=destination if from_folder else None,
            )
            on_disk = load_history(self.history_path)
            if _content_fingerprints(on_disk) != _content_fingerprints(snapshot):
                raise ValueError("Library changed before file verification")
            document_hash = hashlib.sha256(self.history_path.read_bytes()).digest()
            return verify_relink(
                proposal, snapshot, cancelled=cancelled, heartbeat=mark_read
            ), document_hash

        generation = self.work.submit("verify", verify)
        if generation is None:
            return False
        self.owner = owner
        self.destination = str(destination)
        self.from_folder = from_folder
        self.count = len(exact)
        self.records = snapshot
        self.preview = None
        self.updated_history = None
        self._document_hash = None
        self._cancel_requested = False
        self.failure_detail = None
        self.phase = "checking"
        self.status = (
            f"Checking {self.count:,} saved locations and checksums…"
            if from_folder
            else "Checking the selected file and saved details…"
        )
        self._started = time.monotonic()
        return True

    def accept(self, current: list[dict[str, Any]]) -> bool:
        if not self.eligible or self.preview is None:
            return False
        if tuple(record_fingerprint(row) for row in current) != self.preview.snapshot:
            self.phase = "stale"
            self.status = "Library changed. Choose and verify the file again."
            self.failure_detail = FailureDiagnostic(reason="validation", stage="commit")
            return False
        preview = self.preview
        snapshot = self.records
        selected = self.ready_indices

        def commit(cancelled: Any) -> list[dict[str, Any]]:
            if (
                self._document_hash is None
                or hashlib.sha256(self.history_path.read_bytes()).digest()
                != self._document_hash
            ):
                raise ValueError("Library changed before the saved-location update")
            on_disk = load_history(self.history_path)
            if _content_fingerprints(on_disk) != _content_fingerprints(snapshot):
                raise ValueError("Library changed before the saved-location update")
            return commit_relink(
                preview,
                snapshot,
                self.history_path,
                accepted=selected,
                cancelled=cancelled,
            )

        if self.work.submit("commit", commit) is None:
            return False
        self.phase = "working"
        self.status = (
            "Verifying the files again before saving locations…"
            if self.from_folder
            else "Rechecking the file and saving its location…"
        )
        self._started = time.monotonic()
        return True

    def poll(self) -> bool:
        if self.phase == "checking" and time.monotonic() - self._started >= 20:
            self.work.cancel()
            self.phase = "timed_out"
            self.status = (
                "The drive stopped responding. Check the connection and try again."
                if self.from_folder
                else "Checking this file took too long. Try again later."
            )
            return True
        result = self.work.poll()
        if result is None:
            return False
        if result.kind == "verify" and self.phase == "checking":
            if (
                result.error
                or not isinstance(result.value, tuple)
                or not isinstance(result.value[0], RelinkPreview)
            ):
                self.phase = "error"
                self.status = (
                    "Could not verify these locations. Check your Library and try again."
                    if self.from_folder
                    else "The selected file could not be checked."
                )
                self.failure_detail = FailureDiagnostic(stage="validation")
                return True
            self.preview, self._document_hash = result.value
            if self.ready_indices:
                self.phase = "preview"
                self.status = (
                    "The file matches the saved SHA-256 checksum. Confirm the new location to update Library."
                    if self.preview.entries[0].checksum_matched
                    else "This file has no saved checksum. Confirm the contents yourself before updating the location."
                )
            else:
                self.phase = "error"
                # Nothing in the chosen place matched the saved files.
                self.failure_detail = FailureDiagnostic(
                    reason="invalid_input", stage="validation"
                )
                state = (
                    self.preview.entries[0].state
                    if self.preview.entries
                    else "unavailable"
                )
                self.status = {
                    "identity_mismatch": "The file does not match the saved export. Choose the original file.",
                    "collision": "Another Library entry already points here. Choose a different file.",
                    "unavailable": "The file could not be read. Check the drive and folder permissions.",
                    "missing": "The selected file is missing or empty. Choose a readable file.",
                    "unchanged": "The Library already uses this location.",
                    "timed_out": "The drive stopped responding. Check the connection and try again.",
                }.get(
                    state, "This location could not be verified. Choose another file."
                )
            if self.from_folder:
                ready = len(self.ready_indices)
                self.status = (
                    f"{ready:,} of {self.count:,} verified. Only matching Library paths will change. Files stay in place."
                    if ready
                    else "No matching originals found. Choose the folder with the same relative paths as before."
                )
            return True
        if result.kind == "commit" and self.phase == "working":
            if result.error or not isinstance(result.value, list):
                self.phase = "cancelled" if self._cancel_requested else "error"
                self.failure_detail = FailureDiagnostic(stage="commit")
                self.status = (
                    "Update cancelled. Your saved location was not changed."
                    if self._cancel_requested
                    else "The location was not confirmed. Review Library and try again."
                )
            else:
                self.updated_history = result.value
                self.phase = "done"
                self.status = (
                    f"Updated {len(self.ready_indices):,} of {self.count:,} locations. Other entries are unchanged."
                    if self.from_folder
                    else "Saved file location updated."
                )
            return True
        return False

    def file_rows(self) -> list[dict[str, Any]]:
        if not self.from_folder or self.preview is None:
            return []
        labels = {
            "ready": "Verified",
            "identity_mismatch": "Different file",
            "collision": "Already linked",
            "unchanged": "Same location",
            "unavailable": "Missing or inaccessible",
            "missing": "Missing",
            "timed_out": "Timed out",
            "cancelled": "Cancelled",
        }
        result = []
        for entry in self.preview.entries:
            path = Path(str(entry.source)) if entry.source else None
            name = (
                str(path.relative_to(self.from_folder))
                if path and path.is_relative_to(self.from_folder)
                else "Unknown location"
            )
            result.append(
                {
                    "name": name,
                    "label": labels.get(entry.state, "Unverified"),
                    "matched": entry.checksum_matched and entry.state == "ready",
                }
            )
        return result

    def cancel(self) -> None:
        if self.phase == "working":
            self._cancel_requested = True
            self.work.cancel(retire_result=False)
            self.status = "Stopping the saved-location update…"
            return
        self.work.cancel()
        self.phase = "idle"
        self.status = ""
        self.preview = None

    def close(self) -> None:
        self.work.close()
