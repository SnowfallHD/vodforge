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
import update_journey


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
    ("foreground", "owned"),
    [
        (-458619298, True),
        (0xE4AA065E, True),
        (0xFFFFFFFFE4AA065E, True),
        (0xFFFFFFFFE4AA0C5E, False),
        (0x11111111E4AA065E, False),
        (0, False),
        (None, False),
    ],
)
def test_windows_driver_compares_native_and_uia_window_handles(
    monkeypatch, foreground, owned
):
    driver = object.__new__(journey.WindowsDriver)
    window = SimpleNamespace(
        handle=0xFFFFFFFFE4AA065E, window_text=lambda: "Other title"
    )
    driver.windows = lambda: [window]
    driver.qa_window_identity = None
    monkeypatch.setitem(
        sys.modules, "win32gui", SimpleNamespace(GetForegroundWindow=lambda: foreground)
    )
    assert driver.window() is (window if owned else None)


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


@pytest.mark.parametrize(
    "fault", ["", "old_pid", "other_window", "other_exe", "other_tmp", "ambiguous"]
)
def test_repair_adopts_only_the_reopened_windows_app(tmp_path, fault):
    previous = "a" * 32
    fresh = "b" * 32
    token = f"VFQ-{fresh[:12]}-L1"
    title = f"VODForge [{token}]"
    executable = tmp_path / "VODForge.exe"
    executable.touch()
    run = object.__new__(update_journey.UpdateJourney)
    window = SimpleNamespace(
        process_id=lambda: 99 if fault == "other_window" else 48,
        window_text=lambda: title,
    )
    old_identity = (executable, tmp_path, previous, f"VFQ-{previous[:12]}-L1")
    run.driver = SimpleNamespace(
        windows=lambda: [window],
        process=SimpleNamespace(pid=48),
        qa_window_identity=old_identity,
    )
    nonces = [fresh, fresh[:12] + "c" * 20] if fault == "ambiguous" else [fresh]
    for nonce in nonces:
        record = {
            "schema_version": "1.0.0",
            "renderer": "qt",
            "telemetry_production": False,
            "session_nonce": nonce,
            "pid": 47 if fault == "old_pid" else 48,
            "window_title": title,
            "executable": str(
                tmp_path / "other.exe" if fault == "other_exe" else executable
            ),
            "tmp_dir": str(tmp_path.parent if fault == "other_tmp" else tmp_path),
        }
        path = tmp_path / f"vodforge-e2e-attestation-{nonce}.json"
        path.write_text(json.dumps(record), encoding="utf-8")
        path.chmod(0o600)
    assert run.bind_reopened_window() is (not fault)
    assert run.driver.qa_window_identity == (
        old_identity if fault else (executable, tmp_path, fresh, token)
    )


def test_windows_update_button_needs_the_requested_label_visibility_and_owner(
    monkeypatch,
):
    monkeypatch.setattr(update_journey.sys, "platform", "win32")
    run = object.__new__(update_journey.UpdateJourney)
    run.driver = SimpleNamespace(process=SimpleNamespace(pid=42))

    def button(
        label="Later",
        object_name="updateDismiss",
        *,
        visible=True,
        enabled=True,
        pid=42,
        kind="Button",
    ):
        return SimpleNamespace(
            element_info=SimpleNamespace(automation_id=object_name, control_type=kind),
            window_text=lambda: label,
            process_id=lambda: pid,
            is_visible=lambda: visible,
            is_enabled=lambda: enabled,
        )

    unrelated = [
        button("Hide"),
        button(object_name="other"),
        button(visible=False),
        button(enabled=False),
        button(pid=43),
        button(kind="Text"),
    ]
    legacy = button(object_name="")
    exact = button(object_name="VODForge.updateDismiss")
    for nodes, expected in (
        (unrelated, None),
        ([*unrelated, legacy], legacy),
        ([legacy, exact], exact),
        ([legacy, button(object_name="")], None),
    ):
        run._windows_elements = lambda nodes=nodes: nodes
        assert run.offer_control("updateDismiss", ("Later",)) is expected


def test_windows_update_dismiss_waits_for_settled_location_and_clicks_once(monkeypatch):
    monkeypatch.setattr(update_journey.sys, "platform", "win32")
    run = object.__new__(update_journey.UpdateJourney)
    points = iter([None, 120, 87, None, 87, 87])
    offered = []
    pressed = []
    run.driver = SimpleNamespace(press=pressed.append)

    def button(name, labels):
        assert (name, labels) == ("updateDismiss", ("Later",))
        y = next(points)
        control = (
            None
            if y is None
            else SimpleNamespace(
                rectangle=lambda: SimpleNamespace(
                    left=20, top=y, right=80, bottom=y + 30
                )
            )
        )
        offered.append(control)
        return control

    def poll(check, timeout, what, interval):
        assert all(check() is None for _ in range(5))
        return check()

    run.offer_control = button
    monkeypatch.setattr(journey, "wait_for", poll)
    run.dismiss_update_offer()
    assert pressed == [offered[-1]] and pressed[0] is not None


