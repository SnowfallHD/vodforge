"""Release checks for the app's own update and Repair paths.

People get every new version through the updater. If it breaks, the only way
forward is the website, and most people never go there, so a release is not
eligible until a signed older build has updated to the candidate through the
app on every shipping machine: Apple silicon, Intel and Windows.

Each machine needs two passing update journeys (runners/update_journey.py):

- install_on_quit: the automatic download installs when the app quits.
- repair: the first download fails; the app must show "Update needs attention"
  by itself and Repair VODForge must install the candidate and reopen it.

On a Mac both must run with the developer tools unavailable to the app
(the journey's default), as on most people's Macs. Before 0.2.9 the updater
ran Apple's stapler, which only exists with Xcode installed, and every QA Mac
had Xcode, so updates passed in QA and failed for the people who mattered.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

FORMAT = "vodforge-update-journey/v2"
SCENARIOS = ("install_on_quit", "repair")
MACHINES = (
    ("darwin", "arm64", "Apple silicon Mac"),
    ("darwin", "x86_64", "Intel Mac"),
    ("win32", None, "Windows PC"),
)


def _version(value: Any) -> tuple[int, ...] | None:
    if not isinstance(value, str) or re.fullmatch(r"\d+\.\d+\.\d+", value) is None:
        return None
    return tuple(int(part) for part in value.split("."))


def _arch(machine: Mapping[str, Any]) -> str:
    arch = str(machine.get("arch") or "").lower()
    return {"aarch64": "arm64", "amd64": "x86_64", "x64": "x86_64"}.get(arch, arch)


def journey_errors(
    result: Mapping[str, Any], *, candidate_version: str | None
) -> list[str]:
    """What keeps one update journey result from counting for a release."""
    errors = []
    if result.get("format") != FORMAT:
        errors.append(f"format is {result.get('format')!r}, not {FORMAT!r}")
    if result.get("passed") is not True:
        failed = [
            str(step.get("name"))
            for step in result.get("steps", [])
            if isinstance(step, Mapping) and step.get("passed") is not True
        ]
        errors.append(f"journey did not pass (failed steps: {failed or 'unknown'})")
    if result.get("candidate_version") != candidate_version:
        errors.append(
            f"tested {result.get('candidate_version')!r}, "
            f"release candidate is {candidate_version!r}"
        )
    baseline = _version(result.get("baseline_version"))
    target = _version(result.get("candidate_version"))
    if baseline is None or target is None or not baseline < target:
        errors.append(
            "baseline must be an older signed build "
            f"({result.get('baseline_version')!r} -> {result.get('candidate_version')!r})"
        )
    machine = result.get("machine")
    machine = machine if isinstance(machine, Mapping) else {}
    if machine.get("platform") == "darwin" and (
        result.get("developer_tools_available") is not False
    ):
        errors.append(
            "a Mac journey must run without developer tools "
            "(most people's Macs have no Xcode)"
        )
    if result.get("telemetry_target") != "preview":
        errors.append("telemetry must go to the preview service")
    return errors


def _observed_repair_handoff(
    events, attempt, platform, source, prior, version, completed
):
    """Find the usage event immediately following this helper's install operation."""
    expected = {
        "update_attempt": attempt,
        "update_from": prior,
        "update_target": version,
        "update_stage": "handoff",
        "update_trigger": "repair",
        "update_blocker": "none",
        "build_revision": source,
    }
    if not all(row.get("occurred_at") for row in events):
        return False
    timeline = sorted(
        events, key=lambda row: datetime.fromisoformat(row["occurred_at"])
    )
    pairs = []
    for operation, usage in pairwise(timeline):
        if (operation["feature"], operation["action"]) != (
            "updater_operation",
            "handoff",
        ):
            continue
        fields = json.loads(operation["dimensions"])
        if not isinstance(fields, dict) or any(
            fields.get(k) != v for k, v in expected.items()
        ):
            continue
        if (usage["feature"], usage["action"]) != ("updater", "handoff"):
            continue
        sent, used = (
            datetime.fromisoformat(row["occurred_at"]) for row in (operation, usage)
        )
        if (
            all(
                row["event_name"] == "feature_used"
                and row["app_version"] == prior
                and row["platform"] == platform
                for row in (operation, usage)
            )
            and json.loads(usage["dimensions"]) == {}
            and sent.utcoffset() is not None
            and used.utcoffset() is not None
            and sent <= used <= sent + timedelta(seconds=1)
            and used < completed
        ):
            pairs.append(usage["event_id"])
    return len(pairs) == 1


