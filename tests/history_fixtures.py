"""On-disk fixtures for recovery of history journals from earlier releases."""

import json
from pathlib import Path

from yt_downloader.history import pending_history_path


def write_pending_history(ledger: Path, *operations: dict) -> None:
    path = pending_history_path(ledger)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": 1, "operations": operations}), encoding="utf-8"
    )
