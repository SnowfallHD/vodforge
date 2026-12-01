"""Exercise yt-dlp's real metadata pass and the Windows final replacement boundary."""

from __future__ import annotations

import errno
import os
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock

import pytest

from yt_downloader import download_service, private_files


def denied(source, destination, code=5):
    error = PermissionError(
        errno.EACCES, "staged replacement refused", str(source), code, str(destination)
    )
    error.winerror = code
    return error


@pytest.mark.parametrize(
    "mode", ["temporary", "persistent", "other_file", "different_error", "cancel"]
)
def test_only_owned_final_metadata_replacement_can_retry(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(private_files, "_ON_WINDOWS", True)
    monkeypatch.setattr(
        private_files, "BUSY_FILE_RETRY_SECONDS", 0 if mode == "persistent" else 1
    )
    target = tmp_path / "track.mp3"
    temp = tmp_path / "track.temp.mp3"
    target.write_bytes(b"original")
    temp.write_bytes(b"tagged")
    info = {"filepath": str(target)}
    operation = Mock(
        side_effect=[
            denied(
                temp if mode != "other_file" else tmp_path / "other",
                target,
                13 if mode == "different_error" else 5,
            ),
            ([], info),
        ]
    )
    control = Mock(
        side_effect=[None, RuntimeError("cancelled")] if mode == "cancel" else None
    )
    if mode == "temporary":
        assert download_service._run_staged_metadata(
            operation, tmp_path, control, info
        ) == ([], info)
        assert operation.call_count == 2
    elif mode == "cancel":
        with pytest.raises(RuntimeError, match="cancelled"):
            download_service._run_staged_metadata(operation, tmp_path, control, info)
        assert operation.call_count == 1
    else:
        with pytest.raises(PermissionError):
            download_service._run_staged_metadata(operation, tmp_path, control, info)
        assert operation.call_count == 1


def test_bound_postprocessor_preserves_metadata_and_cleanup(tmp_path, monkeypatch):
    import json
    import shutil
    import subprocess

    import yt_dlp
    from yt_dlp.postprocessor import ffmpeg

    target = tmp_path / "track.mp3"
    temp = tmp_path / "track.temp.mp3"
    tool, probe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not tool or not probe:
        pytest.skip("The native metadata check requires FFmpeg and FFprobe")
    subprocess.run(
        [
            tool,
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=d=0.6",
            "-c:a",
            "libmp3lame",
            "-metadata",
            "title=Original",
            str(target),
        ],
        check=True,
    )

    def packets():
        return subprocess.check_output(
            [
                tool,
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(target),
                "-map",
                "0:a:0",
                "-c",
                "copy",
                "-f",
                "hash",
                "-hash",
                "sha256",
                "-",
            ]
        )

    expected = packets()
    info = {
        "id": "fixture",
        "filepath": str(target),
        "ext": "mp3",
        "vcodec": "none",
        "acodec": "mp3",
        "title": "Recovered metadata",
        "epoch": 1,
    }
    attempts = []
    native = os.name == "nt"
    with ExitStack() as held:
        reader = held.enter_context(target.open("rb")) if native else None

        def replace(src, dst):
            assert (Path(src), Path(dst)) == (temp, target)
            attempts.append((src, dst))
            if len(attempts) == 1:
                if reader is None:
                    raise denied(src, dst)
                try:
                    os.replace(src, dst)
                except PermissionError:
                    reader.close()
                    raise
                pytest.fail("The held native handle unexpectedly permitted replacement")
            return os.replace(src, dst)

        class ModuleOS:
            def __getattr__(self, name):
                return replace if name == "replace" else getattr(os, name)

        monkeypatch.setattr(ffmpeg, "os", ModuleOS())
        monkeypatch.setattr(private_files, "_ON_WINDOWS", True)
        opts = {
            "quiet": True,
            "ffmpeg_location": tool,
            "postprocessors": [{"key": "FFmpegMetadata"}],
        }
        with yt_dlp.YoutubeDL(opts) as ydl, ExitStack() as lifetime:
            (processor,) = ydl._pps["post_process"]
            download_service._bind_staged_metadata_retry(
                ydl, lifetime, tmp_path, lambda: None
            )
            assert ydl.run_pp(processor, info)["filepath"] == str(target)
        assert "run" not in vars(processor)
    assert len(attempts) == 2 and not temp.exists() and expected == packets()
    tags = json.loads(
        subprocess.check_output(
            [probe, "-v", "error", "-show_format", "-of", "json", str(target)]
        )
    )
    assert tags["format"]["tags"]["title"] == info["title"]


def test_successful_processing_time_does_not_spend_the_lock_retry_budget(monkeypatch):
    monkeypatch.setattr(private_files, "_ON_WINDOWS", True)
    elapsed = [0.0]
    monkeypatch.setattr(private_files.time, "monotonic", lambda: elapsed[0])

    def slow_pass():
        elapsed[0] += 60
        if elapsed[0] == 60:
            raise PermissionError("lock encountered after a long stream copy")
        return True

    assert private_files.retry_while_file_is_busy(slow_pass) is True
