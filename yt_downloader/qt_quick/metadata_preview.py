"""Qt handoff for the existing metadata-only provider preview operation."""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

from PySide6.QtCore import QLocale

from yt_downloader.archive_work import ArchiveWorkOwner
from yt_downloader.audio_tracks import audio_track_key, has_audio, track_role_label
from yt_downloader.channel_review import ChannelPages, review_channel
from yt_downloader.cookie_inputs import cookie_inputs_for_source
from yt_downloader.download_service import (
    ProviderNetworkCoordinator,
    QueueLogger,
    build_encoding_summary_metadata,
    download_link_error,
    fetch_metadata_preview,
    format_ytdlp_user_error,
    iter_video_infos,
    plan_source_media,
    playlist_choice_rows,
)
from yt_downloader.export_planning import SourceCopyUnavailable, source_format_rows
from yt_downloader.failure_diagnostics import FailureDiagnostic, capture_failure
from yt_downloader.history import MAX_HISTORY_ITEMS, sanitize_durable_text
from yt_downloader.library_diagnostics import begin_metadata_preview
from yt_downloader.library_state import PROJECTION_OWNER_KEY
from yt_downloader.library_verification import FileReport
from yt_downloader.models import (
    CookieSource,
    DownloadJob,
    ExportMode,
    ExportPlan,
    OutputType,
)
from yt_downloader.playlist_review import review_playlist_rows
from yt_downloader.playlist_selection import (
    PlaylistSelection,
    picker_playlist_id,
    playlist_lookup_url,
    youtube_link,
)
from yt_downloader.run_identity import job_output_profile, job_output_variant

# The link in the box can't be previewed (empty, incomplete, or a playlist link
# while playlists are ignored). The user is told why; this is not a fault.
_INPUT_REFUSED = FailureDiagnostic(reason="invalid_input", stage="preparation")


def language_label(code: str) -> str:
    language = QLocale(code).language()
    return (
        QLocale.languageToString(language) if language != QLocale.Language.C else code
    )


def _track_choices(
    info: dict[str, Any], url: str, output: OutputType
) -> list[dict[str, str]]:
    link = youtube_link(url)
    if link.playlist or len(link.video) != 11 or link.video != info.get("id"):
        return []
    keys = set()
    for row in source_format_rows(info):
        if row.get("has_drm") or not row.get("format_id") or not has_audio(row):
            continue
        if output == OutputType.ORIGINAL and (
            row.get("vcodec") != "none"
            or not str(row["acodec"]).lower().startswith(("opus", "mp4a", "aac"))
        ):
            continue
        if key := audio_track_key(row):
            keys.add(key)
    if not keys:
        return []
    options = []
    for key in sorted(keys):
        language = key.partition(":")[0]
        name = language_label(language)
        if "-" in language:
            name += f" ({language.upper()})"
        options.append({"code": key, "label": f"{name}  ·  {track_role_label(key)}"})
    priority = {"original": 0, "dubbed": 1, "unknown": 2, "descriptive": 3}
    options.sort(
        key=lambda row: (
            row["label"].partition("  ·")[0],
            priority[row["code"].partition(":")[2]],
        )
    )
    return [{"code": "", "label": "Automatic"}, *options]