def test_export_waits_for_its_source_format_and_committed_destination(
    tmp_path, monkeypatch
):
    run = object.__new__(journey.Journey)
    run.downloads = tmp_path / "Downloads"
    run.downloads.mkdir()
    staged = run.downloads / ".vfstage"
    staged.mkdir()
    wanted = run.downloads / "requested.mp3"
    prior = run.downloads / "saved.mp3"
    url = journey.DEFAULT_YOUTUBE_URL

    def record(path, source=url, label="MP3"):
        path.write_bytes(b"media")
        return {
            "vodforge_output_path": str(path),
            "vodforge_output_type": label,
            "webpage_url": source,
        }

    records = [
        record(prior),
        record(run.downloads / "previous-step.mp4", label="MP4"),
        record(
            run.downloads / "other-video.mp3",
            source="https://www.youtube.com/watch?v=other",
        ),
        record(staged / "still-working.mp3"),
        record(tmp_path / "outside.mp3"),
    ]
    run.history = lambda: records

    def poll(check, timeout, what, interval):
        assert check() is None
        records.append(record(wanted))
        return check()

    monkeypatch.setattr(journey, "wait_for", poll)
    assert (
        run.wait_for_export(
            [prior], "https://youtu.be/jNQXAC9IVRw?si=private", "MP3", 5
        )
        == wanted
    )


@pytest.mark.parametrize("finish", ["committed", "stalled", "growing"])
def test_long_youtube_encode_requires_growth_then_a_library_commit(
    tmp_path, monkeypatch, finish
):
    run = object.__new__(journey.Journey)
    run.youtube_url = "https://www.youtube.com/watch?v=abcdefghijk"
    run.downloads = tmp_path
    final = tmp_path / "video.mp4"
    temp = tmp_path / ".vfstage/123/__vodforge-tmp.mp4"
    temp.parent.mkdir(parents=True)
    temp.write_bytes(b"start")
    row = {
        "vodforge_output_type": "MP4",
        "webpage_url": run.youtube_url,
        "vodforge_output_path": str(temp),
    }
    run.history = lambda: [row]
    now = 0

    def tick(seconds):
        nonlocal now
        now += seconds
        if finish == "growing" or now == 275:
            with temp.open("ab") as output:
                output.write(b".")
        if finish == "committed" and now == 351:
            temp.rename(final)
            row["vodforge_output_path"] = str(final)

    monkeypatch.setattr(
        journey, "time", SimpleNamespace(monotonic=lambda: now, sleep=tick)
    )
    if finish == "committed":
        assert run.wait_for_export([], run.youtube_url, "MP4", 300) == final.resolve()
        assert now == 351
    else:
        with pytest.raises(journey.JourneyError, match="Timed out"):
            run.wait_for_export([], run.youtube_url, "MP4", 300)
        assert now == (575 if finish == "stalled" else 1800)


@pytest.mark.parametrize("repair", [True, False])
def test_update_install_waits_for_a_fresh_receipt_before_querying_version(
    tmp_path, monkeypatch, repair
):
    probe = object.__new__(update_journey.UpdateJourney)
    probe.profile_dir = tmp_path
    probe.candidate_version = "1.1.0"
    probe.scenario = "repair" if repair else "install_on_quit"
    path = tmp_path / "updates/v1.1.0"
    path.mkdir(parents=True)
    polls, reads = [], []
    probe.driver = SimpleNamespace(
        process=SimpleNamespace(poll=lambda: polls.append(True))
    )
    probe.installed_version = lambda: reads.append(True) or "1.1.0"

    terminal = json.dumps({"status": "relaunched" if repair else "installed"})
    (path / "handoff-stale.json").write_text(terminal)
    other = tmp_path / "updates/v2.0.0"
    other.mkdir()
    (other / "handoff-other.json").write_text(terminal)
    latest = path / "handoff-now.json"

    def wait(check, timeout, what):
        if latest.exists():
            assert not reads
            return check()
        assert not check()
        latest.write_text("{")
        assert not check()
        latest.write_text(terminal, encoding="utf-8-sig")
        assert check()
        assert not reads
        return True

    monkeypatch.setattr(journey, "wait_for", wait)
    assert probe.wait_for_install({"handoff-stale.json"})
    assert len(polls) == (3 if repair else 0)
    assert len(reads) == 1


def test_update_install_reports_failed_helper_before_the_timeout(tmp_path, monkeypatch):
    probe = object.__new__(update_journey.UpdateJourney)
    probe.profile_dir = tmp_path
    probe.candidate_version = "1.1.0"
    probe.scenario = "install_on_quit"
    path = tmp_path / "updates/v1.1.0"
    path.mkdir(parents=True)
    (path / "handoff-attempt.json").write_text(
        json.dumps(
            {"status": "failed", "stage": "waiting_for_exit", "error": "private path"}
        )
    )
    monkeypatch.setattr(journey, "wait_for", lambda check, *args: check())
    with pytest.raises(journey.JourneyError, match="waiting_for_exit") as error:
        probe.wait_for_install(set())
    assert "private path" not in str(error.value)


@pytest.mark.parametrize("windows", [True, False])
def test_update_offer_only_waits_for_an_actual_helper(tmp_path, monkeypatch, windows):
    probe = object.__new__(update_journey.UpdateJourney)
    probe.profile_dir = tmp_path
    folder = tmp_path / "updates/v2.0.0"
    folder.mkdir(parents=True)
    waits = []

    def wait(check, timeout, what):
        waits.append(timeout)
        assert not check()
        receipt = folder / "handoff-now.json"
        receipt.write_text("{")
        assert not check()
        receipt.write_text(json.dumps({"status": "failed", "stage": "verifying"}))
        assert check()
        return True

    monkeypatch.setattr(journey, "wait_for", wait)
    probe.wait_for_offer_helper("2.0.0")
    assert not waits
    if windows:
        (folder / "handoff-now.ps1").touch()
        (folder / "handoff-other.json").write_text(json.dumps({"status": "installed"}))
    else:
        (folder / "staged-x").mkdir()
        (folder / "staged-x/install-update.sh").touch()
    probe.wait_for_offer_helper("2.0.0")
    assert len(waits) == 1