def repair_completion_actions(
    evidence: Mapping[str, Mapping[str, str]],
    packaged: Mapping[str, Any],
    platform: str,
    source: str,
) -> set[tuple[str, str]]:
    """Match the candidate outcomes and any observed handoff for this exact Repair."""
    from .receipt_composition import read_bound
    from .telemetry_target import PREVIEW_DATABASE_ID, PREVIEW_WORKER

    result = read_bound(evidence["journey"])
    helper = read_bound(evidence["helper"])
    snapshot = read_bound(evidence["snapshot"])
    binding = packaged["candidate_binding"]
    version = binding["candidate_version"]
    # The Windows helper writes the digest from PowerShell's Get-FileHash.
    executable = str(helper["executable_sha256"]).lower()
    if (
        binding["verified"] is not True
        or binding["artifact_policy"] != "release"
        or binding["source_commit"] != source
        or not re.fullmatch(r"[0-9a-f]{64}", executable)
        or packaged["artifact_receipt"]["executable_sha256"] != executable
        or not packaged["launches"]
        or any(
            launch["verified"] is not True or launch["executable_sha256"] != executable
            for launch in packaged["launches"]
        )
    ):
        raise ValueError("Repair must have installed the exact packaged executable")

    if (
        journey_errors(result, candidate_version=version)
        or result["scenario"] != "repair"
        or result["machine"]["platform"]
        != {"macos": "darwin", "windows": "win32"}[platform]
        or [s["step"] for s in result["steps"]]
        != [
            "repair_after_failed_download",
            "candidate_reopen",
            "update_window_on_launch",
        ]
        or any(s["passed"] is not True for s in result["steps"])
        or result["steps"][1]["version"] != version
    ):
        raise ValueError("Missing native Repair and subsequent candidate reopen")
    repair = result["steps"][0]
    name = Path(evidence["helper"]["path"]).name
    match = re.fullmatch(r"handoff-([0-9a-f]{32})\.json", name)
    if (
        match is None
        or repair["installed"] is not True
        or repair["reopened_by_repair"] is not True
        or helper["repair"] is not True
        or helper["telemetry_permitted"] is not True
        or helper["status"] != "relaunched"
        or helper["stage"] != "relaunching"
        or helper.get("installed_version", version) != version
        or [
            r["file"]
            for r in repair["receipts"]
            if r["status"] == "relaunched"
            and r["telemetry_permitted"] is True
            and r["error"] is None
        ]
        != [name]
    ):
        raise ValueError("Signed Repair result and original helper disagree")

    install = str(uuid.UUID(result["installation_id"]))
    prior = result["baseline_version"]
    (installation,) = snapshot["installations"]
    transitions = [
        (row["platform"], row["from_version"], row["to_version"])
        for row in snapshot["events"]
        if row["event_name"] == "client_update"
    ]
    if (
        snapshot["database_id"] != PREVIEW_DATABASE_ID
        or snapshot["worker"] != PREVIEW_WORKER
        or snapshot["rows_written"] != 0
        or snapshot["clients"] != 1
        or snapshot["install_id"] != install
        or installation["install_id"] != install
        or installation["platform"] != platform
        or installation["first_app_version"] != prior
        or installation["current_app_version"] != version
        or transitions != [(platform, prior, version)]
    ):
        raise ValueError("Repair requires its own scoped preview upgrade readback")

    token = match.group(1)
    dimensions = {
        "update_attempt": str(uuid.UUID(token)),
        "update_stage": helper["stage"],
    }
    events = snapshot["events"]
    if len({row["event_id"] for row in events}) != len(events):
        raise ValueError("Duplicate event IDs in the Repair installation")
    suffixes = {"relaunched": "relaunched", "repair_completed": "repair"}
    matched = []
    for row in events:
        action = row["action"]
        if row["feature"] != "updater" or action not in suffixes:
            continue
        fields = json.loads(row["dimensions"])
        if not isinstance(fields, dict):
            raise TypeError("Invalid Repair event dimensions")
        if fields.get("update_attempt") != dimensions["update_attempt"]:
            continue
        identity = f"vodforge:product:{install}:feature_used:{token}:{suffixes[action]}"
        if (
            row["event_id"] != str(uuid.uuid5(uuid.NAMESPACE_URL, identity))
            or row["platform"] != platform
            or row["app_version"] != version
            or row["event_name"] != "feature_used"
            or fields != dimensions
        ):
            raise ValueError("Preview event disagrees with its native Repair handoff")
        matched.append(row)
    if sorted(row["action"] for row in matched) != sorted(suffixes):
        raise ValueError("Expected exactly one candidate event per Repair outcome")
    actions = {("updater", row["action"]) for row in matched}
    if all(row.get("occurred_at") for row in matched) and _observed_repair_handoff(
        events,
        dimensions["update_attempt"],
        platform,
        source,
        prior,
        version,
        min(datetime.fromisoformat(row["occurred_at"]) for row in matched),
    ):
        actions.add(("updater", "handoff"))
    return actions


def release_checks(
    results: Sequence[Mapping[str, Any]], candidate: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """One required check per machine and scenario."""
    from .release_gate import _check

    candidate_version = candidate.get("candidate_version")
    checks = []
    for platform, arch, label in MACHINES:
        for scenario in SCENARIOS:
            matching = []
            for result in results:
                machine = result.get("machine")
                machine = machine if isinstance(machine, Mapping) else {}
                if (
                    machine.get("platform") == platform
                    and (arch is None or _arch(machine) == arch)
                    and result.get("scenario") == scenario
                ):
                    matching.append(result)
            evidence: list[str] = []
            if not matching:
                evidence.append(f"No {scenario} update journey from a {label}")
            else:
                # The latest attempt counts; earlier failures stay on record.
                evidence.extend(
                    journey_errors(matching[-1], candidate_version=candidate_version)
                )
            passed = not evidence
            checks.append(
                _check(
                    f"updates.{platform}.{arch or 'any'}.{scenario}",
                    label=f"{label}: update {scenario.replace('_', ' ')}",
                    status="passed" if passed else "failed",
                    required=True,
                    evidence=evidence
                    or [
                        (
                            f"{matching[-1].get('baseline_version')} -> "
                            f"{matching[-1].get('candidate_version')} passed"
                        )
                    ],
                )
            )
    return checks
