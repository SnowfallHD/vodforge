import copy
import hashlib
import json

import pytest
from quality_harness.receipt_composition import (
    QA_WORKFLOW_HASHES,
    compose_profile,
    verify_composition,
)


def manifest(files):
    data = {"format": "vodforge-source-files-v1", "files": files}
    return {
        **data,
        "sha256": hashlib.sha256(
            json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
    }


@pytest.fixture
def evidence(tmp_path):
    files = {
        k: {"kind": "file", "sha256": "a" * 64}
        for k in [
            "yt_downloader/main.py",
            "requirements.txt",
            "VODForge.spec",
            ".github/workflows/build.yml",
            "engineering-quality/quality_harness/release_gate.py",
            "tests/test_main.py",
        ]
    }
    target = manifest(files)
    candidate = {
        "candidate_id": "frozen-1",
        "source": {
            "commit": "a" * 40,
            "manifest": target,
            "manifest_sha256": target["sha256"],
        },
    }
    actual = copy.deepcopy(files)
    actual["engineering-quality/quality_harness/release_gate.py"]["sha256"] = "b" * 64
    observed = manifest(actual)
    original = {
        "schema_version": "1.0.0",
        "repository": {
            "commit": "b" * 40,
            "source_manifest": observed,
            "source_manifest_sha256": observed["sha256"],
            "source_manifest_after_sha256": observed["sha256"],
            "source_manifest_unchanged": True,
        },
        "scenarios": [
            {"id": "example", "status": "passed", "evidence_tier": "unit_static"}
        ],
        "findings": [],
    }
    path = tmp_path / "original.json"

    def save():
        path.write_text(json.dumps(original))
        return {
            "result": {
                "path": str(path),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            },
            "scenario_ids": ["example"],
        }

    return candidate, original, save


@pytest.mark.parametrize(
    "problem",
    [
        "",
        "candidate",
        "different",
        "wrong_sha",
        "dirty",
        "machine",
        "tools",
        "static",
        "missing_cases",
        "duplicate_static",
        "source_changed",
        "source_removed",
        "extra_suite",
        "fresh_changed",
        "raw_changed",
        "fresh_missing",
        "different_ui",
    ],
)
def test_reuse_keeps_one_exact_static_input_and_every_fresh_case(
    evidence, tmp_path, monkeypatch, problem
):
    from pathlib import Path

    from quality_harness import candidate_artifact
    from quality_harness.aggregate_observation import save as record
    from quality_harness.receipt_composition import (
        STATIC_SUITE,
        link_deep_static,
        reusable_static,
    )
    from quality_harness.release_gate import FAST_REQUIRED_COMMANDS
    from test_aggregate_interaction import build

    candidate, original, save = evidence
    candidate_ref = record(tmp_path / "candidate.json", candidate)
    monkeypatch.setattr(
        candidate_artifact, "load_and_verify_candidate", lambda path: candidate
    )
    e2e = tmp_path / "e2e.json"
    record(
        e2e,
        {
            "candidate_receipt_ref": candidate_ref,
            "candidate_binding": {
                "verified": True,
                "candidate_id": "other"
                if problem == "candidate"
                else candidate["candidate_id"],
            },
        },
    )
    original["repository"].update(root=str(tmp_path), status_porcelain=[])
    original.update(
        profile="normal",
        ui="qt",
        tool_versions={"pytest": "1"},
        machine={
            "platform": "Windows",
            "system": "Windows",
            "release": "11",
            "python": "3.13",
            "machine": "AMD64",
            "processor": "AMD64",
            "cpu_count_logical": 8,
            "disk_total_bytes": 1_000_000,
        },
    )
    fresh = copy.deepcopy(original)
    fresh.update(profile="deep")
    commands = {
        key: {"returncode": 0, "timed_out": False} for key in FAST_REQUIRED_COMMANDS
    }
    root, raw = build(tmp_path, STATIC_SUITE)
    observation = record(root / "raw.json", raw)
    original["scenarios"] = [
        {
            "id": STATIC_SUITE,
            "status": "passed",
            "evidence_tier": "unit_static",
            "raw_result": observation["path"],
            "raw_result_sha256": observation["sha256"],
            "interaction_coverage": {"status": "passed"},
            "metrics": {
                "command_failures": [],
                "commands": commands,
                "ruff_complexity_finding_count": 0,
            },
        },
        {"id": "unit_static.bounded_mutation_history", "status": "passed"},
        {"id": "unit_static.telemetry_isolation", "status": "passed"},
    ]
    if problem == "static":
        commands["pytest"]["timed_out"] = True
    if problem == "different":
        original["repository"]["commit"] = "f" * 40
    if problem == "wrong_sha":
        original["repository"]["source_manifest_sha256"] = "f" * 64
    if problem == "dirty":
        original["repository"]["status_porcelain"] = [" M tests/test_main.py"]
    if problem == "machine":
        original["machine"]["processor"] = "arm64"
    if problem == "tools":
        original["tool_versions"]["pytest"] = "2"
    if problem == "different_ui":
        original["ui"] = "other"
    earlier = Path(save()["result"]["path"])

    def reuse():
        return reusable_static(
            earlier,
            e2e,
            repository=fresh["repository"],
            machine=fresh["machine"],
            tools=fresh["tool_versions"],
            ui=fresh["ui"],
        )

    if problem == "missing_cases":
        Path(raw["junit"]["pytest_harness"]["path"]).unlink()
    if problem == "duplicate_static":
        original["scenarios"].append(original["scenarios"][0])
        save()
    if problem in (
        "candidate",
        "different",
        "wrong_sha",
        "dirty",
        "machine",
        "tools",
        "static",
        "missing_cases",
        "duplicate_static",
        "different_ui",
    ):
        with pytest.raises(ValueError):
            reuse()
        return
    checked, selection = reuse()
    if problem == "source_changed":
        earlier.write_text("{}")
    if problem == "source_removed":
        earlier.unlink()
    if problem == "extra_suite":
        fresh["scenarios"].append(original["scenarios"][0])
    if problem == "fresh_missing":
        fresh["scenarios"] = []
    remaining = tmp_path / "remaining.json"
    record(remaining, fresh)
    if problem in ("source_changed", "source_removed", "extra_suite", "fresh_missing"):
        with pytest.raises(ValueError):
            link_deep_static(checked, selection, remaining)
        return
    linked = link_deep_static(checked, selection, remaining)
    assert sorted(s["id"] for s in linked["scenarios"]) == ["example", STATIC_SUITE]
    assert verify_composition(linked, candidate)
    if problem:
        (remaining if problem == "fresh_changed" else earlier).write_text("{}")
        assert not verify_composition(linked, candidate)


def test_qualification_only_change_keeps_original_commit_and_exact_scenario(evidence):
    candidate, original, save = evidence
    before = copy.deepcopy(original)
    result = compose_profile(candidate, "normal", [save()])
    assert verify_composition(result, candidate)
    assert original == before
    assert result["repository"]["commit"] is None
    assert result["repository"]["qualification_source_commits"] == ["b" * 40]
    assert result["scenarios"] == original["scenarios"]


def test_combined_findings_and_counts_describe_each_selected_run(evidence, tmp_path):
    candidate, first, save = evidence
    first["scenarios"].append(
        {"id": "retry", "status": "failed", "evidence_tier": "unit_static"}
    )
    keep = {"id": "current-finding", "scenario_id": "example"}
    retired = {"id": "previous-failure", "scenario_id": "retry"}
    first["findings"] = [keep, retired]
    initial = save()

    rerun = copy.deepcopy(first)
    rerun["scenarios"][1]["status"] = "passed"
    observed = {"id": "info-from-rerun", "scenario_id": "retry"}
    rerun["findings"] = [observed]
    path = tmp_path / "confirmed-rerun.json"
    path.write_bytes(json.dumps(rerun).encode())
    replaced = {
        "result": {
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        },
        "scenario_ids": ["retry"],
    }
    result = compose_profile(candidate, "normal", [initial, replaced])
    assert verify_composition(result, candidate)
    assert result["findings"] == [keep, observed]
    assert result["summary"]["scenarios"] == result["summary"]["passed"] == 2
    assert result["summary"]["failed"] == 0
    assert result["summary"]["by_evidence_tier"]["unit_static"]["passed"] == 2
    assert not verify_composition(
        {**result, "summary": {**result["summary"], "passed": 0}}, candidate
    )
    assert not verify_composition({**result, "aggregate_metrics": {}}, candidate)
    assert (
        first["findings"] == [keep, retired]
        and first["scenarios"][1]["status"] == "failed"
    )
    assert not verify_composition({**result, "findings": [observed]}, candidate)
    assert not verify_composition(
        {**result, "findings": [keep, retired, observed]}, candidate
    )
    historical = {
        **result,
        "summary": {"scenarios": 2},
        "findings": [keep, retired, observed],
    }
    del historical["aggregate_metrics"]
    assert verify_composition(historical, candidate)
    assert not verify_composition(
        {**historical, "findings": [retired, observed]}, candidate
    )


@pytest.mark.parametrize(
    "owner",
    [
        "yt_downloader/main.py",
        "requirements.txt",
        "VODForge.spec",
        ".github/workflows/build.yml",
        "new-runtime.json",
        "THIRD_PARTY_NOTICES.md",
        "assets/brand/credits.md",
    ],
)
def test_any_runtime_or_build_input_change_refuses_adoption(evidence, owner):
    candidate, original, save = evidence
    files = original["repository"]["source_manifest"]["files"]
    files[owner] = {"kind": "file", "sha256": "c" * 64}
    observed = manifest(files)
    original["repository"].update(
        source_manifest=observed,
        source_manifest_sha256=observed["sha256"],
        source_manifest_after_sha256=observed["sha256"],
    )
    with pytest.raises(ValueError, match="differs"):
        compose_profile(candidate, "normal", [save()])


@pytest.mark.parametrize(
    "field",
    [
        "source_manifest_sha256",
        "source_manifest_after_sha256",
        "source_manifest_unchanged",
        "commit",
    ],
)
def test_missing_source_observation_refuses(evidence, field):
    candidate, original, save = evidence
    del original["repository"][field]
    with pytest.raises(ValueError):
        compose_profile(candidate, "normal", [save()])


@pytest.mark.parametrize(
    "control",
    [
        "candidate",
        "manifest",
        "scenario_status",
        "scenario_missing",
        "source_identity",
        "profile",
        "duplicate",
        "changed_original",
        "missing_original",
    ],
)
def test_linked_receipt_cannot_be_promoted_or_substituted(evidence, control):
    candidate, _original, save = evidence
    member = save()
    result = compose_profile(candidate, "normal", [member])
    if control == "candidate":
        result["source_binding"]["candidate_id"] = "foreign"
    elif control == "manifest":
        result["source_binding"]["candidate_source_sha256"] = "0" * 64
    elif control == "scenario_status":
        result["scenarios"][0]["status"] = "failed"
    elif control == "scenario_missing":
        result["scenarios"] = []
    elif control == "source_identity":
        result["repository"]["commit"] = candidate["source"]["commit"]
    elif control == "profile":
        result["profile"] = "deep"
    elif control == "duplicate":
        result["source_binding"]["constituents"].append(member)
    elif control == "changed_original":
        from pathlib import Path

        Path(member["result"]["path"]).write_text("{}")
    elif control == "missing_original":
        from pathlib import Path

        Path(member["result"]["path"]).unlink()
    assert not verify_composition(result, candidate)


def test_original_failure_is_preserved_and_not_inferred_as_passed(evidence):
    candidate, original, save = evidence
    original["scenarios"][0]["status"] = "failed"
    result = compose_profile(candidate, "normal", [save()])
    assert verify_composition(result, candidate)
    assert result["scenarios"][0]["status"] == "failed"


@pytest.mark.parametrize(
    "control",
    ["candidate_id", "candidate_manifest", "source_manifest", "source_commit"],
)
def test_missing_or_malformed_identity_refuses_composition(evidence, control):
    candidate, original, save = evidence
    if control == "candidate_id":
        candidate["candidate_id"] = None
    elif control == "candidate_manifest":
        candidate["source"]["manifest_sha256"] = "0" * 64
    elif control == "source_manifest":
        original["repository"]["source_manifest"] = None
    elif control == "source_commit":
        original["repository"]["commit"] = "z" * 40
    with pytest.raises(ValueError):
        compose_profile(candidate, "normal", [save()])


@pytest.mark.parametrize(
    ("owner", "reviewed_hash"),
    [
        (name, digest)
        for name, digests in QA_WORKFLOW_HASHES.items()
        for digest in sorted(digests)
    ],
)
@pytest.mark.parametrize("control", ["reviewed", "changed", "symlink", "missing"])
def test_dispatch_only_workflows_require_exact_reviewed_bytes(
    evidence, owner, reviewed_hash, control
):

    candidate, original, save = evidence
    files = original["repository"]["source_manifest"]["files"]
    entry = {"kind": "file", "sha256": reviewed_hash}
    if control == "changed":
        entry["sha256"] = "c" * 64
    elif control == "symlink":
        entry["kind"] = "symlink"
    elif control == "missing":
        entry = {"kind": "missing"}
    files[owner] = entry
    observed = manifest(files)
    original["repository"].update(
        source_manifest=observed,
        source_manifest_sha256=observed["sha256"],
        source_manifest_after_sha256=observed["sha256"],
    )
    if control == "reviewed":
        assert verify_composition(
            compose_profile(candidate, "normal", [save()]), candidate
        )
    else:
        with pytest.raises(ValueError):
            compose_profile(candidate, "normal", [save()])
