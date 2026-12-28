"""Qt-neutral adapter for the existing serialized download and history owners.

The worker remains the production worker. This adapter owns only thread/event
handoff and refuses new work when durable run or history recovery is blocked.
"""

from __future__ import annotations

import queue
import threading
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from yt_downloader.caption_languages import (
    translated_subtitle_language as validate_subtitle_language,
)
from yt_downloader.cookie_inputs import (
    cookie_inputs_for_source,
    windows_chromium_cookie_warning,
)
from yt_downloader.download_service import (
    DownloadWorkerCore,
    ProviderNetworkCoordinator,
    canonical_youtube_url,
    download_link_error,
    retry_url_for_item,
    set_active_child_process_observer,
    terminate_all_active_child_processes,
    validate_output_directory_access,
    youtube_url_video_id,
)
from yt_downloader.history import (
    MAX_HISTORY_ITEMS,
    RETRY_JOB_METADATA_KEY,
    HistoryError,
    file_operations_pending,
    history_file_path,
    sanitize_run_activity,
    upsert_history,
)
from yt_downloader.library_annotations import LibraryAnnotation
from yt_downloader.library_history import LibraryHistory
from yt_downloader.library_media_recovery import retain_other_exports
from yt_downloader.local_audio_video import LocalAudioVideoResult
from yt_downloader.models import (
    CookieSource,
    DownloadJob,
    DownloadOutcome,
    ExportMode,
    ManualExportSettings,
    Mp3ExportSettings,
    OutputType,
)
from yt_downloader.playlist_selection import (
    PlaylistSelection,
    has_youtube_source,
    picker_playlist_id,
    youtube_link,
)
from yt_downloader.product_telemetry import product_output_kind
from yt_downloader.run_identity import matching_attempt
from yt_downloader.run_state import (
    RunRecoveryOwner,
    RunStateError,
    run_state_file_path,
    serialize_download_job,
)
from yt_downloader.telemetry_features import export_dimensions
from yt_downloader.youtube_access import COOKIE_BROWSER_VALUES


def link_label(url: str) -> str:
    """A short, recognisable form of a source link for when no title is known."""
    text = str(url or "").strip()
    video_id = youtube_url_video_id(text) if text else None
    if video_id:
        return f"youtube.com/watch?v={video_id}"
    parsed = urlparse(text)
    if parsed.netloc:
        label = (parsed.netloc.removeprefix("www.") + parsed.path).rstrip("/")
        return label[:80] + ("…" if len(label) > 80 else "")
    return ""


def job_display_title(job: DownloadJob) -> str:
    """The run's video title, or, before one is known, the link it came from.

    A download that never started (for example one waiting when VODForge was
    closed) has no title yet; a generic "MP4 download" made every such card
    look the same.
    """
    if job.playlist_selection:
        picked = job.playlist_selection
        return picked.title.strip() or f"Playlist · {len(picked.items)} selected"
    title = str((job.preview_info or {}).get("title") or "")
    if title.strip():
        return title
    urls = [str(u) for u in (job.urls or []) if str(u).strip()]
    if len(urls) > 1:
        return f"{len(urls)} links"
    return (
        link_label(urls[0] if urls else job.url) or f"{job.output_type.value} download"
    )


@dataclass(frozen=True, slots=True)
class DownloadPreferences:
    single_video_only: bool = True
    use_nvenc: bool = False
    embed_thumbnail: bool = False
    write_thumbnail: bool = True
    embed_metadata: bool = False
    write_info_json: bool = True
    include_captions: bool = True


class _WorkerEventQueue(queue.Queue[Any]):
    """Put-only worker sink retaining the originating execution object."""

    def __init__(self, target: queue.Queue[tuple[str, Any]], job: DownloadJob) -> None:
        super().__init__()
        self._target = target
        self._job = job

    def put(self, item: Any, block: bool = True, timeout: float | None = None) -> None:
        self._target.put(
            ("worker_event", {"job": self._job, "event": item}),
            block=block,
            timeout=timeout,
        )


