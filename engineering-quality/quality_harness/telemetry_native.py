"""Bind supplemental native observations to the tested package and preview installation."""

import ast
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path, PureWindowsPath
from struct import unpack

from .receipt_composition import read_bound
from .source_identity import bound_source_files
from .telemetry_target import PREVIEW_DATABASE_ID, PREVIEW_WORKER
from .util import sha256_file


def reviewed_qt_methods(source, names, expected_digest, *, root=None, runtime=False):
    """Verify the Qt slots covered by a native test, including their decorators."""
    owner = "DownloadRuntime" if runtime else "Bridge"
    path = "yt_downloader/qt_quick/" + ("runtime.py" if runtime else "main.py")
    try:
        text = bound_source_files(
            root or Path(__file__).resolve().parents[2],
            source["manifest"],
            (path,),
            source.get("commit"),
        )[path]
        (owner_class,) = [
            n
            for n in ast.parse(text).body
            if isinstance(n, ast.ClassDef) and n.name == owner
        ]
    except (OSError, SyntaxError, ValueError):
        return False
    lines = text.splitlines()
    bodies = {}
    for node in owner_class.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            if node.name in bodies:
                return False
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
            bodies[node.name] = "\n".join(lines[start : node.end_lineno])
    if bodies.keys() != set(names):
        return False
    serialized = json.dumps(bodies, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(serialized).hexdigest() == expected_digest


def signed_capture(directory, name, digest):
    path = directory / (name + ".png")
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > 32 * 1024 * 1024
    ):
        raise ValueError("Missing or invalid signed window capture")
    if sha256_file(path) != digest:
        raise ValueError("Signed window capture digest changed")
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
        raise ValueError("Invalid signed window PNG")
    width, height = unpack(">II", header[16:])
    if not (
        320 <= width <= 8192 and 200 <= height <= 8192 and width * height <= 36_000_000
    ):
        raise ValueError("Invalid signed window image dimensions")
    return path


def new_preview_events(before, after, platform):
    """Read only additions to one enrolled QA installation on the requested platform."""
    for snapshot in (before, after):
        if (
            snapshot["worker"] != PREVIEW_WORKER
            or snapshot["database_id"] != PREVIEW_DATABASE_ID
            or snapshot["rows_written"] != 0
            or snapshot["clients"] != 1
            or len(snapshot["installations"]) != 1
            or snapshot["installations"][0]["install_id"] != snapshot["install_id"]
            or snapshot["installations"][0]["platform"] != platform
        ):
            raise ValueError(
                "Expected an enrolled installation on the isolated preview"
            )
    start, end = (datetime.fromisoformat(s["read_at"]) for s in (before, after))
    if (
        start.utcoffset() is None
        or end.utcoffset() is None
        or before["install_id"] != after["install_id"]
        or start >= end
    ):
        raise ValueError("Preview readbacks must bracket one installation")
    first, last = ({r["event_id"]: r for r in s["events"]} for s in (before, after))
    if (
        len(first) != len(before["events"])
        or len(last) != len(after["events"])
        or any(last.get(k) != v for k, v in first.items())
    ):
        raise ValueError("Preview readback lost, changed or repeated an event")
    return [row for key, row in last.items() if key not in first]


def verified_native_cases(data, candidate, proof, cases, *, snapshot=None):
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
    if snapshot is None:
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


def signed_clipboard_actions(data, candidate, proof):
    """Verify the actual copied values and the content-free counters on a signed QA desktop."""
    before, after = (read_bound(proof[key]) for key in ("before", "after"))
    new_ids = {
        e["event_id"] for e in new_preview_events(before, after, data["platform"])
    }
    verified = verified_native_cases(data, candidate, proof, ("copy",), snapshot=after)
    if verified is None:
        raise ValueError("Clipboard observation does not match the signed package")
    _, natives, events = verified
    native = natives["copy"]
    checks = native["copy_checks"]
    labels = {
        "Copy tags to clipboard": ("library", "personal_tags_copied"),
        "Copy displayed note to clipboard": ("library", "personal_note_copied"),
        "Copy original description": ("library", "source_description_copied"),
        "Copy source tags": ("library", "source_tags_copied"),
        "Copy thumbnail URL": ("library", "thumbnail_url_copied"),
        "Copy media path": ("archive", "location_copied"),
        "Player source URL": ("library", "youtube_url_copied"),
    }
    expected = proof["expected_value_hashes"]
    if (
        set(expected) != set(labels) | {"Copy saved location", "Copy source URL"}
        or len(set(expected.values())) != len(expected) - 1
        or expected["Copy source URL"] != expected["Player source URL"]
        or any(
            not re.fullmatch(r"[a-f0-9]{64}", digest)
            or checks[name]["matched_sha256"] != digest
            for name, digest in expected.items()
        )
        or checks["clipboard_after"]["empty"] is not True
        or not re.fullmatch(
            r"[a-f0-9]{64}", checks["all_values_verified"]["media_sha256"]
        )
        or datetime.fromisoformat(before["read_at"])
        > datetime.fromisoformat(native["started_at"])
    ):
        raise ValueError("Clipboard output or original QA state could not be verified")
    for label, pair in labels.items():
        read_at = datetime.fromisoformat(checks[label]["at"])
        matching = [
            e
            for e in events["copy"]
            if (e["feature"], e["action"]) == pair
            and e["event_id"] in new_ids
            and 0
            <= (read_at - datetime.fromisoformat(e["occurred_at"])).total_seconds()
            <= 5
        ]
        if len(matching) != 1 or json.loads(matching[0]["dimensions"]) != {}:
            raise ValueError("Missing, ambiguous or content-bearing clipboard event")
    return set(labels.values())
