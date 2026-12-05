"""A release can't pass the gate unless the app updated itself everywhere."""

from __future__ import annotations

import copy
import json
import uuid

import pytest
from quality_harness.aggregate_observation import ref
from quality_harness.telemetry_target import PREVIEW_DATABASE_ID, PREVIEW_WORKER
from quality_harness.update_release import (
    MACHINES,
    SCENARIOS,
    release_checks,
    repair_completion_actions,
)

CANDIDATE = {"candidate_version": "0.2.9"}


def journey(platform: str, arch: str, scenario: str, **changes):
    result = {
        "format": "vodforge-update-journey/v2",
        "passed": True,
        "scenario": scenario,
        "machine": {"platform": platform, "arch": arch},
        "baseline_version": "0.2.8",
        "candidate_version": "0.2.9",
        "developer_tools_available": False,
        "telemetry_target": "preview",
        "steps": [{"name": "candidate_reopen", "passed": True}],
    }
    result.update(changes)
    return result


def complete():
    arches = {"arm64": "arm64", "x86_64": "x86_64", None: "AMD64"}
    return [
        journey(platform, arches[arch], scenario)
        for platform, arch, _label in MACHINES
        for scenario in SCENARIOS
    ]


def failed(checks):
    return {check["id"] for check in checks if check["status"] != "passed"}


@pytest.fixture
def repair_inputs(tmp_path):
    source, exe = "a" * 40, "b" * 64
    install, token = str(uuid.uuid4()), uuid.uuid4().hex
    helper_name = f"handoff-{token}.json"
    helper = {
        "status": "relaunched",
        "stage": "relaunching",
        "repair": True,
        "telemetry_permitted": True,
        "executable_sha256": exe.upper(),
    }
    original = {
        "file": helper_name,
        "status": "relaunched",
        "telemetry_permitted": True,
        "error": None,
    }
    result = journey("win32", "AMD64", "repair", installation_id=install)
    result["steps"] = [
        {
            "step": "repair_after_failed_download",
            "passed": True,
            "installed": True,
            "reopened_by_repair": True,
            "receipts": [original],
        },
        {
            "step": "candidate_reopen",
            "passed": True,
            "version": result["candidate_version"],
        },
        {"step": "update_window_on_launch", "passed": True},
    ]
    old, version = result["baseline_version"], result["candidate_version"]
    snapshot = {
        "database_id": PREVIEW_DATABASE_ID,
        "worker": PREVIEW_WORKER,
        "rows_written": 0,
        "clients": 1,
        "install_id": install,
        "installations": [
            {
                "install_id": install,
                "first_app_version": old,
                "current_app_version": version,
                "platform": "windows",
            }
        ],
        "events": [
            {
                "event_id": str(uuid.uuid4()),
                "event_name": "client_update",
                "feature": None,
                "action": None,
                "platform": "windows",
                "from_version": old,
                "to_version": version,
            }
        ],
    }
    for action, suffix in (
        ("relaunched", "relaunched"),
        ("repair_completed", "repair"),
    ):
        identity = f"vodforge:product:{install}:feature_used:{token}:{suffix}"
        snapshot["events"].append(
            {
                "event_id": str(uuid.uuid5(uuid.NAMESPACE_URL, identity)),
                "event_name": "feature_used",
                "feature": "updater",
                "action": action,
                "platform": "windows",
                "app_version": version,
                "dimensions": json.dumps(
                    {
                        "update_stage": "relaunching",
                        "update_attempt": str(uuid.UUID(token)),
                    }
                ),
            }
        )
    packaged = {
        "candidate_binding": {
            "verified": True,
            "artifact_policy": "release",
            "source_commit": source,
            "candidate_version": version,
        },
        "artifact_receipt": {"executable_sha256": exe},
        "launches": [{"verified": True, "executable_sha256": exe}],
    }

    def files():
        inputs = {}
        for key, name, value in (
            ("journey", "update-result.json", result),
            ("helper", helper_name, helper),
            ("snapshot", "preview.json", snapshot),
        ):
            path = tmp_path / name
            path.write_text(json.dumps(value))
            inputs[key] = ref(path)
        return inputs

    return packaged, source, result, helper, snapshot, files


def test_repair_counts_only_the_two_helper_outcomes(repair_inputs):
    packaged, source, _, _, _, files = repair_inputs
    inputs = files()
    assert repair_completion_actions(inputs, packaged, "windows", source) == {
        ("updater", "relaunched"),
        ("updater", "repair_completed"),
    }
    inputs["helper"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="changed"):
        repair_completion_actions(inputs, packaged, "windows", source)


