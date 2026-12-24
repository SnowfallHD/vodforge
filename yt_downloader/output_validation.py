from __future__ import annotations

import hashlib
import math
import os
import re
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from .failure_diagnostics import OutputCheckError
from .models import (
    AudioExportPlan,
    ExportMode,
    ExportPlan,
    ManualAudioCodec,
    OutputType,
)
from .platform_services import file_change_time_ns
from .safe_output import is_symlink_or_reparse


class OutputIntegrityError(OutputCheckError):
    """The file or its identity changed while its bytes were being read."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="output_changed")


class _OutputTouchedError(OutputIntegrityError):
    """Only the file's times moved, so its bytes may still be the same.

    Sync, backup, security and tagging programs all update a file's change time
    without writing to it.
    """


def saved_output_integrity(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    size, digest = value.get("bytes"), value.get("sha256")
    if (
        type(size) is not int
        or not 0 < size < 2**63
        or not isinstance(digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", digest)
    ):
        return None
    return {"bytes": size, "sha256": digest}


@contextmanager
def _stable_output(path: Path, *, allow_touch: bool = False) -> Iterator[BinaryIO]:
    """Open one regular file and refuse it if it was replaced or rewritten.

    `allow_touch` accepts changed file times. Use it only where a checksum
    already proves the bytes.
    """
    before = path.lstat()
    if is_symlink_or_reparse(before) or not stat.S_ISREG(before.st_mode):
        raise OutputIntegrityError("The output is not a regular media file.")
    descriptor = os.open(
        path,
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0),
    )
    # Unbuffered, so reading the file again always reads the disk's copy.
    with os.fdopen(descriptor, "rb", buffering=0) as source:
        opened = os.fstat(descriptor)
        if not os.path.samestat(before, opened) or not stat.S_ISREG(opened.st_mode):
            raise OutputIntegrityError("The output changed before validation.")
        change_time = file_change_time_ns(descriptor, opened)
        yield source
        after = os.fstat(descriptor)
        visible = path.lstat()
        if (
            is_symlink_or_reparse(visible)
            or not os.path.samestat(after, visible)
            or opened.st_size != after.st_size
        ):
            raise OutputIntegrityError("The output changed during validation.")
        if not allow_touch and (opened.st_mtime_ns, change_time) != (
            after.st_mtime_ns,
            file_change_time_ns(descriptor, after),
        ):
            raise _OutputTouchedError("The output changed during validation.")


def _read_output_digest(
    source: BinaryIO, check: Callable[[], None] | None
) -> dict[str, Any]:
    digest = hashlib.sha256()
    count = 0
    while True:
        if check is not None:
            check()
        block = source.read(1024 * 1024)
        if not block:
            break
        digest.update(block)
        count += len(block)
    if count <= 0 or count != os.fstat(source.fileno()).st_size:
        raise OutputIntegrityError("The complete output could not be read.")
    return {"bytes": count, "sha256": digest.hexdigest()}


def current_output_digest(
    path: Path, *, check: Callable[[], None] | None = None
) -> dict[str, Any]:
    """Measure a regular file for an explicit local report, without trusting it."""
    try:
        with _stable_output(path) as source:
            return _read_output_digest(source, check)
    except _OutputTouchedError:
        return _repeated_output_digest(path, lambda: None, check)[0]


def _repeated_output_digest(
    path: Path, between: Callable[[], Any], check: Callable[[], None] | None
) -> tuple[dict[str, Any], Any]:
    """Prove by content that nothing was written while `between` ran."""
    with _stable_output(path, allow_touch=True) as source:
        before = _read_output_digest(source, check)
        result = between()
        source.seek(0)
        if _read_output_digest(source, check) != before:
            raise OutputIntegrityError("The output changed during validation.")
    return before, result


def matches_saved_output(
    path: Path, expected: dict[str, Any], *, check: Callable[[], None] | None = None
) -> bool:
    """Recheck a Library receipt without decoding or rewriting the user's file."""
    with _stable_output(path, allow_touch=True) as source:
        return (
            os.fstat(source.fileno()).st_size == expected["bytes"]
            and _read_output_digest(source, check) == expected
        )


def verify_published_output(path: Path, expected: dict[str, Any]) -> None:
    # Publication has already happened. Finish recording the committed bytes
    # even when a stop arrives between the atomic move and this readback.
    with _stable_output(path, allow_touch=True) as source:
        if _read_output_digest(source, None) != expected:
            raise RuntimeError("The published output differs from the validated file.")


