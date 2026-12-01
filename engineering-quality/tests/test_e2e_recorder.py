from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from quality_harness import e2e_record
from quality_harness.e2e_record import record_e2e_event
from quality_harness.fixtures import LIBRARY_DESCRIPTION_STRESS_DESCRIPTION

TEST_PID = 4312
TEST_WINDOW_ID = 9876
TEST_WINDOW_TOKEN = "VFQ-0123456789ab-L1"


@pytest.mark.parametrize("foreign", [False, True])
@pytest.mark.parametrize("windows_capture", [False, True])
def test_separate_window_capture_checks_owner_and_captures_actual_id(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    foreign: bool,
    windows_capture: bool,
) -> None:
    session, trace = _write_session(tmp_path)
    monkeypatch.setattr(e2e_record, "verify_live_launch", _verified_live_receipt)
    args = _args(session, "app_visible")
    args.capture_window_id = 12345
    args.capture_window_title = "VODForge Player — fixture"
    inspected: list[int] = []

    def verify(*, window_id: int, expected_pid: int, expected_title: str):
        inspected.append(window_id)
        return {
            "verified": not (foreign and window_id == 12345),
            "window_id": window_id,
            "owner_pid": expected_pid if not foreign else expected_pid + 1,
            "title": expected_title,
            "inspection_method": "win32-window-identity"
            if windows_capture
            else "coregraphics",
            "bounds": {"x": 10, "y": 20, "width": 300, "height": 200},
        }

    commands: list[list[str]] = []

    def capture(command: list[str], *, check: bool) -> None:
        assert check
        commands.append(command)
        Path(command[-1]).write_bytes(b"test-capture")

    monkeypatch.setattr(e2e_record, "verify_native_window_identity", verify)
    monkeypatch.setattr(e2e_record.subprocess, "run", capture)
    captured_bounds = []
    if windows_capture:
        from PIL import ImageGrab

        def grab(*, bbox, all_screens):
            assert all_screens is True
            captured_bounds.append(bbox)
            return SimpleNamespace(
                save=lambda path: path.write_bytes(b"windows-capture")
            )

        monkeypatch.setattr(ImageGrab, "grab", grab)
    if foreign:
        with pytest.raises(RuntimeError, match="does not belong"):
            record_e2e_event(args)
        assert not commands
        assert not captured_bounds
        assert json.loads(trace.read_text())["events"] == []
    else:
        assert record_e2e_event(args) == 0
        assert inspected == [TEST_WINDOW_ID, 12345, 12345]
        if windows_capture:
            assert captured_bounds == [(10, 20, 310, 220)]
            assert not commands
        else:
            assert commands[0][0:5] == ["screencapture", "-x", "-o", "-l", "12345"]
        event = json.loads(trace.read_text())["events"][0]
        assert event["native_window_identity"]["window_id"] == TEST_WINDOW_ID
        assert event["capture_window_identity"]["window_id"] == 12345
        assert event["capture_method"] == (
            "win32-window-bounds" if windows_capture else "screencapture-window-id"
        )


def _args(
    session: Path,
    event: str,
    *,
    screenshot: Path | None = None,
    allow_gap: bool = False,
    window_pid: int = TEST_PID,
    window_owner_pid: int = TEST_PID,
    window_id: int = TEST_WINDOW_ID,
    window_title_token: str = TEST_WINDOW_TOKEN,
    observed_text: str | None = None,
) -> argparse.Namespace:
    return argparse.Namespace(
        session=session,
        event=event,
        screenshot=screenshot,
        note="test receipt",
        observed_text=observed_text,
        allow_gap=allow_gap,
        control_action=None,
        window_pid=window_pid,
        window_owner_pid=window_owner_pid,
        window_id=window_id,
        window_title_token=window_title_token,
    )


def _write_session(tmp_path: Path) -> tuple[Path, Path]:
    session_dir = tmp_path / "session"
    ui_dir = session_dir / "ui"
    ui_dir.mkdir(parents=True)
    trace_path = session_dir / "driver-events.json"
    control_path = session_dir / "control.json"
    trace_path.write_text('{"events": [], "screenshots": [], "notes": []}\n')
    control_path.write_text('{"action": "running"}\n')
    (session_dir / "active-run.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "state": "active",
                "owner_pid": TEST_PID,
                "queued_jobs": [],
            }
        )
    )
    session_path = session_dir / "session.json"
    session_path.write_text(
        json.dumps(
            {
                "session_dir": str(session_dir),
                "e2e_profile": "smoke",
                "driver_events_path": str(trace_path),
                "control_path": str(control_path),
                "driver_ready": True,
                "session_nonce": "0123456789abcdef0123456789abcdef",
                "library_visibility_expectation": {
                    "description": LIBRARY_DESCRIPTION_STRESS_DESCRIPTION
                },
                "current_launch": {
                    "state_paths": {"application_data": str(session_dir)},
                    "verified": True,
                    "session_nonce": "0123456789abcdef0123456789abcdef",
                    "launch_id": "launch-1",
                    "launch_sequence": 1,
                    "pid": TEST_PID,
                    "create_time": 1234.5,
                    "executable_sha256": "a" * 64,
                    "bundle_tree_sha256": "b" * 64,
                    "window_token": TEST_WINDOW_TOKEN,
                    "window_title": f"VODForge [{TEST_WINDOW_TOKEN}]",
                },
            }
        )
        + "\n"
    )
    return session_path, trace_path


