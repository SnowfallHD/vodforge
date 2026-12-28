from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from .failure_diagnostics import FailureDiagnostic
from .playlist_selection import PlaylistSelection

AUDIO_SAMPLE_RATE = "48000"
AUDIO_CHANNELS = "2"
STRICT_VIDEO_BITRATE_KBPS = 10000
STRICT_AUDIO_BITRATE_KBPS = 320


class OutputType(str, Enum):
    MP4 = "MP4"
    MP3 = "MP3"
    ORIGINAL = "Original audio"

    @classmethod
    def _missing_(cls, value: object) -> OutputType | None:
        return next(
            (item for item in cls if item.value.casefold() == str(value).casefold()),
            None,
        )


class CookieSource(str, Enum):
    PUBLIC = "Public"
    FILE = "cookies.txt"
    BROWSER = "Browser"


class ExportMode(str, Enum):
    EVERYDAY = "Everyday"
    STREAMING = "Streaming"
    EDITING = "Editing"
    SHARING = "Sharing"
    SOURCE_COPY = "Source copy"
    # Keep durable values for existing settings, retry snapshots and identities.
    AUTO_CBR = "Auto CBR"
    STRICT_COMPLIANCE = "Strict Compliance"
    MANUAL_OVERRIDE = "Manual Override"


class ManualAudioCodec(str, Enum):
    AAC = "AAC"
    MP3 = "MP3"

    @property
    def ffmpeg_encoder(self) -> str:
        return "aac" if self is ManualAudioCodec.AAC else "libmp3lame"

    @property
    def ffprobe_codec(self) -> str:
        return "aac" if self is ManualAudioCodec.AAC else "mp3"


@dataclass(frozen=True)
class ExportPlan:
    mode: ExportMode
    video_format_id: str | None
    audio_format_id: str | None
    format_selector: str
    output_width: int | None
    output_height: int | None
    source_video_kbps: float
    effective_video_kbps: float
    video_bitrate_kbps: int
    source_audio_kbps: float
    effective_audio_kbps: float
    audio_bitrate_kbps: int
    audio_sample_rate: str = AUDIO_SAMPLE_RATE
    audio_channels: str = AUDIO_CHANNELS
    output_audio_codec: ManualAudioCodec = ManualAudioCodec.AAC
    x264_preset: str = "medium"
    fps: float | None = None
    video_codec: str = "unknown"
    audio_codec: str = "unknown"
    warnings: list[str] = field(default_factory=list)
    summary: str = ""
    video_crf: int | None = None
    nvenc_cq: int | None = None
    keyframe_seconds: float | None = None
    constant_frame_rate: bool = False
    video_maxrate_kbps: int | None = None
    source_quality_tier: int = 0
    selection_dimensions: dict[str, str] = field(default_factory=dict)

    @property
    def video_target_label(self) -> str:
        if self.mode is ExportMode.SOURCE_COPY:
            return "Preserve source"
        if self.video_crf is None:
            return f"{self.video_bitrate_kbps} kbps"
        cap = (
            f", VBV max {self.video_maxrate_kbps} kbps"
            if self.video_maxrate_kbps
            else ""
        )
        quality = (
            f"NVENC CQ {self.nvenc_cq}"
            if self.nvenc_cq is not None
            else f"CRF {self.video_crf}"
        )
        return f"Quality {quality} (variable bitrate{cap})"


@dataclass(frozen=True)
class Mp3ExportSettings:
    bitrate_kbps: int = 320
    sample_rate: str | None = None
    channels: str | None = None
    embed_metadata: bool = True
    embed_cover_art: bool = False
    custom_cover_art_path: Path | None = None


@dataclass(frozen=True)
class AudioExportPlan:
    output_type: OutputType
    audio_format_id: str
    format_selector: str
    source_audio_kbps: float
    effective_audio_kbps: float
    audio_bitrate_kbps: int
    source_sample_rate: str | None
    output_sample_rate: str | None
    source_channels: str | None
    output_channels: str | None
    audio_codec: str
    embed_metadata: bool
    embed_cover_art: bool
    cover_art_source: str
    output_extension: str = ".mp3"
    warnings: list[str] = field(default_factory=list)
    summary: str = ""


