from __future__ import annotations

import inspect
import io
import json
import os
import shutil
import subprocess
import threading
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from yt_downloader.history import upsert_history
from yt_downloader.library_state import LibraryProjectionOwner
from yt_downloader.local_audio_video import (
    LOCAL_VIDEO_GOP_FRAMES,
    LOCAL_VIDEO_HEIGHT,
    LOCAL_VIDEO_PROFILE_OPTIONS,
    LOCAL_VIDEO_WIDTH,
    LocalAudioVideoCancelled,
    LocalAudioVideoConversionOwner,
    LocalAudioVideoError,
    LocalAudioVideoRuntime,
    LocalConversionRecoveryOwner,
    LocalVideoProfile,
    build_local_audio_command,
    build_local_audio_video_command,
    build_local_audio_video_history_metadata,
    local_video_filename,
    local_video_profile_spec,
    new_local_audio_video_request,
)
from yt_downloader.models import OutputType
from yt_downloader.process_lifecycle import ProcessOwnershipError


def _input_probe(*, title: str = "Quiet hours", artist: str = "Local artist"):
    return {
        "format": {
            "format_name": "mp3",
            "duration": "3.0",
            "tags": {"title": title, "artist": artist},
        },
        "streams": [
            {
                "codec_type": "audio",
                "codec_name": "mp3",
                "bit_rate": "192000",
                "sample_rate": "44100",
                "channels": 2,
            }
        ],
    }


def _output_probe():
    return {
        "format": {
            "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
            "duration": "3.0",
            "size": "4096",
        },
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "duration_ts": 90,
                "time_base": "1/30",
                "width": LOCAL_VIDEO_WIDTH,
                "height": LOCAL_VIDEO_HEIGHT,
                "avg_frame_rate": "30/1",
                "bit_rate": "25000",
                "pix_fmt": "yuv420p",
                "profile": "High",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "duration_ts": 144000,
                "time_base": "1/48000",
                "bit_rate": "192000",
                "sample_rate": "48000",
                "channels": 2,
            },
        ],
    }


class FakeProcess:
    def __init__(self, command: list[str], *, blocking: bool = False) -> None:
        self.args = command
        self.pid = 43210
        self.returncode: int | None = None
        self._done = threading.Event()
        self.stdout: Any
        if blocking:
            self.stdout = _BlockingOutput(self._done)
        else:
            self.stdout = io.StringIO("out_time_us=1500000\nprogress=end\n")
            if command[-1] != "-":
                Path(command[-1]).write_bytes(b"fake validated mp4")

    def communicate(self, *, timeout):
        assert self.args[-3:] == ["-f", "null", "-"]
        self.wait(timeout=timeout)
        return "out_time_us=3000000\nprogress=end\n", ""

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if (
            self.returncode is None
            and isinstance(self.stdout, _BlockingOutput)
            and not self._done.wait(timeout=timeout)
        ):
            raise subprocess.TimeoutExpired(self.args, timeout)
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def terminate(self):
        self.returncode = -15
        self._done.set()

    def kill(self):
        self.returncode = -9
        self._done.set()


class _BlockingOutput:
    def __init__(self, done: threading.Event) -> None:
        self.done = done

    def __iter__(self):
        return self

    def __next__(self):
        self.done.wait(timeout=3)
        raise StopIteration


class _UnstoppableProcess:
    def __init__(self, command: list[str]) -> None:
        self.args = command
        self.pid = 43211
        self.returncode = None
        self.stdout = io.StringIO("progress=end\n")

    def poll(self):
        return None

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired(self.args, timeout)

    def terminate(self):
        return None

    def kill(self):
        return None


def _owner(
    tmp_path: Path,
    *,
    popen,
    probe_reader=None,
) -> LocalAudioVideoConversionOwner:
    state = tmp_path / "state" / "local-conversion-state.json"

    def default_probe(_ffprobe: str, path: Path):
        return _input_probe() if path.suffix.casefold() == ".mp3" else _output_probe()

    return LocalAudioVideoConversionOwner(
        ffmpeg="/trusted/ffmpeg",
        ffprobe="/trusted/ffprobe",
        recovery=LocalConversionRecoveryOwner(state),
        runtime=LocalAudioVideoRuntime(
            popen=popen,
            probe_reader=probe_reader or default_probe,
            image_normalizer=lambda _source, destination: destination.write_bytes(
                b"normalized image"
            ),
        ),
    )


