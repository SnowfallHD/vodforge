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
from yt_downloader.history import history_archive_owner, load_history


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
    """Keep one reviewed file decision separate from canonical history ownership."""

    def __init__(self, history_path: Path) -> None:
        self.history_path = history_path
        self.work = ArchiveWorkOwner()
        self.phase = "idle"
        self.status = ""
        self.owner = ""
        self.destination = ""
        self.index = -1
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
        index = indices[0]
        snapshot = [dict(row) for row in records]
        proposal = preview_relink(
            snapshot, selected=[index], exact_files={index: str(destination)}
        )

        def mark_read() -> None:
            self._started = time.monotonic()

        def verify(cancelled: Any) -> tuple[RelinkPreview, bytes]:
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
        self.index = index
        self.records = snapshot
        self.preview = None
        self.updated_history = None
        self._document_hash = None
        self._cancel_requested = False
        self.failure_detail = None
        self.phase = "checking"
        self.status = "Checking the selected files and saved details…"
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
        self.status = "Saving the verified file location…"
        self._started = time.monotonic()
        return True

    def poll(self) -> bool:
        if self.phase == "checking" and time.monotonic() - self._started >= 20:
            self.work.cancel()
            self.phase = "timed_out"
            self.status = "Checking this file took too long. Try again later."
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
                self.status = "The selected file could not be checked."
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
                self.status = "Saved file location updated."
            return True
        return False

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
