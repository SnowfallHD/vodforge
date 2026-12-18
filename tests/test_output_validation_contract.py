from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from yt_downloader import download_service
from yt_downloader.models import (
    AudioExportPlan,
    ExportMode,
    ExportPlan,
    OutputType,
)
from yt_downloader.original_audio import build_original_audio_plan
from yt_downloader.output_validation import (
    output_artifact_plan_mismatches,
    qualify_output_bytes,
    validate_output_artifact,
    verify_published_output,
)


@pytest.fixture
def native_media_tools(monkeypatch):
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("Native FFmpeg and FFprobe are required")
    monkeypatch.setattr(download_service, "find_runtime_executable", lambda _: ffmpeg)
    return ffmpeg, ffprobe


def test_native_mp4_retry_verifies_the_payload_and_preserves_the_original(
    tmp_path, native_media_tools, monkeypatch
):
    ffmpeg, ffprobe = native_media_tools
    path = tmp_path / "download.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=128x96:r=25:d=4",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=3",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(path),
        ],
        check=True,
    )
    original = path.read_bytes()

    def validate(**options):
        return download_service.validate_output_artifact(
            path, OutputType.MP4, ffprobe, expected_duration_seconds=4, **options
        )

    proof = validate()["vodforge_output_integrity"]
    assert proof == {
        "bytes": len(original),
        "sha256": hashlib.sha256(original).hexdigest(),
    }
    with monkeypatch.context() as cached:
        cached.setattr(
            download_service,
            "decode_output_streams",
            lambda *_: pytest.fail("re-decoded a verified file"),
        )
        assert validate(known_integrity=proof)["vodforge_output_integrity"] == proof
        # An MP4 file-type box can change without altering stream metadata or duration.
        changed = original.replace(b"isom", b"iso2", 1)
        assert len(changed) == len(original) and changed != original
        path.write_bytes(changed)
        with pytest.raises(RuntimeError, match="differs"):
            validate(known_integrity=proof)
        with pytest.raises(RuntimeError, match="differs"):
            verify_published_output(path, proof)
    partial = original[: len(original) // 2]
    path.write_bytes(partial)
    assert (
        float(download_service.run_ffprobe_json(ffprobe, path)["format"]["duration"])
        == 4
    )
    with pytest.raises(RuntimeError, match="decoded|ends before"):
        validate()  # A pre-upgrade Library entry has no SHA-256.
    with pytest.raises(RuntimeError, match="size differs"):
        validate(known_integrity=proof)
    assert path.read_bytes() == partial


@pytest.mark.parametrize(
    "extension,codec", [(".mp3", "libmp3lame"), (".m4a", "aac"), (".opus", "libopus")]
)
def test_native_audio_integrity_including_original_and_mp3_with_art(
    tmp_path, native_media_tools, extension, codec
):
    ffmpeg, ffprobe = native_media_tools
    path = tmp_path / ("audio" + extension)
    command = [
        ffmpeg,
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "sine=sample_rate=48000:duration=1.75",
    ]
    plan = None
    if extension == ".mp3":
        command += [
            "-f",
            "lavfi",
            "-i",
            "color=s=32x32:d=0.04",
            "-map",
            "0:a",
            "-map",
            "1:v",
            "-frames:v",
            "1",
            "-c:v",
            "mjpeg",
            "-disposition:v",
            "attached_pic",
        ]
        kind = OutputType.MP3
    else:
        kind = OutputType.ORIGINAL
        plan = build_original_audio_plan(
            {
                "formats": [
                    {
                        "format_id": "audio",
                        "acodec": "opus" if codec == "libopus" else "mp4a.40.2",
                        "vcodec": "none",
                        "abr": 128,
                        "asr": 48000,
                        "audio_channels": 1,
                        "protocol": "https",
                    }
                ]
            }
        )
    subprocess.run([*command, "-c:a", codec, str(path)], check=True)
    original = path.read_bytes()
    result = download_service.validate_output_artifact(path, kind, ffprobe, plan=plan)
    assert (
        result["vodforge_output_integrity"]["sha256"]
        == hashlib.sha256(original).hexdigest()
    )
    assert path.read_bytes() == original
    if extension == ".mp3":
        assert any(s["disposition"]["attached_pic"] for s in result["streams"])


def test_valid_one_frame_video_and_delayed_audio_reach_their_own_track_ends(
    tmp_path, native_media_tools
):
    ffmpeg, ffprobe = native_media_tools
    path = tmp_path / "delayed.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=96x64:r=1:d=1",
            "-itsoffset",
            "2",
            "-f",
            "lavfi",
            "-i",
            "sine=d=1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )
    valid = download_service.validate_output_artifact(path, OutputType.MP4, ffprobe)
    streams = {stream["codec_type"]: stream for stream in valid["streams"]}
    video, audio = streams["video"], streams["audio"]
    assert float(video["start_time"]) == 0 and float(video["duration"]) == 1
    audio_start = float(audio["start_time"])
    assert audio_start > 1  # The only video frame has already ended.
    audio_end = audio_start + float(audio["duration"])
    # AAC priming and MP4 timestamp rounding can shift the encoded end slightly.
    aac_frame_seconds = 1024 / int(audio["sample_rate"])
    assert audio_end == pytest.approx(3, abs=aac_frame_seconds)
    assert float(valid["format"]["duration"]) == pytest.approx(audio_end, abs=0.001)
    assert valid["vodforge_output_integrity"]["bytes"] == path.stat().st_size


def test_validation_stops_on_cancellation_and_detects_an_intervening_write(tmp_path):
    path = tmp_path / "output"
    path.write_bytes(b"before")

    def cancel():
        raise InterruptedError("stopped")

    with pytest.raises(InterruptedError):
        qualify_output_bytes(path, dict, lambda _: None, control_check=cancel)
    assert path.read_bytes() == b"before"
    with pytest.raises(RuntimeError, match="changed during"):
        qualify_output_bytes(path, dict, lambda _: path.write_bytes(b"after"))


def _audio_plan(
    *,
    embed_metadata: bool = True,
    embed_cover_art: bool = True,
) -> AudioExportPlan:
    return AudioExportPlan(
        output_type=OutputType.MP3,
        audio_format_id="251",
        format_selector="251",
        source_audio_kbps=128,
        effective_audio_kbps=128,
        audio_bitrate_kbps=320,
        source_sample_rate="48000",
        output_sample_rate="48000",
        source_channels="2",
        output_channels="2",
        audio_codec="opus",
        embed_metadata=embed_metadata,
        embed_cover_art=embed_cover_art,
        cover_art_source="YouTube thumbnail" if embed_cover_art else "No Art",
    )


def _mp3_probe(
    *,
    tags: dict[str, str] | None = None,
    attached_art: bool = True,
) -> dict[str, Any]:
    streams: list[dict[str, Any]] = [
        {
            "codec_type": "audio",
            "codec_name": "mp3",
            "bit_rate": "320000",
            "sample_rate": "48000",
            "channels": 2,
        }
    ]
    if attached_art:
        streams.append(
            {
                "codec_type": "video",
                "codec_name": "mjpeg",
                "disposition": {"attached_pic": 1},
            }
        )
    return {
        "format": {
            "format_name": "mp3",
            "duration": "60.0",
            "tags": tags if tags is not None else {"TITLE": "Example"},
        },
        "streams": streams,
    }


def _mp4_plan() -> ExportPlan:
    return ExportPlan(
        mode=ExportMode.AUTO_CBR,
        video_format_id="18",
        audio_format_id="18",
        format_selector="18",
        output_width=640,
        output_height=360,
        source_video_kbps=1200,
        effective_video_kbps=1200,
        video_bitrate_kbps=1500,
        source_audio_kbps=192,
        effective_audio_kbps=192,
        audio_bitrate_kbps=320,
        audio_sample_rate="48000",
        audio_channels="2",
    )


def _mp4_probe(*, tags: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "format": {
            "format_name": "mov,mp4",
            "duration": "60.0",
            "tags": tags if tags is not None else {},
        },
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 640,
                "height": 360,
                "profile": "High",
                "pix_fmt": "yuv420p",
                "bit_rate": "1500000",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "sample_rate": "48000",
                "channels": 2,
                "bit_rate": "160000",
            },
        ],
    }