@dataclass(frozen=True)
class ManualExportSettings:
    video_bitrate_kbps: int = STRICT_VIDEO_BITRATE_KBPS
    audio_bitrate_kbps: int = STRICT_AUDIO_BITRATE_KBPS
    audio_sample_rate: str = AUDIO_SAMPLE_RATE
    audio_channels: str = AUDIO_CHANNELS
    audio_codec: ManualAudioCodec = ManualAudioCodec.AAC
    x264_preset: str = "medium"
    video_crf: int | None = None


@dataclass
class DownloadJob:
    url: str
    output_dir: Path
    output_type: OutputType
    quality_label: str
    export_mode: ExportMode
    manual_settings: ManualExportSettings
    mp3_settings: Mp3ExportSettings
    single_video_only: bool
    use_nvenc: bool
    embed_thumbnail: bool
    write_thumbnail: bool
    embed_metadata: bool
    write_info_json: bool
    tags: list[str]
    urls: list[str] = field(default_factory=list)
    use_cookies: bool = False
    cookie_file: Path | None = None
    cookie_browser: str | None = None
    batch_mode: bool = False
    completed_batch_items: int = 0
    batch_outcome: DownloadOutcome = field(default_factory=lambda: DownloadOutcome())
    batch_list_path: str = ""
    preview_info: dict[str, Any] | None = None
    # Ephemeral canonical preview provenance; consumed only after run admission.
    preview_source_owner: str | None = None
    # Durable fallback captured before admission; preserves annotations on write failure.
    annotation_source_owner: str | None = None
    admission_observer: Any | None = field(default=None, repr=False)
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    origin_run_id: str | None = None
    recovery_reason: str | None = None
    execution_run_id: str | None = None
    retry_of_run_id: str | None = None
    # Stable across list retries. Children keep their actual execution ID.
    list_origin_run_id: str | None = None
    metadata_keys: set[tuple[str, str]] = field(default_factory=set)
    history_identities: set[tuple[str, str, str]] = field(default_factory=set)
    history_archive_owners: set[str] = field(default_factory=set)
    preview_thumbnail_image: Any | None = field(default=None, repr=False)
    activity_lines: list[str] = field(default_factory=list, repr=False)
    terminal_status: str | None = None
    terminal_message: str = ""
    item_terminal_emitted: bool = False
    # An early failed playlist child can only be retried at its verified item URL.
    exact_item_retry: bool = False
    playlist_selection: PlaylistSelection | None = None
    # A completed attempt's local display only. Never inherited by a retry.
    selection_result: str = field(default="", init=False, compare=False, repr=False)
    failure_diagnostic: FailureDiagnostic | None = None
    # Attempt-local support context. Neither field belongs in analytics or a journal.
    support_video_id: str = field(default="", repr=False)
    terminal_failed_items: int = 0
    # Ephemeral observations follow the existing serialized worker, never own files.
    telemetry_operation_id: str | None = None
    failure_stage: str = "preparation"
    selection_dimensions: dict[str, str] = field(default_factory=dict)
    # How many videos in this run YouTube access could have helped, by failure
    # code. A URL list shares one tally with the child job of each link.
    access_blocks: dict[str, int] = field(
        default_factory=dict, compare=False, repr=False
    )
    # Closed yt-dlp warning codes seen while analysing the current item; reported
    # with a failure, never persisted or sent as text.
    extractor_warnings: set[str] = field(default_factory=set, repr=False)
    # Display provenance only; never selects an encoder or restores authentication.
    nvenc_applicable: bool | None = None
    translated_subtitle_language: str | None = None
    include_captions: bool = True
    # Optional per-video intent from a preview, independent of the output codec.
    audio_track: str = ""
    # Display-only advice on a failed attempt. Never authorizes an automatic retry.
    retry_hint: str = ""


@dataclass(frozen=True)
class DownloadOutcome:
    success_count: int = 0
    failure_count: int = 0
    skipped_count: int = 0
    sidecar_failure_count: int = 0

    def combined_with(self, other: DownloadOutcome) -> DownloadOutcome:
        return DownloadOutcome(
            success_count=self.success_count + other.success_count,
            failure_count=self.failure_count + other.failure_count,
            skipped_count=self.skipped_count + other.skipped_count,
            sidecar_failure_count=self.sidecar_failure_count
            + other.sidecar_failure_count,
        )
