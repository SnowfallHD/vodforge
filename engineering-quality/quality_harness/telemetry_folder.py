"""Qualify the signed Qt folder handoff and its missing-folder recovery controls."""

import json
import re
from datetime import datetime
from pathlib import Path

from .receipt_composition import read_bound
from .telemetry_native import reviewed_bridge_methods, verified_native_cases
from .util import sha256_file


def reviewed_folder_source(source, *, root=None):
    files = source["manifest"]["files"]
    return (
        "yt_downloader/archive_library_ui.py" not in files
        and files.get("yt_downloader/qt_quick/LibraryDetail.qml", {}).get("sha256")
        == "65112534ec2c9a5fc6e86787809594f29c8506fdea3571d7dcc4e9007b607d1e"
        and reviewed_bridge_methods(
            source,
            (
                "openLibraryCurrentFolder",
                "openSelectedFolderFileLocation",
                "openInspectorLocation",
                "inspectorRecoveryActions",
                "openLibraryFolderComponent",
                "openLibraryFolder",
            ),
            "6da35958ac9043814dfb2ac57fec5efc3d3b704e8ef4f9ff9399fe17606b06ab",
            root=root,
        )
    )


def signed_folder_handoff(data, candidate):
    proof = data.get("folder_handoff_evidence")
    if proof is None:
        return False
    source = candidate["source"]
    if not reviewed_folder_source(source):
        return False
    observed = verified_native_cases(data, candidate, proof, ("opened", "missing"))
    if observed is None:
        return False
    current, checks, coverage = observed
    manager = {"windows": "Explorer", "macos": "Finder"}[data["platform"]]
    version = data["packaged_e2e"]["candidate_binding"]["candidate_version"]
    exe = data["packaged_e2e"]["artifact_receipt"]["executable_sha256"]
    if any(
        r.get("feature") == "archive_location_operation"
        and json.loads(r["dimensions"]).get("build_revision") == source["commit"]
        for r in current
    ):
        raise ValueError("The reviewed desktop emitted a retired folder operation")
    open_case, missing_case = checks["opened"], checks["missing"]
    opened = open_case["storage_checks"]["show_in_folder"]
    missing = missing_case["relink_checks"]["missing_parent"]
    upgrade = read_bound(proof["upgrade"])
    frame = proof["missing"]["missing_frame"]
    path = Path(frame["path"])
    if (
        open_case["fixture_id"] == missing_case["fixture_id"]
        or not path.is_file()
        or path.is_symlink()
        or path
        != Path(proof["missing"]["native"]["path"]).with_name("missing-parent.png")
        or path.stat().st_size > 32 * 1024 * 1024
    ):
        return False
    with path.open("rb") as image:
        if image.read(8) != b"\x89PNG\r\n\x1a\n":
            return False
    archived = {
        r["action"] for r in coverage["opened"] if r.get("feature") == "archive"
    }
    relinked = {
        r["action"]
        for r in coverage["missing"]
        if r.get("feature") == "archive_relink_operation"
        and json.loads(r["dimensions"]).get("build_revision") == source["commit"]
    }
    return (
        upgrade["passed"] is True
        and upgrade["same_preview_install"] is True
        and upgrade["source"] == source["commit"]
        and upgrade["version"] == version
        and upgrade["executable_sha256"] == exe
        and len(upgrade["original_files"]) == 4
        and opened["native_application"] == manager
        and opened["exact_directory"] is True
        and opened["media_sha256"]
        in {
            v
            for k, v in upgrade["original_files"].items()
            if k.lower().endswith(".mp4")
        }
        and datetime.fromisoformat(open_case["started_at"])
        <= datetime.fromisoformat(opened["at"])
        <= datetime.fromisoformat(open_case["ended_at"])
        and archived >= {"folders", "all_media", "issues"}
        and relinked >= {"requested", "verified", "cancelled", "committed"}
        and missing["open_location_available"] is False
        and missing["relink_available"] is True
        and re.fullmatch("[0-9a-f]{64}", missing["history_sha256"]) is not None
        and frame["sha256"] == missing["screenshot_sha256"] == sha256_file(path)
    )