def test_audio_plan_derives_metadata_and_attached_artwork_expectations() -> None:
    plan = _audio_plan()
    matching = _mp3_probe(tags={"TITLE": "Example", "KEYWORDS": "Alpha, Beta"})

    assert not output_artifact_plan_mismatches(
        matching,
        plan,
        expected_tags=["alpha", "BETA"],
    )

    no_metadata = _mp3_probe(tags={"encoder": "Lavf"})
    assert "the requested embedded metadata is missing" in (
        output_artifact_plan_mismatches(no_metadata, plan)
    )

    no_artwork = _mp3_probe(attached_art=False)
    assert "the requested embedded artwork is missing" in (
        output_artifact_plan_mismatches(no_artwork, plan)
    )

    missing_tag = output_artifact_plan_mismatches(
        matching,
        plan,
        expected_tags=["alpha", "gamma"],
    )
    assert missing_tag == ["the embedded keywords are missing requested tags: gamma"]

    substring_only = _mp3_probe(
        tags={"TITLE": "Example", "KEYWORDS": "not-alpha, Beta-suffix"}
    )
    assert output_artifact_plan_mismatches(
        substring_only,
        plan,
        expected_tags=["alpha", "beta"],
    ) == ["the embedded keywords are missing requested tags: alpha, beta"]

    empty_metadata = _mp3_probe(tags={"TITLE": "", "COMMENT": "   "})
    assert "the requested embedded metadata is missing" in (
        output_artifact_plan_mismatches(empty_metadata, plan)
    )


