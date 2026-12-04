"""The telemetry gate binds current native folder behavior independently for each platform."""

import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image
from quality_harness.telemetry_folder import (
    reviewed_folder_source,
    signed_folder_handoff,
)
from quality_harness.telemetry_target import PREVIEW_DATABASE_ID, PREVIEW_WORKER
from quality_harness.telemetry_visual import reviewed_visual_source


def test_native_producer_rules_bind_each_feature_to_its_qt_methods(tmp_path):
    root = Path(__file__).resolve().parents[2]
    manifest = {"files": {}}
    for filename in (
        "LibraryDetail.qml",
        "Main.qml",
        "PlayerOverlay.qml",
        "PlayerScene.qml",
        "presentation.py",
        "main.py",
    ):
        path = "yt_downloader/qt_quick/" + filename
        content = (root / path).read_text(encoding="utf-8").encode()
        manifest["files"][path] = {
            "kind": "file",
            "sha256": hashlib.sha256(content).hexdigest(),
        }
    name = "yt_downloader/qt_quick/main.py"
    bridge = tmp_path / name
    bridge.parent.mkdir(parents=True)
    original = (root / name).read_text(encoding="utf-8")
    source = {"manifest": manifest}

    def review(text):
        bridge.write_bytes(text.encode())
        manifest["files"][name]["sha256"] = hashlib.sha256(
            bridge.read_bytes()
        ).hexdigest()
        return reviewed_folder_source(source, root=tmp_path), reviewed_visual_source(
            source, root=tmp_path
        )

    assert review(original + "\n# Unrelated Library edit\n") == (True, True)
    assert review(
        original.replace("def openLibraryFolder(", "def changedFolderAction(")
    ) == (False, True)
    assert review(
        original.replace("def recordPresentation(", "def changedPlayerAction(")
    ) == (True, False)
    manifest["files"][name]["sha256"] = "0" * 64
    assert not reviewed_folder_source(source, root=tmp_path)
    assert not reviewed_visual_source(source, root=tmp_path)


def bound(path: Path, document: dict) -> dict:
    path.write_text(json.dumps(document), encoding="utf-8")
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


