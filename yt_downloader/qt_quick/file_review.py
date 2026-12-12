"""Modal Library check. File IO and digest calculations stay off the GUI thread."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from threading import Event
from typing import Any, cast

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from yt_downloader.archive_work import ArchiveWorkOwner
from yt_downloader.history import MAX_HISTORY_ITEMS, history_archive_owner
from yt_downloader.library_verification import FileReport, verify_files

_LIST = cast(type, "QVariantList")


def _check(event: Event) -> None:
    if event.is_set():
        raise InterruptedError


class FileReview(QObject):
    changed = Signal()
    filesChanged = Signal()

    def __init__(self, history: Callable[[], list[dict[str, Any]]]) -> None:
        super().__init__()
        self._history = history
        self._work: ArchiveWorkOwner | None = None
        self._report: FileReport | None = None
        self._progress = [0, 0]
        self._phase = ""
        self._message = ""
        self._count = 0

    @Property(str, notify=changed)
    def phase(self) -> str:
        return self._phase

    @Property(str, notify=changed)
    def message(self) -> str:
        return self._message

    @Property(float, notify=changed)
    def progress(self) -> float:
        return self._count / max(1, self._progress[1])

    @Property(str, notify=filesChanged)
    def summary(self) -> str:
        return self._report.summary if self._report else ""

    @Property(_LIST, notify=filesChanged)
    def files(self) -> list[dict[str, Any]]:
        return (
            [item.display_row() for item in self._report.files] if self._report else []
        )

    @Property(QUrl, notify=filesChanged)
    def playlistFolder(self) -> QUrl:
        folder = self._report.playlist_folder if self._report else None
        return QUrl.fromLocalFile(str(folder)) if folder else QUrl()

    @Property(int, notify=filesChanged)
    def playlistCount(self) -> int:
        return sum(item.playable for item in self._report.files) if self._report else 0

    def _status(self, phase: str, message: str) -> None:
        self._message = message
        self._phase = phase
        self.changed.emit()

    @Slot(_LIST)
    def begin(self, owners: list[str]) -> None:
        if self._phase in {"saving", "checking"}:
            return
        self.reset()
        if (
            not owners
            or len(owners) > MAX_HISTORY_ITEMS
            or not all(isinstance(owner, str) for owner in owners)
        ):
            self._status("error", "Select saved files in the Library first.")
            return
        wanted = set(owners)
        matches: dict[str, dict[str, Any]] = {}
        for row in self._history():
            key = history_archive_owner(row)
            if key in wanted:
                if key in matches:
                    self._status(
                        "error",
                        "Some saved locations are ambiguous. Check them in My Files first.",
                    )
                    return
                matches[key] = row
        if len(matches) != len(owners):
            self._status("error", "The selection changed. Select the files again.")
            return
        records = tuple(matches[owner] for owner in owners)
        progress = self._progress = [0, len(records)]

        def run(cancel: Event) -> FileReport:
            def update(index: int, _total: int) -> None:
                progress[0] = index

            return verify_files(records, lambda: _check(cancel), update)

        if self._work is None:
            self._work = ArchiveWorkOwner()
        if self._work.submit("verify", run) is None:
            self._status("error", "The last check is finishing. Try again in a moment.")
            return
        self._status("checking", "Reading saved files…")

    @Slot(QUrl, str)
    def save(self, url: QUrl, kind: str) -> None:
        report = self._report
        if self._phase != "ready" or report is None or self._work is None:
            return
        if not url.isLocalFile() or url.host() or url.hasQuery() or url.hasFragment():
            self._status("ready", "Choose a local destination.")
            return
        destination = Path(url.toLocalFile())

        def write(cancel: Event) -> str:
            try:
                report.save(destination, kind, lambda: _check(cancel))
            except FileExistsError:
                return "That file already exists. Choose another name to preserve it."
            except ValueError as exc:
                return str(exc)
            except (RuntimeError, OSError):
                return "Could not save the file. Check the folder access and choose a new name."
            return f"Saved {destination.name}"

        if self._work.submit("save", write) is not None:
            self._status("saving", "Saving the local export…")

    def poll(self) -> None:
        if not self._work or self._phase not in {"checking", "saving"}:
            return
        if result := self._work.poll():
            if result.kind == "verify" and isinstance(result.value, FileReport):
                self._report = result.value
                self.filesChanged.emit()
                self._status("ready", "")
            elif result.kind == "save":
                self._status("ready", result.value or "Could not save the export.")
            else:
                self._status(
                    "error",
                    "File checking ended early. Check your drives and try again.",
                )
        elif self._phase == "checking" and self._progress[0] != self._count:
            self._count = self._progress[0]
            self._status(
                "checking", f"Checking file {self._count:,} of {self._progress[1]:,}…"
            )

    @Slot()
    def reset(self) -> None:
        if self._work:
            self._work.cancel()
        self._report = None
        self._count = 0
        self._progress = [0, 0]
        self.filesChanged.emit()
        self._status("", "")

    def close(self) -> None:
        if self._work:
            self._work.close()
