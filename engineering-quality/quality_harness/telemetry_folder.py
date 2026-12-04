"""Qualify the signed Qt folder handoff and its missing-folder recovery controls."""

import json
import re
from datetime import datetime
from pathlib import Path, PureWindowsPath

from .receipt_composition import read_bound
from .telemetry_target import PREVIEW_DATABASE_ID, PREVIEW_WORKER
from .util import sha256_file


def signed_folder_handoff(data, candidate):
    proof = data.get("folder_handoff_evidence")
    if proof is None:
        return False
    source = candidate["source"]
    files = source["manifest"]["files"]
    # These reviewed producers dispatch directly to the operating system.
    main = "yt_downloader/qt_quick/main.py"
    detail = "yt_downloader/qt_quick/LibraryDetail.qml"
    if (
        "yt_downloader/archive_library_ui.py" in files
        or files[main]["sha256"]
        != "0ba4433dab2d788336b8f42ef19dc79a58eda4376394b555e6fba6039614a600"
        or files[detail]["sha256"]
        != "65112534ec2c9a5fc6e86787809594f29c8506fdea3571d7dcc4e9007b607d1e"
    ):
        return False
    platform = data["platform"]
    if (
        platform == "macos"
        or candidate.get("artifact", {}).get("platform") == "windows"
    ) and proof["archive_sha256"] != candidate["immutable_archive"]["sha256"]:
        return False
    machine, manager = {
        "windows": ("win32", "Explorer"),
        "macos": ("darwin", "Finder"),
    }[platform]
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
        return False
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
        return False
    current = [
        r
        for r in snapshot["events"]
        if r.get("app_version") == version and r.get("platform") == platform
    ]
    if any(
        r.get("feature") == "archive_location_operation"
        and json.loads(r["dimensions"]).get("build_revision") == source["commit"]
        for r in current
    ):
        raise ValueError("The reviewed desktop emitted a retired folder operation")
    checks = {}
    coverage = {}
    for case in ("opened", "missing"):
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
            return False
        checks[case] = native
        coverage[case] = [
            r
            for r in current
            if r["event_name"] == "feature_used"
            and start <= datetime.fromisoformat(r["occurred_at"]) <= end
        ]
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