def _verified_live_receipt(_launch: dict[str, Any]) -> dict[str, Any]:
    return {"verified": True, "errors": []}


def test_owned_qt_player_records_measured_volume_only_on_its_player_step(
    monkeypatch, tmp_path
):
    session_path, trace_path = _write_session(tmp_path)
    session = json.loads(session_path.read_text())
    session["e2e_profile"] = "telemetry"
    session["current_launch"]["attestation"] = {"renderer": "qt"}
    session_path.write_text(json.dumps(session))
    monkeypatch.setattr(e2e_record, "verify_live_launch", _verified_live_receipt)
    screenshot = tmp_path / "volume.png"
    screenshot.write_bytes(b"test screenshot")
    args = _args(
        session_path, "player_features_observed", screenshot=screenshot, allow_gap=True
    )
    with pytest.raises(ValueError, match="volume levels"):
        record_e2e_event(args)
    assert json.loads(trace_path.read_text())["events"] == []
    args.volume_levels = [0.8, 0.3, 0.0, 0.3]
    args.volume_playback_ms = [123, 780]
    args.event = "app_visible"
    with pytest.raises(ValueError, match="player_features_observed"):
        record_e2e_event(args)
    args.event = "player_features_observed"
    assert record_e2e_event(args) == 0
    (observed,) = json.loads(trace_path.read_text())["events"]
    assert observed["volume_controls"] == {
        "levels": args.volume_levels,
        "playback_ms": [123, 780],
    }
    assert observed["pid"] == TEST_PID and observed["launch_id"] == "launch-1"


@pytest.mark.parametrize(
    "event",
    [
        "progress_observed",
        "slow_run_started",
        "second_run_queued",
        "queued_run_started",
    ],
)
@pytest.mark.parametrize("state", ["idle", "active"])
def test_active_checkpoints_refuse_completed_or_cached_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, event: str, state: str
) -> None:
    session_path, trace_path = _write_session(tmp_path)
    session = json.loads(session_path.read_text())
    session["e2e_profile"] = "deep"
    session_path.write_text(json.dumps(session))
    (session_path.parent / "active-run.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "state": state,
                "owner_pid": TEST_PID,
                "queued_jobs": [{"url": "private fixture"}],
            }
        )
    )
    monkeypatch.setattr(e2e_record, "verify_live_launch", _verified_live_receipt)
    screenshot = tmp_path / "observed.png"
    screenshot.write_bytes(b"test screenshot")
    args = _args(session_path, event, screenshot=screenshot, allow_gap=True)
    if state == "idle":
        with pytest.raises(RuntimeError, match="no longer active"):
            record_e2e_event(args)
        assert json.loads(trace_path.read_text())["events"] == []
    else:
        assert record_e2e_event(args) == 0
        recorded = json.loads(trace_path.read_text())["events"][0]
        assert recorded["active_work_evidence"] == {
            "state": "active",
            "queued_count": 1,
        }
        assert "private fixture" not in trace_path.read_text()


def test_queue_checkpoint_requires_real_pending_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session_path, trace_path = _write_session(tmp_path)
    session = json.loads(session_path.read_text())
    session["e2e_profile"] = "deep"
    session_path.write_text(json.dumps(session))
    monkeypatch.setattr(e2e_record, "verify_live_launch", _verified_live_receipt)
    screenshot = tmp_path / "observed.png"
    screenshot.write_bytes(b"test screenshot")
    with pytest.raises(RuntimeError, match="no durable queued job"):
        record_e2e_event(
            _args(
                session_path, "second_run_queued", screenshot=screenshot, allow_gap=True
            )
        )
    assert json.loads(trace_path.read_text())["events"] == []


