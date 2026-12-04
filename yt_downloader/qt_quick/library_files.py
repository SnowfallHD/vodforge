"""Qt event handoff for the existing exact-file Library transaction owner."""

from __future__ import annotations

import copy
import queue
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from yt_downloader.archive_file_operations import (
    FileOperationPlan,
    PendingFileOperation,
    delete_files,
    keep_current_file_state,
    move_files,
    pending_file_operations,
    plan_file_operation,
    plan_move_operation,
    recover_move_cleanup,
)
from yt_downloader.archive_observations import bind_operation, operation
from yt_downloader.archive_relink import record_fingerprint
from yt_downloader.history import (
    MAX_HISTORY_ITEMS,
    history_activity_owner_keys,
    history_archive_owner,
    load_history,
)
from yt_downloader.library_move_summary import move_summary
from yt_downloader.platform_services import is_windows, system_trash_available
from yt_downloader.product_telemetry import BoundProductOperation, ProductTelemetryOwner


def relocated_owner_map(
    previous: Sequence[dict[str, Any]], current: Sequence[dict[str, Any]]
) -> dict[str, str]:
    """Follow only the durable relink lineage, never titles or list positions."""
    current_owners = {history_archive_owner(row) for row in current}
    relocated = {}
    for row in previous:
        owner = history_archive_owner(row)
        if owner in current_owners:
            continue
        matches = history_activity_owner_keys({owner}) & current_owners
        if len(matches) == 1:
            relocated[owner] = matches.pop()
    return relocated


def trash_name(platform: str | None = None) -> str:
    """What the person's system calls the place deleted files go."""
    return "Recycle Bin" if is_windows(platform) else "Trash"


def trash_summary(ready: int, missing: int, files: int, leftover_files: int = 0) -> str:
    """Plain wording for what moving Library items to the Trash does."""
    place = trash_name()
    parts = []
    if ready:
        videos = "1 video" if ready == 1 else f"{ready} videos"
        their = "its" if ready == 1 else "their"
        count = f"{files} file{'s' if files != 1 else ''} in all"
        parts.append(
            f"Move {videos} to the {place}, with {their} metadata and thumbnail "
            f"files ({count})."
        )
    if missing:
        gone = "1 item is" if missing == 1 else f"{missing} items are"
        parts.append(
            f"{gone} already gone from disk, so only "
            + ("its Library entry is" if missing == 1 else "their Library entries are")
            + " removed"
            + (
                f", and the {leftover_files} metadata and thumbnail file"
                + ("s" if leftover_files != 1 else "")
                + f" left behind go to the {place}."
                if leftover_files
                else "."
            )
        )
    parts.append(
        "Folders left empty are removed too, up to the channel folder once nothing "
        "else is in it. Other files in those folders stay."
    )
    return " ".join(parts)