@pytest.mark.parametrize(
    ("platform", "machine", "signature", "manager"),
    [
        ("windows", "win32", "authenticode", "Explorer"),
        ("macos", "darwin", "developer_id", "Finder"),
    ],
)
def test_folder_handoff_requires_the_tested_platform_and_both_native_outcomes(
    tmp_path, platform, machine, signature, manager
):
    revision, manifest, archive, executable, video = (
        "a" * 40,
        "b" * 64,
        "c" * 64,
        "d" * 64,
        "e" * 64,
    )
    source = {
        "commit": revision,
        "manifest_sha256": manifest,
        "manifest": {
            "files": {
                "yt_downloader/qt_quick/main.py": {
                    "sha256": "0ba4433dab2d788336b8f42ef19dc79a58eda4376394b555e6fba6039614a600"
                },
                "yt_downloader/qt_quick/LibraryDetail.qml": {
                    "sha256": "65112534ec2c9a5fc6e86787809594f29c8506fdea3571d7dcc4e9007b607d1e"
                },
            }
        },
    }
    package = {
        "publish_eligible": True,
        "verification": {"verified": True},
        "artifact": {"signature_state": signature, "executable_sha256": executable},
        "immutable_archive": {"sha256": archive},
        "source": source,
        "candidate_id": "tested-package",
        "candidate_version": "1.2.3",
    }
    manifest_ref = bound(tmp_path / "candidate.json", package)
    binding = {
        "verified": True,
        "artifact_policy": "release",
        "source_commit": revision,
        "archive_sha256": archive,
        "source_manifest_sha256": manifest,
        "receipt_sha256": manifest_ref["sha256"],
        "candidate_version": "1.2.3",
        "candidate_id": "tested-package",
    }
    journey = {
        "candidate_binding": binding,
        "candidate_receipt_ref": manifest_ref,
        "artifact_receipt": package["artifact"],
        "launches": [{"verified": True, "executable_sha256": executable}],
    }
    after = {
        "install_id": "enrolled",
        "database_id": PREVIEW_DATABASE_ID,
        "worker": PREVIEW_WORKER,
        "clients": 1,
        "rows_written": 0,
        "events": [],
        "read_at": "2026-01-01T00:03:00Z",
    }
    data = {
        "update": {"after": after},
        "platform": platform,
        "source_commit": revision,
        "packaged_e2e": journey,
    }
    proof = {
        "source_commit": revision,
        "archive_sha256": archive,
        "source_manifest_sha256": manifest,
        "candidate": manifest_ref,
        "platform": platform,
        "install_id": after["install_id"],
    }
    proof["upgrade"] = bound(
        tmp_path / "upgrade.json",
        {
            "passed": True,
            "same_preview_install": True,
            "source": revision,
            "version": "1.2.3",
            "executable_sha256": executable,
            "original_files": {
                "sample.mp4": video,
                "metadata.json": "f" * 64,
                "picture": "6" * 64,
                "history": "7" * 64,
            },
        },
    )
    for minute, case in enumerate(("opened", "missing")):
        nonce = ("12345678" if minute == 0 else "87654321") + "f" * 24
        start = f"2026-01-01T00:0{minute}:00Z"
        end = f"2026-01-01T00:0{minute}:45Z"
        at = f"2026-01-01T00:0{minute}:15Z"
        path = tmp_path / case
        path.mkdir()
        launch = {
            "pid": 13 + minute,
            "renderer": "qt",
            "app_version": "1.2.3",
            "telemetry_preview": True,
            "telemetry_production": False,
            "session_nonce": nonce,
            "recorded_at": at,
        }
        stamp = bound(path / f"vodforge-e2e-attestation-{nonce}.json", launch)
        native = {
            "started_at": start,
            "ended_at": end,
            "passed": True,
            "exit_code": 0,
            "machine": machine,
            "source": revision,
            "executable_sha256": executable,
            "install_id": after["install_id"],
            "four_saved_hashes_preserved": True,
            "consent_retained": True,
            "pid": launch["pid"],
            "fixture_id": "vfQ" + nonce[:8],
            "attestation": stamp["path"],
        }
        case_proof = {"attestation": stamp}
        if case == "opened":
            native["storage_checks"] = {
                "show_in_folder": {
                    "native_application": manager,
                    "exact_directory": True,
                    "media_sha256": video,
                    "at": at,
                }
            }
            feature, actions = "archive", ("folders", "all_media", "issues")
        else:
            frame = path / "missing-parent.png"
            Image.new("RGB", (320, 256)).save(frame)
            digest = hashlib.sha256(frame.read_bytes()).hexdigest()
            case_proof["missing_frame"] = {"path": str(frame), "sha256": digest}
            native["relink_checks"] = {
                "missing_parent": {
                    "open_location_available": False,
                    "relink_available": True,
                    "history_sha256": "f" * 64,
                    "screenshot_sha256": digest,
                }
            }
            feature, actions = (
                "archive_relink_operation",
                ("requested", "verified", "cancelled", "committed"),
            )
        case_proof["native"] = bound(path / "native.json", native)
        proof[case] = case_proof
        for action in actions:
            after["events"].append(
                {
                    "event_name": "feature_used",
                    "feature": feature,
                    "action": action,
                    "app_version": "1.2.3",
                    "platform": platform,
                    "occurred_at": at,
                    "dimensions": json.dumps({"build_revision": revision}),
                }
            )

    # The publication receipt supplies the shared source. The OS-specific draft
    # archive must match the original packaged journey's own verified receipt.
    publication = {
        "source": source,
        "immutable_archive": {"sha256": archive if platform == "macos" else "9" * 64},
    }
    assert not signed_folder_handoff(data, publication)
    data["folder_handoff_evidence"] = proof
    assert signed_folder_handoff(data, publication)
    for obj, field, substitute in (
        (binding, "archive_sha256", "other-archive"),
        (binding, "receipt_sha256", "other-package"),
        (after, "worker", "other-receiver"),
        (proof, "platform", "another-platform"),
        (proof, "install_id", "different-installation"),
        (journey["launches"][0], "verified", False),
        (after, "events", after["events"][:-1]),
    ):
        original = obj[field]
        obj[field] = substitute
        assert not signed_folder_handoff(data, publication)
        obj[field] = original

    after["events"].append(
        {**after["events"][-1], "feature": "archive_location_operation"}
    )
    with pytest.raises(ValueError, match="retired folder operation"):
        signed_folder_handoff(data, publication)
    after["events"].pop()
    Path(proof["missing"]["missing_frame"]["path"]).write_bytes(b"different capture")
    assert not signed_folder_handoff(data, publication)
