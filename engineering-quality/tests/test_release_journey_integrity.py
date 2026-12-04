from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runners"))
import release_journey as journey


@pytest.mark.parametrize(
    ("outage", "statuses"),
    [(None, [200, 200]), ("once", [503, 200]), ("permanent", [503, 503])],
)
def test_only_middle_segment_gets_experience_the_outage(tmp_path, outage, statuses):
    directory = tmp_path / "hls-long"
    directory.mkdir()
    for name in ("segment-000.ts", "segment-001.ts"):
        (directory / name).write_bytes(b"fixture segment")
    with journey.FixtureHTTPServer(tmp_path, segment_outage=outage) as server:
        url = server.url(journey.MIDDLE_SEGMENT_ROUTE)
        with urlopen(Request(url, method="HEAD"), timeout=3) as head:
            assert head.status == 200
        with urlopen(server.url("/hls/hls-long/segment-000.ts"), timeout=3) as neighbor:
            assert neighbor.read() == b"fixture segment"
        for expected in statuses:
            if expected == 503:
                with pytest.raises(HTTPError) as error:
                    urlopen(url, timeout=3)
                assert error.value.code == expected
                error.value.close()
            else:
                with urlopen(url, timeout=3) as segment:
                    assert segment.read() == b"fixture segment"
        assert server.state.snapshot()["segment_fetches"] == 2


@pytest.mark.parametrize("expect_link", [True, False])
def test_signed_feedback_check_rejects_unexpected_attachment_defaults(
    tmp_path, expect_link
):
    clicked = []
    # An unchecked optional link should still fail the local-source check if it appears.
    driver = SimpleNamespace(
        find=lambda role, names: "link",
        checked=lambda item: item == "link" and expect_link,
        press=clicked.append,
    )
    run = object.__new__(journey.Journey)
    run.home = tmp_path
    run.driver = driver
    run.control = lambda role, names, timeout, description: names[0]
    with pytest.raises(journey.JourneyError, match="attachment defaults"):
        run.failure_report(expect_video_link=expect_link)
    assert clicked == ["Report…"]


def test_dismissing_native_feedback_never_enters_the_form(tmp_path):
    clicked = []
    run = object.__new__(journey.Journey)
    run.home = tmp_path
    run.driver = SimpleNamespace(find=lambda role, names: None, press=clicked.append)
    run.control = lambda role, names, timeout, description: names[0]
    assert run.failure_report(dismiss=True)["submitted"] is False
    assert clicked == ["Dismiss"]


@pytest.mark.parametrize("original_audio", [False, True])
def test_release_hashes_handle_bundled_windows_ffmpeg(monkeypatch, original_audio):
    video, audio, packets = ("a" * 64, "b" * 64, "c" * 64)

    def ffmpeg(argv, **options):
        assert options["check"] and "-xerror" in argv
        streams = [
            argv[i + 1].split(":")[1] for i, arg in enumerate(argv) if arg == "-map"
        ]
        assert len(streams) == len(set(streams))
        copied = "-c:a" in argv and argv[argv.index("-c:a") + 1] == "copy"
        assert copied is original_audio
        values = {"v": video, "a": packets if copied else audio}
        if argv[argv.index("-f") + 1] == "streamhash":
            header = "#format: stream checksums\n#version: 2\n#hash: SHA256\n"
            for index, stream in enumerate(streams):
                kind = "video" if stream == "v" else "audio"
                header += f"#media_type {index}: {kind}\n"
            output = header + "".join(
                f"{i}, 12345, {values[s]}\n" for i, s in enumerate(streams)
            )
        else:
            assert argv[argv.index("-f") + 1] == "hash"
            (stream,) = streams
            output = f"SHA256={values[stream]}\n"
        return SimpleNamespace(stdout=output)

    monkeypatch.setattr(journey.subprocess, "run", ffmpeg)
    runner = object.__new__(journey.Journey)
    runner.ffmpeg = Path("ffmpeg")
    expected = {"a": packets} if original_audio else {"v": video, "a": audio}
    assert (
        runner.stream_hashes(Path("recording.mkv"), original_audio=original_audio)
        == expected
    )


def test_release_hashes_reject_truncated_digest(monkeypatch):
    monkeypatch.setattr(
        journey.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(stdout="SHA256=abcd\n"),
    )
    runner = object.__new__(journey.Journey)
    runner.ffmpeg = Path("ffmpeg")
    with pytest.raises(journey.JourneyError, match="hash"):
        runner.stream_hashes(Path("recording.mkv"))