def test_audio_plan_embed_contract_cannot_be_weakened_by_caller_overrides() -> None:
    mismatches = output_artifact_plan_mismatches(
        _mp3_probe(tags={"encoder": "Lavf"}, attached_art=False),
        _audio_plan(),
        embed_metadata=False,
        embed_cover_art=False,
    )

    assert "the requested embedded metadata is missing" in mismatches
    assert "the requested embedded artwork is missing" in mismatches


def test_disabled_audio_embedding_rejects_unexpected_metadata_and_artwork() -> None:
    mismatches = output_artifact_plan_mismatches(
        _mp3_probe(),
        _audio_plan(embed_metadata=False, embed_cover_art=False),
    )

    assert "the output contains unexpected embedded metadata" in mismatches
    assert "the output contains unexpected embedded artwork" in mismatches


def test_fresh_mp3_validation_enforces_derived_full_audio_contract(
    tmp_path: Path,
) -> None:
    output = tmp_path / "audio.mp3"
    output.write_bytes(b"candidate")

    with pytest.raises(RuntimeError, match="requested embedded artwork is missing"):
        validate_output_artifact(
            output,
            OutputType.MP3,
            "ffprobe",
            probe_reader=lambda *_args, **_kwargs: {},
            plan=_audio_plan(),
            ffprobe_data=_mp3_probe(attached_art=False),
        )


def test_fresh_mp4_validation_accepts_optional_job_embedding_expectations(
    tmp_path: Path,
) -> None:
    output = tmp_path / "video.mp4"
    output.write_bytes(b"candidate")
    probe = _mp4_probe(tags={"title": "Example", "keywords": "alpha,beta"})

    assert (
        validate_output_artifact(
            output,
            OutputType.MP4,
            "ffprobe",
            probe_reader=lambda *_args, **_kwargs: {},
            plan=_mp4_plan(),
            embed_metadata=True,
            embed_cover_art=False,
            expected_tags=["Alpha", "beta"],
            ffprobe_data=probe,
        )
        is probe
    )

    with pytest.raises(RuntimeError, match="missing requested tags: gamma"):
        validate_output_artifact(
            output,
            OutputType.MP4,
            "ffprobe",
            probe_reader=lambda *_args, **_kwargs: {},
            plan=_mp4_plan(),
            embed_metadata=True,
            embed_cover_art=False,
            expected_tags=["gamma"],
            ffprobe_data=probe,
        )

    with pytest.raises(RuntimeError, match="requested embedded artwork is missing"):
        validate_output_artifact(
            output,
            OutputType.MP4,
            "ffprobe",
            probe_reader=lambda *_args, **_kwargs: {},
            plan=_mp4_plan(),
            embed_metadata=True,
            embed_cover_art=True,
            expected_tags=["alpha"],
            ffprobe_data=probe,
        )


def test_tags_are_not_required_when_metadata_embedding_is_disabled() -> None:
    assert not output_artifact_plan_mismatches(
        _mp4_probe(),
        _mp4_plan(),
        embed_metadata=False,
        embed_cover_art=False,
        expected_tags=["not-requested-without-metadata"],
    )


