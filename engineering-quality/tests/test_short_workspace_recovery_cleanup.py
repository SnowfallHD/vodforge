from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from quality_harness import cli, scenarios, util


def test_workspace_is_short_private_unique_and_receipted(monkeypatch, tmp_path):
    monkeypatch.delenv("VODFORGE_QUALITY_WORKSPACE_ROOT", raising=False)
    monkeypatch.setattr(util.tempfile, "gettempdir", lambda: str(tmp_path))
    report = tmp_path / ("named-worktree-" * 8) / "report"
    first = cli._create_quality_workspace(report, "first")
    second = cli._create_quality_workspace(report / "second", "second")
    assert first.parent == tmp_path
    assert first != second
    assert first.name.startswith("vfq-")
    # Windows stat mode bits do not describe the inherited user-temp ACL.
    if os.name != "nt":
        assert first.stat().st_mode & 0o777 == 0o700
    assert len(str(first)) < len(str(report))
    assert json.loads((report / "workspace.json").read_text()) == {
        "run_id": "first",
        "run_root": str(first),
        "retained_for_evidence": True,
    }
    assert first.exists() and second.exists()


def test_retained_source_workspace_is_private_and_respects_override(
    monkeypatch, tmp_path
):
    monkeypatch.delenv("VODFORGE_QUALITY_WORKSPACE_ROOT", raising=False)
    reports = tmp_path / "reports"
    parent = tmp_path / ".runs"
    root = cli._create_quality_workspace(reports, "first", retained_parent=parent)
    assert root.parent == parent
    assert json.loads((reports / "workspace.json").read_bytes())["run_root"] == str(
        root
    )
    if os.name != "nt":
        assert parent.stat().st_mode & 0o777 == 0o700
    monkeypatch.setenv("VODFORGE_QUALITY_WORKSPACE_ROOT", str(tmp_path))
    second = cli._create_quality_workspace(
        reports / "second", "second", retained_parent=parent
    )
    assert second.parent == tmp_path and root.is_dir()


def test_explicit_workspace_parent_and_unrelated_files_preserved(monkeypatch, tmp_path):
    sentinel = tmp_path / "unrelated.txt"
    sentinel.write_text("keep")
    monkeypatch.setenv("VODFORGE_QUALITY_WORKSPACE_ROOT", str(tmp_path))
    root = cli._create_quality_workspace(tmp_path / "receipts", "run")
    assert root.parent == tmp_path
    assert sentinel.read_text() == "keep"
    monkeypatch.setenv("VODFORGE_QUALITY_WORKSPACE_ROOT", "relative")
    with pytest.raises(ValueError, match="must be absolute"):
        cli._create_quality_workspace(tmp_path / "receipts", "invalid")


def test_blocked_recovery_returns_explicit_failed_receipt(monkeypatch, tmp_path):
    trace = [
        {
            "owned_fixture_child_reaped": True,
            "recovery_error": "ProcessOwnershipError: denied",
        }
    ]
    monkeypatch.setattr(
        scenarios,
        "_recover_with_orphan_child",
        lambda *_args: ([], "ProcessOwnershipError: denied", False, trace),
    )
    result, findings = scenarios.lifecycle_quit_restart_recovery(
        SimpleNamespace(run_root=tmp_path)
    )
    assert result["status"] == "failed"
    assert result["error"] == "ProcessOwnershipError: denied"
    assert result["metrics"] == {
        "recovery_blocked": True,
        "owned_fixture_child_reaped": True,
    }
    assert findings == []
    receipt = json.loads(Path(result["artifacts"][0]).read_text())
    assert receipt["snapshots"] == trace