@pytest.mark.parametrize("owner_pid", [None, TEST_PID + 1])
def test_active_checkpoint_rejects_stale_launch_journal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, owner_pid: int | None
) -> None:
    session_path, trace_path = _write_session(tmp_path)
    (session_path.parent / "active-run.json").write_text(
        json.dumps({"schema_version": 1, "state": "active", "owner_pid": owner_pid})
    )
    monkeypatch.setattr(e2e_record, "verify_live_launch", _verified_live_receipt)
    screenshot = tmp_path / "observed.png"
    screenshot.write_bytes(b"test screenshot")
    with pytest.raises(RuntimeError, match="different app launch"):
        record_e2e_event(
            _args(
                session_path, "progress_observed", screenshot=screenshot, allow_gap=True
            )
        )
    assert json.loads(trace_path.read_text())["events"] == []


@pytest.fixture(autouse=True)
def verified_native_window(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        e2e_record,
        "verify_native_window_identity",
        lambda *, window_id, expected_pid, expected_title: {
            "verified": True,
            "errors": [],
            "window_id": window_id,
            "owner_pid": expected_pid,
            "title": expected_title,
            "layer": 0,
        },
    )


def test_recorder_copies_hashes_and_enforces_event_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    session_path, trace_path = _write_session(tmp_path)
    observed_launches: list[dict[str, Any]] = []

    def verify(launch: dict[str, Any]) -> dict[str, Any]:
        observed_launches.append(launch)
        return _verified_live_receipt(launch)

    monkeypatch.setattr(e2e_record, "verify_live_launch", verify)
    screenshot = tmp_path / "visible.png"
    screenshot.write_bytes(b"not-a-real-png-but-nonempty-driver-evidence")

    assert (
        record_e2e_event(_args(session_path, "app_visible", screenshot=screenshot)) == 0
    )
    trace = json.loads(trace_path.read_text())
    event = trace["events"][0]
    assert event["event"] == "app_visible"
    assert event["screenshot_sha256"]
    assert Path(event["screenshot"]).is_file()
    assert trace["screenshots"] == [event["screenshot"]]
    assert event["session_nonce"] == "0123456789abcdef0123456789abcdef"
    assert event["launch_id"] == "launch-1"
    assert event["launch_sequence"] == 1
    assert event["pid"] == TEST_PID
    assert event["window_id"] == TEST_WINDOW_ID
    assert event["window_owner_pid"] == TEST_PID
    assert event["window_title_token"] == TEST_WINDOW_TOKEN
    assert event["native_window_identity"]["verified"] is True
    assert observed_launches[0]["pid"] == TEST_PID

    with pytest.raises(RuntimeError, match="expected next E2E event"):
        record_e2e_event(_args(session_path, "forge_started", screenshot=screenshot))

    assert (
        record_e2e_event(
            _args(
                session_path,
                "forge_started",
                screenshot=screenshot,
                allow_gap=True,
            )
        )
        == 0
    )
    trace = json.loads(trace_path.read_text())
    assert trace["events"][1]["unobserved_prior_events"] == [
        "url_entered",
        "settings_observed",
    ]

    with pytest.raises(RuntimeError, match="already recorded"):
        record_e2e_event(
            _args(
                session_path,
                "forge_started",
                screenshot=screenshot,
                allow_gap=True,
            )
        )

    # Once a forward gap is explicit, subsequent events continue from the
    # latest receipt instead of being blocked forever by the earlier gap.
    assert (
        record_e2e_event(
            _args(session_path, "progress_observed", screenshot=screenshot)
        )
        == 0
    )


@pytest.mark.parametrize("geometry_verified", [False, True])
def test_recorder_requires_exact_visible_description_for_library_receipt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, geometry_verified: bool
) -> None:
    session_path, trace_path = _write_session(tmp_path)
    monkeypatch.setattr(e2e_record, "verify_live_launch", _verified_live_receipt)
    screenshot = tmp_path / "library.png"
    screenshot.write_bytes(b"visible-library-description")
    monkeypatch.setattr(
        e2e_record,
        "_library_description_visibility_receipt",
        lambda **kwargs: {
            "verified": geometry_verified,
            "errors": [] if geometry_verified else ["wrong first selected item"],
        },
    )

    with pytest.raises(RuntimeError, match="exact visible fixture description"):
        record_e2e_event(
            _args(
                session_path,
                "library_description_observed",
                screenshot=screenshot,
                allow_gap=True,
                observed_text="wrong description",
            )
        )

    if not geometry_verified:
        with pytest.raises(RuntimeError, match="wrong first selected item"):
            record_e2e_event(
                _args(
                    session_path,
                    "library_description_observed",
                    screenshot=screenshot,
                    allow_gap=True,
                    observed_text=LIBRARY_DESCRIPTION_STRESS_DESCRIPTION,
                )
            )
        assert json.loads(trace_path.read_text())["events"] == []
        return

    assert (
        record_e2e_event(
            _args(
                session_path,
                "library_description_observed",
                screenshot=screenshot,
                allow_gap=True,
                observed_text=LIBRARY_DESCRIPTION_STRESS_DESCRIPTION,
            )
        )
        == 0
    )
    event = json.loads(trace_path.read_text())["events"][0]
    assert event["observed_text"] == LIBRARY_DESCRIPTION_STRESS_DESCRIPTION