def qualify_output_bytes(
    path: Path,
    inspect: Callable[[], dict[str, Any]],
    decode: Callable[[dict[str, Any]], None],
    *,
    known: dict[str, Any] | None = None,
    control_check: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Tie the export settings and stream checks to these exact, readable bytes."""

    def inspect_and_decode() -> dict[str, Any]:
        probe = inspect()
        decode(probe)
        return probe

    if known is not None:
        with _stable_output(path, allow_touch=True) as source:
            if os.fstat(source.fileno()).st_size != known["bytes"]:
                raise OutputCheckError(
                    "The saved file size differs from the validated export.",
                    code="output_changed",
                )
            probe = inspect()
            proof = _read_output_digest(source, control_check)
            if proof != known:
                raise OutputCheckError(
                    "The saved file differs from the validated export.",
                    code="output_changed",
                )
        return {**probe, "vodforge_output_integrity": proof}
    try:
        with _stable_output(path) as source:
            probe = inspect_and_decode()
            proof = _read_output_digest(source, control_check)
    except _OutputTouchedError:
        # Another program updated the file's times or tags. Check again, and
        # compare the bytes themselves before and after.
        proof, probe = _repeated_output_digest(path, inspect_and_decode, control_check)
    return {**probe, "vodforge_output_integrity": proof}


def _media_seconds(value: Any, *, default: float = 0.0) -> float:
    if value in (None, "N/A"):
        return default
    try:
        seconds = float(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("The saved media has an invalid timestamp.") from exc
    if not math.isfinite(seconds):
        raise RuntimeError("The saved media has an invalid timestamp.")
    return seconds


def _decode_failure_reason(result: Any, progress: dict[str, str], path: Path) -> str:
    """Say which check failed, without the user's file path."""
    said = " ".join(result.stderr.replace(str(path), "the file").split())[:240]
    return (
        f" (exit {result.returncode}, progress {progress.get('progress', 'missing')},"
        f" time {progress.get('out_time_us', 'missing')[:20]}"
        + (f", FFmpeg: {said}" if said else "")
        + ")"
    )


def decode_output_streams(
    ffmpeg: str,
    path: Path,
    probe: dict[str, Any],
    run: Callable[[list[str], float], Any],
) -> None:
    """Read each required track through its end without retaining decoded media."""
    duration = _media_seconds(probe["format"]["duration"])
    start = _media_seconds(probe["format"].get("start_time"))
    ends = []
    declared_ends = []
    for position, stream in enumerate(probe["streams"]):
        kind = stream.get("codec_type")
        if kind not in {"audio", "video"} or int(
            (stream.get("disposition") or {}).get("attached_pic") or 0
        ):
            continue
        index = stream.get("index", position)
        if type(index) is not int or index < 0:
            raise RuntimeError("The saved output has an invalid stream index.")
        filtering = (
            ["-af", "asetpts=PTS-STARTPTS"]
            if kind == "audio"
            else ["-vf", "setpts=PTS-STARTPTS", "-fps_mode", "passthrough"]
        )
        result = run(
            [
                ffmpeg,
                "-nostdin",
                "-nostats",
                "-v",
                "error",
                "-xerror",
                "-err_detect",
                "explode",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(path),
                "-map",
                f"0:{index}",
                *filtering,
                "-stats_period",
                "600",
                "-progress",
                "pipe:1",
                "-f",
                "null",
                "-",
            ],
            max(60.0, duration * 2 + 30),
        )
        progress = dict(
            line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
        )
        elapsed = progress.get("out_time_us", "")
        if (
            result.returncode
            or result.stderr.strip()
            or progress.get("progress") != "end"
            or not elapsed.isdecimal()
        ):
            raise OutputCheckError(
                f"The saved {kind} stream could not be decoded through its end."
                + _decode_failure_reason(result, progress, path),
                code="output_incomplete",
            )
        end = int(elapsed) / 1_000_000
        declared = _media_seconds(stream.get("duration"))
        if end <= 0 or declared < 0 or end + max(0.25, declared * 0.001) < declared:
            raise OutputCheckError(
                f"The saved {kind} stream ends before its recorded duration.",
                code="output_incomplete",
            )
        offset = _media_seconds(stream.get("start_time"), default=start) - start
        ends.append(offset + end)
        declared_ends.append(offset + declared if declared > 0 else duration)
    if any(
        stream.get("codec_type") not in {"audio", "video"}
        for stream in probe["streams"]
    ):
        # The file's length also counts captions that run up to a second past
        # the last picture and sound, so compare with the tracks that play.
        duration = min(duration, max(declared_ends, default=duration))
    if not ends or max(ends) + max(0.25, duration * 0.02) < duration:
        raise OutputCheckError(
            "The saved media ends before the recorded output duration.",
            code="output_incomplete",
        )


@dataclass(frozen=True)
class _ProbeView:
    fmt: dict[str, Any]
    streams: tuple[dict[str, Any], ...]
    video: dict[str, Any]
    audio: dict[str, Any]
    video_streams: tuple[dict[str, Any], ...]
    audio_streams: tuple[dict[str, Any], ...]
    container_tokens: frozenset[str]


def _probe_view(probe_data: dict[str, Any]) -> _ProbeView:
    streams = tuple(
        stream for stream in probe_data.get("streams") or [] if isinstance(stream, dict)
    )
    raw_format = probe_data.get("format")
    fmt: dict[str, Any] = raw_format if isinstance(raw_format, dict) else {}
    video_streams = tuple(
        stream for stream in streams if stream.get("codec_type") == "video"
    )
    audio_streams = tuple(
        stream for stream in streams if stream.get("codec_type") == "audio"
    )
    video = next(
        (
            stream
            for stream in video_streams
            if not int((stream.get("disposition") or {}).get("attached_pic") or 0)
        ),
        {},
    )
    audio = audio_streams[0] if audio_streams else {}
    container_tokens = frozenset(
        token.strip().lower()
        for token in str(fmt.get("format_name") or "").split(",")
        if token.strip()
    )
    return _ProbeView(
        fmt=fmt,
        streams=streams,
        video=video,
        audio=audio,
        video_streams=video_streams,
        audio_streams=audio_streams,
        container_tokens=container_tokens,
    )


def _close_numeric(
    actual: Any,
    expected: Any,
    *,
    relative: float = 0.10,
) -> bool:
    try:
        actual_number = float(actual)
        expected_number = float(expected)
    except (TypeError, ValueError):
        return False
    return abs(actual_number - expected_number) <= max(
        1.0,
        abs(expected_number) * relative,
    )


def _exact_numeric(actual: Any, expected: Any) -> bool:
    try:
        return float(actual) == float(expected)
    except (TypeError, ValueError):
        return False


def _stream_kbps(
    view: _ProbeView,
    stream: dict[str, Any],
    *,
    allow_format_fallback: bool = False,
) -> float | None:
    value = stream.get("bit_rate")
    if (value is None or value == "") and allow_format_fallback:
        value = view.fmt.get("bit_rate")
    if value is None or value == "":
        return None
    try:
        return float(value) / 1000.0
    except (TypeError, ValueError):
        return None


def _normalized_format_tags(view: _ProbeView) -> dict[str, str]:
    raw_tags = view.fmt.get("tags")
    tags = raw_tags if isinstance(raw_tags, dict) else {}
    return {str(key).casefold(): str(value) for key, value in tags.items()}


def _artwork_contract_mismatches(
    view: _ProbeView,
    *,
    embed_cover_art: bool | None,
) -> list[str]:
    attached_art = any(
        int((stream.get("disposition") or {}).get("attached_pic") or 0)
        for stream in view.video_streams
    )
    if embed_cover_art is None or attached_art == embed_cover_art:
        return []
    if embed_cover_art:
        return ["the requested embedded artwork is missing"]
    return ["the output contains unexpected embedded artwork"]


def _metadata_presence_mismatches(
    normalized_tags: dict[str, str],
    *,
    embed_metadata: bool | None,
) -> list[str]:
    user_metadata_keys = {
        "title",
        "artist",
        "album",
        "album_artist",
        "comment",
        "description",
        "synopsis",
        "keywords",
    }
    has_user_metadata = any(
        key in user_metadata_keys and value.strip()
        for key, value in normalized_tags.items()
    )
    if embed_metadata is True and not has_user_metadata:
        return ["the requested embedded metadata is missing"]
    if embed_metadata is False and has_user_metadata:
        return ["the output contains unexpected embedded metadata"]
    return []


def _keyword_contract_mismatches(
    normalized_tags: dict[str, str],
    *,
    embed_metadata: bool | None,
    expected_tags: list[str] | None,
) -> list[str]:
    requested_tags = [
        tag.strip().casefold()
        for tag in (expected_tags or [])
        if embed_metadata is True and tag.strip()
    ]
    if not requested_tags:
        return []
    stored_keywords = {
        tag.strip().casefold()
        for tag in normalized_tags.get("keywords", "").split(",")
        if tag.strip()
    }
    missing_tags = [tag for tag in requested_tags if tag not in stored_keywords]
    if not missing_tags:
        return []
    return [
        "the embedded keywords are missing requested tags: " + ", ".join(missing_tags)
    ]


def _embedding_contract_mismatches(
    view: _ProbeView,
    *,
    embed_metadata: bool | None,
    embed_cover_art: bool | None,
    expected_tags: list[str] | None,
) -> list[str]:
    normalized_tags = _normalized_format_tags(view)
    return [
        *_artwork_contract_mismatches(
            view,
            embed_cover_art=embed_cover_art,
        ),
        *_metadata_presence_mismatches(
            normalized_tags,
            embed_metadata=embed_metadata,
        ),
        *_keyword_contract_mismatches(
            normalized_tags,
            embed_metadata=embed_metadata,
            expected_tags=expected_tags,
        ),
    ]


def _original_audio_plan_mismatches(
    view: _ProbeView, plan: AudioExportPlan
) -> list[str]:
    """Original is a source-preservation contract, not an MP3 encode request."""
    if plan.output_extension not in {".opus", ".m4a"}:
        return ["Original audio output extension is unsupported."]
    expected_codec = "opus" if plan.output_extension == ".opus" else "aac"
    expected_container = "ogg" if expected_codec == "opus" else "m4a"
    mismatches = []
    if (
        not view.audio
        or view.audio.get("codec_name") != expected_codec
        or view.video_streams
    ):
        mismatches.append("Original audio codec or stream structure changed.")
    if expected_container not in view.container_tokens:
        mismatches.append("Original audio container does not match its source codec.")
    for key, expected in (
        ("sample_rate", plan.source_sample_rate),
        ("channels", plan.source_channels),
    ):
        if expected and str(view.audio.get(key)) != str(expected):
            mismatches.append(f"Original audio {key} changed.")
    return mismatches


def _audio_plan_mismatches(
    view: _ProbeView,
    plan: AudioExportPlan,
    summary: dict[str, Any],
    *,
    require_sidecar: bool,
) -> list[str]:
    mismatches: list[str] = []
    if require_sidecar and str(summary.get("Output rate-control mode") or "") != "CBR":
        mismatches.append("the saved audio rate-control mode is not CBR")
    if (
        require_sidecar
        and str(summary.get("Target audio bitrate") or "")
        != f"{plan.audio_bitrate_kbps} kbps"
    ):
        mismatches.append("the saved target audio bitrate does not match")
    if str(view.audio.get("codec_name") or "").lower() != "mp3":
        mismatches.append("the output audio codec is not MP3")
    measured_kbps = _stream_kbps(
        view,
        view.audio,
        allow_format_fallback=True,
    )
    if measured_kbps is None or not _close_numeric(
        measured_kbps,
        plan.audio_bitrate_kbps,
        relative=0.12,
    ):
        mismatches.append(
            f"the measured audio bitrate ({measured_kbps if measured_kbps is not None else 'unavailable'} kbps) does not match {plan.audio_bitrate_kbps} kbps"
        )
    if plan.output_sample_rate and not _exact_numeric(
        view.audio.get("sample_rate"),
        plan.output_sample_rate,
    ):
        mismatches.append(
            f"the audio sample rate does not match {plan.output_sample_rate} Hz"
        )
    if plan.output_channels and not _exact_numeric(
        view.audio.get("channels"),
        plan.output_channels,
    ):
        mismatches.append(
            f"the audio channel count does not match {plan.output_channels}"
        )
    return mismatches


def _mp4_audio_bitrate_matches(
    measured_audio_kbps: float | None,
    plan: ExportPlan,
) -> bool:
    if measured_audio_kbps is None:
        return False
    if plan.output_audio_codec is ManualAudioCodec.MP3:
        return _close_numeric(
            measured_audio_kbps,
            plan.audio_bitrate_kbps,
            relative=0.18,
        )
    # FFmpeg's native AAC encoder treats -b:a as a target rather than a
    # constant-rate guarantee. Silence can encode at only a few kbps, so no
    # target-relative lower bound proves correctness. Stream presence, codec,
    # duration, sample rate and channels are validated independently.
    target_kbps = float(plan.audio_bitrate_kbps)
    return 0 < measured_audio_kbps <= target_kbps * 1.25


def _video_sidecar_target_mismatches(
    plan: ExportPlan,
    summary: dict[str, Any],
    *,
    require_sidecar: bool,
) -> list[str]:
    mismatches: list[str] = []
    if (
        require_sidecar
        and str(summary.get("Output rate-control mode") or "") != plan.mode.value
    ):
        mismatches.append("the saved video rate-control mode does not match")
    if (
        require_sidecar
        and str(summary.get("Target video bitrate") or "") != plan.video_target_label
    ):
        mismatches.append("the saved target video bitrate does not match")
    if (
        require_sidecar
        and str(summary.get("Target audio bitrate") or "")
        != f"{plan.audio_bitrate_kbps} kbps"
    ):
        mismatches.append("the saved target audio bitrate does not match")
    return mismatches


def _video_codec_profile_mismatches(
    view: _ProbeView,
    plan: ExportPlan,
    summary: dict[str, Any],
    *,
    require_sidecar: bool,
) -> list[str]:
    mismatches: list[str] = []
    if str(view.video.get("codec_name") or "").lower() != "h264":
        mismatches.append("the output video codec is not H.264")
    if (
        str(view.audio.get("codec_name") or "").lower()
        != plan.output_audio_codec.ffprobe_codec
    ):
        mismatches.append(
            f"the output audio codec is not {plan.output_audio_codec.ffprobe_codec.upper()}"
        )
    if require_sidecar:
        expected_audio_label = (
            "AAC"
            if plan.output_audio_codec is ManualAudioCodec.AAC
            else "MP3 (libmp3lame)"
        )
        saved_audio_label = str(summary.get("Output audio codec") or "")
        if saved_audio_label and saved_audio_label.casefold() not in {
            expected_audio_label.casefold(),
            plan.output_audio_codec.ffprobe_codec.casefold(),
        }:
            mismatches.append("the saved output audio codec does not match")
    if str(view.video.get("pix_fmt") or "").lower() != "yuv420p":
        mismatches.append("the output pixel format is not yuv420p")
    if str(view.video.get("profile") or "").casefold() != "high":
        mismatches.append("the output H.264 profile is not High")
    return mismatches


def _video_geometry_mismatches(
    view: _ProbeView,
    plan: ExportPlan,
) -> list[str]:
    mismatches: list[str] = []
    # H.264 stores even sizes only, so an odd source size moves by one.
    for name, expected in (
        ("width", plan.output_width),
        ("height", plan.output_height),
    ):
        if expected and abs(int(view.video.get(name) or 0) - int(expected)) > 1:
            mismatches.append(f"the output {name} does not match {expected}")
    return mismatches


def _video_rate_and_audio_shape_mismatches(
    view: _ProbeView,
    plan: ExportPlan,
) -> list[str]:
    mismatches: list[str] = []
    measured_video_kbps = _stream_kbps(view, view.video)
    if plan.video_crf is not None:
        video_rate_matches = (
            measured_video_kbps is not None
            and math.isfinite(measured_video_kbps)
            and measured_video_kbps > 0
        )
        if video_rate_matches and plan.video_maxrate_kbps is not None:
            video_rate_matches = (
                float(measured_video_kbps or 0) <= plan.video_maxrate_kbps * 1.18
            )
    else:
        video_rate_matches = measured_video_kbps is not None and _close_numeric(
            measured_video_kbps, plan.video_bitrate_kbps, relative=0.18
        )
    if not video_rate_matches:
        mismatches.append(
            f"the measured video bitrate ({measured_video_kbps} kbps) does not match {plan.video_target_label}"
        )
    if (
        plan.mode == ExportMode.AUTO_CBR
        and plan.source_quality_tier == 1080
        and measured_video_kbps is not None
        and measured_video_kbps < 2000
    ):
        mismatches.append(
            "CTV 1080p-tier video must measure at least 2000 kbps; choose Custom with a higher CBR video bitrate"
        )
    measured_audio_kbps = _stream_kbps(view, view.audio)
    if not _mp4_audio_bitrate_matches(measured_audio_kbps, plan):
        mismatches.append(
            f"the measured audio bitrate ({measured_audio_kbps if measured_audio_kbps is not None else 'unavailable'} kbps) does not match {plan.audio_bitrate_kbps} kbps"
        )
    if plan.audio_sample_rate and not _exact_numeric(
        view.audio.get("sample_rate"),
        plan.audio_sample_rate,
    ):
        mismatches.append(
            f"the audio sample rate does not match {plan.audio_sample_rate} Hz"
        )
    if plan.audio_channels and not _exact_numeric(
        view.audio.get("channels"),
        plan.audio_channels,
    ):
        mismatches.append(
            f"the audio channel count does not match {plan.audio_channels}"
        )
    return mismatches


def _copied_stream_mismatches(view: _ProbeView, plan: ExportPlan) -> list[str]:
    problems = _video_geometry_mismatches(view, plan)
    videos = [
        stream
        for stream in view.video_streams
        if not int((stream.get("disposition") or {}).get("attached_pic") or 0)
    ]
    if not ({"mp4", "mov"} & view.container_tokens):
        problems.append("the copied streams are not in an MP4 container")
    if (
        len(videos) != 1
        or plan.video_codec not in {"h264", "vp9", "av1"}
        or view.video.get("codec_name") != plan.video_codec
    ):
        problems.append("the selected video stream changed")
    if (
        len(view.audio_streams) != 1
        or plan.audio_codec not in {"aac", "opus"}
        or view.audio.get("codec_name") != plan.audio_codec
    ):
        problems.append("the selected audio stream changed")
    for key, expected in (
        ("sample_rate", plan.audio_sample_rate),
        ("channels", plan.audio_channels),
    ):
        if expected and not _exact_numeric(view.audio.get(key), expected):
            problems.append(f"the copied audio {key} changed")
    return problems


def _video_plan_mismatches(
    view: _ProbeView,
    plan: ExportPlan,
    summary: dict[str, Any],
    *,
    require_sidecar: bool,
) -> list[str]:
    if plan.mode is ExportMode.SOURCE_COPY:
        problems = _copied_stream_mismatches(view, plan)
        if (
            require_sidecar
            and summary.get("Output rate-control mode") != plan.mode.value
        ):
            problems.append("the saved file was not made with Source copy")
        return problems
    return [
        *_video_sidecar_target_mismatches(
            plan,
            summary,
            require_sidecar=require_sidecar,
        ),
        *_video_codec_profile_mismatches(
            view,
            plan,
            summary,
            require_sidecar=require_sidecar,
        ),
        *_video_geometry_mismatches(view, plan),
        *_video_rate_and_audio_shape_mismatches(view, plan),
    ]


def output_artifact_plan_mismatches(
    probe_data: dict[str, Any],
    plan: ExportPlan | AudioExportPlan,
    *,
    embed_metadata: bool | None = None,
    embed_cover_art: bool | None = None,
    expected_tags: list[str] | None = None,
    sidecar_summary: dict[str, Any] | None = None,
    require_sidecar: bool = False,
) -> list[str]:
    """Return concrete reasons an artifact does not satisfy its export contract.

    The resolved plan contains source-selected dimensions and encoder targets,
    so comparing against it enforces the actual encoder contract without
    assuming every source can reach the quality ceiling requested in the UI.
    Audio plans also own their metadata and cover-art choices. MP4 plans do not,
    so callers provide those optional expectations from the corresponding job.
    """
    view = _probe_view(probe_data)
    if isinstance(plan, AudioExportPlan) and plan.output_type == OutputType.ORIGINAL:
        # Metadata/artwork and an advertised source bitrate are not encode
        # targets for a preserved stream. Match the same contract as fresh output.
        return _original_audio_plan_mismatches(view, plan)
    if isinstance(plan, AudioExportPlan):
        embed_metadata = plan.embed_metadata
        embed_cover_art = plan.embed_cover_art

    mismatches = _embedding_contract_mismatches(
        view,
        embed_metadata=embed_metadata,
        embed_cover_art=embed_cover_art,
        expected_tags=expected_tags,
    )
    if require_sidecar and not isinstance(sidecar_summary, dict):
        mismatches.append("the VODForge output contract is missing")
    summary = sidecar_summary if isinstance(sidecar_summary, dict) else {}
    if isinstance(plan, AudioExportPlan):
        mismatches.extend(
            _audio_plan_mismatches(
                view,
                plan,
                summary,
                require_sidecar=require_sidecar,
            )
        )
    else:
        mismatches.extend(
            _video_plan_mismatches(
                view,
                plan,
                summary,
                require_sidecar=require_sidecar,
            )
        )
    return mismatches


def _load_probe_data(
    path: Path,
    ffprobe: str,
    *,
    probe_reader: Callable[..., dict[str, Any]],
    ffprobe_data: dict[str, Any] | None,
    control_check: Any | None,
) -> dict[str, Any]:
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            raise RuntimeError("the output file is missing or empty")
    except OSError as exc:
        raise RuntimeError(f"the output file could not be read: {exc}") from exc

    try:
        data = (
            ffprobe_data
            if ffprobe_data is not None
            else probe_reader(ffprobe, path, control_check=control_check)
        )
    except Exception as exc:
        raise RuntimeError(f"ffprobe could not validate the output: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(  # noqa: TRY004 - artifact validation has one failure API
            "ffprobe returned malformed output metadata"
        )
    return data


def _validate_duration(
    view: _ProbeView,
    expected_duration_seconds: float | None,
) -> None:
    try:
        duration = float(view.fmt.get("duration") or 0)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("the output duration is missing or invalid") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("the output duration is missing or zero")
    if expected_duration_seconds and expected_duration_seconds > 0:
        tolerance = max(2.0, expected_duration_seconds * 0.02)
        if duration + tolerance < expected_duration_seconds:
            raise RuntimeError(
                f"the output is truncated ({duration:.2f}s versus "
                f"{expected_duration_seconds:.2f}s expected)"
            )


def _validate_mp3_structure(
    view: _ProbeView,
    plan: ExportPlan | AudioExportPlan | None,
) -> None:
    if isinstance(plan, ExportPlan):
        raise RuntimeError(  # noqa: TRY004 - artifact validation has one failure API
            "the MP3 output was validated against an incompatible MP4 export plan"
        )
    if "mp3" not in view.container_tokens:
        container = ",".join(sorted(view.container_tokens)) or "unknown"
        raise RuntimeError(f"the output container is not MP3 ({container})")
    if not any(
        str(stream.get("codec_name") or "").lower() == "mp3"
        for stream in view.audio_streams
    ):
        raise RuntimeError("the MP3 output does not contain a valid MP3 audio stream")


def _validate_mp4_structure(
    view: _ProbeView,
    plan: ExportPlan | AudioExportPlan | None,
    *,
    require_audio: bool,
    expected_audio_codec: str,
) -> None:
    if isinstance(plan, AudioExportPlan):
        raise RuntimeError(  # noqa: TRY004 - artifact validation has one failure API
            "the MP4 output was validated against an incompatible audio export plan"
        )
    if not ({"mp4", "mov"} & view.container_tokens):
        container = ",".join(sorted(view.container_tokens)) or "unknown"
        raise RuntimeError(f"the output container is not MP4 ({container})")
    if plan is not None and plan.mode is ExportMode.SOURCE_COPY:
        # The required source codecs and stream counts are checked together
        # with geometry by _copied_stream_mismatches.
        return
    if not any(
        str(stream.get("codec_name") or "").lower() == "h264"
        and not int((stream.get("disposition") or {}).get("attached_pic") or 0)
        for stream in view.video_streams
    ):
        raise RuntimeError(
            "the MP4 output does not contain the required H.264 video stream"
        )
    expected_codec = (
        plan.output_audio_codec.ffprobe_codec
        if isinstance(plan, ExportPlan)
        else str(expected_audio_codec or "aac").strip().lower()
    )
    if require_audio and not any(
        str(stream.get("codec_name") or "").lower() == expected_codec
        for stream in view.audio_streams
    ):
        raise RuntimeError(
            f"the MP4 output does not contain the required {expected_codec.upper()} audio stream"
        )


def _mismatch_code(mismatch: str) -> str:
    """Which kind of check failed, as a closed vocabulary without any values."""
    text = mismatch.lower()
    for code, words in (
        ("output_bitrate_mismatch", ("bitrate", "kbps", "rate-control")),
        ("output_audio_mismatch", ("sample rate", "sample_rate", "channel")),
        ("output_size_mismatch", (" width ", " height ")),
        ("output_codec_mismatch", ("codec", "profile", "pixel", "container", "stream")),
    ):
        if any(word in text for word in words):
            return code
    return "output_mismatch"


def _raise_plan_mismatches(
    label: str,
    data: dict[str, Any],
    plan: ExportPlan | AudioExportPlan,
    *,
    embed_metadata: bool | None,
    embed_cover_art: bool | None,
    expected_tags: list[str] | None,
) -> None:
    mismatches = output_artifact_plan_mismatches(
        data,
        plan,
        embed_metadata=embed_metadata,
        embed_cover_art=embed_cover_art,
        expected_tags=expected_tags,
    )
    if mismatches:
        raise OutputCheckError(
            f"the {label} output does not match its export plan: "
            + "; ".join(mismatches),
            code=_mismatch_code(mismatches[0]),
        )


def validate_output_artifact(
    path: Path,
    output_type: OutputType,
    ffprobe: str,
    *,
    probe_reader: Callable[..., dict[str, Any]],
    expected_duration_seconds: float | None = None,
    require_audio: bool = True,
    expected_audio_codec: str = "aac",
    plan: ExportPlan | AudioExportPlan | None = None,
    embed_metadata: bool | None = None,
    embed_cover_art: bool | None = None,
    expected_tags: list[str] | None = None,
    ffprobe_data: dict[str, Any] | None = None,
    control_check: Any | None = None,
) -> dict[str, Any]:
    """Fail closed unless a final artifact has the required streams and duration."""
    data = _load_probe_data(
        path,
        ffprobe,
        probe_reader=probe_reader,
        ffprobe_data=ffprobe_data,
        control_check=control_check,
    )
    view = _probe_view(data)
    _validate_duration(view, expected_duration_seconds)

    if output_type == OutputType.ORIGINAL:
        if not isinstance(plan, AudioExportPlan) or plan.output_type != output_type:
            raise RuntimeError("Original audio requires its source preservation plan.")
        mismatches = _original_audio_plan_mismatches(view, plan)
        if mismatches:
            raise RuntimeError(" ".join(mismatches))
        return data

    if output_type == OutputType.MP3:
        _validate_mp3_structure(view, plan)
        if plan is not None:
            _raise_plan_mismatches(
                "MP3",
                data,
                plan,
                embed_metadata=embed_metadata,
                embed_cover_art=embed_cover_art,
                expected_tags=expected_tags,
            )
        return data

    _validate_mp4_structure(
        view,
        plan,
        require_audio=require_audio,
        expected_audio_codec=expected_audio_codec,
    )
    if plan is not None:
        _raise_plan_mismatches(
            "MP4",
            data,
            plan,
            embed_metadata=embed_metadata,
            embed_cover_art=embed_cover_art,
            expected_tags=expected_tags,
        )
    return data


def _observed_positive_integer(value: Any, high: int) -> int | None:
    if type(value) is int:
        number = value
    elif (
        isinstance(value, str)
        and value.isascii()
        and value.isdigit()
        and len(value) <= 9
    ):
        number = int(value)
    else:
        return None
    return number if 0 < number <= high else None


def _observed_audio_stream(probe_data: Any) -> tuple[str, dict[str, Any] | None]:
    if not isinstance(probe_data, dict):
        return "unknown", None
    streams = probe_data.get("streams")
    if not isinstance(streams, (list, tuple)) or len(streams) > 64:
        return "unknown", None
    if any(not isinstance(stream, dict) for stream in streams):
        return "unknown", None
    audio = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if len(audio) == 1:
        return "single", audio[0]
    return ("multiple" if audio else "none"), None


def observed_audio_characteristics(
    probe_data: Any, *, artifact_count: int = 1
) -> dict[str, str]:
    """Use existing ffprobe facts, without substituting requested settings.

    Bitrate is stream-reported kbps rounded to the nearest integer, not a fresh
    decode or instantaneous VBR measurement. Absent/invalid fields stay absent.
    """
    state = (
        "single"
        if artifact_count == 1
        else "multiple"
        if artifact_count > 1
        else "unavailable"
    )
    facts = {"output_observation": state, "observed_audio_state": "unknown"}
    if artifact_count != 1:
        return facts
    audio_state, stream = _observed_audio_stream(probe_data)
    facts["observed_audio_state"] = audio_state
    if stream is None:
        return facts
    codec = stream.get("codec_name")
    known = {"aac", "mp3", "opus", "vorbis", "flac", "alac", "pcm_s16le", "pcm_s24le"}
    facts["observed_audio_codec"] = (
        codec if isinstance(codec, str) and codec in known else "other"
    )
    for source_key, dimension, high, divisor in (
        ("bit_rate", "observed_audio_bitrate_kbps", 100_000_000, 1000),
        ("sample_rate", "observed_audio_sample_rate_hz", 768000, 1),
        ("channels", "observed_audio_channels", 64, 1),
    ):
        number = _observed_positive_integer(stream.get(source_key), high)
        if number is not None:
            normalized = (number + divisor // 2) // divisor
            if normalized > 0:
                facts[dimension] = str(normalized)
    return facts
