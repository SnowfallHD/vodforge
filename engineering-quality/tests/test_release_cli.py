from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pytest
from quality_harness import candidate_artifact, cli
from quality_harness.release_gate import FAST_REQUIRED_COMMANDS
from quality_harness.util import json_dump


def _fast_source_result() -> dict[str, Any]:
    commands = {
        name: {
            "returncode": 0,
            "timed_out": False,
            "unavailable": False,
            "duration_seconds": 0.01,
        }
        for name in FAST_REQUIRED_COMMANDS
    }
    return {
        "scenarios": [
            {"id": "unit_static.telemetry_isolation", "status": "passed"},
            {
                "id": "unit_static.repository_suite",
                "status": "failed",
                "metrics": {
                    "commands": commands,
                    "ruff_complexity_finding_count": 74,
                    "command_failures": ["ruff_complexity"],
                },
                "evidence": ["complexity remains visible"],
            },
            {
                "id": "unit_static.bounded_mutation_history",
                "status": "passed",
                "metrics": {},
                "evidence": ["bounded mutation was caught"],
            },
        ]
    }


def test_fast_command_passes_required_checks_without_hiding_complexity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    repo = tmp_path / "repo"
    harness = repo / "engineering-quality"
    harness.mkdir(parents=True)
    package = repo / "yt_downloader"
    package.mkdir()
    (package / "control.py").write_text('def record():\n    return "shown"\n')

    def fake_run_profile(
        args: argparse.Namespace, *, repo_root: Path, harness_root: Path
    ) -> int:
        assert args.no_fail is True
        assert args.scenario == [
            "unit_static.repository_suite",
            "unit_static.bounded_mutation_history",
            "unit_static.telemetry_isolation",
        ]
        args.output_dir.mkdir(parents=True)
        json_dump(args.output_dir / "results.json", _fast_source_result())
        return 0

    monkeypatch.setattr(cli, "run_profile", fake_run_profile)
    monkeypatch.setattr(
        cli,
        "machine_snapshot",
        lambda _root: ({}, {"commit": "a" * 40, "branch": "test"}),
    )
    output = tmp_path / "fast"
    status = cli.run_fast_gate(
        cli._parser().parse_args(["fast", "--output-dir", str(output)]),
        repo_root=repo,
        harness_root=harness,
    )

    receipt = json.loads((output / "fast-gate.json").read_text(encoding="utf-8"))
    assert status == 0
    review = json.loads((output / "telemetry-source-review.json").read_bytes())
    assert "volume_applied" in review["reviewed_qt_rules"]["playback_operation"]
    assert receipt["status"] == "passed"
    assert receipt["blocking_check_ids"] == []
    assert receipt["visible_nonblocking_debt"][0]["status"] == "failed"