@pytest.mark.parametrize("receipt_verified", [False, True])
def test_qt_restart_refuses_missing_description_receipt_before_shutdown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, receipt_verified: bool
) -> None:
    session_path, trace_path = _write_session(tmp_path)
    session = json.loads(session_path.read_text())
    session["current_launch"]["attestation"] = {"renderer": "qt"}
    session_path.write_text(json.dumps(session))
    monkeypatch.setattr(e2e_record, "verify_live_launch", _verified_live_receipt)
    screenshot = tmp_path / "restart.png"
    screenshot.write_bytes(b"visible-restarted-library")
    observed_events: list[str] = []

    def visibility(**kwargs: Any) -> dict[str, Any]:
        observed_events.append(kwargs["event_name"])
        return {
            "verified": receipt_verified,
            "errors": [] if receipt_verified else ["launch-2 receipt missing"],
        }

    monkeypatch.setattr(
        e2e_record, "_library_description_visibility_receipt", visibility
    )
    with pytest.raises(RuntimeError, match="exact visible fixture description"):
        record_e2e_event(
            _args(
                session_path, "restart_observed", screenshot=screenshot, allow_gap=True
            )
        )
    assert observed_events == []
    assert json.loads(trace_path.read_text())["events"] == []

    args = _args(
        session_path,
        "restart_observed",
        screenshot=screenshot,
        allow_gap=True,
        observed_text=LIBRARY_DESCRIPTION_STRESS_DESCRIPTION,
    )
    if not receipt_verified:
        with pytest.raises(RuntimeError, match="launch-2 receipt missing"):
            record_e2e_event(args)
        assert json.loads(trace_path.read_text())["events"] == []
    else:
        assert record_e2e_event(args) == 0
        assert json.loads(trace_path.read_text())["events"][0]["observed_text"] == (
            LIBRARY_DESCRIPTION_STRESS_DESCRIPTION
        )
    assert observed_events == ["restart_observed"]


@pytest.mark.parametrize(
    ("argument_overrides", "message"),
    [
        ({"window_pid": TEST_PID + 1}, "window PID"),
        ({"window_owner_pid": TEST_PID + 1}, "window PID"),
        ({"window_title_token": "VFQ-wrong-L1"}, "window title token"),
    ],
)
def test_recorder_rejects_window_identity_not_owned_by_current_launch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    argument_overrides: dict[str, Any],
    message: str,
) -> None:
    session_path, trace_path = _write_session(tmp_path)
    monkeypatch.setattr(e2e_record, "verify_live_launch", _verified_live_receipt)
    screenshot = tmp_path / "visible.png"
    screenshot.write_bytes(b"visible")

    with pytest.raises(RuntimeError, match=message):
        record_e2e_event(
            _args(
                session_path,
                "app_visible",
                screenshot=screenshot,
                **argument_overrides,
            )
        )

    assert json.loads(trace_path.read_text())["events"] == []


def test_recorder_fails_closed_when_current_launch_no_longer_verifies(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    session_path, trace_path = _write_session(tmp_path)
    monkeypatch.setattr(
        e2e_record,
        "verify_live_launch",
        lambda _launch: {
            "verified": False,
            "errors": ["live launch executable mismatch"],
        },
    )

    with pytest.raises(RuntimeError, match="no longer verifies"):
        record_e2e_event(
            _args(
                session_path,
                "app_visible",
                screenshot=tmp_path / "not-read.png",
            )
        )

    assert json.loads(trace_path.read_text())["events"] == []


def test_recorder_fails_closed_when_native_window_owner_is_unverified(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    session_path, trace_path = _write_session(tmp_path)
    monkeypatch.setattr(e2e_record, "verify_live_launch", _verified_live_receipt)
    monkeypatch.setattr(
        e2e_record,
        "verify_native_window_identity",
        lambda **_kwargs: {
            "verified": False,
            "errors": ["native window owner PID mismatch"],
        },
    )

    with pytest.raises(RuntimeError, match="native window identity"):
        record_e2e_event(
            _args(
                session_path,
                "app_visible",
                screenshot=tmp_path / "not-read.png",
            )
        )

    assert json.loads(trace_path.read_text())["events"] == []