def test_static_image_uses_one_video_encode_and_copies_full_audio(
    tmp_path: Path,
) -> None:
    audio = tmp_path / "source.mp3"
    image = tmp_path / "still.png"
    output = tmp_path / "result.mp4"

    command = build_local_audio_video_command(
        "/trusted/ffmpeg",
        audio_path=audio,
        image_path=image,
        output_path=output,
        frame_count=91,
    )

    assert command[0] == "/trusted/ffmpeg"
    assert command.count("-i") == 2
    assert "loop=loop=90:size=1:start=0" in command[command.index("-vf") + 1]
    assert "scale=1920:1080" in command[command.index("-vf") + 1]
    assert command[command.index("-c:v") + 1] == "libx264"
    assert command[command.index("-g") + 1] == str(LOCAL_VIDEO_GOP_FRAMES)
    assert command[command.index("-keyint_min") + 1] == str(LOCAL_VIDEO_GOP_FRAMES)
    assert command[command.index("-sc_threshold") + 1] == "0"
    assert command[command.index("-flags") + 1] == "+cgop"
    assert command[command.index("-crf") + 1] == "18"
    assert "-minrate" not in command
    assert command[command.index("-c:a") + 1] == "copy"
    assert "-shortest" not in command
    assert command[command.index("-movflags") + 1] == "+faststart"
    assert command[-1] == str(output)
    assert not any(value.startswith(("http://", "https://")) for value in command)


@pytest.mark.parametrize(
    ("profile", "resolution", "audio_bitrate"),
    [
        (LocalVideoProfile.STANDARD, "scale=1920:1080", "192k"),
        (LocalVideoProfile.UHD, "scale=3840:2160", "192k"),
        (LocalVideoProfile.STRICT_CBR, "scale=1920:1080", "192k"),
        (LocalVideoProfile.COMPACT, "scale=1280:720", "160k"),
    ],
)
def test_static_video_profiles_own_their_encoding_policy(
    tmp_path: Path,
    profile: LocalVideoProfile,
    resolution: str,
    audio_bitrate: str,
) -> None:
    command = build_local_audio_video_command(
        "/trusted/ffmpeg",
        audio_path=tmp_path / "source.mp3",
        image_path=tmp_path / "still.png",
        output_path=tmp_path / "result.mp4",
        frame_count=90,
        profile=profile,
    )

    assert resolution in command[command.index("-vf") + 1]
    audio = build_local_audio_command(
        "/trusted/ffmpeg", tmp_path / "source.mp3", tmp_path / "audio.m4a", profile
    )
    assert audio[audio.index("-b:a") + 1] == audio_bitrate
    assert audio[audio.index("-c:a") + 1] == "aac"
    assert command[command.index("-g") + 1] == "60"
    if profile is LocalVideoProfile.STRICT_CBR:
        assert command[command.index("-b:v") + 1] == "2000k"
        assert command[command.index("-minrate") + 1] == "2000k"
        assert command[command.index("-maxrate") + 1] == "2000k"
        assert command[command.index("-bufsize") + 1] == "4000k"
        assert command[command.index("-x264-params") + 1] == ("nal-hrd=cbr:force-cfr=1")
        assert "-crf" not in command
    else:
        assert "-minrate" not in command
        assert "-x264-params" not in command


def test_profile_choice_is_captured_by_the_request_and_library_metadata(
    tmp_path: Path,
) -> None:
    request = new_local_audio_video_request(
        tmp_path / "source.mp3",
        tmp_path / "still.png",
        tmp_path / "exports",
        profile=LocalVideoProfile.STRICT_CBR,
    )
    metadata = build_local_audio_video_history_metadata(
        request,
        output_path=tmp_path / "exports" / "source.mp4",
        input_probe=_input_probe(),
        output_probe=_output_probe(),
    )

    assert request.profile is LocalVideoProfile.STRICT_CBR
    assert "1080p • Broadcast" in metadata["vodforge_output_profile"]
    output = metadata["vodforge_encoding_summary"]["output"]
    assert output["Output rate-control mode"] == "Strict CBR"
    assert output["Target video bitrate"] == "2000 kbps"