def test_sidecar_contract_remains_opt_in_for_fresh_validation(tmp_path: Path) -> None:
    output = tmp_path / "video.mp4"
    output.write_bytes(b"candidate")
    plan = _mp4_plan()
    probe = _mp4_probe()

    assert not output_artifact_plan_mismatches(probe, plan)
    assert "the VODForge output contract is missing" in output_artifact_plan_mismatches(
        probe,
        plan,
        require_sidecar=True,
    )
    assert (
        validate_output_artifact(
            output,
            OutputType.MP4,
            "ffprobe",
            probe_reader=lambda *_args, **_kwargs: {},
            plan=plan,
            ffprobe_data=probe,
        )
        is probe
    )


def test_plan_mismatch_aggregation_order_remains_deterministic() -> None:
    probe = {
        "format": {"format_name": "mov,mp4", "duration": "60.0"},
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "vp9",
                "width": 320,
                "height": 180,
                "profile": "Baseline",
                "pix_fmt": "yuv444p",
                "bit_rate": "100000",
            },
            {
                "codec_type": "audio",
                "codec_name": "opus",
                "sample_rate": "44100",
                "channels": 1,
                "bit_rate": "0",
            },
        ],
    }

    assert output_artifact_plan_mismatches(
        probe,
        _mp4_plan(),
        embed_metadata=True,
        embed_cover_art=True,
        expected_tags=["Alpha"],
        require_sidecar=True,
    ) == [
        "the requested embedded artwork is missing",
        "the requested embedded metadata is missing",
        "the embedded keywords are missing requested tags: alpha",
        "the VODForge output contract is missing",
        "the saved video rate-control mode does not match",
        "the saved target video bitrate does not match",
        "the saved target audio bitrate does not match",
        "the output video codec is not H.264",
        "the output audio codec is not AAC",
        "the output pixel format is not yuv420p",
        "the output H.264 profile is not High",
        "the output width does not match 640",
        "the output height does not match 360",
        "the measured video bitrate (100.0 kbps) does not match 1500 kbps",
        "the measured audio bitrate (0.0 kbps) does not match 320 kbps",
        "the audio sample rate does not match 48000 Hz",
        "the audio channel count does not match 2",
    ]


@pytest.mark.parametrize(
    ("output_type", "plan", "message"),
    [
        (
            OutputType.MP3,
            _mp4_plan(),
            "MP3 output was validated against an incompatible MP4 export plan",
        ),
        (
            OutputType.MP4,
            _audio_plan(embed_metadata=False, embed_cover_art=False),
            "MP4 output was validated against an incompatible audio export plan",
        ),
    ],
)
def test_incompatible_plan_rejection_precedes_container_and_stream_errors(
    tmp_path: Path,
    output_type: OutputType,
    plan: ExportPlan | AudioExportPlan,
    message: str,
) -> None:
    output = tmp_path / f"candidate.{output_type.value.lower()}"
    output.write_bytes(b"candidate")
    malformed_probe = {
        "format": {"format_name": "wrong", "duration": "60.0"},
        "streams": [],
    }

    with pytest.raises(RuntimeError, match=message):
        validate_output_artifact(
            output,
            output_type,
            "ffprobe",
            probe_reader=lambda *_args, **_kwargs: {},
            plan=plan,
            ffprobe_data=malformed_probe,
        )


@pytest.mark.parametrize("bitrate", [None, "0", "-1", "999999"])
def test_aac_invalid_or_excessive_bitrate_still_fails(bitrate):
    probe = _mp4_probe()
    probe["streams"][1]["bit_rate"] = bitrate
    assert any(
        "measured audio bitrate" in issue
        for issue in output_artifact_plan_mismatches(probe, _mp4_plan())
    )


def test_failed_decode_names_the_check_without_the_file_path(tmp_path):
    from types import SimpleNamespace

    from yt_downloader.output_validation import decode_output_streams

    path = tmp_path / "Private title.mp4"
    result = SimpleNamespace(
        returncode=1,
        stderr=f"Error opening {path}: Invalid data\n" + "x" * 900,
        stdout="out_time_us=N/A\nprogress=continue\n",
    )
    probe = {
        "format": {"duration": "2"},
        "streams": [{"index": 0, "codec_type": "video", "duration": "2"}],
    }
    with pytest.raises(RuntimeError) as failure:
        decode_output_streams("ffmpeg", path, probe, lambda *_args: result)
    message = str(failure.value)
    assert "could not be decoded through its end. (exit 1, progress continue" in message
    assert "Invalid data" in message
    assert "Private title" not in message and str(tmp_path) not in message
    assert len(message) < 420