def preview_source_facts(
    info: dict[str, Any],
    record: dict[str, Any],
    quality: str,
    mode: str,
) -> dict[str, Any]:
    """Bounded presentation data only. Never expose raw format records or stream URLs."""
    output = OutputType(record["type"])
    track = str(record.get("audioTrack") or "")
    result: dict[str, Any] = {
        "choices": _track_choices(info, str(record.get("source") or ""), output),
        "track": track,
        "owner": str(info.get(PROJECTION_OWNER_KEY) or ""),
        "audio": "",
        "transfer": "",
        "usable": False,
    }
    if track and not result["choices"]:
        # An explicit track can become ineligible after an output change.
        # The user must still be able to return to automatic selection.
        result["choices"] = [{"code": "", "label": "Automatic"}]
    if not source_format_rows(info):
        return result
    try:
        plan = plan_source_media(
            info, output, quality=quality, mode=ExportMode(mode), audio_track=track
        )
        source = build_encoding_summary_metadata(info, plan)[
            "vodforge_encoding_summary"
        ]["source"]
    except SourceCopyUnavailable:
        result["audio"] = "Source copy unavailable"
        result["transfer"] = "Choose another quality or switch to Everyday."
        return result
    except (RuntimeError, ValueError, ArithmeticError, TypeError, KeyError):
        result["audio"] = "No matching stream in this preview"
        result["transfer"] = (
            "Choose another track or format." if track else "Download will check again."
        )
        return result
    codec = str(source.get("Source audio codec") or "")
    codec = (
        "AAC"
        if codec.casefold().startswith(("mp4a", "aac"))
        else "Opus"
        if codec.casefold() == "opus"
        else codec
        if re.fullmatch(r"[a-zA-Z0-9_.-]{1,24}", codec)
        else "Unknown codec"
    )
    language = source["Audio language"]
    name = language_label(language) if language != "Unknown" else "Unknown language"
    if "-" in language:
        name += f" ({language.upper()})"
    result["audio"] = "  ·  ".join([name, source["Audio track"], codec])
    copying = output == OutputType.MP4 and mode == ExportMode.SOURCE_COPY.value
    size = source["File size estimate"]
    resolution = source.get("Source resolution", "").replace("x", " × ")
    result["transfer"] = "  ·  ".join(
        filter(
            None,
            (
                resolution if resolution != "Unknown" else "",
                ("H.264" if plan.video_codec == "h264" else plan.video_codec.upper())
                if copying and isinstance(plan, ExportPlan)
                else "",
                f"{size} to transfer" if size != "Unknown" else "Transfer size unknown",
            ),
        )
    )
    result["usable"] = True
    return result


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
        if self._work.busy:
            self.message = "A metadata preview is already running."
            return False
        observation = begin_metadata_preview(self.product_telemetry)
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
            link = youtube_link(source)
            if (
                len(link.video) == 11
                and (not link.playlist or ignore_playlists)
                and isinstance(info, dict)
                and info.get("id") != link.video
            ):
                return {
                    "error": "The source returned a different video. Check the link and preview again."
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


def playlist_destination_label(path: Path) -> str:
    """Keep a destination inside the home directory readable, without probing it."""
    try:
        relative = path.relative_to(Path.home())
        if ".." not in relative.parts:
            return str(Path("~") / relative)
    except (ValueError, RuntimeError, OSError):
        pass
    return str(path)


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
        self.report: FileReport | None = None
        self._progress = [""]
        self._variant = ""
        self._destination: Path | None = None
        self.from_library = False
        self._channel_result: dict[str, Any] = {}
        self._pages: ChannelPages | None = None
        self._load_page: Callable[..., dict[str, Any]] | None = None
        self.loading_more = ""

    def reset(self, *, keep_channel: bool = False) -> None:
        if self.work is not None:
            self.work.cancel()
        self.source = self.title = self.message = ""
        self.rows = []
        self.summary = {}
        self.report = None
        self._progress = [""]
        self._variant = ""
        self._destination = None
        self.from_library = False
        self.loading_more = ""
        if not keep_channel:
            if self._pages:
                self._pages.close()
            self._pages = self._load_page = None
            self._channel_result = {}

    @property
    def channel(self) -> dict[str, Any]:
        return (
            self._channel_result.get("channel", {})
            if self._channel_result.get("source") == self.source
            else {}
        )

    @property
    def inside_channel(self) -> bool:
        return bool(self._channel_result and not self.channel)

    def back_to_channel(self) -> bool:
        if not self.inside_channel:
            return False
        if self.work is not None:
            self.work.cancel()
        self._publish(self._channel_result)
        return True

    def load_more(self, kind: str) -> bool:
        if kind not in {"videos", "playlists"} or not self.channel.get(kind + "More"):
            return False
        if not self.work or self.work.busy or not self._load_page:
            return False
        load = partial(self._load_page, previous=self._channel_result, more=kind)
        if self.work.submit("channel_more", load) is None:
            return False
        self.loading_more = kind
        return True

    def begin(
        self,
        url: str,
        cookies: tuple[bool, Path | None, str | None],
        deno: str | None,
        *,
        job: DownloadJob | None = None,
        history: tuple[dict[str, Any], ...] = (),
        from_library: bool = False,
        channel: bool = False,
    ) -> None:
        playlist_id = picker_playlist_id(url)
        canonical = url if channel else playlist_lookup_url(url)
        child = bool(self.channel and from_library and not channel)
        if child and not any(
            row["source"] == canonical for row in self.channel["playlists"]
        ):
            raise ValueError("Choose a playlist from this channel.")
        if self.work is None:
            self.work = ArchiveWorkOwner()
        if self.work.busy:
            raise ValueError("The previous lookup is finishing. Try again in a moment.")
        self.reset(keep_channel=child)
        pages = ChannelPages() if channel else None
        progress = self._progress

        def fetch(
            cancelled: Any, *, previous: dict[str, Any] | None = None, more: str = ""
        ) -> dict[str, Any]:
            def check() -> None:
                if cancelled.is_set():
                    raise InterruptedError

            def report(index: int, count: int) -> None:
                progress[0] = f"Checking saved files · {index + 1:,} of {count:,}"

            def lookup(target: str) -> dict[str, Any]:
                check()
                legacy = channel and bool(youtube_link(target).video)
                if channel and not more:
                    progress[0] = (
                        "Finding channel…"
                        if legacy
                        else "Reading playlists…"
                        if target.endswith("/playlists")
                        else "Reading recent uploads…"
                    )
                try:
                    info = fetch_metadata_preview(
                        target,
                        OutputType.MP4,
                        ignore_playlists=legacy,
                        cookie_inputs=cookies,
                        ffmpeg=None,
                        deno=deno,
                        logger=QueueLogger(None),
                        coordinator=self.coordinator,
                        should_abort=cancelled.is_set,
                        flat_playlist=True,
                        channel_page=partial(pages.read, more=bool(more))
                        if pages
                        else None,
                    )
                except Exception as exc:
                    check()
                    raise RuntimeError(format_ytdlp_user_error(exc)) from exc
                check()
                return info or {}

            try:
                counts: dict[str, int] = {}
                if channel:
                    listing = review_channel(
                        previous["source"] if previous else canonical,
                        history,
                        lookup,
                        previous=previous,
                        more=more,
                    )
                    if previous:
                        return {**previous, **listing}
                else:
                    info = lookup(canonical)
                    rows, counts, file_report = review_playlist_rows(
                        playlist_choice_rows(info, canonical),
                        playlist_id,
                        history,
                        job,
                        check=check,
                        progress=report,
                    )
                    listing = {
                        "rows": rows,
                        "report": file_report,
                        "title": sanitize_durable_text(
                            info.get("title") or playlist_id
                        )[:500],
                    }
                free = ""
                if job:
                    try:
                        available = shutil.disk_usage(job.output_dir).free
                        free = f"{available / 1_000_000_000:.1f} GB free"
                    except OSError:
                        pass
                check()
                return {
                    **listing,
                    "summary": {
                        **counts,
                        "isMix": playlist_id.startswith("RD"),
                        "remaining": max(0, MAX_HISTORY_ITEMS - len(history)),
                        "profile": job_output_profile(job) if job else "",
                        "destination": str(job.output_dir) if job else "",
                        "folder": playlist_destination_label(job.output_dir)
                        if job
                        else "",
                        "free": free,
                    },
                    "variant": job_output_variant(job) if job else "",
                    "destination": job.output_dir if job else None,
                }
            except (ValueError, RuntimeError, OSError) as exc:
                return {"error": format_ytdlp_user_error(exc)}

        if self.work.submit("playlist_choices", fetch) is None:
            if pages:
                pages.close()
            raise ValueError("The previous lookup is finishing. Try again in a moment.")
        if pages:
            self._pages = pages
            self._load_page = fetch
        self.source = url.strip()
        self.message = "Reading channel…" if channel else "Reading playlist…"
        self.from_library = from_library

    def poll(self) -> bool:
        result = self.work.poll() if self.work is not None else None
        if result is None:
            message = self._progress[0]
            if message and message != self.message:
                self.message = message
                return True
            return False
        value = result.value if isinstance(result.value, dict) else {}
        if self.loading_more:
            kind, self.loading_more = self.loading_more, ""
            if not value.get("channel"):
                self.channel[kind + "More"] = False
                self.channel[kind + "Error"] = (
                    f"Couldn’t load more {kind}. Reopen the channel to try again."
                )
                return True
        self._publish(value)
        return True

    def _publish(self, value: dict[str, Any]) -> None:
        self._progress = [""]
        if value.get("channel"):
            self._channel_result = value
        self.source = value.get("source", self.source)
        self._destination = value.get("destination")
        self.rows = value.get("rows", [])
        self.summary = value.get("summary", {})
        self.report = value.get("report")
        self._variant = value.get("variant", "")
        self.title = value.get("title", "")
        self.message = (
            ""
            if self.rows or self.channel
            else value.get("error")
            or "Could not read the playlist. Check access and try again."
        )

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
        self.reset()
        if self.work is not None:
            self.work.close()