@pytest.mark.parametrize("failure", ["", "normal", "fast", "missing"])
def test_combined_source_gate_runs_once_and_checks_both_profiles(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failure: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from quality_harness import interaction_coverage, release_gate

    repo = tmp_path / "repo"
    (repo / "yt_downloader").mkdir(parents=True)
    (repo / "yt_downloader/control.py").write_text(
        "action = 'shown'\n", encoding="utf-8"
    )
    output = tmp_path / "combined"
    calls = []
    result = _fast_source_result()
    result["profile"] = "normal"
    if failure == "fast":
        commands = result["scenarios"][1]["metrics"]["commands"]
        commands["pytest"]["returncode"] = 1
    # Exercise both real gate evaluators with a single controlled headless case.
    case = "correctness.local_mp4_real_pipeline"
    monkeypatch.setattr(release_gate, "NORMAL_REQUIRED_SCENARIOS", {case})
    # The CLI test supplies synthetic scenario statuses, without a recorded UI trace.
    monkeypatch.setattr(
        interaction_coverage,
        "interaction_coverage",
        lambda _: {
            "status": "not_applicable",
            "reason": "test fixture",
            "usability_review": {"status": "not_applicable", "reason": "test fixture"},
        },
    )
    if failure != "missing":
        result["scenarios"].append(
            {"id": case, "status": "failed" if failure == "normal" else "passed"}
        )

    def run(args: argparse.Namespace, **kwargs: Any) -> int:
        calls.append((args.command, args.scenario))
        args.output_dir.mkdir(parents=True)
        json_dump(args.output_dir / "results.json", result)
        return 0

    monkeypatch.setattr(cli, "run_profile", run)
    monkeypatch.setattr(cli, "machine_snapshot", lambda _: ({}, {"commit": "a" * 40}))
    args = cli._parser().parse_args(
        ["fast", "--with-normal", "--output-dir", str(output)]
    )
    status = cli.run_fast_gate(
        args, repo_root=repo, harness_root=repo / "engineering-quality"
    )
    assert calls == [("normal", [])]
    receipt = json.loads((output / "fast-gate.json").read_bytes())
    assert json.loads(Path(receipt["source_result"]).read_bytes()) == result
    assert (status == 0) == receipt["passed"] == (not failure)
    assert bool(receipt["blocking_check_ids"]) == bool(failure)
    output_text = capsys.readouterr().out
    assert ("blocking=" in output_text) == bool(failure)
    assert all(name in output_text for name in receipt["blocking_check_ids"])


def test_candidate_command_records_reviewed_argv_and_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    repo = tmp_path / "repo"
    harness = repo / "engineering-quality"
    harness.mkdir(parents=True)
    observed: dict[str, Any] = {}

    def fake_create(archive: Path, **kwargs: Any) -> tuple[Path, dict[str, Any]]:
        observed.update({"archive": archive, **kwargs})
        receipt_path = harness / "candidate-artifact.json"
        return receipt_path, {
            "immutable_archive": {"sha256": "f" * 64},
            "packaged_e2e_eligible": True,
            "publish_eligible": False,
        }

    monkeypatch.setattr(candidate_artifact, "create_candidate_receipt", fake_create)
    args = argparse.Namespace(
        archive=Path("dist/candidate.zip"),
        version="1.2.3-dev",
        artifact_policy="development",
        build_command="./build_and_package_macos.sh 1.2.3-dev",
        build_env=["VODFORGE_UNSIGNED_REVIEW=1"],
        candidate_root=Path("engineering-quality/candidates"),
    )

    assert cli.run_candidate_gate(args, repo_root=repo, harness_root=harness) == 0
    assert observed["archive"] == (repo / "dist/candidate.zip").resolve()
    assert observed["build_command"] == [
        "./build_and_package_macos.sh",
        "1.2.3-dev",
    ]
    assert observed["build_environment"] == {"VODFORGE_UNSIGNED_REVIEW": "1"}


def test_build_environment_rejects_duplicates_and_malformed_values() -> None:
    with pytest.raises(ValueError, match="KEY=VALUE"):
        cli._build_environment(["missing-separator"])
    with pytest.raises(ValueError, match="duplicate"):
        cli._build_environment(["VODFORGE_PYTHON=a", "VODFORGE_PYTHON=b"])


def test_packaged_parser_separates_direct_bundle_from_candidate() -> None:
    candidate = cli._parser().parse_args(
        ["packaged-e2e", "--candidate", "candidate-artifact.json"]
    )
    direct = cli._parser().parse_args(
        ["packaged-e2e", "--artifact", "dist/VODForge.app"]
    )

    assert candidate.candidate == Path("candidate-artifact.json")
    assert candidate.artifact is None
    assert direct.artifact == Path("dist/VODForge.app")
    assert direct.candidate is None


@pytest.mark.parametrize(
    "args",
    [
        ["fast", "--with-normal"],
        ["normal"],
        ["deep"],
        ["normal", "--scenario", "unit_static.telemetry_backend_suite"],
        ["normal", "--scenario", "unit_static.telemetry_local_contract"],
        ["normal", "--scenario", "unit_static.telemetry_presentation_contract"],
    ],
)
def test_receiver_required_before_starting_integrated_checks(args, monkeypatch, capsys):
    monkeypatch.delenv("VODFORGE_SITE_REPO", raising=False)
    monkeypatch.setattr(cli, "run_profile", lambda *a, **kw: pytest.fail("started"))
    monkeypatch.setattr(cli, "run_fast_gate", lambda *a, **kw: pytest.fail("started"))
    with pytest.raises(SystemExit) as error:
        cli.main(args)
    assert error.value.code == 2
    assert "VODFORGE_SITE_REPO" in capsys.readouterr().err


@pytest.mark.parametrize(
    "args",
    [
        ["fast"],
        ["normal", "--scenario", "unit_static.telemetry_isolation"],
        ["deep", "--scenario", "correctness.local_mp4_real_pipeline"],
    ],
)
def test_desktop_checks_do_not_require_a_receiver(args, monkeypatch):
    monkeypatch.delenv("VODFORGE_SITE_REPO", raising=False)
    monkeypatch.setattr(cli, "run_profile", lambda *a, **kw: 0)
    monkeypatch.setattr(cli, "run_fast_gate", lambda *a, **kw: 0)
    with pytest.raises(SystemExit) as result:
        cli.main(args)
    assert result.value.code == 0


def test_receiver_requires_explicit_absolute_checkout_with_validator(
    tmp_path, monkeypatch
):
    from quality_harness.telemetry_target import receiver_checkout

    site = tmp_path / "receiver"
    (site / "src/lib").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VODFORGE_SITE_REPO", str(site))
    with pytest.raises(ValueError, match="VODFORGE_SITE_REPO"):
        receiver_checkout()
    (site / "src/lib/product-telemetry.ts").touch()
    monkeypatch.setenv("VODFORGE_SITE_REPO", site.name)
    with pytest.raises(ValueError, match="VODFORGE_SITE_REPO"):
        receiver_checkout()
    monkeypatch.setenv("VODFORGE_SITE_REPO", str(site))
    assert receiver_checkout() == site.resolve()
