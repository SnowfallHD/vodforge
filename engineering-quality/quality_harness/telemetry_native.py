"""Bind supplemental native observations to the tested package and preview installation."""

import ast
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path, PureWindowsPath

from .receipt_composition import read_bound
from .source_identity import bound_source_files
from .telemetry_target import PREVIEW_DATABASE_ID, PREVIEW_WORKER


def reviewed_bridge_methods(source, names, expected_digest, *, root=None):
    """Verify the Qt slots covered by a native test, including their decorators."""
    path = "yt_downloader/qt_quick/main.py"
    entry = source["manifest"]["files"].get(path, {})
    if entry.get("kind", "file") != "file":
        return False
    if (
        entry.get("sha256")
        == "0ba4433dab2d788336b8f42ef19dc79a58eda4376394b555e6fba6039614a600"
    ):
        # The complete bridge used for the original signed folder and player trials.
        return True
    try:
        text = bound_source_files(
            root or Path(__file__).resolve().parents[2],
            source["manifest"],
            (path,),
            source.get("commit"),
        )[path]
        (bridge,) = [
            n
            for n in ast.parse(text).body
            if isinstance(n, ast.ClassDef) and n.name == "Bridge"
        ]
    except (OSError, SyntaxError, ValueError):
        return False
    lines = text.splitlines()
    bodies = {}
    for node in bridge.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            if node.name in bodies:
                return False
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
            bodies[node.name] = "\n".join(lines[start : node.end_lineno])
    if bodies.keys() != set(names):
        return False
    serialized = json.dumps(bodies, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(serialized).hexdigest() == expected_digest


def verified_native_cases(data, candidate, proof, cases):
    source = candidate["source"]
    platform = data["platform"]
    if (
        platform == "macos"
        or candidate.get("artifact", {}).get("platform") == "windows"
    ) and proof["archive_sha256"] != candidate["immutable_archive"]["sha256"]:
        return None
    machine = {"windows": "win32", "macos": "darwin"}[platform]
    journey = data["packaged_e2e"]
    binding = journey["candidate_binding"]
    snapshot = data["update"]["after"]
    exe = journey["artifact_receipt"]["executable_sha256"]
    version = binding["candidate_version"]
    if not (
        binding["verified"] is True
        and binding["artifact_policy"] == "release"
        and proof["source_commit"]
        == source["commit"]
        == binding["source_commit"]
        == data["source_commit"]
        and proof["archive_sha256"] == binding["archive_sha256"]
        and proof["candidate"]["sha256"]
        == binding["receipt_sha256"]
        == journey["candidate_receipt_ref"]["sha256"]
        and proof["source_manifest_sha256"]
        == binding["source_manifest_sha256"]
        == source["manifest_sha256"]
        and proof["platform"] == platform
        and proof["install_id"] == snapshot["install_id"]
        and snapshot["database_id"] == PREVIEW_DATABASE_ID
        and snapshot["worker"] == PREVIEW_WORKER
        and snapshot["clients"] == 1
        and snapshot["rows_written"] == 0
        and journey["launches"]
        and all(
            x["verified"] is True and x["executable_sha256"] == exe
            for x in journey["launches"]
        )
    ):
        return None
    package = read_bound(proof["candidate"])
    if not (
        package["publish_eligible"] is True
        and package["verification"]["verified"] is True
        and package["artifact"]["signature_state"]
        == {"windows": "authenticode", "macos": "developer_id"}[platform]
        and package["source"]["commit"] == source["commit"]
        and package["source"]["manifest_sha256"] == source["manifest_sha256"]
        and package["artifact"]["executable_sha256"] == exe
        and package["candidate_id"] == binding["candidate_id"]
        and package["candidate_version"] == version
        and package["immutable_archive"]["sha256"] == binding["archive_sha256"]
    ):
        return None
    current = [
        r
        for r in snapshot["events"]
        if r.get("app_version") == version and r.get("platform") == platform
    ]
    checks = {}
    coverage = {}
    for case in cases:
        native = read_bound(proof[case]["native"])
        launch = read_bound(proof[case]["attestation"])
        start, end = (
            datetime.fromisoformat(native[key]) for key in ("started_at", "ended_at")
        )
        nonce = launch["session_nonce"]
        if not (
            native["passed"] is True
            and native["exit_code"] == 0
            and native["machine"] == machine
            and native["source"] == source["commit"]
            and native["executable_sha256"] == exe
            and native["install_id"] == snapshot["install_id"]
            and native["four_saved_hashes_preserved"] is True
            and native["consent_retained"] is True
            and native["pid"] == launch["pid"]
            and native["pid"] > 0
            and launch["renderer"] == "qt"
            and launch["app_version"] == version
            and launch["telemetry_preview"] is True
            and launch["telemetry_production"] is False
            and re.fullmatch("[0-9a-f]{32}", nonce)
            and native["fixture_id"] == "vfQ" + nonce[:8]
            and PureWindowsPath(native["attestation"]).name
            == "vodforge-e2e-attestation-" + nonce + ".json"
            and start
            <= datetime.fromisoformat(launch["recorded_at"])
            <= end
            <= datetime.fromisoformat(snapshot["read_at"])
        ):
            return None
        checks[case] = native
        coverage[case] = [
            r
            for r in current
            if r["event_name"] == "feature_used"
            and start <= datetime.fromisoformat(r["occurred_at"]) <= end
        ]
    return current, checks, coverage