def test_profile_names_are_general_and_standard_is_default(tmp_path: Path) -> None:
    request = new_local_audio_video_request(
        tmp_path / "source.mp3",
        tmp_path / "still.png",
        tmp_path / "exports",
    )

    assert request.profile is LocalVideoProfile.STANDARD
    assert LOCAL_VIDEO_PROFILE_OPTIONS[0] == "1080p Standard (Recommended)"
    assert all("ctv" not in value.casefold() for value in LOCAL_VIDEO_PROFILE_OPTIONS)
    assert (
        "two-second keyframes" in local_video_profile_spec(request.profile).description
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("An evening: mix?.mp3", "An evening_ mix_.mp4"),
        ("CON.mp3", "CON_video.mp4"),
        ("  .mp3", "Audio video.mp4"),
    ],
)
def test_local_video_filename_is_cross_platform_safe(
    source: str, expected: str
) -> None:
    assert local_video_filename(Path(source)) == expected


def test_conversion_commits_directly_to_output_and_projects_into_mp4_library(
    tmp_path: Path,
) -> None:
    audio = tmp_path / "Quiet hours.mp3"
    image = tmp_path / "portrait.jpg"
    output_dir = tmp_path / "chosen destination"
    audio.write_bytes(b"mp3")
    image.write_bytes(b"jpg")
    processes: list[FakeProcess] = []

    def popen(command, **_kwargs):
        process = FakeProcess(command)
        processes.append(process)
        return process

    owner = _owner(tmp_path, popen=popen)
    request = new_local_audio_video_request(audio, image, output_dir)

    result = owner.convert(request, on_progress=lambda _progress: None)

    assert result.output_path == output_dir / "Quiet hours.mp4"
    assert result.output_path.is_file()
    assert result.output_path.parent == output_dir
    assert not (output_dir / ".vfstage").exists()
    assert owner.active is False
    assert processes[0].returncode == 0
    metadata = dict(result.history_metadata)
    assert metadata["vodforge_output_type"] == OutputType.MP4.value
    assert metadata["vodforge_run_id"] == request.run_id
    assert metadata["vodforge_output_path"] == str(result.output_path)
    assert metadata["title"] == "Quiet hours"
    assert metadata["uploader"] == "Local artist"
    serialized = json.dumps(metadata)
    assert str(audio) not in serialized
    assert str(image) not in serialized

    history = upsert_history([], metadata, output_dir)
    projection = LibraryProjectionOwner().reconcile(
        history_items=history,
        active_job=None,
        queued_jobs=[],
        terminal_jobs=[],
    )
    assert len(projection.rows) == 1
    assert projection.rows[0]["vodforge_run_id"] == request.run_id
    assert projection.rows[0]["vodforge_output_type"] == "MP4"
    assert projection.rows[0]["vodforge_output_path"] == str(result.output_path)


def test_existing_filename_is_preserved_and_new_output_gets_suffix(
    tmp_path: Path,
) -> None:
    audio = tmp_path / "Song.mp3"
    image = tmp_path / "still.png"
    output_dir = tmp_path / "exports"
    audio.write_bytes(b"mp3")
    image.write_bytes(b"png")
    output_dir.mkdir()
    original = output_dir / "Song.mp4"
    original.write_bytes(b"existing media")

    owner = _owner(
        tmp_path,
        popen=lambda command, **_kwargs: FakeProcess(command),
    )
    result = owner.convert(
        new_local_audio_video_request(audio, image, output_dir),
        on_progress=lambda _progress: None,
    )

    assert original.read_bytes() == b"existing media"
    assert result.output_path == output_dir / "Song (1).mp4"


