"""Qualify the signed Qt folder handoff and its missing-folder recovery controls."""

import json
import re
from datetime import datetime
from pathlib import Path

from .receipt_composition import read_bound
from .telemetry_native import (
    reviewed_qt_methods,
    reviewed_source_files,
    verified_native_cases,
)
from .util import sha256_file

FORMER_FOLDER_OPERATIONS = {
    ("archive_location_operation", action)
    for action in ("requested", "completed", "failed", "cancelled", "timed_out")
}
FORMER_DRIVE_SELECTION = ("archive", "volume_selected")


def reviewed_folder_source(source, *, root=None):
    files = source["manifest"]["files"]
    detail = "yt_downloader/qt_quick/LibraryDetail.qml"
    original = "65112534ec2c9a5fc6e86787809594f29c8506fdea3571d7dcc4e9007b607d1e"
    if "yt_downloader/archive_library_ui.py" in files or not reviewed_source_files(
        source, {detail: original}
    ):
        return False
    methods = (
        "openLibraryCurrentFolder",
        "openSelectedFolderFileLocation",
        "openInspectorLocation",
        "inspectorRecoveryActions",
        "openLibraryFolderComponent",
        "openLibraryFolder",
    )
    digest = "6da35958ac9043814dfb2ac57fec5efc3d3b704e8ef4f9ff9399fe17606b06ab"
    if files[detail]["sha256"] != original:
        methods += ("readFolderView", "_inspector_recovery_actions")
        digest = "75086a953efa19caa00566b442cd03af2756d3993406a508d3c322411554ce4f"
    return reviewed_qt_methods(source, methods, digest, root=root)


def reviewed_storage_source(source, *, root=None):
    return reviewed_source_files(
        source,
        {
            "yt_downloader/qt_quick/LibraryScene.qml": "d2931294b61fc28c3e04e7781c75edc51cc9805c8cb3e3ac983b1f780329d565",
            "yt_downloader/qt_quick/LibraryFolders.qml": "b72006f2909d61735fff2051a7735adcc33c05a279d58c165752bdc54d87b34b",
        },
    ) and reviewed_qt_methods(
        source,
        (
            "storageSummary",
            "openLibraryStorage",
            "navigateLibrary",
            "navigateLibraryFolders",
        ),
        "2be51fa9d09a65a80ee49ab7ba1d5a7772c672e44085e8f59e1873231aa8c795",
        root=root,
    )


def signed_storage_navigation(data, candidate):
    """The capacity tile now opens My Files. Verify the signed click and resulting views."""
    proof = data.get("folder_handoff_evidence")
    if proof is None or not reviewed_storage_source(candidate["source"]):
        return False
    observed = verified_native_cases(data, candidate, proof, ("opened",))
    if observed is None:
        return False
    _, checks, coverage = observed
    native = checks["opened"]
    steps = native["storage_checks"]
    labels = (
        "drive_capacity_presented",
        "opened_my_files_from_the_capacity_tile",
        "saved_video_visible_in_all_media",
        "returned_to_library",
    )
    if not all(label in steps for label in labels) or not re.fullmatch(
        r"[0-9a-f]{64}", steps[labels[0]].get("label_hash", "")
    ):
        return False
    times = [datetime.fromisoformat(steps[label]["at"]) for label in labels]
    if (
        not datetime.fromisoformat(native["started_at"])
        <= times[0]
        < times[1]
        < times[2]
        < times[3]
        <= datetime.fromisoformat(native["ended_at"])
    ):
        return False
    rows = [r for r in coverage["opened"] if r.get("feature") == "archive"]
    if any((r["feature"], r["action"]) == FORMER_DRIVE_SELECTION for r in rows):
        raise ValueError(
            "The signed capacity tile emitted the retired volume selection"
        )
    return all(
        any(
            row["action"] == action
            and json.loads(row["dimensions"]).get("archive_mode") == mode
            and start <= datetime.fromisoformat(row["occurred_at"]) <= end
            for row in rows
        )
        for start, end, (action, mode) in zip(
            times[:-1],
            times[1:],
            (("folders", "folders"), ("all_media", "all"), ("issues", "issues")),
            strict=True,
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
