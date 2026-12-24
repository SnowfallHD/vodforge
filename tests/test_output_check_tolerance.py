"""Good files that other programs touch, or whose captions run long, are kept."""

import json
import os
import shutil
import subprocess
import time

import pytest

from yt_downloader import output_validation as checks
from yt_downloader.download_service import build_vod_ffmpeg_command
from yt_downloader.export_planning import build_auto_export_plan
from yt_downloader.failure_diagnostics import FAILURE_CODES, capture_failure
from yt_downloader.models import ExportMode

needs_ffmpeg = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="requires FFmpeg and ffprobe",
)


def ffmpeg(*arguments):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", *map(str, arguments)],
        check=True,
        capture_output=True,
        timeout=60,
    )


def probe(path):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                path,
            ],
            timeout=30,
        )
    )


def decode(path):
    def run(command, timeout):
        return subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )

    checks.decode_output_streams("ffmpeg", path, probe(path), run)


def touch(path):
    """Change the file's times and nothing else, like a sync or tagging program."""
    before = path.stat()
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 5_000_000_000))


@pytest.fixture
def saved(tmp_path):
    path = tmp_path / "saved.mp4"
    path.write_bytes(os.urandom(3 * 1024 * 1024))
    return path


def test_a_file_whose_times_change_is_checked_again_and_kept(saved):
    decoded = []

    def busy_neighbour(data):
        decoded.append(data)
        touch(saved)

    result = checks.qualify_output_bytes(saved, lambda: {"probe": 1}, busy_neighbour)

    assert result["vodforge_output_integrity"] == checks.current_output_digest(saved)
    assert len(decoded) == 2


def test_an_undisturbed_file_is_only_decoded_once(saved):
    decoded = []
    checks.qualify_output_bytes(saved, dict, decoded.append)
    assert len(decoded) == 1


@pytest.mark.parametrize("restore_times", [False, True])
@pytest.mark.parametrize("size", [2048, 3 * 1024 * 1024])
def test_rewritten_bytes_are_still_refused(saved, restore_times, size):
    saved.write_bytes(os.urandom(size))

    def rewrite(_data):
        # Windows' file clock moves in steps of about 16 ms. Real files finish
        # long before they are checked; this one was written a moment ago.
        time.sleep(0.05)
        before = saved.stat()
        with saved.open("r+b") as stream:
            stream.seek(1024)
            stream.write(os.urandom(32))
        if restore_times:
            os.utime(saved, ns=(before.st_atime_ns, before.st_mtime_ns))

    with pytest.raises(checks.OutputIntegrityError) as refused:
        checks.qualify_output_bytes(saved, dict, rewrite)
    assert capture_failure(refused.value).failure_code == "output_changed"


def test_a_replaced_file_is_still_refused(saved, tmp_path):
    def replace(_data):
        other = tmp_path / "other.mp4"
        other.write_bytes(saved.read_bytes())
        os.replace(other, saved)

    if os.name == "nt":
        pytest.skip("Windows refuses to replace a file that is open")
    with pytest.raises(checks.OutputIntegrityError):
        checks.qualify_output_bytes(saved, dict, replace)


@pytest.mark.parametrize(
    "read",
    [
        lambda path, proof, check: checks.matches_saved_output(
            path, proof, check=check
        ),
        lambda path, proof, check: (
            checks.current_output_digest(path, check=check) == proof
        ),
        lambda path, proof, check: (
            checks.qualify_output_bytes(
                path, dict, None, known=proof, control_check=check
            )["vodforge_output_integrity"]
            == proof
        ),
    ],
)
def test_saved_files_still_match_when_another_program_touches_them(saved, read):
    proof = checks.current_output_digest(saved)
    assert read(saved, proof, lambda: touch(saved))


@needs_ffmpeg
@pytest.mark.parametrize("caption_end", ["08,400", "08,950", "09,500"])
def test_a_caption_that_outlasts_the_video_does_not_fail_it(tmp_path, caption_end):
    captions = tmp_path / "late.srt"
    captions.write_text(
        f"1\n00:00:01,000 --> 00:00:03,000\nhello\n\n"
        f"2\n00:00:06,000 --> 00:00:{caption_end}\nlate\n",
        encoding="utf-8",
    )
    video = tmp_path / "video.mp4"
    ffmpeg(
        *("-f", "lavfi", "-i", "testsrc=s=160x90:d=8:r=10"),
        *("-f", "lavfi", "-i", "sine=d=8", "-i", captions),
        *("-map", "0", "-map", "1", "-map", "2"),
        *("-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-c:s", "mov_text"),
        video,
    )
    decode(video)


