"""Recover the Library at startup and publish durable completed-output history."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from .archive_observations import history_operation
from .history import (
    HistoryError,
    load_history,
    save_history,
)


class LibraryHistory:
    def __init__(self, path: Path, telemetry: Any = None) -> None:
        self.history_path = path
        self.product_telemetry = telemetry
        self.download_history: list[dict[str, Any]] = []
        self.blocked = False
        self.notice = ""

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