class QtLibraryFiles:
    """Holds only the current UI decision; file and history authority stays shared."""

    def __init__(self, history_path: Path) -> None:
        self.history_path = history_path
        self.journal_directory = history_path.parent / "file-operations"
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.cancelled = threading.Event()
        self.phase = "idle"
        self.status = ""
        self.action = ""
        self.destination: Path | None = None
        self.records: list[dict[str, Any]] = []
        self.plan: FileOperationPlan | None = None
        self.pending: tuple[PendingFileOperation, ...] = ()
        self.latest_history: list[dict[str, Any]] | None = None
        self.uncertain = False
        self.telemetry: ProductTelemetryOwner | None = None
        self._operation: BoundProductOperation | None = None
        self._operation_action = ""

    def _bind(self, file_action: str) -> None:
        self._operation_action = file_action
        self._operation = bind_operation(self.telemetry, "library_file_operation")

    def _observe(self, action: str, stage: str, **counts: int) -> None:
        if self._operation is None:
            return
        operation(
            self.telemetry,
            "library_file_operation",
            action,
            self._operation,
            {
                "file_action": self._operation_action,
                "stage": stage,
                **{
                    name: str(min(MAX_HISTORY_ITEMS, value))
                    for name, value in counts.items()
                },
            },
        )
        if action not in {"requested", "started"}:
            self._operation = None

    def dismiss_preview(self) -> None:
        if self.phase == "preview":
            self._observe("cancelled", "analysis")
            self.plan = None
            self.phase = "idle"

    def reject_confirmation(self, message: str) -> None:
        self._observe("needs_attention", "commit")
        self.plan = None
        self.phase = "error"
        self.status = message

    @property
    def busy(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    @property
    def eligible(self) -> bool:
        if self.plan is None:
            return False
        counts = self.plan.counts
        return bool(
            counts.get("ready", 0)
            or (self.action == "delete" and counts.get("missing", 0))
        )

    @property
    def can_finish(self) -> bool:
        return len(self.pending) == 1 and self.pending[0].can_finish

    def _start(self, target: Any, name: str) -> bool:
        if self.busy:
            return False
        self.cancelled = threading.Event()
        self.worker = threading.Thread(target=target, name=name, daemon=False)
        self.worker.start()
        return True

    def begin(
        self,
        action: str,
        owners: Sequence[str] | str,
        records: Sequence[dict[str, Any]],
        *,
        destination: Path | None = None,
    ) -> bool:
        selected = tuple(
            dict.fromkeys((owners,) if isinstance(owners, str) else owners)
        )
        if (
            action not in {"move", "delete"}
            or not selected
            or any(not owner for owner in selected)
            or self.busy
            or self.phase in {"checking", "working"}
        ):
            return False
        if action == "move" and destination is None:
            return False
        self.dismiss_preview()
        self._bind(action)
        self._observe("requested", "analysis", item_count=len(selected))
        if action == "delete" and not system_trash_available():
            self.phase = "error"
            self.status = f"The {trash_name()} is unavailable. The media and Library card were kept."
            self._observe("needs_attention", "analysis")
            return False
        self.action, self.destination = action, destination
        self.records = copy.deepcopy(list(records))
        self.plan = None
        self.phase = "checking"
        self.status = "Checking the exact saved files…"

        def work() -> None:
            try:
                pending = pending_file_operations(self.journal_directory)
                if pending:
                    self.events.put(("pending", pending))
                    return
                if action == "move":
                    if destination is None:
                        raise ValueError("Move destination is unavailable")
                    plan = plan_move_operation(
                        self.records, selected, destination, cancelled=self.cancelled
                    )
                else:
                    plan = plan_file_operation(
                        self.records, selected, cancelled=self.cancelled
                    )
                self.events.put(("plan", plan))
            except Exception:  # noqa: BLE001 - worker reports a bounded UI outcome
                self.events.put(("error", "The files could not be checked safely."))

        return self._start(work, "vodforge-qt-library-plan")

    def confirm(self, current: Sequence[dict[str, Any]]) -> bool:
        plan = self.plan
        if self.phase != "preview" or plan is None or not self.eligible or self.busy:
            return False
        if tuple(map(record_fingerprint, current)) != plan.snapshot:
            self.reject_confirmation(
                "Library changed. Review the selected files again."
            )
            return False
        self.phase = "working"
        self.uncertain = True
        self.status = "Updating your Library and media…"

        def work() -> None:
            result = None
            error = False
            try:
                if pending_file_operations(self.journal_directory):
                    raise ValueError("An earlier file change needs recovery")
                actual = load_history(self.history_path)
                if tuple(map(record_fingerprint, actual)) != plan.snapshot:
                    raise ValueError("Durable Library changed")
                if self.action == "move":
                    if self.destination is None:
                        raise ValueError("Move destination is unavailable")
                    result = move_files(
                        plan,
                        actual,
                        self.destination,
                        self.history_path,
                        self.journal_directory,
                        cancelled=self.cancelled,
                    )
                else:
                    result = delete_files(
                        plan,
                        actual,
                        self.history_path,
                        self.journal_directory,
                        permanent=False,
                        cancelled=self.cancelled,
                    )
            except Exception:  # noqa: BLE001 - preserve recovery after any worker failure
                error = True
            try:
                actual = load_history(self.history_path)
                pending = pending_file_operations(self.journal_directory)
            except Exception:  # noqa: BLE001 - keep an uncertain receipt for review
                self.events.put(("error", "Library recovery needs attention."))
                return
            self.events.put(("finished", (result, actual, pending, error)))

        started = self._start(work, "vodforge-qt-library-commit")
        if started:
            self._observe("started", "commit")
        return started

    def refresh_recovery(self) -> bool:
        if self.busy or self.phase in {"checking", "working"}:
            return False
        self.dismiss_preview()
        try:
            self.pending = pending_file_operations(self.journal_directory)
        except Exception:  # noqa: BLE001 - malformed private receipts block new work
            self.phase = "error"
            self.uncertain = True
            self.status = "Library file recovery needs attention."
            return False
        self.phase = "recovery" if self.pending else "idle"
        self.uncertain = bool(self.pending)
        self.status = (
            "Review the interrupted file change before starting new work."
            if self.pending
            else ""
        )
        return bool(self.pending)

    def recover(self, *, finish: bool) -> bool:
        if (
            self.phase != "recovery"
            or self.busy
            or len(self.pending) != 1
            or (finish and not self.can_finish)
        ):
            return False
        receipt = self.pending[0].path
        # An explicit recovery is a new decision, including after a restart.
        self._bind("recovery")
        self.phase = "working"
        self.uncertain = True
        self.status = "Verifying the saved file change…"

        def work() -> None:
            error = False
            try:
                actual = load_history(self.history_path)
                if finish:
                    recover_move_cleanup(
                        receipt, actual, self.history_path, cancelled=self.cancelled
                    )
                else:
                    keep_current_file_state(receipt, actual, self.history_path)
            except Exception:  # noqa: BLE001 - never infer file success from an error
                error = True
            try:
                actual = load_history(self.history_path)
                pending = pending_file_operations(self.journal_directory)
            except Exception:  # noqa: BLE001 - keep an uncertain receipt for review
                self.events.put(("error", "Library recovery needs attention."))
                return
            self.events.put(("recovered", (actual, pending, error)))

        started = self._start(work, "vodforge-qt-library-recovery")
        if started:
            self._observe("started", "commit")
        return started

    def poll(self) -> bool:
        changed = False
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            changed = True
            if kind == "plan" and isinstance(payload, FileOperationPlan):
                self.plan = payload
                self.phase = "preview"
                counts = payload.counts
                ready, missing = counts.get("ready", 0), counts.get("missing", 0)
                unknown_roots = sum(
                    item.reason == "hierarchy_root_unknown" for item in payload.items
                )
                if self.action == "move":
                    self.status = f"Destination: {self.destination}. " + move_summary(
                        payload
                    )
                else:
                    owned_files = sum(len(item.artifacts) for item in payload.items)
                    leftover_files = sum(
                        len(item.artifacts)
                        for item in payload.items
                        if item.state == "missing"
                    )
                    self.status = trash_summary(
                        ready, missing, owned_files - leftover_files, leftover_files
                    )
                if not self.eligible and self.action != "move":
                    reasons = []
                    if unknown_roots:
                        reasons.append(
                            "The original archive root is not recorded, so the "
                            "saved folder hierarchy cannot be preserved safely."
                        )
                    if counts.get("unavailable", 0) > unknown_roots:
                        reasons.append("The saved location could not be accessed.")
                    if counts.get("ambiguous", 0):
                        reasons.append(
                            "The saved files could not be matched to one Library item."
                        )
                    if counts.get("changed", 0):
                        reasons.append("The selected Library item has changed.")
                    self.status = (
                        " ".join(reasons) or "No selected files could be verified."
                    )
                    self.status += " No files will change. Find the saved file or remove only its Library card."
            elif kind == "pending":
                self.pending = payload
                self.plan = None
                self.phase = "recovery"
                self.status = "Review the interrupted file change first."
                self._observe("needs_attention", "analysis")
            elif kind == "finished":
                result, actual, pending, error = payload
                reviewed_plan = self.plan
                self.latest_history = actual
                self.pending = pending
                self.uncertain = bool(pending)
                self.plan = None
                self.phase = "recovery" if pending else "error" if error else "done"
                completed = (
                    sum(
                        state in {"completed", "entry_removed"}
                        for _, state in result.outcomes
                    )
                    if result is not None
                    else 0
                )
                if pending or error or result is None or not completed:
                    self._observe("needs_attention", "commit")
                else:
                    self._observe(
                        "completed",
                        "commit",
                        committed_count=completed,
                        skipped_count=len(result.outcomes) - completed,
                    )
                self.status = (
                    "An interrupted file change needs review."
                    if pending
                    else "The file change could not be confirmed. Review Library."
                    if error or result is None
                    else "Library and media updated."
                    if completed
                    else "No files changed. Review the selected item."
                )
                if (
                    self.action == "move"
                    and result is not None
                    and reviewed_plan is not None
                ):
                    self.status = move_summary(reviewed_plan, result.outcomes) + (
                        " An interrupted file change needs review." if pending else ""
                    )
                    if error:
                        self.status += " The saved Library could not be confirmed; review it before continuing."
            elif kind == "recovered":
                actual, pending, error = payload
                self.latest_history = actual
                self.pending = pending
                self.uncertain = bool(pending)
                self.phase = "recovery" if pending else "error" if error else "done"
                self._observe(
                    "needs_attention" if pending or error else "completed", "commit"
                )
                self.status = (
                    "The file change still needs review."
                    if pending
                    else "The recovery could not be confirmed."
                    if error
                    else "Library file state confirmed."
                )
            else:
                self._observe(
                    "needs_attention",
                    "analysis" if self.phase == "checking" else "commit",
                )
                self.phase = "error"
                self.status = str(payload)
        return changed

    def close(self) -> bool:
        self.cancelled.set()
        if self.worker is not None and self.worker.is_alive():
            self.worker.join(timeout=10)
        if self.busy:
            self.status = "Waiting for Library files to stop. Restore the drive or network connection; unfinished files remain protected."
            return False
        self.poll()
        self.dismiss_preview()
        return True