def test_default_workspace_fits_previously_failed_fixture_paths(monkeypatch, tmp_path):
    from yt_downloader import download_service as app

    monkeypatch.delenv("VODFORGE_QUALITY_WORKSPACE_ROOT", raising=False)
    root = cli._create_quality_workspace(tmp_path / "external-receipt", "budget")
    metadata = {
        "id": "unicode?staging-lifecycle=successor-1",
        "title": "A long title" * 50,
        "vodforge_output_variant": "MP4 360p CTV [3a352b362be3df98]",
    }
    output = root / "cases" / "lifecycle-staging-successor" / "output"
    directory, filename = app.resolved_video_output_target(output, metadata, ".mp4")
    assert len(str(directory / filename).encode("utf-16-le")) // 2 <= 240
    assert not output.exists()


def setup_orphan(monkeypatch, tmp_path):
    from yt_downloader import process_lifecycle

    monkeypatch.setattr(
        scenarios.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(stdout="12345\n"),
    )
    stage = tmp_path / "stage"
    stage.mkdir()
    partial = stage / "part"
    partial.write_bytes(b"partial")
    # The fixture records the orphan's creation time, as the app does.
    monkeypatch.setattr(process_lifecycle, "process_birth_time", lambda _pid: 1.0)
    store = SimpleNamespace(child_started=lambda *_args, **_kwargs: None, load=dict)
    return store, stage, partial, process_lifecycle


def test_orphan_identity_denial_remains_blocked_without_signal(monkeypatch, tmp_path):
    store, stage, partial, lifecycle = setup_orphan(monkeypatch, tmp_path)

    def denied(_pid):
        raise lifecycle.ProcessOwnershipError("identity denied")

    monkeypatch.setattr(lifecycle, "process_command", denied)
    monkeypatch.setattr(
        lifecycle,
        "terminate_pid",
        lambda *_args: pytest.fail("unreadable PID signaled"),
    )
    monkeypatch.setattr(
        scenarios,
        "_settle_interrupted_download",
        lambda *_args: pytest.fail("recovery reached"),
    )
    recovered, error, reaped, trace = scenarios._recover_with_orphan_child(
        store, ["fixture"], stage, partial
    )
    assert recovered == [] and not reaped
    assert "identity denied" in error and "cleanup blocked" in error
    assert trace[0]["child_pid"] == 12345
    assert trace[-1]["child_ownership"] == "orphan_launcher"
    assert not trace[-1]["owned_fixture_child_reaped"]


def test_orphan_production_recovery_must_reap_before_cleanup(monkeypatch, tmp_path):
    store, stage, partial, lifecycle = setup_orphan(monkeypatch, tmp_path)
    commands = iter(["fixture", None, None, None])
    monkeypatch.setattr(lifecycle, "process_command", lambda _pid: next(commands))
    monkeypatch.setattr(
        lifecycle, "terminate_pid", lambda *_args: pytest.fail("unexpected cleanup")
    )
    monkeypatch.setattr(
        scenarios, "_settle_interrupted_download", lambda *_args: ["recovered"]
    )
    recovered, error, reaped, trace = scenarios._recover_with_orphan_child(
        store, ["fixture"], stage, partial
    )
    assert recovered == ["recovered"] and error is None and reaped
    assert trace[-1]["recovery_reaped_child"]
    assert trace[-1]["child_ownership"] == "orphan_launcher"


def test_orphan_fixture_cleanup_cannot_turn_failed_recovery_into_pass(
    monkeypatch, tmp_path
):
    store, stage, partial, lifecycle = setup_orphan(monkeypatch, tmp_path)
    alive = True

    def terminate(_pid):
        nonlocal alive
        alive = False
        return True

    def failed(_store):
        raise RuntimeError("recovery failed")

    monkeypatch.setattr(
        lifecycle, "process_command", lambda _pid: "fixture" if alive else None
    )
    monkeypatch.setattr(lifecycle, "terminate_pid", terminate)
    monkeypatch.setattr(scenarios, "_settle_interrupted_download", failed)
    _, error, reaped, trace = scenarios._recover_with_orphan_child(
        store, ["fixture"], stage, partial
    )
    assert error == "RuntimeError: recovery failed" and not reaped
    assert trace[-1]["owned_fixture_child_reaped"]
    assert not trace[-1]["recovery_reaped_child"]