def test_fast_cancel_reaps_child_and_removes_private_stage(tmp_path: Path) -> None:
    audio = tmp_path / "Song.mp3"
    image = tmp_path / "still.png"
    output_dir = tmp_path / "exports"
    audio.write_bytes(b"mp3")
    image.write_bytes(b"png")
    started = threading.Event()

    def popen(command, **_kwargs):
        started.set()
        return FakeProcess(command, blocking=True)

    owner = _owner(tmp_path, popen=popen)
    errors: list[BaseException] = []

    def convert() -> None:
        try:
            owner.convert(
                new_local_audio_video_request(audio, image, output_dir),
                on_progress=lambda _progress: None,
            )
        except BaseException as exc:  # noqa: BLE001 - test captures worker failure
            errors.append(exc)

    worker = threading.Thread(target=convert)
    worker.start()
    assert started.wait(timeout=2)
    owner.cancel()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], LocalAudioVideoCancelled)
    assert owner.active is False
    assert not (output_dir / ".vfstage").exists()
    assert not (tmp_path / "state" / "local-conversion-state.json").exists()


def test_unconfirmed_child_retains_stage_and_recovery_ownership(
    tmp_path: Path,
) -> None:
    audio = tmp_path / "Song.mp3"
    image = tmp_path / "still.png"
    output_dir = tmp_path / "exports"
    audio.write_bytes(b"mp3")
    image.write_bytes(b"png")
    owner = _owner(
        tmp_path,
        popen=lambda command, **_kwargs: _UnstoppableProcess(command),
    )

    with pytest.raises(LocalAudioVideoError, match="did not finish cleanly"):
        owner.convert(
            new_local_audio_video_request(audio, image, output_dir),
            on_progress=lambda _progress: None,
        )

    state_path = tmp_path / "state" / "local-conversion-state.json"
    payload = json.loads(state_path.read_text(encoding="utf-8"))
    assert payload["children"][0]["pid"] == 43211
    assert Path(payload["staging_dir"]).is_dir()


def test_shutdown_before_worker_start_prevents_late_child_spawn(tmp_path: Path) -> None:
    audio = tmp_path / "Song.mp3"
    image = tmp_path / "still.png"
    audio.write_bytes(b"mp3")
    image.write_bytes(b"png")
    calls: list[list[str]] = []
    owner = _owner(
        tmp_path,
        popen=lambda command, **_kwargs: calls.append(command),
    )

    assert owner.shutdown() is True
    with pytest.raises(LocalAudioVideoCancelled, match="closing"):
        owner.convert(
            new_local_audio_video_request(audio, image, tmp_path / "exports"),
            on_progress=lambda _progress: None,
        )

    assert calls == []


def test_restart_recovers_only_recorded_abandoned_stage(tmp_path: Path) -> None:
    output_root = tmp_path / "exports"
    staging = output_root / ".vfstage" / "owned-transaction"
    staging.mkdir(parents=True)
    (staging / "partial.mp4").write_bytes(b"partial")
    state = tmp_path / "local-conversion-state.json"
    state.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "state": "active",
                "owner_pid": os.getpid() + 100_000,
                "run_id": "interrupted-run",
                "output_root": str(output_root),
                "staging_dir": str(staging),
                "children": [],
            }
        ),
        encoding="utf-8",
    )
    owner = LocalConversionRecoveryOwner(
        state,
        owner_command_reader=lambda _pid: None,
    )

    assert owner.recover_interrupted() is True
    assert not staging.exists()
    assert not (output_root / ".vfstage").exists()
    assert not state.exists()


def test_recovery_child_receipt_does_not_persist_source_paths(tmp_path: Path) -> None:
    output_root = tmp_path / "exports"
    staging = output_root / ".vfstage" / "owned-transaction"
    staging.mkdir(parents=True)
    state = tmp_path / "local-conversion-state.json"
    owner = LocalConversionRecoveryOwner(state)
    owner.begin(output_root=output_root, staging_dir=staging, run_id="private-run")

    owner.child_started(
        SimpleNamespace(
            pid=54321,
            args=[
                "/trusted/ffmpeg",
                "-i",
                str(tmp_path / "private song.mp3"),
                str(staging / "rendered.mp4"),
            ],
        )
    )

    payload = json.loads(state.read_text(encoding="utf-8"))
    assert payload["children"] == [{"pid": 54321, "argv": ["/trusted/ffmpeg"]}]
    serialized = json.dumps(payload)
    assert "private song.mp3" not in serialized