@needs_ffmpeg
def test_a_cut_short_video_is_still_refused_when_it_has_captions(tmp_path):
    captions = tmp_path / "a.srt"
    captions.write_text("1\n00:00:01,000 --> 00:00:08,500\nhello\n", encoding="utf-8")
    video = tmp_path / "video.mp4"
    ffmpeg(
        *("-f", "lavfi", "-i", "testsrc=s=160x90:d=8:r=10", "-i", captions),
        *("-map", "0", "-map", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p"),
        *("-c:s", "mov_text", video),
    )
    data = probe(video)
    stream = next(s for s in data["streams"] if s["codec_type"] == "video")
    stream["duration"] = "12.0"

    def run(command, timeout):
        return subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )

    with pytest.raises(RuntimeError) as refused:
        checks.decode_output_streams("ffmpeg", video, data, run)
    assert capture_failure(refused.value).failure_code == "output_incomplete"


@needs_ffmpeg
def test_an_odd_sized_source_is_converted_and_passes_its_check(tmp_path):
    source, output = tmp_path / "source.webm", tmp_path / "output.mp4"
    ffmpeg(
        *("-f", "lavfi", "-i", "testsrc2=s=200x120:d=1:r=10"),
        *("-f", "lavfi", "-i", "sine=d=1"),
        *("-vf", "format=yuv444p,crop=161:91:0:0:exact=1,format=yuv420p"),
        *("-c:v", "libvpx-vp9", "-c:a", "libopus", source),
    )
    size = next(s for s in probe(source)["streams"] if s["codec_type"] == "video")
    assert (size["width"], size["height"]) == (161, 91)
    plan = build_auto_export_plan(
        {
            "formats": [
                {
                    "format_id": "v",
                    "vcodec": "vp9",
                    "acodec": "none",
                    "width": 161,
                    "height": 91,
                    "fps": 10,
                    "vbr": 200,
                    "ext": "webm",
                },
                {
                    "format_id": "a",
                    "vcodec": "none",
                    "acodec": "opus",
                    "abr": 96,
                    "ext": "webm",
                },
            ]
        },
        ExportMode.EVERYDAY,
        1080,
    )
    subprocess.run(
        build_vod_ffmpeg_command(
            "ffmpeg",
            source,
            output,
            audio_bitrate_kbps=plan.audio_bitrate_kbps,
            video_crf=plan.video_crf,
        ),
        check=True,
        capture_output=True,
        timeout=60,
    )
    view = checks._probe_view(probe(output))
    assert (view.video["width"], view.video["height"]) == (160, 90)
    assert not checks._video_geometry_mismatches(view, plan)
    view.video["height"] = 88
    assert checks._video_geometry_mismatches(view, plan)


@pytest.mark.parametrize(
    "mismatch,code",
    [
        (
            "the measured audio bitrate (240 kbps) does not match 192 kbps",
            "output_bitrate_mismatch",
        ),
        ("the output height does not match 1080", "output_size_mismatch"),
        ("the output H.264 profile is not High", "output_codec_mismatch"),
        (
            "the audio sample rate does not match 48000 Hz",
            "output_audio_mismatch",
        ),
        ("the saved tags do not match", "output_mismatch"),
    ],
)
def test_a_refused_file_reports_which_check_failed(monkeypatch, mismatch, code):
    monkeypatch.setattr(
        checks, "output_artifact_plan_mismatches", lambda *_a, **_k: [mismatch]
    )
    with pytest.raises(RuntimeError) as refused:
        checks._raise_plan_mismatches(
            "MP4",
            {},
            None,
            embed_metadata=None,
            embed_cover_art=None,
            expected_tags=None,
        )
    facts = capture_failure(refused.value, stage="validation").payload()
    assert facts["failure_code"] == code
    assert code in FAILURE_CODES
    assert facts["reason"] == "validation"
    assert "192" not in json.dumps({**facts, "source_line": 0, "source_trace": ""})
