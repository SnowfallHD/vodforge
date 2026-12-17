"""Preservation compares the compressed packets, independent of container tags."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import replace
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from tests.test_playlist_roundtrip import finished
from tests.test_run_identity import make_job
from yt_downloader import download_service as service
from yt_downloader.export_planning import SourceCopyUnavailable, build_auto_export_plan
from yt_downloader.history import history_output_path
from yt_downloader.models import ExportMode
from yt_downloader.output_validation import output_artifact_plan_mismatches
from yt_downloader.qt_quick.runtime import DownloadPreferences, DownloadRuntime
from yt_downloader.run_identity import job_attempt_signature, job_output_variant
from yt_downloader.run_state import deserialize_download_job, serialize_download_job
from yt_downloader.telemetry_features import (
    committed_export_dimensions,
    validate_dimensions,
)

VIDEO = "https://www.youtube.com/watch?v=4Jksab3786C"
VIDEO_FORMATS = {
    "h264": ("mp4", "avc1.64001f", "libx264", "-preset", "fast"),
    "vp9": ("webm", "vp9", "libvpx-vp9", "-deadline", "realtime"),
    "av1": ("mp4", "av01.0.05M.08", "libsvtav1", "-preset", "12"),
}


def packets(path: Path, stream: str):
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            stream,
            "-show_packets",
            "-show_entries",
            "packet=size,data_hash",
            "-show_data_hash",
            "sha256",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    data = json.loads(result.stdout)["packets"]
    assert len(data) >= 20
    return [(row["size"], row["data_hash"]) for row in data]


def make_pair(root, vcodec, acodec, progressive):
    vext, _, venc, key, value = VIDEO_FORMATS[vcodec]
    aext, aenc = ("m4a", "aac") if acodec == "aac" else ("webm", "libopus")
    video = root / ("video." + vext)
    audio = root / ("audio." + aext)
    encoders = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    if not all(" " + enc + " " in encoders for enc in (venc, aenc)):
        pytest.skip(f"Generating test inputs requires {venc} and {aenc}")
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=320x180:rate=24:duration=2",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=528:sample_rate=48000:duration=2",
    ]
    vopts = ["-c:v", venc, key, value]
    aopts = ["-c:a", aenc, "-ac", "1", "-b:a", "96k"]
    if progressive:
        audio = video
        cmd += [*vopts, *aopts, str(video)]
    else:
        cmd += ["-map", "0:v", *vopts, str(video), "-map", "1:a", *aopts, str(audio)]
    # A software encoder can emit a damaged sample on some hosted processors.
    # The product must refuse it, so confirm the input before testing the copy.
    for _ in range(3):
        subprocess.run([*cmd, "-y"], check=True, capture_output=True, timeout=30)
        problems = [
            checked.stderr
            for path in {video, audio}
            if (
                checked := subprocess.run(
                    ["ffmpeg", "-nostdin", "-v", "error", "-xerror"]
                    + ["-err_detect", "explode", "-i", str(path), "-f", "null", "-"],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
            ).returncode
            or checked.stderr.strip()
        ]
        if not problems:
            return video, audio
    raise AssertionError(f"Could not generate a clean {vcodec} sample: {problems}")


def formats(vcodec="h264", acodec="aac", progressive=False):
    video = {
        "format_id": "137",
        "width": 320,
        "height": 180,
        "fps": 24,
        "vbr": 320,
        "vcodec": VIDEO_FORMATS[vcodec][1],
        "acodec": "none",
        "ext": VIDEO_FORMATS[vcodec][0],
        "dynamic_range": "SDR",
    }
    audio = {
        "acodec": "mp4a.40.2" if acodec == "aac" else "opus",
        "abr": 96,
        "language": "en",
        "language_preference": 10,
        "asr": 48000,
        "audio_channels": 1,
    }
    if progressive:
        return [{**video, **audio}]
    return [
        video,
        {
            **audio,
            "format_id": "140",
            "vcodec": "none",
            "ext": "m4a" if acodec == "aac" else "webm",
        },
    ]


@pytest.mark.parametrize(
    "vcodec,acodec,progressive",
    [
        ("h264", "aac", True),
        ("h264", "aac", False),
        ("h264", "opus", False),
        ("vp9", "aac", False),
        ("vp9", "opus", False),
        ("av1", "aac", False),
        ("av1", "opus", False),
    ],
)
def test_stream_copy_survives_provider_transfer_and_reuse(
    tmp_path, monkeypatch, vcodec, acodec, progressive
):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Packet comparison requires ffmpeg and ffprobe")
    for key in ("HOME", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    monkeypatch.setattr(service, "write_diagnostic", lambda *_: None)
    monkeypatch.setattr(
        service,
        "transcode_to_vod_streaming_settings",
        lambda *a, **k: pytest.fail("unexpected encode"),
    )
    provider = tmp_path / "inputs"
    output = tmp_path / "exports"
    output.mkdir()
    provider.mkdir()
    video, audio = make_pair(provider, vcodec, acodec, progressive)
    streams = formats(vcodec, acodec, progressive)
    requests = []

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            super().do_GET()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(Handler, directory=str(provider))
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    for fmt, path in zip(
        streams, [video] if progressive else [video, audio], strict=True
    ):
        fmt["url"] = f"http://127.0.0.1:{server.server_port}/{path.name}"
        fmt["filesize"] = path.stat().st_size

    captions = vcodec == "vp9" and acodec == "opus"
    if captions:
        (provider / "Captions.vtt").write_text(
            "WEBVTT\n\n00:00:00.000 --> 00:00:01.700\nListen for the valley\n",
            encoding="utf-8",
        )
    expected_requests = len(streams) + int(captions)

    def analyze(*args, **kwargs):
        subtitles = [
            {"url": f"http://127.0.0.1:{server.server_port}/Captions.vtt", "ext": "vtt"}
        ]
        return {
            "id": "4Jksab3786C",
            "title": "An evening recording",
            "extractor": "youtube",
            "extractor_key": "Youtube",
            "webpage_url": VIDEO,
            "duration": 2,
            **(
                {
                    "subtitles": {"en": subtitles},
                    "automatic_captions": {"en-orig": subtitles},
                }
                if captions
                else {}
            ),
            "formats": [dict(row) for row in streams],
        }, ()

    monkeypatch.setattr(service, "_analyze_source_formats_step", analyze)
    runtime = DownloadRuntime()
    preferences = DownloadPreferences(
        write_thumbnail=False, embed_metadata=True, use_nvenc=True
    )
    try:

        def start():
            job = runtime.start(
                VIDEO, output, "MP4", "Source copy", preferences=preferences
            )
            assert job.export_mode is ExportMode.SOURCE_COPY and not job.use_nvenc
            finished(runtime)

        start()
        [row] = runtime.history
        path = history_output_path(row)
        assert path.suffix == ".mp4" and path.is_relative_to(output)
        assert len(requests) == expected_requests, requests
        if captions:
            text = subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(path),
                    "-map",
                    "0:s:0",
                    "-f",
                    "srt",
                    "-",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            assert "Listen for the valley" in text.stdout
        expected_video, expected_audio = packets(video, "v:0"), packets(audio, "a:0")
        assert packets(path, "v:0") == expected_video
        assert packets(path, "a:0") == expected_audio
        print(
            vcodec,
            acodec,
            "combined" if progressive else "separate",
            len(expected_video),
            len(expected_audio),
            "matching packets each",
            flush=True,
        )
        summary = row["vodforge_encoding_summary"]["output"]
        assert summary["Output rate-control mode"] == "Source copy"
        assert (
            summary["Output video codec"] == vcodec
            and summary["Output audio codec"] == acodec
        )
        assert summary["Validation status"] == "Validated"
        assert row.get("vodforge_output_integrity")
        assert not list(output.rglob("*.part"))
        original = path.read_bytes()
        start()
        assert path.read_bytes() == original
        assert len(requests) == expected_requests, requests
        if progressive:
            # Even a valid, decodable, same-codec edit needs a new rendition.
            edited = tmp_path / "Edited.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(path),
                    "-c",
                    "copy",
                    "-metadata",
                    "title=Personal edit",
                    str(edited),
                ],
                check=True,
                capture_output=True,
            )
            edited.replace(path)
            kept = path.read_bytes()
            assert kept != original
            start()
            assert len(requests) == 2 * expected_requests
            assert path.read_bytes() == kept
            other = [
                history_output_path(item)
                for item in runtime.history
                if history_output_path(item) != path
            ]
            assert len(other) == 1 and packets(other[0], "v:0") == expected_video
    finally:
        runtime.close()
        server.shutdown()
        server.server_close()
        thread.join(2)


@pytest.mark.parametrize(
    "field,value",
    [
        ("vcodec", "unknown"),
        ("vcodec", "avc1fake"),
        ("width", 0),
        ("dynamic_range", "HDR10"),
        ("acodec", "vorbis"),
        ("format_id", "best"),
        ("format_id", "137/18"),
        ("format_id", "137+140"),
        ("format_id", "137,18"),
        ("format_id", "140"),
    ],
)
def test_unsupported_sources_fail_before_transfer(field, value):
    streams = formats()
    streams[1 if field == "acodec" else 0][field] = value
    with pytest.raises(SourceCopyUnavailable) as failure:
        build_auto_export_plan({"formats": streams}, mode=ExportMode.SOURCE_COPY)
    assert "switch to Everyday" in service.format_ytdlp_user_error(failure.value)


def test_copy_intent_is_distinct_from_encodes_on_disk_after_restart_and_on_reuse(
    tmp_path,
):
    job = replace(
        make_job(tmp_path), url=VIDEO, urls=[VIDEO], export_mode=ExportMode.SOURCE_COPY
    )
    restored = deserialize_download_job(serialize_download_job(job))
    assert restored.export_mode is ExportMode.SOURCE_COPY
    assert job_output_variant(restored) == job_output_variant(job)
    assert job_attempt_signature(job) == job_attempt_signature(restored)
    assert job_output_variant(job) != job_output_variant(
        replace(job, export_mode=ExportMode.EVERYDAY)
    )
    assert job_output_variant(job) == job_output_variant(replace(job, use_nvenc=True))
    assert job_output_variant(job) != job_output_variant(
        replace(job, audio_track="es:dubbed")
    )

    # An unrelated output cannot be promoted based on codec names alone.
    plan = build_auto_export_plan({"formats": formats()}, mode=job.export_mode)
    path = tmp_path / "earlier.mp4"
    path.write_bytes(b"not a source copy")
    rejected = []
    assert (
        service._validate_existing_output_candidate(
            path,
            "ffprobe",
            service.ExistingOutputRequirements(job.output_type, plan=plan),
            control_check=None,
            on_rejection=lambda message, _: rejected.append(message),
        )
        is None
    )
    assert rejected == ["plan_mismatch"]


def test_source_contract_records_stream_copy_and_rejects_shape_changes():
    plan = build_auto_export_plan(
        {"formats": formats("vp9", "opus")}, mode=ExportMode.SOURCE_COPY
    )
    image = {
        "codec_type": "video",
        "codec_name": "mjpeg",
        "disposition": {"attached_pic": 1},
    }
    v = {"codec_type": "video", "codec_name": "vp9", "width": 320, "height": 180}
    a = {
        "codec_type": "audio",
        "codec_name": "opus",
        "sample_rate": "48000",
        "channels": 1,
    }
    probe = {
        "format": {"format_name": "mov,mp4", "duration": "2"},
        "streams": [image, v, a],
    }
    assert not output_artifact_plan_mismatches(probe, plan, embed_cover_art=True)
    assert output_artifact_plan_mismatches(probe, plan, embed_cover_art=False)
    assert output_artifact_plan_mismatches(
        probe,
        plan,
        sidecar_summary={"Output rate-control mode": "Everyday"},
        require_sidecar=True,
    )
    for streams in (
        [a],
        [v],
        [image, a],
        [v, a, v],
        [v, a, a],
        [v, {**a, "codec_name": "aac"}],
        [v, {**a, "channels": 2}],
        [v, {**a, "sample_rate": "44100"}],
        [{**v, "codec_name": "h264"}, a],
        [{**v, "width": 300}, a],
    ):
        assert output_artifact_plan_mismatches({**probe, "streams": streams}, plan)
    assert output_artifact_plan_mismatches(
        {**probe, "format": {"format_name": "matroska"}}, plan
    )
    job = replace(
        make_job(Path.cwd()), export_mode=ExportMode.SOURCE_COPY, use_nvenc=True
    )
    dims = committed_export_dimensions(job, plan, probe)
    assert dims["encoder"] == dims["rate_control"] == "copy"
    assert "encoder_preference" not in dims
    assert validate_dimensions(dims) == dims
