"""Recover the Library at startup and publish durable completed-output history."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from .archive_observations import history_operation
from .history import (
    HistoryError,
    HistoryRepair,
    file_operations_pending,
    load_history,
    save_history,
)

# Problems with the file's contents, which only a newer version may understand.
_UNREADABLE_CAUSES = frozenset(
    {
        "malformed_json",
        "invalid_encoding",
        "invalid_structure",
        "unsupported_schema",
        "limit_exceeded",
    }
)


class LibraryHistory:
    def __init__(self, path: Path, telemetry: Any = None) -> None:
        self.history_path = path
        self.product_telemetry = telemetry
        self.download_history: list[dict[str, Any]] = []
        self.blocked = False
        self.notice = ""
        # Shown once, and unlike `notice` it does not hold up new work.
        self.repair_notice = ""
        self._blocked_cause = ""

    @property
    def unreadable(self) -> bool:
        """The saved Library can't be read, and no file move is unfinished."""
        if not self.blocked or self._blocked_cause not in _UNREADABLE_CAUSES:
            return False
        try:
            return not file_operations_pending(self.history_path)
        except (OSError, ValueError):
            return False

    def _repaired(self, operation: str, repair: HistoryRepair, error: Any) -> None:
        restored = {
            0: "None of it could be read",
            1: "The 1 readable item was restored",
        }.get(repair.items, f"The {repair.items:,} readable items were restored")
        self.repair_notice = (
            "Your Library list was damaged, which can happen when a computer loses "
            f"power. {restored}, and the damaged list was kept as "
            f"{repair.kept.name}. Your saved videos and audio were not touched. "
            "Use Import in the Library to add anything missing."
        )
        self._observe(
            "recovered", operation, "startup", item_count=repair.items, error=error
        )

    def _observe(
        self, action: str, operation: str, boundary: str, **kwargs: Any
    ) -> None:
        history_operation(self.product_telemetry, action, operation, boundary, **kwargs)

    def load(self) -> bool:
        operation = str(uuid.uuid4())
        self._observe("started", operation, "startup")
        try:
            self.download_history = load_history(
                self.history_path,
                on_recovered=lambda count: self._observe(
                    "recovered", operation, "startup", item_count=count
                ),
                on_repaired=lambda repair, error: self._repaired(
                    operation, repair, error
                ),
            )
        except (HistoryError, OSError, ValueError) as error:
            self.blocked = True
            self.download_history = []
            self.notice = "Library data needs attention before new work. The existing files were left untouched."
            if not isinstance(error, HistoryError):
                # Keep the original as the cause, so its reason (access denied,
                # disk full) reaches telemetry instead of an empty wrapper.
                wrapped = HistoryError("Library recovery needs attention.")
                wrapped.__cause__ = error
                error = wrapped
            self._blocked_cause = error.cause
            self._observe("failed", operation, "startup", error=error)
            return False
        self.blocked = False
        self.notice = ""
        self._observe("completed", operation, "startup")
        return True

    def publish(
        self,
        records: list[dict[str, Any]],
        *,
        previous: list[dict[str, Any]] | None = None,
    ) -> None:
        if self.blocked:
            raise HistoryError("History recovery must finish before new work.")
        self.download_history = save_history(
            self.history_path,
            records,
            self.download_history if previous is None else previous,
        )