@pytest.mark.parametrize(
    ("change", "observed"),
    [
        (None, True),
        ("attempt", False),
        ("platform", False),
        ("delay", False),
        ("interleaved", False),
        ("duplicate", False),
        ("revision", False),
        ("version", False),
    ],
)
def test_usage_handoff_belongs_to_the_verified_repair(repair_inputs, change, observed):
    packaged, source, result, _, snapshot, files = repair_inputs
    events = snapshot["events"]
    for row in events:
        row["occurred_at"] = "2026-01-01T00:01:00+00:00"
    attempt = json.loads(events[-1]["dimensions"])["update_attempt"]
    prior = result["baseline_version"]
    fields = {
        "update_attempt": str(uuid.uuid4()) if change == "attempt" else attempt,
        "update_from": prior,
        "update_target": result["candidate_version"],
        "update_stage": "handoff",
        "update_trigger": "repair",
        "update_blocker": "none",
        "build_revision": "0" * 40 if change == "revision" else source,
    }
    operation = {
        "feature": "updater_operation",
        "action": "handoff",
        "event_name": "feature_used",
        "event_id": str(uuid.uuid4()),
        "platform": "windows",
        "app_version": prior,
        "dimensions": json.dumps(fields),
        "occurred_at": "2026-01-01T00:00:00+00:00",
    }
    usage = {
        **operation,
        "feature": "updater",
        "event_id": str(uuid.uuid4()),
        "dimensions": "{}",
        "occurred_at": "2026-01-01T00:00:00.020+00:00",
    }
    if change == "platform":
        usage["platform"] = "macos"
    if change == "version":
        usage["app_version"] = result["candidate_version"]
    if change == "delay":
        usage["occurred_at"] = "2026-01-01T00:00:10+00:00"
    if change == "interleaved":
        events.append(
            {
                **usage,
                "action": "other",
                "event_id": str(uuid.uuid4()),
                "occurred_at": "2026-01-01T00:00:00.010+00:00",
            }
        )
    if change == "duplicate":
        for seconds, row in (("01", operation), ("01.020", usage)):
            events.append(
                {
                    **row,
                    "event_id": str(uuid.uuid4()),
                    "occurred_at": f"2026-01-01T00:00:{seconds}+00:00",
                }
            )
    events.extend([operation, usage])
    actions = repair_completion_actions(files(), packaged, "windows", source)
    assert (("updater", "handoff") in actions) is observed
    assert {("updater", "relaunched"), ("updater", "repair_completed")} <= actions


@pytest.mark.parametrize(
    ("document", "path", "value"),
    [
        ("helper", ["executable_sha256"], "c" * 64),
        ("packaged", ["candidate_binding", "source_commit"], "d" * 40),
        ("packaged", ["launches", 0, "verified"], False),
        (
            "result",
            ["steps", 0, "receipts", 0, "file"],
            "handoff-" + "c" * 32 + ".json",
        ),
        ("helper", ["repair"], False),
        ("helper", ["telemetry_permitted"], False),
        ("result", ["installation_id"], str(uuid.UUID(int=1))),
        ("snapshot", ["events", -1, "platform"], "macos"),
        ("snapshot", ["database_id"], str(uuid.UUID(int=2))),
        ("snapshot", ["events", 0, "from_version"], "0.0.1"),
        ("result", ["steps", 0, "reopened_by_repair"], False),
        ("snapshot", ["events", -1, "event_id"], str(uuid.UUID(int=3))),
        ("snapshot", ["events", -1, "dimensions"], "{}"),
    ],
)
def test_unrelated_repair_cannot_supply_candidate_actions(
    repair_inputs, document, path, value
):
    packaged, source, result, helper, snapshot, files = repair_inputs
    field = {
        "packaged": packaged,
        "result": result,
        "helper": helper,
        "snapshot": snapshot,
    }[document]
    for key in path[:-1]:
        field = field[key]
    field[path[-1]] = value
    with pytest.raises(ValueError):
        repair_completion_actions(files(), packaged, "windows", source)


@pytest.mark.parametrize("change", ["missing", "duplicate_id", "duplicate_outcome"])
def test_repair_requires_exactly_one_delivery_of_each_outcome(repair_inputs, change):
    packaged, source, _, _, snapshot, files = repair_inputs
    last = snapshot["events"][-1]
    if change == "missing":
        snapshot["events"].pop()
    elif change == "duplicate_id":
        snapshot["events"].append(last)
    else:
        snapshot["events"].append({**last, "event_id": str(uuid.uuid4())})
    with pytest.raises(ValueError):
        repair_completion_actions(files(), packaged, "windows", source)


def test_all_six_journeys_pass_the_gate():
    checks = release_checks(complete(), CANDIDATE)
    assert len(checks) == 6 and not failed(checks)


def test_missing_repair_on_any_machine_blocks_release():
    for index in range(6):
        results = complete()
        missing = results.pop(index)
        assert len(failed(release_checks(results, CANDIDATE))) == 1, missing


def test_a_mac_with_developer_tools_does_not_count():
    """Every QA Mac had Xcode; that is how the 0.2.8 Mac updater shipped broken."""
    results = complete()
    results[0]["developer_tools_available"] = True
    assert failed(release_checks(results, CANDIDATE)) == {
        "updates.darwin.arm64.install_on_quit"
    }


@pytest.mark.parametrize(
    "change",
    [
        {"passed": False},
        {"candidate_version": "0.2.8"},
        {"baseline_version": "0.2.9"},
        {"baseline_version": "0.2.10"},
        {"telemetry_target": "production"},
        {"format": "vodforge-update-journey/v1"},
    ],
)
def test_a_journey_that_proves_less_is_refused(change):
    results = complete()
    results[-1] = {**copy.deepcopy(results[-1]), **change}
    assert failed(release_checks(results, CANDIDATE)) == {"updates.win32.any.repair"}


def test_the_latest_attempt_counts():
    results = complete()
    results.insert(0, journey("win32", "AMD64", "repair", passed=False))
    assert not failed(release_checks(results, CANDIDATE))
