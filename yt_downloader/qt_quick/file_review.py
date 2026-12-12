"""Modal Library check. File IO and digest calculations stay off the GUI thread."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from threading import Event
from typing import Any, cast

from PySide6.QtCore import Property, QMimeData, QObject, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDrag, QGuiApplication

from yt_downloader.archive_work import ArchiveWorkOwner
from yt_downloader.history import (
    MAX_HISTORY_ITEMS,
    history_archive_owner,
    history_output_path,
)
from yt_downloader.library_verification import (
    FileReport,
    remember_measurements,
    verify_files,
)

_LIST = cast(type, "QVariantList")


def _check(event: Event) -> None:
    if event.is_set():
        raise InterruptedError


def _file_links(paths: tuple[Path, ...]) -> QMimeData:
    """Qt supplies the native file types. Never attach the source records."""
    urls = []
    for path in paths:
        url = QUrl.fromLocalFile(str(path))
        if (
            not path.is_absolute()
            or not url.isValid()
            or not url.isLocalFile()
            or url.host()
            or url.hasQuery()
            or url.hasFragment()
            or Path(url.toLocalFile()) != path
        ):
            raise ValueError("Choose files on a local drive to copy or drag.")
        urls.append(url)
    data = QMimeData()
    data.setUrls(urls)
    return data


def _offer_files(data: QMimeData, drag: bool) -> str:
    if not drag:
        clipboard = QGuiApplication.clipboard()
        wanted = data.urls()
        clipboard.setMimeData(data)
        placed = clipboard.mimeData()
        if not placed or placed.urls() != wanted:
            return "Could not copy these files. Try dragging them to your editor."
        return "File links copied. Paste in a folder or an app that accepts files."
    window = QGuiApplication.focusWindow()
    if window is None or not QGuiApplication.mouseButtons() & Qt.MouseButton.LeftButton:
        return "Hold the mouse button while dragging files to another app."
    transfer = QDrag(window)
    transfer.setMimeData(data)
    try:
        transfer.exec(Qt.DropAction.CopyAction)
    finally:
        transfer.deleteLater()
    return ""


class FileReview(QObject):
    changed = Signal()
    filesChanged = Signal()
    measurementsFinished = Signal(object)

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

    @Property(int, notify=filesChanged)
    def absentCount(self) -> int:
        """A negative value distinguishes a Library check from a playlist snapshot."""
        if self._report is None or self._report.not_listed is None:
            return -1
        return self._report.not_listed

    @property
    def relocation(self) -> FileReport | None:
        return self._report if self._phase == "ready" else None

    @Property(str, notify=filesChanged)
    def previousFolder(self) -> str:
        return str(self._report.previous_folder or "") if self._report else ""

    @Property(int, notify=filesChanged)
    def locateCount(self) -> int:
        return len(self._report.to_locate) if self._report else 0

    @Property(int, notify=filesChanged)
    def measuredCount(self) -> int:
        return len(self._report.measured) if self._report else 0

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

    def present_listing(self, report: FileReport | None) -> bool:
        """Keep the current selection intact while exporting the entire listing."""
        if (
            self._phase
            or report is None
            or report.not_listed is None
            or not report.files
        ):
            return False
        if self._work is None:
            self._work = ArchiveWorkOwner()
        self._ready(report)
        return True

    def _ready(self, report: FileReport) -> None:
        self._report = report
        self.filesChanged.emit()
        self._status("ready", "")

    @Slot(_LIST)
    def begin(self, owners: list[str]) -> None:
        if self._phase not in {"", "ready", "error"}:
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

    def remember(self, history_path: Path) -> bool:
        report = self._report
        if (
            self._phase != "ready"
            or not report
            or not report.measured
            or not self._work
        ):
            return False
        records = [dict(row) for row in self._history()]
        progress = self._progress = [0, len(report.measured)]
        self._count = 0

        def run(cancel: Event) -> tuple[list[dict[str, Any]], FileReport]:
            def update(index: int, _total: int) -> None:
                progress[0] = index

            return remember_measurements(
                report, history_path, records, lambda: _check(cancel), update
            )

        if self._work.submit("baseline", run) is None:
            return False
        self._status("remembering", "Rechecking your files before saving checksums…")
        return True

    @Slot()
    def stopRemembering(self) -> None:
        if self._phase == "remembering" and self._work:
            self._work.cancel(retire_result=False)
            self._status("stopping", "Stopping the file check…")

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
        else:
            self._status("ready", "The last check is finishing. Try again in a moment.")

    @Slot(bool)
    def offerFiles(self, drag: bool) -> None:
        report = self._report
        if self._phase != "ready" or not report or not self._work:
            return

        def prepare(cancel: Event) -> str | tuple[Path, ...]:
            try:
                return report.checked_paths(lambda: _check(cancel))
            except InterruptedError:
                raise
            except (OSError, ValueError):
                return "A file moved or changed. Check the files again."

        if self._work.submit("drag" if drag else "copy", prepare) is not None:
            self._status("dragging" if drag else "copying", "Checking file locations…")
        else:
            self._status("ready", "The last check is finishing. Try again in a moment.")

    @Slot()
    def cancelDrag(self) -> None:
        if self._phase == "dragging" and self._work:
            self._work.cancel()
            self._status("ready", "")

    def _offer(self, paths: tuple[Path, ...], *, drag: bool) -> None:
        report = self._report
        if not report:
            return
        expected = {item.owner: item.path for item in report.files if item.playable}
        seen: set[str] = set()
        for row in self._history():
            owner = history_archive_owner(row)
            if owner not in expected:
                continue
            if owner in seen or expected[owner] != history_output_path(row):
                self._status("ready", "The Library changed. Check the files again.")
                return
            seen.add(owner)
        if expected.keys() != seen:
            self._status("ready", "The Library changed. Check the files again.")
            return
        try:
            data = _file_links(paths)
        except ValueError as exc:
            self._status("ready", str(exc))
            return
        # Native drag enters a nested event loop. Consume this result first,
        # then honor a close, reset or selection change during that loop.
        self._status("offering", "")
        if self._report is not report or self._phase != "offering":
            return
        try:
            message = _offer_files(data, drag)
        except RuntimeError:
            message = "Could not share files with the desktop. Try again."
        if self._report is report and self._phase == "offering":
            self._status("ready", message)

    def poll(self) -> None:
        if not self._work or self._phase not in {
            "checking",
            "remembering",
            "stopping",
            "saving",
            "dragging",
            "copying",
        }:
            return
        if result := self._work.poll():
            if result.kind == "baseline":
                if result.error or not isinstance(result.value, tuple):
                    stopped = self._phase == "stopping"
                    self.measurementsFinished.emit(None)
                    self._status(
                        "ready",
                        "Cancelled. No checksums saved."
                        if stopped
                        else "Could not save checksums. Check your files and Library again.",
                    )
                else:
                    updated, report = result.value
                    self.measurementsFinished.emit(updated)
                    self._report = report
                    self.filesChanged.emit()
                    self._status(
                        "ready",
                        "First checksums saved. Future checks can detect changes to these files.",
                    )
            elif result.kind == "verify" and isinstance(result.value, FileReport):
                self._ready(result.value)
            elif result.kind in {"drag", "copy"} and isinstance(result.value, tuple):
                self._offer(result.value, drag=result.kind == "drag")
            elif result.kind in {"drag", "copy"}:
                self._status("ready", result.value or "Could not prepare these files.")
            elif result.kind == "save":
                self._status("ready", result.value or "Could not save the export.")
            else:
                self._status(
                    "error",
                    "File checking ended early. Check your drives and try again.",
                )
        elif (
            self._phase in {"checking", "remembering"}
            and self._progress[0] != self._count
        ):
            self._count = self._progress[0]
            label = "Rechecking" if self._phase == "remembering" else "Checking"
            self._status(
                self._phase, f"{label} file {self._count:,} of {self._progress[1]:,}…"
            )

    @Slot()
    def reset(self) -> None:
        if self._phase in {"remembering", "stopping"}:
            return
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
