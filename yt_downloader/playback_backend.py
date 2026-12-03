from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .failure_diagnostics import FailureDiagnostic


class MediaPlayerError(RuntimeError):
    """User-facing failure with optional bounded original-provider provenance."""

    def __init__(
        self, message: str, *, diagnostic: FailureDiagnostic | None = None
    ) -> None:
        super().__init__(message)
        self.diagnostic = diagnostic


PlaybackStatus = Literal[
    "Idle",
    "Ready",
    "Starting",
    "Playing",
    "Paused",
    "Stopped",
    "Ended",
    "Failed",
    "Closed",
]


@dataclass(frozen=True, slots=True)
class PlaybackSnapshot:
    """Immutable rendering value derived from the media engine's current state."""

    path: Path | None
    status: PlaybackStatus
    position: float
    duration: float
