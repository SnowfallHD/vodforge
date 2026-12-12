"""Qt handoff for the existing metadata-only provider preview operation."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from yt_downloader.archive_work import ArchiveWorkOwner
from yt_downloader.cookie_inputs import cookie_inputs_for_source
from yt_downloader.download_service import (
    ProviderNetworkCoordinator,
    QueueLogger,
    download_link_error,
    fetch_metadata_preview,
    format_ytdlp_user_error,
    iter_video_infos,
    playlist_choice_rows,
)
from yt_downloader.failure_diagnostics import FailureDiagnostic, capture_failure
from yt_downloader.history import MAX_HISTORY_ITEMS, sanitize_durable_text
from yt_downloader.library_diagnostics import begin_metadata_preview
from yt_downloader.models import CookieSource, DownloadJob, OutputType
from yt_downloader.playlist_review import review_playlist_rows
from yt_downloader.playlist_selection import (
    PlaylistSelection,
    picker_playlist_id,
    playlist_lookup_url,
)
from yt_downloader.run_identity import job_output_profile, job_output_variant

# The link in the box can't be previewed (empty, incomplete, or a playlist link
# while playlists are ignored). The user is told why; this is not a fault.
_INPUT_REFUSED = FailureDiagnostic(reason="invalid_input", stage="preparation")


class QtMetadataPreview:
    """One current request; metadata is transient until a run is admitted."""

    def __init__(self, coordinator: ProviderNetworkCoordinator) -> None:
        self._coordinator = coordinator
        self._work = ArchiveWorkOwner()
        self.phase = "idle"
        self.message = ""
        self.info: dict[str, Any] | None = None
        self.product_telemetry: Any | None = None
        self._observation: Any | None = None

    def begin(
        self,
        url: str,
        output_type: OutputType,
        *,
        ignore_playlists: bool,
        cookie_source: CookieSource,
        cookie_file: Path | None,
        cookie_browser: str | None,
        ffmpeg: str | None,
        deno: str | None,
    ) -> bool:
        source = url.strip()
        parsed = urlparse(source)
        if self._work.busy:
            self.message = "A metadata preview is already running."
            return False
        observation = begin_metadata_preview(self.product_telemetry)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            self.message = "Paste a complete video URL first."
            observation.emit("rejected", "validation", failure_detail=_INPUT_REFUSED)
            return False
        if error := download_link_error(source, single_video_only=ignore_playlists):
            self.message = error
            observation.emit("rejected", "validation", failure_detail=_INPUT_REFUSED)
            return False
        try:
            cookies = cookie_inputs_for_source(
                cookie_source, cookie_file, cookie_browser
            )
        except (OSError, RuntimeError, ValueError) as exc:
            self.message = str(exc)
            observation.emit(
                "rejected",
                "validation",
                failure_detail=capture_failure(exc, stage="preparation"),
            )
            return False

        def work(cancelled: Any) -> dict[str, Any]:
            try:
                info = fetch_metadata_preview(
                    source,
                    output_type,
                    ignore_playlists=ignore_playlists,
                    cookie_inputs=cookies,
                    ffmpeg=ffmpeg,
                    deno=deno,
                    logger=QueueLogger(None),
                    coordinator=self._coordinator,
                    should_abort=cancelled.is_set,
                )
            except Exception as exc:  # noqa: BLE001 - provider errors become user-facing state
                return {
                    "error": format_ytdlp_user_error(exc),
                    "failure": capture_failure(exc, stage="analysis"),
                }
            return {"info": info}

        if self._work.submit("metadata_preview", work) is None:
            self.message = "A metadata preview is already running."
            observation.emit("rejected", "launch")
            return False
        self._observation = observation
        observation.emit("admitted", "launch")
        self.phase = "loading"
        self.message = "Fetching title, creator, and thumbnail…"
        self.info = None
        return True

    def poll(self) -> bool:
        result = self._work.poll()
        if result is None:
            return False
        payload = result.value if isinstance(result.value, dict) else {}
        info = payload.get("info")
        observation, self._observation = self._observation, None
        if isinstance(info, dict) and info and iter_video_infos(info):
            self.phase = "complete"
            self.message = "Preview complete — no media has been downloaded."
            self.info = info
            if observation is not None:
                observation.emit("completed", "completed")
        else:
            self.phase = "failed"
            self.message = str(
                payload.get("error") or "Metadata preview returned no usable item."
            )
            self.info = None
            if observation is not None:
                detail = payload.get("failure")
                observation.emit(
                    "rejected",
                    "launch",
                    failure_detail=detail
                    if isinstance(detail, FailureDiagnostic)
                    # The provider answered but nothing in it can be previewed.
                    else FailureDiagnostic(
                        reason="source_unavailable", stage="analysis"
                    ),
                )
        return True

    def close(self) -> None:
        if self._observation is not None:
            self._observation.emit("cancelled", "confirmation")
            self._observation = None
        self._work.close()


class QtPlaylistPicker:
    """Read a flat listing on demand. Only a confirmed subset becomes a job."""

    def __init__(self, coordinator: ProviderNetworkCoordinator) -> None:
        self.coordinator = coordinator
        self.work: ArchiveWorkOwner | None = None
        self.source = ""
        self.title = ""
        self.rows: list[dict[str, Any]] = []
        self.message = ""
        self.summary: dict[str, Any] = {}
        self._progress = [""]
        self._variant = ""
        self._destination: Path | None = None
        self.from_library = False

    def reset(self) -> None:
        if self.work is not None:
            self.work.cancel()
        self.source = self.title = self.message = ""
        self.rows = []
        self.summary = {}
        self._progress = [""]
        self._variant = ""
        self._destination = None
        self.from_library = False

    def begin(
        self,
        url: str,
        cookies: tuple[bool, Path | None, str | None],
        deno: str | None,
        *,
        job: DownloadJob | None = None,
        history: tuple[dict[str, Any], ...] = (),
        from_library: bool = False,
    ) -> None:
        playlist_id = picker_playlist_id(url)
        canonical = playlist_lookup_url(url)
        if self.work is None:
            self.work = ArchiveWorkOwner()
        self.reset()
        progress = self._progress

        def fetch(cancelled: Any) -> dict[str, Any]:
            def check() -> None:
                if cancelled.is_set():
                    raise InterruptedError

            def report(index: int, count: int) -> None:
                progress[0] = f"Checking saved files · {index + 1:,} of {count:,}"

            try:
                info = (
                    fetch_metadata_preview(
                        canonical,
                        OutputType.MP4,
                        ignore_playlists=False,
                        cookie_inputs=cookies,
                        ffmpeg=None,
                        deno=deno,
                        logger=QueueLogger(None),
                        coordinator=self.coordinator,
                        should_abort=cancelled.is_set,
                        flat_playlist=True,
                    )
                    or {}
                )
                check()
                rows, counts = review_playlist_rows(
                    playlist_choice_rows(info, canonical),
                    playlist_id,
                    history,
                    job,
                    check=check,
                    progress=report,
                )
                free = ""
                if job:
                    try:
                        available = shutil.disk_usage(job.output_dir).free
                        free = f"{available / 1_000_000_000:.1f} GB free"
                    except OSError:
                        pass
                check()
                return {
                    "rows": rows,
                    "summary": {
                        **counts,
                        "isMix": playlist_id.startswith("RD"),
                        "remaining": max(0, MAX_HISTORY_ITEMS - len(history)),
                        "profile": job_output_profile(job) if job else "",
                        "destination": str(job.output_dir) if job else "",
                        "free": free,
                    },
                    "variant": job_output_variant(job) if job else "",
                    "title": sanitize_durable_text(info.get("title") or playlist_id)[
                        :500
                    ],
                }
            except (ValueError, RuntimeError, OSError) as exc:
                return {"error": format_ytdlp_user_error(exc)}

        if self.work.submit("playlist_choices", fetch) is None:
            raise ValueError("The previous lookup is finishing. Try again in a moment.")
        self.source = url.strip()
        self.message = "Reading playlist…"
        self.from_library = from_library
        self._destination = job.output_dir if job else None

    def poll(self) -> bool:
        result = self.work.poll() if self.work is not None else None
        if result is None:
            message = self._progress[0]
            if message and message != self.message:
                self.message = message
                return True
            return False
        self._progress = [""]
        value = result.value if isinstance(result.value, dict) else {}
        self.rows = value.get("rows", [])
        self.summary = value.get("summary", {})
        self._variant = value.get("variant", "")
        self.title = value.get("title", "")
        self.message = (
            ""
            if self.rows
            else value.get("error")
            or "Could not read the playlist. Check access and try again."
        )
        return True

    def check_output(self, job: DownloadJob) -> None:
        if self._destination != job.output_dir or self._variant != job_output_variant(
            job
        ):
            raise ValueError("Output settings changed. Review the playlist again.")

    def selection(self, source: str, positions: list[Any]) -> PlaylistSelection:
        if (
            not self.source
            or self.source != source.strip()
            or not positions
            or any(type(i) is not int for i in positions)
        ):
            raise ValueError("Choose videos from the current playlist.")
        wanted = set(positions)
        items = [
            (r["position"], r["id"])
            for r in self.rows
            if r["id"] and r["position"] in wanted
        ]
        if len(items) != len(positions):
            raise ValueError("The playlist selection changed. Choose the videos again.")
        return PlaylistSelection.from_record(
            {
                "playlist_id": picker_playlist_id(source),
                "title": self.title,
                "items": items,
            },
            source,
        )

    def close(self) -> None:
        if self.work is not None:
            self.work.close()