def test_restart_fails_closed_when_prior_owner_is_still_live(tmp_path: Path) -> None:
    output_root = tmp_path / "exports"
    staging = output_root / ".vfstage" / "owned-transaction"
    staging.mkdir(parents=True)
    state = tmp_path / "local-conversion-state.json"
    state.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "state": "active",
                "owner_pid": os.getpid() + 100_000,
                "run_id": "live-run",
                "output_root": str(output_root),
                "staging_dir": str(staging),
                "children": [],
            }
        ),
        encoding="utf-8",
    )
    owner = LocalConversionRecoveryOwner(
        state,
        owner_command_reader=lambda _pid: "/trusted/ffmpeg rendered.mp4",
    )

    assert owner.recover_interrupted() is False
    assert staging.exists()
    assert state.exists()


def test_local_recovery_preserves_files_when_owner_is_unreadable(tmp_path: Path):
    output_root = tmp_path / "exports"
    staging = output_root / ".vfstage" / "owned-transaction"
    staging.mkdir(parents=True)
    media = staging / "partial.mp4"
    media.write_bytes(b"partial")
    state = tmp_path / "local-conversion-state.json"
    writer = LocalConversionRecoveryOwner(state)
    writer.begin(output_root=output_root, staging_dir=staging, run_id="private-run")
    payload = json.loads(state.read_text(encoding="utf-8"))
    payload["owner_pid"] = os.getpid() + 100_000
    state.write_text(json.dumps(payload), encoding="utf-8")
    original = state.read_bytes()

    def unreadable(_pid):
        raise ProcessOwnershipError("Unavailable owner identity")

    owner = LocalConversionRecoveryOwner(state, owner_command_reader=unreadable)
    assert owner.recover_interrupted() is False
    assert state.read_bytes() == original
    assert media.read_bytes() == b"partial"
    with pytest.raises(LocalAudioVideoError, match="could not be recovered safely"):
        owner.begin(output_root=output_root, staging_dir=staging, run_id="next-run")


@pytest.mark.parametrize(
    "method,stage",
    [
        ("_prepare_request", "preparation"),
        ("_image_normalizer", "image_preparation"),
        ("_run_ffmpeg", "transcode"),
        ("_validate_output_shape", "validation"),
        ("_commit_distinct_output", "commit"),
    ],
)
def test_conversion_owner_captures_actual_failed_phase_and_preserves_exception(
    tmp_path, monkeypatch, method, stage
):
    audio = tmp_path / "private song.mp3"
    audio.write_bytes(b"mp3")
    image = tmp_path / "private image.png"
    image.write_bytes(b"png")
    owner = _owner(tmp_path, popen=lambda command, **kwargs: FakeProcess(command))
    error = PermissionError(13, "PRIVATE file URL")

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(owner, method, fail)
    facts = []
    with pytest.raises(PermissionError) as caught:
        owner.convert(
            new_local_audio_video_request(audio, image, tmp_path / "out"),
            on_progress=lambda _progress: None,
            on_failure=facts.append,
        )
    assert caught.value is error
    assert len(facts) == 1
    assert facts[0].stage == stage
    assert facts[0].reason == "permission_denied"
    assert facts[0].os_error == 13
    assert "PRIVATE" not in json.dumps(facts[0].payload())
    assert owner.active is False
    assert not (tmp_path / "out" / ".vfstage").exists()