@pytest.mark.parametrize(
    ("platform", "place", "close"),
    [("win32", "Recycle Bin", "fileActionDismissButton"), ("darwin", "Trash", "Close")],
)
def test_deletion_journey_uses_visible_system_trash_controls(
    monkeypatch, platform, place, close
):
    import deletion_journey as deletion

    clicked = []
    controls = [f"Move media to {place}", f"Move to {place}", close]
    journals = iter([0, 1])
    run = object.__new__(deletion.DeletionJourney)
    run.driver = SimpleNamespace(press=clicked.append)
    run.go = lambda name: None
    run.open_details = lambda: None
    run.dismiss_first_run = lambda: None
    run.completed_journals = lambda: next(journals)

    def control(role, names, timeout, description):
        assert role == "AXButton"
        assert names == (controls[len(clicked)],)
        return names[0]

    run.control = control
    monkeypatch.setattr(deletion, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(deletion, "time", SimpleNamespace(sleep=lambda _: None))
    run.delete_in_app()
    assert clicked == controls


def test_journey_dismisses_a_modal_even_when_accessibility_exposes_a_button_behind_it(
    monkeypatch,
):
    run = object.__new__(journey.Journey)
    pressed = []
    modal = ["No thanks"]

    def find(_role, names):
        if modal and "No thanks" in names:
            return modal[0]
        return "Library" if "Library" in names else None

    def press(button):
        pressed.append(button)
        modal.clear()

    run.driver = SimpleNamespace(find=find, _label=str, press=press)
    monkeypatch.setattr(
        journey,
        "time",
        SimpleNamespace(sleep=lambda _: None, monotonic=journey.time.monotonic),
    )
    assert run.control("AXButton", ("Library",), 2, "the Library") == "Library"
    assert pressed == ["No thanks"]


@pytest.mark.parametrize("url_field_visible", [True, False])
def test_observing_startup_leaves_consent_for_the_journey_to_choose(url_field_visible):
    run = object.__new__(journey.Journey)

    def find(role, names):
        if role == "AXTextField" and url_field_visible:
            return "URL"
        return "No thanks" if "No thanks" in names else None

    def unexpected_press(button):
        pytest.fail(f"Observing startup pressed {button!r}")

    run.driver = SimpleNamespace(window=lambda: True, find=find, press=unexpected_press)
    run.wait_ready()


@pytest.mark.parametrize(
    "fault",
    [
        "",
        "other_pid",
        "other_executable",
        "other_tmp",
        "other_title",
        "other_nonce",
        "same_prefix",
        "other_token",
        "renamed",
        "production",
        "unreadable",
        "exited",
    ],
)
def test_windows_driver_recognizes_only_its_attested_background_window(
    tmp_path, monkeypatch, fault
):
    nonce = "abc123" * 5 + "aa"
    title = f"VODForge [VFQ-{nonce[:12]}-L2]"
    executable = tmp_path / "VODForge.exe"
    executable.touch()
    window = SimpleNamespace(
        handle=22, window_text=lambda: title, process_id=lambda: 42
    )
    process = SimpleNamespace(pid=42, poll=lambda: 0 if fault == "exited" else None)
    driver = object.__new__(journey.WindowsDriver)
    driver.process = process
    driver.windows = lambda: [window]
    driver.qa_window_identity = (
        executable.resolve(),
        tmp_path.resolve(),
        nonce[:12] + "f" * 20 if fault == "same_prefix" else nonce,
        "another-test-window" if fault == "other_token" else f"VFQ-{nonce[:12]}-L2",
    )
    monkeypatch.setitem(
        sys.modules, "win32gui", SimpleNamespace(GetForegroundWindow=lambda: 999)
    )
    data = {
        "schema_version": "1.0.0",
        "renderer": "qt",
        "telemetry_production": fault == "production",
        "session_nonce": "f" * 32 if fault == "other_nonce" else nonce,
        "pid": 99 if fault == "other_pid" else 42,
        "window_title": "VODForge" if fault == "other_title" else title,
        "executable": str(
            tmp_path / "other.exe" if fault == "other_executable" else executable
        ),
        "tmp_dir": str(tmp_path.parent if fault == "other_tmp" else tmp_path),
    }
    filename = nonce + "bad" if fault == "renamed" else nonce
    record = tmp_path / f"vodforge-e2e-attestation-{filename}.json"
    record.write_text(
        "{" if fault == "unreadable" else json.dumps(data), encoding="utf-8"
    )
    record.chmod(0o600)
    assert driver.window() is (None if fault else window)
