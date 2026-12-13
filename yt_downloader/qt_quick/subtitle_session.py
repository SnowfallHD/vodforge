"""Generation-owned saved captions; no audio decoder or media mutation."""

from __future__ import annotations

import math
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import Property, QLocale, QObject, Signal, Slot
from PySide6.QtGui import QGuiApplication

from yt_downloader.subtitle_cues import (
    CueTimeline,
    Transcript,
    extract_saved_cues,
    file_identity,
    probe_saved_subtitles,
)


class SubtitleSession(QObject):
    changed = Signal()
    transcriptChanged = Signal()
    page_size = 40
    completed = Signal(object)

    def __init__(self, ffmpeg: str | None, parent: QObject | None = None):
        super().__init__(parent)
        self.ffmpeg = ffmpeg
        self.generation = 0
        self.path: Path | None = None
        self.identity: tuple[int, int, int, int] | None = None
        self.catalog: dict[str, Any] = {"original": None, "translations": []}
        self.enabled = False
        self.selected = -1
        self.loading = False
        self.message = "No saved captions available"
        self.cues: dict[str, CueTimeline] = {}
        self.requests: dict[str, threading.Event] = {}
        self._transcript: Transcript | None = None
        self._stream = -1
        self._first = 0
        self._revision = 0
        self._transcript_error = ""
        self.completed.connect(self._accept)

    def load(self, path: Path | None, summary: Any = None) -> None:
        for event in self.requests.values():
            event.set()
        self.requests.clear()
        self.generation += 1
        self.closeTranscript()
        self.path = path
        self.catalog = {"original": None, "translations": []}
        self.enabled = False
        self.selected = -1
        self.cues.clear()
        self.loading = bool(path and self.ffmpeg)
        self.message = (
            "Reading saved captions…" if self.loading else "No saved captions available"
        )
        try:
            self.identity = file_identity(path) if path else None
        except OSError:
            self.identity = None
            self.loading = False
            self.message = "Saved file is unavailable"
        self.changed.emit()
        if self.loading:
            self._start(
                "catalog",
                lambda cancel: probe_saved_subtitles(
                    cast(str, self.ffmpeg), cast(Path, path), cancel, summary
                ),
            )

    def _start(self, role: str, work: Callable[[threading.Event], Any]) -> None:
        previous = self.requests.get(role)
        if previous:
            previous.set()
        cancel: threading.Event = threading.Event()
        self.requests[role] = cancel
        generation, path, identity = self.generation, self.path, self.identity
        self.changed.emit()

        def run():
            try:
                if not path or file_identity(path) != identity:
                    raise ValueError("Saved file changed")
                result = work(cancel)
                if file_identity(path) != identity:
                    raise ValueError("Saved file changed")
                error = False
            except (OSError, ValueError, TypeError, RuntimeError):
                result, error = None, True
            if not cancel.is_set():
                self.completed.emit((generation, role, cancel, result, error))

        threading.Thread(target=run, daemon=True, name="saved-subtitles").start()

    @Slot(object)
    def _accept(self, payload: tuple[int, str, threading.Event, Any, bool]) -> None:
        generation, role, cancel, result, error = payload
        if (
            generation != self.generation
            or self.requests.get(role) is not cancel
            or cancel.is_set()
        ):
            return
        self.requests.pop(role)
        if role == "transcript":
            if error:
                self._transcript = None
                self._transcript_error = (
                    "Couldn’t read this saved track. Check the file and try again."
                )
            else:
                self._transcript = result
            self.transcriptChanged.emit()
            return
        if role == "catalog":
            self.loading = False
            if not error:
                self.catalog = result
                for row in self.catalog["translations"]:
                    language = QLocale.languageToString(
                        QLocale(row["language"]).language()
                    )
                    if language != "C":
                        row["label"] = f"{language} · Track {row['index'] + 1}"
            labels = [row["label"] for row in self.catalog["translations"]]
            for number, row in enumerate(self.catalog["translations"], 1):
                if labels.count(row["label"]) > 1:
                    row["label"] += f" ({number})"
            if error:
                self.message = "Saved captions unavailable"
            elif self.catalog["original"]:
                self.message = ""
            elif self.catalog.get("readable"):
                self.message = "Original track unknown. Choose a saved track in Sub."
            else:
                self.message = "No supported text tracks in this file"
        elif error:
            if role == "original":
                self.enabled = False
            else:
                self.selected = -1
            self.cues.pop(role, None)
            self.message = "Saved subtitle text could not be read. Try again."
        else:
            self.cues[role] = CueTimeline(result)
            self.message = ""
        self.changed.emit()

    @Property(cast(type, "QVariantMap"), notify=changed)
    def state(self) -> dict[str, Any]:
        readable = self._track_options()
        return {
            "generation": self.generation,
            "readable": readable,
            "originalAvailable": bool(self.catalog["original"]),
            "originalEnabled": self.enabled,
            # A file can contain readable text without identifying the
            # original. Let Sub select it without inventing a language role.
            "subtitleTracks": self.catalog["translations"]
            if self.catalog["original"]
            else readable,
            "subtitleIndex": self.selected,
            "loading": self.loading,
            "message": self.message,
            "originalPending": "original" in self.requests,
            "subtitlePending": "translation" in self.requests,
        }

    @Slot()
    def toggleOriginal(self) -> None:
        original = self.catalog["original"]
        if not original:
            return
        self.enabled = not self.enabled
        if (
            self.enabled
            and "original" not in self.cues
            and "original" not in self.requests
        ):
            self._start(
                "original",
                lambda cancel: extract_saved_cues(
                    cast(str, self.ffmpeg),
                    cast(Path, self.path),
                    original["index"],
                    cancel,
                ),
            )
        self.changed.emit()

    @Slot(int)
    def selectSubtitle(self, index: int) -> None:
        if index == self.selected:
            return
        row = next(
            (row for row in self.state["subtitleTracks"] if row["index"] == index), None
        )
        if index != -1 and row is None:
            return
        previous = self.requests.pop("translation", None)
        if previous:
            previous.set()
        self.selected = index
        self.cues.pop("translation", None)
        if row:
            self._start(
                "translation",
                lambda cancel: extract_saved_cues(
                    cast(str, self.ffmpeg), cast(Path, self.path), index, cancel
                ),
            )
        self.changed.emit()

    @Slot(float, result="QVariantMap")
    def textAt(self, position_ms: float) -> dict[str, str]:
        if not math.isfinite(position_ms) or position_ms < 0:
            return {"original": "", "translation": ""}
        return {
            "original": self.cues.get("original", CueTimeline()).text_at(
                int(position_ms)
            )
            if self.enabled
            else "",
            "translation": self.cues.get("translation", CueTimeline()).text_at(
                int(position_ms)
            )
            if self.selected >= 0
            else "",
        }

    def _track_options(self) -> list[dict[str, Any]]:
        original = (self.catalog.get("original") or {}).get("index")
        tracks = []
        for row in self.catalog.get("readable", []):
            index = row["index"]
            language = row["language"]
            name = (
                QLocale.languageToString(QLocale(language).language())
                if language
                else ""
            )
            if not name or name == "C":
                name = language.upper() if language else "Language unknown"
            prefix = "Original · " if index == original else ""
            tracks.append(
                {"index": index, "label": f"{prefix}{name} · Track {index + 1}"}
            )
        return sorted(tracks, key=lambda row: row["index"] != original)

    @Slot()
    def closeTranscript(self) -> None:
        previous = self.requests.pop("transcript", None)
        if previous:
            previous.set()
        self._transcript = None
        self._transcript_error = ""
        self._stream = -1
        self._first = 0
        self._revision += 1
        self.transcriptChanged.emit()

    @Slot(int, int, str)
    def searchTranscript(self, generation: int, index: int, phrase: str) -> None:
        if generation != self.generation or len(phrase) > 160:
            return
        if (
            not self.ffmpeg
            or not self.path
            or not any(
                row["index"] == index for row in self.catalog.get("readable", [])
            )
        ):
            return
        ffmpeg, path = self.ffmpeg, self.path
        prior = self._transcript if index == self._stream else None
        original = (self.catalog.get("original") or {}).get("index")
        timeline = (
            self.cues.get("original")
            if index == original
            else self.cues.get("translation")
            if index == self.selected
            else None
        )
        self.closeTranscript()
        self._stream = index

        def search(cancel: threading.Event) -> Transcript:
            if prior is not None:
                cues = prior.cues
            elif timeline is not None:
                cues = timeline.cues
            else:
                cues = extract_saved_cues(ffmpeg, path, index, cancel)
            return Transcript.search(cues, phrase, cancel)

        self._start("transcript", search)
        self.transcriptChanged.emit()

    @Property(cast(type, "QVariantMap"), notify=transcriptChanged)
    def transcript(self) -> dict[str, Any]:
        current = self._transcript
        return {
            "revision": self._revision,
            "pending": "transcript" in self.requests,
            "error": self._transcript_error,
            "first": self._first,
            "count": len(current.matches) if current else 0,
            "phrase": current.phrase if current else "",
            "rows": [
                {**row, "revision": self._revision}
                for row in current.page(self._first, self.page_size)
            ]
            if current
            else [],
        }

    @Slot(int, int)
    def turnTranscriptPage(self, revision: int, direction: int) -> None:
        if (
            revision != self._revision
            or not self._transcript
            or direction not in (-1, 1)
        ):
            return
        new = self._first + direction * self.page_size
        if 0 <= new < len(self._transcript.matches):
            self._first = new
            self._revision += 1
            self.transcriptChanged.emit()

    @Slot(int, int, result=int)
    def transcriptTime(self, revision: int, number: int) -> int:
        current = self._transcript
        if (
            revision != self._revision
            or not current
            or not self._first
            <= number
            < min(self._first + self.page_size, len(current.matches))
        ):
            return -1
        return current.cues[current.matches[number][0]].start_ms

    @Slot(int, int, result=bool)
    def copyTranscriptLine(self, revision: int, number: int) -> bool:
        time_ms = self.transcriptTime(revision, number)
        if time_ms < 0 or self._transcript is None:
            return False
        clipboard = QGuiApplication.clipboard()
        if clipboard is None:
            return False
        seconds = time_ms // 1000
        timestamp = f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"
        text = self._transcript.page(number, 1)[0]["text"]
        clipboard.setText(f"{timestamp}  {text}")
        return True