def test_unexpected_probe_shape_localizes_first_party_frame_without_private_context(
    tmp_path, monkeypatch
):
    audio = tmp_path / "PRIVATE song.mp3"
    audio.write_bytes(b"mp3")
    image = tmp_path / "PRIVATE image.png"
    image.write_bytes(b"png")
    owner = _owner(tmp_path, popen=lambda command, **kwargs: FakeProcess(command))
    # Held-out provider shape; failure arises in actual shipped validation code.
    monkeypatch.setattr(
        owner,
        "_probe",
        lambda _path: None,
    )
    facts = []
    with pytest.raises(AttributeError):
        owner.convert(
            new_local_audio_video_request(audio, image, tmp_path / "out"),
            on_progress=lambda _event: None,
            on_failure=facts.append,
        )
    assert len(facts) == 1
    detail = facts[0].payload()
    assert detail["error_type"] == "AttributeError"
    assert detail["stage"] == "preparation"
    assert detail["source_module"] == "local_audio_video"
    assert detail["source_scope"] == "first_party_frame"
    source = (
        Path(inspect.getfile(LocalAudioVideoConversionOwner)).read_text().splitlines()
    )
    assert 'probe.get("streams")' in source[int(detail["source_line"]) - 1]
    assert "PRIVATE" not in json.dumps(detail)
    assert str(tmp_path) not in json.dumps(detail)
    assert not (tmp_path / "out").exists()


def test_commit_observation_survives_later_metadata_failure(tmp_path, monkeypatch):
    from yt_downloader import local_audio_video as module

    audio = tmp_path / "source.mp3"
    audio.write_bytes(b"mp3")
    image = tmp_path / "image.png"
    image.write_bytes(b"png")
    owner = _owner(tmp_path, popen=lambda command, **kwargs: FakeProcess(command))
    committed = []
    facts = []

    def fail_history(*_args, **_kwargs):
        raise ValueError("PRIVATE metadata state")

    def observe_commit(committed_output):
        outputs = list((tmp_path / "out").glob("*.mp4"))
        assert len(outputs) == 1 and outputs[0].stat().st_size > 0
        assert committed_output.output_path == outputs[0]
        assert committed_output.output_probe == _output_probe()
        committed.append(outputs[0].read_bytes())

    monkeypatch.setattr(
        module, "build_local_audio_video_history_metadata", fail_history
    )
    with pytest.raises(ValueError):
        owner.convert(
            new_local_audio_video_request(audio, image, tmp_path / "out"),
            on_progress=lambda _event: None,
            on_failure=facts.append,
            **(
                {"on_commit": observe_commit}
                if "on_commit" in inspect.signature(owner.convert).parameters
                else {}
            ),
        )
    outputs = list((tmp_path / "out").glob("*.mp4"))
    assert len(outputs) == 1 and outputs[0].stat().st_size > 0
    assert len(committed) == 1
    assert outputs[0].read_bytes() == committed[0]
    assert facts[0].stage == "history"
    assert not (tmp_path / "out" / ".vfstage").exists()
    assert not owner.active


def test_commit_observer_failure_does_not_interrupt_history_or_cleanup(tmp_path):
    audio = tmp_path / "source.mp3"
    audio.write_bytes(b"mp3")
    image = tmp_path / "image.png"
    image.write_bytes(b"png")
    owner = _owner(tmp_path, popen=lambda command, **kwargs: FakeProcess(command))

    def broken_observer(_committed):
        raise RuntimeError("PRIVATE observer failure")

    result = owner.convert(
        new_local_audio_video_request(audio, image, tmp_path / "out"),
        on_progress=lambda _event: None,
        on_commit=broken_observer,
    )
    assert result.output_path.is_file()
    assert result.history_metadata["vodforge_output_path"] == str(result.output_path)
    assert not (tmp_path / "out" / ".vfstage").exists()
    assert not owner.active