class DownloadRuntime:
    @property
    def history_recovery_required(self) -> bool:
        return self._history_store.blocked

    @property
    def history_repair_notice(self) -> str:
        return self._history_store.repair_notice

    @property
    def only_unreadable_data(self) -> bool:
        """Saved data this version can't read is all that stops new work.

        A newer version may be able to read it, so this must not hold up an
        update.
        """
        library_unreadable = self._history_store.unreadable
        runs_unreadable = self.recovery.unreadable
        return (
            (library_unreadable or runs_unreadable)
            and (library_unreadable or not self._history_store.blocked)
            and (runs_unreadable or not self.recovery.recovery_notice)
        )

    def __init__(self, *, product_telemetry: Any | None = None) -> None:
        self.annotation_snapshot: (
            Callable[[], Mapping[str, LibraryAnnotation]] | None
        ) = None
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.history_path = history_file_path()
        self.product_telemetry = product_telemetry
        self._history_store = LibraryHistory(self.history_path, product_telemetry)
        self._history_store.load()
        self.history = self._history_store.download_history
        self.recovery = RunRecoveryOwner(run_state_file_path())
        self.recovered, self.queued = self.recovery.prepare_startup()
        self._resources_stale = False
        self.recovery_job: DownloadJob | None = None
        self._recovery_thread: threading.Thread | None = None
        self._recovery_cancel = threading.Event()
        self.resource_recoveries: dict[str, dict[str, Any]] = {}
        if not self.recovery.recovery_notice:
            self._refresh_resource_recoveries()
        self.recovery_notice = (
            self._history_store.notice or self.recovery.recovery_notice
        )
        if self.recovery_notice is None and file_operations_pending(self.history_path):
            self.recovery_notice = (
                "Library file recovery must finish before new downloads."
            )
        self.worker: threading.Thread | None = None
        self.active_job: DownloadJob | None = None
        self._active_feedback_job: DownloadJob | None = None
        self._active_status = "Preparing download"
        self._active_progress = 0.0
        self._active_batch_child: DownloadJob | None = None
        self._batch_index = 0
        self._batch_total = 0
        self._worker_app: DownloadWorkerCore | None = None
        self.provider_network = ProviderNetworkCoordinator()
        # Runs YouTube refused one after another, counted by the workers.
        self.refusals = {"runs": 0}
        self._closing = False
        self._history_error = self._history_store.blocked
        self.activity: list[dict[str, str]] = []
        for job in [*self.recovered, *self.queued]:
            if job.retry_of_run_id:
                job.preview_info = {
                    **(job.preview_info or {}),
                    "vodforge_issue_retry": True,
                }
            self._activity_upsert(
                job,
                job.terminal_status or "Queued",
                job.terminal_message or "Waiting to resume",
            )
        # Each admitted worker binds its own execution observer below.

    def resume_queued(self) -> None:
        """Resume only after the caller binds consent and operation observers."""
        if self._closing or self.recovery_notice:
            return
        if self.recovery_pending:
            self._start_resource_recovery()
        elif self.queued:
            self._launch_next_queued()

    def _reload_recovered(self) -> None:
        """Follow a save that already succeeded; a failed read is retried later.

        Stopping here would leave the finished run active and the queue stuck.
        """
        try:
            self.recovered = self.recovery.store.load_terminal_jobs()
        except (OSError, RunStateError):
            self.recovery.store.mark_failures_stale()

    def _reload_resources(self) -> None:
        """Until this succeeds, no queued download may start over held files."""
        try:
            self._refresh_resource_recoveries()
        except (OSError, RunStateError):
            self._resources_stale = True
        else:
            self._resources_stale = False

    def _refresh_resource_recoveries(self) -> None:
        self.resource_recoveries = {
            r["job"]["run_id"]: r for r in self.recovery.store.recovery_records()
        }

    @property
    def recovery_pending(self) -> bool:
        return self.recovery_job is not None or any(
            (
                r["recovery_state"] in {"pending", "attempting"}
                or r.get("recovery_inflight")
            )
            for r in self.resource_recoveries.values()
        )

    def _start_resource_recovery(self) -> None:
        if (
            self.recovery_job is not None
            or self.active_job is not None
            or self.busy
            or self._closing
        ):
            return
        jobs = self.recovery.store.pending_recovery_jobs()
        if not jobs:
            return
        job = jobs[0]
        token = self.recovery.store.claim_recovery(job.run_id)
        self.recovery_job = job
        self._recovery_cancel = threading.Event()
        cancel = self._recovery_cancel
        self._refresh_resource_recoveries()

        def recover() -> None:
            error = None
            try:
                self.recovery.attempt_resources(job, token, cancel.is_set)
            except Exception as exc:  # noqa: BLE001 - thread boundary must preserve queued intent on any failure
                error = exc
            try:
                self.recovery.store.release_recovery_claim(job.run_id, token)
            except Exception as exc:  # noqa: BLE001 - failed durable release must block admission
                error = exc
            self.events.put(("resource_recovery", {"job": job, "error": error}))

        self._recovery_thread = threading.Thread(
            target=recover, name="vodforge-resource-recovery", daemon=False
        )
        try:
            self._recovery_thread.start()
        except RuntimeError as exc:
            self.recovery.store.finish_recovery(
                job.run_id,
                "failed",
                "Recovery could not start; resources preserved. Retry in Issues & Recovery.",
                token=token,
            )
            self.recovery_job = None
            self._recovery_thread = None
            self._refresh_resource_recoveries()
            self.recovered = self.recovery.store.load_terminal_jobs()
            self.events.put(("recovery_changed", str(exc)))

    def cancel_recovery(self, run_id: str) -> bool:
        if run_id not in self.resource_recoveries:
            return False
        if self.recovery_job is not None and self.recovery_job.run_id == run_id:
            self._recovery_cancel.set()
        if not self.recovery.store.cancel_recovery(run_id):
            return False
        self._refresh_resource_recoveries()
        self.recovered = self.recovery.store.load_terminal_jobs()
        return True

    def retry_resource_recovery(self, run_id: str) -> bool:
        row = self.resource_recoveries.get(run_id)
        if row is None or row["recovery_state"] == "ready":
            return False
        if row["recovery_state"] in {"pending", "attempting"} or row.get(
            "recovery_inflight"
        ):
            raise RuntimeError("Resource recovery is already waiting or running.")
        self.recovery.store.retry_recovery(run_id)
        self._refresh_resource_recoveries()
        self.recovered = self.recovery.store.load_terminal_jobs()
        self.resume_queued()
        return True

    @property
    def busy(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    @property
    def active_status(self) -> str:
        if self.active_job is None:
            return ""
        if self._active_feedback_job is not self.active_job:
            return "Preparing download"
        return self._active_status

    @property
    def active_progress(self) -> float:
        if self.active_job is None or self._active_feedback_job is not self.active_job:
            return 0.0
        return self._active_progress

    def _reset_active_feedback(self, job: DownloadJob) -> None:
        self._active_feedback_job = job
        self._active_status = "Preparing download"
        self._active_progress = (
            100.0 * job.completed_batch_items / max(1, len(job.urls))
        )

    def start(
        self,
        url: str,
        output_dir: Path,
        output_type: str,
        export_mode: str,
        quality_label: str = "1080p Full HD",
        preferences: DownloadPreferences | None = None,
        manual_settings: ManualExportSettings | None = None,
        mp3_settings: Mp3ExportSettings | None = None,
        *,
        urls: list[str] | None = None,
        batch_mode: bool = False,
        batch_list_path: str = "",
        playlist_selection: PlaylistSelection | None = None,
        cookie_source: CookieSource = CookieSource.PUBLIC,
        cookie_file: Path | None = None,
        cookie_browser: str | None = None,
        tags: list[str] | None = None,
        nvenc_applicable: bool | None = None,
        translated_subtitle_language: str | None = None,
    ) -> DownloadJob:
        self._check_download_admission()
        job = self.prepare_job(
            url,
            output_dir,
            output_type,
            export_mode,
            quality_label,
            preferences,
            manual_settings,
            mp3_settings,
            urls=urls,
            batch_mode=batch_mode,
            batch_list_path=batch_list_path,
            playlist_selection=playlist_selection,
            cookie_source=cookie_source,
            cookie_file=cookie_file,
            cookie_browser=cookie_browser,
            tags=tags,
            nvenc_applicable=nvenc_applicable,
            translated_subtitle_language=translated_subtitle_language,
        )
        return self.start_job(job)

    def _check_download_admission(self, attempt_key: str | None = None) -> None:
        if self._closing:
            raise RuntimeError("VODForge is closing.")
        if self.recovery_notice:
            self.recovery.require_available(attempt_key)
            raise RunStateError(self.recovery_notice)
        if self.active_job is None and self.busy:
            raise RuntimeError("The previous download is finishing.")
        if self.active_job is None and self.queued:
            self._launch_next_queued()

    def start_job(self, job: DownloadJob) -> DownloadJob:
        """Admit a validated saved-profile recovery through the same queue owner."""
        self._check_download_admission(job.run_id)
        validate_output_directory_access(job.output_dir)
        active_and_queued = [
            *([self.active_job] if self.active_job is not None else []),
            *self.queued,
        ]
        if matching_attempt(job, active_and_queued):
            raise ValueError("This download is already active or queued.")
        if selection := job.playlist_selection:
            # Use a lower bound. A verified replacement can fit even in a full
            # Library. The history store still enforces the actual write limit.
            known = {
                str(record.get("id"))
                for record in self.history
                if record.get("playlist_id") == selection.playlist_id
                and record.get("vodforge_output_type") == job.output_type.value
            }
            new_count = len({item for _, item in selection.items} - known)
            remaining = max(0, MAX_HISTORY_ITEMS - len(self.history))
            if new_count > remaining:
                raise ValueError(
                    f"The Library has room for {remaining:,} more files. "
                    f"This selection needs at least {new_count:,}. Choose fewer videos or free space in the Library."
                )
        self.recovery.store.assert_output_available(job.output_dir)
        if self.active_job is not None or self.recovery_pending:
            pending = [*self.queued, job]
            self.recovery.queue_changed(pending)
            self.queued = pending
            self._activity_upsert(
                job,
                "Queued",
                "Waiting for resource recovery"
                if self.recovery_pending
                else "Waiting for the active download",
            )
            self._observe_run("run_queued", job)
            return job
        self._launch(job)
        return job

    @staticmethod
    def _validated_cookie_inputs(
        cookie_source: CookieSource,
        cookie_file: Path | None,
        cookie_browser: str | None,
    ) -> tuple[bool, Path | None, str | None]:
        """Resolve the current session choice before admitting any new work."""
        use_cookies, selected_file, selected_browser = cookie_inputs_for_source(
            cookie_source, cookie_file, cookie_browser
        )
        if cookie_source is CookieSource.FILE and (
            selected_file is None or not selected_file.is_file()
        ):
            raise ValueError("Choose an existing YouTube cookies.txt file.")
        if cookie_source is CookieSource.BROWSER:
            if selected_browser not in COOKIE_BROWSER_VALUES.values():
                raise ValueError("Choose a browser profile for YouTube access.")
            warning = windows_chromium_cookie_warning(selected_browser)
            if warning:
                raise ValueError(warning)
        return use_cookies, selected_file, selected_browser

    def prepare_job(
        self,
        url: str,
        output_dir: Path,
        output_type: str,
        export_mode: str,
        quality_label: str = "1080p Full HD",
        preferences: DownloadPreferences | None = None,
        manual_settings: ManualExportSettings | None = None,
        mp3_settings: Mp3ExportSettings | None = None,
        *,
        urls: list[str] | None = None,
        batch_mode: bool = False,
        batch_list_path: str = "",
        playlist_selection: PlaylistSelection | None = None,
        cookie_source: CookieSource = CookieSource.PUBLIC,
        cookie_file: Path | None = None,
        cookie_browser: str | None = None,
        tags: list[str] | None = None,
        nvenc_applicable: bool | None = None,
        translated_subtitle_language: str | None = None,
        for_playlist_review: bool = False,
        for_channel_review: bool = False,
        existing_folder: bool = False,
    ) -> DownloadJob:
        """Validate current Forge inputs without admitting a run."""
        preferences = preferences or DownloadPreferences()
        if for_playlist_review or for_channel_review:
            # Older Library records can identify their channel only through
            # a saved watch link. This seed is never a submit-ready selection.
            legacy = for_channel_review and len(youtube_link(url).video) == 11
            if batch_mode or not (picker_playlist_id(url) or legacy):
                raise ValueError("Paste a YouTube playlist link first.")
            preferences = replace(preferences, single_video_only=False)
        selected_urls = [item.strip() for item in (urls or [url]) if item.strip()]
        if not selected_urls:
            raise ValueError("Enter a complete video URL or load a URL list.")
        if playlist_selection is not None:
            if (
                batch_mode
                or selected_urls != [url.strip()]
                or picker_playlist_id(url) != playlist_selection.playlist_id
            ):
                raise ValueError("The playlist changed. Choose the videos again.")
            # A watch or Music share link selected a playlist, and can contain private
            # sharing parameters. Keep its public playlist identity in the durable run.
            url = f"https://www.youtube.com/playlist?list={playlist_selection.playlist_id}"
            selected_urls = [url]
        for item in selected_urls:
            parsed = urlparse(item)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("Every URL must be a complete video URL.")
            source_error = download_link_error(
                item,
                single_video_only=preferences.single_video_only
                and playlist_selection is None,
            )
            if source_error:
                raise ValueError(source_error)
        url = selected_urls[0]
        selected_type = OutputType(output_type)
        selected_mode = ExportMode(export_mode)
        use_cookies, selected_file, selected_browser = self._validated_cookie_inputs(
            cookie_source, cookie_file, cookie_browser
        )
        if not (for_playlist_review or for_channel_review):
            validate_output_directory_access(output_dir, create=not existing_folder)
        job = DownloadJob(
            url=url,
            include_captions=preferences.include_captions
            if selected_type == OutputType.MP4
            else True,
            translated_subtitle_language=validate_subtitle_language(
                translated_subtitle_language
            )
            if selected_type == OutputType.MP4 and preferences.include_captions
            else None,
            urls=selected_urls,
            output_dir=output_dir,
            output_type=selected_type,
            quality_label=quality_label,
            export_mode=selected_mode,
            manual_settings=manual_settings or ManualExportSettings()
            if selected_type == OutputType.MP4
            and selected_mode == ExportMode.MANUAL_OVERRIDE
            else ManualExportSettings(),
            mp3_settings=mp3_settings or Mp3ExportSettings()
            if selected_type == OutputType.MP3
            else Mp3ExportSettings(),
            single_video_only=preferences.single_video_only
            and playlist_selection is None,
            playlist_selection=playlist_selection,
            batch_mode=batch_mode,
            batch_list_path=batch_list_path,
            use_cookies=use_cookies,
            cookie_file=selected_file,
            cookie_browser=selected_browser,
            use_nvenc=preferences.use_nvenc
            if selected_type == OutputType.MP4
            and selected_mode is not ExportMode.SOURCE_COPY
            else False,
            embed_thumbnail=preferences.embed_thumbnail
            if selected_type == OutputType.MP4
            else False,
            write_thumbnail=preferences.write_thumbnail
            if selected_type == OutputType.MP4
            else False,
            embed_metadata=preferences.embed_metadata
            if selected_type == OutputType.MP4
            else False,
            write_info_json=preferences.write_info_json
            if selected_type == OutputType.MP4
            else False,
            tags=list(tags or []),
            nvenc_applicable=nvenc_applicable
            if selected_type == OutputType.MP4
            and selected_mode is not ExportMode.SOURCE_COPY
            else False,
        )
        return job

    def _launch(self, job: DownloadJob) -> None:
        self.recovery.begin(job, self.queued)
        self._activity_upsert(job, "Running", "Preparing download")
        self._make_worker(job)
        self._observe_run("run_started", job)

    def terminal_retry_source(self, run_id: str) -> tuple[str, str]:
        """Resolve a single durable terminal source for the view's settings choice."""
        matches = [job for job in self.recovered if job.run_id == run_id]
        if len(matches) != 1 or matches[0].terminal_status not in {
            "Failed",
            "Stopped",
            "Skipped",
            "Paused",
            "Partial",
        }:
            raise ValueError("That saved run is no longer available to retry.")
        previous = matches[0]
        preview = previous.preview_info or {}
        url = (
            previous.url
            if previous.exact_item_retry
            or previous.terminal_status in {"Paused", "Partial"}
            or previous.playlist_selection
            or previous.batch_mode
            or previous.audio_track
            else retry_url_for_item(preview, previous.url)
        )
        parsed = urlparse(url)
        if previous.exact_item_retry and (
            previous.urls != [url]
            or not preview.get("id")
            or url != canonical_youtube_url(preview)
        ):
            raise ValueError("This playlist item has no verified video link to retry.")
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(
                "This run has no usable source link. Enter one before retrying."
            )
        status = previous.terminal_status
        if status is None:
            raise ValueError("That saved run is no longer available to retry.")
        return status, url

    def retry_terminal(
        self,
        run_id: str,
        *,
        current_job: DownloadJob | None = None,
        cookie_source: CookieSource = CookieSource.PUBLIC,
        cookie_file: Path | None = None,
        cookie_browser: str | None = None,
    ) -> DownloadJob:
        """Admit one saved terminal attempt through the existing durable run owner."""
        if self._closing or self.recovery_notice:
            raise RunStateError("Run recovery needs attention before retrying.")
        if self.active_job is None and self.busy:
            raise RuntimeError("The previous download is finishing.")
        previous = next((job for job in self.recovered if job.run_id == run_id), None)
        if previous is None:
            raise ValueError("That saved run is no longer available to retry.")
        try:
            status, url = self.terminal_retry_source(run_id)
        except ValueError:
            if previous.exact_item_retry or previous.terminal_status not in {
                "Failed",
                "Stopped",
                "Skipped",
                "Paused",
            }:
                raise
            saved_url = retry_url_for_item(previous.preview_info or {}, previous.url)
            parsed = urlparse(saved_url)
            if current_job is None or (
                parsed.scheme in {"http", "https"} and parsed.netloc
            ):
                raise
            status = previous.terminal_status
            url = current_job.url
        if status in {"Paused", "Partial"}:
            url = previous.url
            current_job = None
        expected_urls = previous.urls if previous.batch_mode else [url]
        if status == "Failed" and current_job is None:
            raise ValueError("Review current Forge settings before retrying.")
        if current_job is not None and (
            current_job.url != url
            or current_job.urls != expected_urls
            or current_job.batch_mode != previous.batch_mode
        ):
            raise ValueError("Review the selected run settings before retrying.")
        # Output and progress belong to the saved run. Sign-in belongs only
        # to this user-initiated attempt and must never come from the journal.
        settings_job = current_job or previous
        youtube = has_youtube_source(expected_urls)
        if current_job is None:
            validate_output_directory_access(settings_job.output_dir, create=False)
            use_cookies, selected_file, selected_browser = (
                self._validated_cookie_inputs(
                    cookie_source if youtube else CookieSource.PUBLIC,
                    cookie_file,
                    cookie_browser,
                )
            )
        else:
            use_cookies = youtube and current_job.use_cookies
            selected_file = current_job.cookie_file if use_cookies else None
            selected_browser = current_job.cookie_browser if use_cookies else None
        preview = dict(previous.preview_info or {})
        for key in (
            "vodforge_active_run_id",
            "vodforge_queued_run_id",
            "vodforge_run_status",
            "vodforge_terminal_status",
            "vodforge_terminal_message",
            "vodforge_terminal_run_id",
        ):
            preview.pop(key, None)
        # Recovery membership belongs to the admitted terminal lineage, not the
        # surface that initiated it. Ordinary new downloads never pass here.
        preview["vodforge_issue_retry"] = True
        retry = replace(
            settings_job,
            use_cookies=use_cookies,
            cookie_file=selected_file,
            cookie_browser=selected_browser,
            url=url,
            urls=list(previous.urls)
            if previous.batch_mode or status in {"Paused", "Partial"}
            else [url],
            audio_track=previous.audio_track,
            single_video_only=(
                bool(previous.audio_track)
                or previous.exact_item_retry
                or (
                    settings_job.single_video_only
                    and previous.playlist_selection is None
                )
            ),
            batch_mode=False if previous.exact_item_retry else settings_job.batch_mode,
            exact_item_retry=previous.exact_item_retry,
            playlist_selection=previous.playlist_selection,
            completed_batch_items=previous.completed_batch_items
            if status == "Paused"
            else 0,
            batch_outcome=previous.batch_outcome
            if status == "Paused"
            else DownloadOutcome(),
            run_id=uuid.uuid4().hex,
            origin_run_id=None if status in {"Paused", "Partial"} else previous.run_id,
            retry_of_run_id=previous.execution_run_id or previous.run_id,
            list_origin_run_id=(
                previous.list_origin_run_id or previous.run_id
                if previous.batch_mode
                or previous.playlist_selection
                or (not previous.single_video_only and youtube_link(url).playlist)
                else None
            ),
            execution_run_id=None,
            preview_source_owner=None,
            annotation_source_owner=previous.annotation_source_owner,
            admission_observer=None,
            preview_info=preview,
            metadata_keys=set(),
            history_identities=set(),
            history_archive_owners=set(),
            activity_lines=list(previous.activity_lines) if status == "Paused" else [],
            terminal_status=None,
            terminal_message="",
            retry_hint="",
            failure_diagnostic=previous.failure_diagnostic
            if status == "Paused"
            else None,
            item_terminal_emitted=False,
        )
        if matching_attempt(
            retry,
            [
                *([self.active_job] if self.active_job is not None else []),
                *self.queued,
            ],
        ):
            raise ValueError("This download is already active or queued.")
        self.recovery.store.assert_output_available(retry.output_dir)
        if self.active_job is None and self.queued:
            self._launch_next_queued()
        if self.active_job is not None or self.busy or self.recovery_pending:
            pending = [*self.queued, retry]
            self.recovery.queue_changed(
                pending,
                superseded_run_id=previous.run_id,
                successor_run_id=retry.run_id,
            )
            self.queued = pending
            self._activity_upsert(retry, "Queued", "Waiting for the active download")
            self._observe_run("run_queued", retry)
        else:
            self.recovery.begin(retry, self.queued, superseded_run_id=previous.run_id)
            self._activity_upsert(retry, "Running", "Preparing download")
            self._make_worker(retry)
            self._observe_run("run_started", retry)
        self.recovered = self.recovery.store.load_terminal_jobs()
        # Recovery presentation follows the successor, while Activity retains
        # the original attempt and its failure detail for investigation.
        return retry

    def _launch_next_queued(self) -> None:
        if (
            self.active_job is not None
            or self.busy
            or self.recovery_pending
            or not self.queued
            or self.recovery_notice
        ):
            return
        job = self.queued[0]
        remaining = self.queued[1:]
        self.recovery.begin(job, remaining)
        self.queued = remaining
        self._activity_upsert(job, "Running", "Preparing download")
        self._make_worker(job)
        self._observe_run("run_started", job)

    def _observe_run(
        self, event_name: str, job: DownloadJob, *, status: str = ""
    ) -> None:
        telemetry = self.product_telemetry
        if telemetry is None:
            return
        dimensions = export_dimensions(job)
        if status:
            dimensions["outcome"] = {
                "Completed": "complete",
                "Partial": "partial",
                "Failed": "failed",
                "Stopped": "stopped",
                "Paused": "stopped",
            }[status]
        try:
            telemetry.record(
                event_name,
                dedupe_key=job.run_id,
                attempt_key=job.run_id,
                retry_key=job.retry_of_run_id,
                dimensions=dimensions,
                run_kind="youtube",
                output_type=product_output_kind(job.output_type.value),
                failure_reason=(
                    job.failure_diagnostic.reason
                    if event_name == "run_failed" and job.failure_diagnostic
                    else None
                ),
                failure_detail=(
                    job.failure_diagnostic.payload()
                    if event_name == "run_failed" and job.failure_diagnostic
                    else None
                ),
            )
        except (OSError, ValueError):
            # Optional observation cannot change the durable run outcome.
            pass

    def _activity_upsert(self, job: DownloadJob, status: str, detail: str) -> None:
        title = job_display_title(job)
        entry = {
            "runId": job.run_id,
            "title": title[:300],
            "status": status,
            "detail": detail[:500],
        }
        if job.selection_result and status in {
            "Completed",
            "Partial",
            "Failed",
            "Stopped",
            "Paused",
        }:
            entry["selectionResult"] = job.selection_result
        self.activity = [
            entry,
            *[item for item in self.activity if item["runId"] != job.run_id],
        ][:100]

    def _make_worker(self, job: DownloadJob) -> None:
        worker_app = DownloadWorkerCore()
        worker_app.events = _WorkerEventQueue(self.events, job)
        worker_app.cancel_requested = False
        worker_app.skip_video_requested = False
        worker_app.skip_url_requested = False
        worker_app._active_progress_context = None
        worker_app._last_progress_event_at = 0.0
        worker_app.video_output_dirs_by_id = {}
        worker_app.download_history = self.history
        worker_app.run_recovery = self.recovery
        worker_app._provider_network = self.provider_network
        worker_app.refusals = self.refusals
        worker_app.product_telemetry = self.product_telemetry
        self._worker_app = worker_app
        self._history_error = False
        self.active_job = job
        self._reset_active_feedback(job)
        set_active_child_process_observer(self.recovery.child_observer(job))
        self.worker = threading.Thread(
            target=worker_app._download_worker,
            args=(job,),
            name="vodforge-qt-download",
            daemon=False,
        )
        try:
            self.worker.start()
        except RuntimeError:
            # Only a confirmed unstarted worker can relinquish admission. A
            # durable terminal write precedes clearing any in-memory owner.
            if self.worker.ident is not None or self.worker.is_alive():
                raise
            message = "Download could not start. Retry this run in Issues & Recovery."
            try:
                self.recovery.terminal("Failed", message)
                self.recovered = self.recovery.store.load_terminal_jobs()
                self._refresh_resource_recoveries()
            except RunStateError:
                self.recovery_notice = "Download startup state could not be saved. Queued work remains preserved; check app-data access."
                raise
            self._activity_upsert(job, "Failed", message)
            self._observe_run("run_failed", job, status="Failed")
            self.active_job = None
            self._worker_app = None
            self.worker = None
            set_active_child_process_observer(None)
            raise RuntimeError(message) from None

    def cancel(self) -> None:
        if self._worker_app is not None:
            self._worker_app.cancel_requested = True
            threading.Thread(
                target=terminate_all_active_child_processes,
                name="vodforge-qt-stop-children",
                daemon=True,
            ).start()

    def skip_item(self) -> None:
        if self._worker_app is not None:
            self._worker_app.skip_video_requested = True
            threading.Thread(
                target=terminate_all_active_child_processes,
                name="vodforge-qt-skip-item-children",
                daemon=True,
            ).start()

    def skip_source(self) -> None:
        if self._worker_app is not None:
            self._worker_app.skip_url_requested = True
            self._worker_app.skip_video_requested = True
            threading.Thread(
                target=terminate_all_active_child_processes,
                name="vodforge-qt-skip-source-children",
                daemon=True,
            ).start()

    def dismiss_terminal(self, run_id: str) -> bool:
        """Dismiss one durable terminal card without changing media or active work."""
        if self.active_job is not None and self.active_job.run_id == run_id:
            return False
        if any(job.run_id == run_id for job in self.queued):
            return False
        matches = [job for job in self.recovered if job.run_id == run_id]
        if len(matches) != 1:
            return False
        if not self.recovery.store.clear(run_id, terminal_only=True):
            return False
        # Removing a retry ends its lineage; free any predecessor's held files.
        self.recovery.store.release_superseded()
        self.recovered = [job for job in self.recovered if job is not matches[0]]
        return True

    def remove_queued(self, run_id: str) -> bool:
        matches = [job for job in self.queued if job.run_id == run_id]
        if len(matches) != 1:
            return False
        remaining = [job for job in self.queued if job.run_id != run_id]
        parked = self.recovery.queue_changed(remaining)
        self.queued = remaining
        self._observe_run("run_dequeued", matches[0])
        saved = None
        if parked:
            self.recovered = self.recovery.store.load_terminal_jobs()
            saved = next((job for job in self.recovered if job.run_id == run_id), None)
        if saved:
            self._activity_upsert(saved, "Paused", saved.terminal_message)
        else:
            self._activity_upsert(matches[0], "Removed", "Removed from the queue")
        return True

    def poll(self) -> list[tuple[str, Any]]:
        result: list[tuple[str, Any]] = []
        if self._resources_stale:
            self._reload_resources()
        try:
            trimmed = self.recovery.store.reload_trimmed_failures()
        except (OSError, RunStateError):
            # Still due, so the next poll retries. Refreshing this list must not
            # interrupt a running download.
            trimmed = None
        if trimmed is not None:
            self.recovered = trimmed
            result.append(("recovery_changed", None))
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            kind, payload = event
            if kind == "resource_recovery":
                if (
                    self.recovery_job is None
                    or payload.get("job") is not self.recovery_job
                ):
                    continue
                if (
                    self._recovery_thread is not None
                    and self._recovery_thread.is_alive()
                ):
                    self.events.put(event)
                    break  # no active slot promotion until the resource thread has actually exited
                if payload.get("error") is not None:
                    self.recovery_notice = "Recovery state could not be saved. Queued work remains preserved; check app-data access."
                self.recovery_job = None
                self._recovery_thread = None
                self._reload_resources()
                self._reload_recovered()
                result.append(("recovery_changed", None))
                continue
            if kind == "worker_event":
                if payload["job"] is not self.active_job:
                    continue
                event = payload["event"]
                kind, payload = event
                # Source-bearing context is flattened below for UI display.
                # Forward it only after validating the captured worker owner;
                # the queue cannot safely unwrap envelopes on its own.
                retain_context = getattr(self.events, "retain_context_event", None)
                if retain_context is not None:
                    retain_context(event)
            if kind == "batch_item" and isinstance(payload, dict):
                if payload.get("job") is not self.active_job:
                    continue
                active_job = self.active_job
                if active_job is None:
                    continue
                if self._active_feedback_job is not self.active_job:
                    self._reset_active_feedback(active_job)
                child = payload.get("child")
                index, total = payload.get("index"), payload.get("total")
                if (
                    not isinstance(child, DownloadJob)
                    or child.run_id != active_job.run_id
                    or not isinstance(index, int)
                    or not isinstance(total, int)
                    or not 1 <= index <= total
                    or total != len(active_job.urls)
                ):
                    continue
                if payload.get("finished") and not self._history_error:
                    # Prior history_record events have now committed durably.
                    active_job.completed_batch_items = index
                    outcome = payload.get("outcome")
                    if isinstance(outcome, DownloadOutcome):
                        active_job.batch_outcome = outcome
                    self.recovery.store.checkpoint_batch(active_job)
                self._batch_index, self._batch_total = index, total
                self._active_batch_child = child
                if not payload.get("finished"):
                    active_job.preview_info = {}
                self._active_progress = (
                    100.0 * (index if payload.get("finished") else index - 1) / total
                )
                result.append(("progress", self._active_progress))
                result.append(event)
                continue
            if self.active_job is not None and kind in {
                "status",
                "progress",
                "progress_determinate",
            }:
                if self._active_feedback_job is not self.active_job:
                    self._reset_active_feedback(self.active_job)
                if kind == "status":
                    self._active_status = str(payload)
                elif payload is not None:
                    percentage = max(0.0, min(100.0, float(payload)))
                    if self._batch_total:
                        # Equal source shares; prevent an intermediate audio or
                        # video transfer from completing its whole source early.
                        percentage = max(
                            self._active_progress,
                            100.0
                            * (self._batch_index - 1 + min(99.0, percentage) / 100.0)
                            / self._batch_total,
                        )
                        event = kind, percentage
                    self._active_progress = percentage
            if kind == "history_record" and isinstance(payload, dict):
                try:
                    self._record_history(payload)
                except (HistoryError, OSError, ValueError):
                    self._history_error = True
                    if self.active_job is not None:
                        if self._active_feedback_job is not self.active_job:
                            self._reset_active_feedback(self.active_job)
                        self._active_status = (
                            "Output saved, but Library history needs attention."
                        )
                    result.append(
                        ("status", "Output saved, but Library history needs attention.")
                    )
            elif kind == "job_metadata" and isinstance(payload, dict):
                job = payload.get("job")
                info = payload.get("info")
                if (
                    isinstance(job, DownloadJob)
                    and self.active_job is not None
                    and (job is self.active_job or job is self._active_batch_child)
                    and isinstance(info, dict)
                ):
                    if (
                        job.retry_of_run_id
                        or (job.preview_info or {}).get("vodforge_issue_retry") is True
                    ):
                        self.active_job.preview_info = {
                            **info,
                            "vodforge_issue_retry": True,
                        }
                    else:
                        self.active_job.preview_info = info
                    self._activity_upsert(
                        self.active_job, "Running", "Processing media"
                    )
            elif kind == "item_terminal":
                if not self._record_item_terminal(payload):
                    continue
            elif kind in {"job_log", "job_technical"} and isinstance(payload, dict):
                job = payload.get("job")
                active = self.active_job
                if (
                    isinstance(job, DownloadJob)
                    and active is not None
                    and job.run_id == active.run_id
                ):
                    line = str(payload.get("line") or "").rstrip()
                    active.activity_lines.append(line)
                    result.append(
                        ("run_technical" if kind == "job_technical" else "log", line)
                    )
                continue
            elif kind in {"done", "partial", "stopped", "error"}:
                if self._history_error and kind in {"done", "partial"}:
                    kind, payload = (
                        "partial",
                        "Output saved, but Library history could not be updated.",
                    )
                    event = kind, payload
                self._finish(kind, str(payload))
            result.append(event)
        if (
            self.active_job is None
            and not self._closing
            and not self.busy
            and not self._resources_stale
        ):
            self.resume_queued()
        return result

    def _record_item_terminal(self, payload: Any) -> bool:
        """Persist one playlist child before exposing its retryable Library row."""
        if not isinstance(payload, dict):
            return False
        child = payload.get("job")
        info = payload.get("info")
        active = self.active_job
        if not (
            isinstance(child, DownloadJob)
            and isinstance(info, dict)
            and active is not None
            and child.origin_run_id == active.run_id
            and child.execution_run_id == active.run_id
            and child.run_id != active.run_id
            and child.terminal_status
            in {"Failed", "Stopped", "Skipped", "Paused", "Partial"}
        ):
            return False
        terminal = replace(child, preview_info=dict(info))
        status = terminal.terminal_status
        if status is None:
            return False
        self.recovery.terminal_attempt(terminal, status, terminal.terminal_message)
        self._reload_recovered()
        self._retire_replaced_playlist_issue(active, info)
        self._activity_upsert(terminal, status, terminal.terminal_message)
        return True

    def _retire_replaced_playlist_issue(
        self, job: DownloadJob, info: Mapping[str, Any]
    ) -> None:
        """Replace a prior child only after its new outcome is durable."""
        if not job.retry_of_run_id or job.exact_item_retry:
            return
        video = info.get("id")
        position = info.get("playlist_index")
        playlist = info.get("playlist_id")
        if not playlist or not video or type(position) is not int:
            return
        for issue in self.recovered:
            previous = issue.preview_info or {}
            if (
                issue.execution_run_id
                and issue.execution_run_id == issue.origin_run_id
                and issue.execution_run_id != job.run_id
                and (issue.list_origin_run_id or issue.execution_run_id)
                == (job.list_origin_run_id or job.retry_of_run_id)
                and previous.get("playlist_index") == position
                and previous.get("playlist_id") == playlist
                and previous.get("id") == video
                and youtube_link(issue.url).video == video
            ):
                self.dismiss_terminal(issue.run_id)

    def _record_history(self, payload: dict[str, Any]) -> None:
        job = payload.get("job")
        info = payload.get("info")
        output_dir = payload.get("output_dir")
        active = self.active_job
        same_batch_child = (
            isinstance(job, DownloadJob)
            and active is not None
            and active.batch_mode
            and job.run_id == active.run_id
            and job.url in active.urls
            and job.urls == [job.url]
            and job.output_dir == active.output_dir
            and job.output_type == active.output_type
        )
        if (
            not isinstance(job, DownloadJob)
            or not (job is active or same_batch_child)
            or not isinstance(info, dict)
            or not output_dir
        ):
            raise HistoryError("Stale or invalid download history event.")
        record_info = dict(info)
        record_info.pop("vodforge_preview_complete", None)
        record_info.pop("vodforge_preview_run_id", None)
        record_info["vodforge_run_id"] = job.run_id
        if job.annotation_source_owner:
            canonical = f"run:{job.run_id}"
            annotations = self.annotation_snapshot() if self.annotation_snapshot else {}
            record_info["vodforge_archive_annotation_owner"] = (
                canonical if canonical in annotations else job.annotation_source_owner
            )
        record_info["vodforge_run_activity"] = sanitize_run_activity(job.activity_lines)
        # A Library row recovers one file. The run journal alone owns a whole selection.
        record_info[RETRY_JOB_METADATA_KEY] = serialize_download_job(
            replace(job, playlist_selection=None) if job.playlist_selection else job
        )
        from yt_downloader.output_config_snapshot import (
            OUTPUT_CONFIG_DISPLAY_KEY,
            output_config_display,
        )

        record_info[OUTPUT_CONFIG_DISPLAY_KEY] = output_config_display(job)
        from yt_downloader.archive_file_operations import reconcile_file_record_delta

        target = Path(output_dir)
        record_info.setdefault("vodforge_output_dir", str(target))
        reconciled = reconcile_file_record_delta(
            record_info, self.history, self.history_path.parent / "file-operations"
        )
        if reconciled is None:
            return
        target = Path(reconciled.get("vodforge_output_dir") or target)
        self._publish_record(reconciled, target, job)
        self._retire_replaced_playlist_issue(job, reconciled)

    def _publish_record(
        self, info: dict[str, Any], directory: Path, job: DownloadJob | None = None
    ) -> None:
        current = self.history
        if job is not None and job.recovery_reason == "missing_media":
            current = retain_other_exports(current, job, info)
            updated = upsert_history(current, info, directory)
        else:
            updated = upsert_history(
                current, info, directory, replace_missing_media=True
            )
        self._history_store.publish(updated, previous=self.history)
        self.history = self._history_store.download_history

    def record_local_conversion(self, result: LocalAudioVideoResult) -> None:
        """Commit a completed local video through the same durable Library owner."""
        from yt_downloader.download_service import save_custom_cached_thumbnail_image

        metadata = dict(result.history_metadata)
        try:
            save_custom_cached_thumbnail_image(metadata, result.image_path)
        except (OSError, RuntimeError, ValueError):
            # The media and Library record remain valid without cached artwork.
            pass
        self._publish_record(metadata, result.output_path.parent)

    def _finish(self, kind: str, message: str) -> None:
        job = self.active_job
        if job is None:
            return
        status = {
            "done": "Completed",
            "partial": "Partial",
            "stopped": "Stopped",
            "error": "Failed",
        }[kind]
        if self._closing and status in {"Stopped", "Failed", "Partial"}:
            status = "Paused"
            message = "Paused because VODForge closed. Resume continues remaining URLs; the interrupted item may need to download again."
        self._observe_run(
            "run_completed"
            if status in {"Completed", "Partial"}
            else "run_stopped"
            if status in {"Stopped", "Paused"}
            else "run_failed",
            job,
            status=status,
        )
        self._activity_upsert(job, status, message)
        if status in {"Failed", "Stopped", "Paused", "Partial"}:
            paused_stage = getattr(self._worker_app, "paused_fragment_stage", None)
            if status == "Paused" and paused_stage is not None:
                self.recovery.terminal(
                    status,
                    message,
                    activity_lines=job.activity_lines,
                    paused_stage=paused_stage,
                )
            else:
                self.recovery.terminal(
                    status,
                    message,
                    activity_lines=job.activity_lines,
                    retry_hint=job.retry_hint,
                )
            self._reload_recovered()
        if status not in {"Failed", "Stopped", "Paused", "Partial"}:
            self.recovery.finished(job.run_id, application_closing=self._closing)
            self._reload_recovered()
        self._reload_resources()
        if status == "Completed" and job.recovery_reason == "missing_media":
            telemetry = self.product_telemetry
            if telemetry is not None:
                try:
                    telemetry.record_feature("missing_media", "completed")
                except (OSError, ValueError):
                    pass
        self.active_job = None
        self._worker_app = None

    def begin_shutdown(self) -> None:
        """Retire admission before asynchronously stopping the active worker."""
        self._closing = True
        if self._worker_app is not None:
            self._worker_app.pausing_for_shutdown = True
        if self.recovery_job is not None:
            self.cancel_recovery(self.recovery_job.run_id)
        self.cancel()

    def close(self) -> None:
        self.begin_shutdown()
        if self.worker is not None and self.worker.is_alive():
            self.worker.join(timeout=10)
        if self._recovery_thread is not None and self._recovery_thread.is_alive():
            self._recovery_thread.join(timeout=10)
        if not self.busy:
            self.poll()
            set_active_child_process_observer(None)
        elif self.active_job is not None:
            # The download didn't stop within the wait, so its end is never
            # handled here. Record it as a quit would, so the run isn't left
            # open in telemetry; recovery at the next launch is unchanged.
            self._observe_run("run_stopped", self.active_job, status="Paused")