@pytest.mark.parametrize("duration", ["0.012", "3.017"])
def test_real_static_picture_covers_every_encoded_audio_sample(tmp_path, duration):
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("Native FFmpeg and FFprobe are required")
    image, audio = tmp_path / "still.png", tmp_path / "sound.mp3"
    Image.new("RGB", (40, 30), "navy").save(image)
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=sample_rate=48000:duration={duration}",
            "-codec:a",
            "libmp3lame",
            "-q:a",
            "4",
            str(audio),
        ],
        check=True,
    )
    owner = LocalAudioVideoConversionOwner(
        ffmpeg=ffmpeg,
        ffprobe=ffprobe,
        recovery=LocalConversionRecoveryOwner(tmp_path / "state.json"),
    )
    result = owner.convert(
        new_local_audio_video_request(
            audio, image, tmp_path / "save", profile=LocalVideoProfile.COMPACT
        ),
        on_progress=lambda _: None,
    )
    reference = tmp_path / "reference.m4a"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(audio),
            "-map",
            "0:a:0",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-b:a",
            "160k",
            "-movie_timescale",
            "48000",
            str(reference),
        ],
        check=True,
    )

    def audio_bytes(path, options):
        return subprocess.check_output(
            [ffmpeg, "-v", "error", "-i", str(path), "-map", "0:a:0", *options, "-"]
        )

    for options in (["-c:a", "copy", "-f", "adts"], ["-f", "s16le"]):
        assert audio_bytes(result.output_path, options) == audio_bytes(
            reference, options
        )
    probe = json.loads(
        subprocess.check_output(
            [
                ffprobe,
                "-v",
                "error",
                "-show_streams",
                "-of",
                "json",
                str(result.output_path),
            ]
        )
    )
    lengths = {
        s["codec_type"]: int(s["duration_ts"]) * Fraction(s["time_base"])
        for s in probe["streams"]
    }
    assert 0 <= lengths["video"] - lengths["audio"] < Fraction(1, 30)
    assert not (tmp_path / "save" / ".vfstage").exists()


@pytest.mark.parametrize("kind,ticks", [("audio", 143999), ("video", 91)])
def test_track_timing_mismatch_rolls_back_before_adding_output(tmp_path, kind, ticks):
    audio = tmp_path / "Sound.mp3"
    image = tmp_path / "Image.png"
    audio.write_bytes(b"mp3")
    image.write_bytes(b"image")

    def probe(_ffprobe, path):
        if path.suffix == ".mp3":
            return _input_probe()
        result = _output_probe()
        if path.suffix == ".mp4":
            track = next(s for s in result["streams"] if s["codec_type"] == kind)
            track["duration_ts"] = ticks
        return result

    owner = _owner(
        tmp_path, popen=lambda command, **kw: FakeProcess(command), probe_reader=probe
    )
    existing = tmp_path / "save" / "Sound.mp4"
    existing.parent.mkdir()
    existing.write_bytes(b"previous export")
    commits = []
    with pytest.raises(LocalAudioVideoError, match="timing"):
        owner.convert(
            new_local_audio_video_request(audio, image, existing.parent),
            on_progress=lambda _: None,
            on_commit=commits.append,
        )
    assert not commits
    assert list(existing.parent.iterdir()) == [existing]
    assert existing.read_bytes() == b"previous export"


def test_truncated_still_image_render_is_rejected_before_publication(
    tmp_path, monkeypatch
):
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("Native FFmpeg and FFprobe are required")
    image, audio = tmp_path / "still.png", tmp_path / "sound.mp3"
    Image.new("RGB", (40, 30), "navy").save(image)
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=3",
            "-c:a",
            "libmp3lame",
            str(audio),
        ],
        check=True,
    )
    owner = LocalAudioVideoConversionOwner(
        ffmpeg=ffmpeg,
        ffprobe=ffprobe,
        recovery=LocalConversionRecoveryOwner(tmp_path / "state.json"),
    )
    render = owner._run_ffmpeg

    def truncate_after_encode(command, **options):
        render(command, **options)
        output = Path(command[-1])
        if output.suffix == ".mp4":
            with output.open("r+b") as stream:
                stream.truncate(output.stat().st_size // 2)
            assert float(owner._probe(output)["format"]["duration"]) >= 3

    monkeypatch.setattr(owner, "_run_ffmpeg", truncate_after_encode)
    destination = tmp_path / "save"
    commits = []
    with pytest.raises(RuntimeError, match="decoded|ends before"):
        owner.convert(
            new_local_audio_video_request(
                audio, image, destination, profile=LocalVideoProfile.COMPACT
            ),
            on_progress=lambda _: None,
            on_commit=commits.append,
        )
    assert not commits and not list(destination.glob("*.mp4"))
    assert not (destination / ".vfstage").exists()
