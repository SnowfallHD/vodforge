"""The telemetry gate binds current native folder behavior independently for each platform."""

import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image
from quality_harness import telemetry_library_routes as routes
from quality_harness import telemetry_native
from quality_harness.telemetry_folder import (
    reviewed_folder_source,
    reviewed_storage_source,
    signed_folder_handoff,
    signed_storage_navigation,
)
from quality_harness.telemetry_target import PREVIEW_WORKER
from quality_harness.telemetry_visual import (
    reviewed_timeline_source,
    reviewed_visual_source,
)
from test_telemetry_release import SAMPLE_DATABASE_ID

pytestmark = pytest.mark.usefixtures("sample_preview")


def control_files():
    root = Path(__file__).resolve().parents[2]
    paths = (
        set(telemetry_native._COLLECTION_CONTROLS)
        | {
            "yt_downloader/qt_quick/" + name
            for name in (
                "PlayerOverlay.qml",
                "ChapterSeekTrack.qml",
                "previews.py",
                "presentation.py",
                "library_window_model.py",
                "runtime.py",
                "main.py",
            )
        }
        | {
            "yt_downloader/playback_progress_binding.py",
            "yt_downloader/library_state.py",
            "yt_downloader/library_annotations.py",
            "yt_downloader/library_media_recovery.py",
            "yt_downloader/library_diagnostics.py",
        }
    )
    return {
        name: {
            "kind": "file",
            "sha256": hashlib.sha256(
                (root / name).read_bytes()
                if name.endswith(("/main.py", "/runtime.py"))
                else (root / name).read_text(encoding="utf-8").encode()
            ).hexdigest(),
        }
        for name in paths
    }


def test_reviewed_renderers_require_one_complete_reviewed_revision(monkeypatch):
    expected = {"Library.qml": "previous-library", "Watch.qml": "previous-watch"}
    monkeypatch.setattr(
        telemetry_native,
        "_REVIEWED_SCROLL_RENDERERS",
        {"previous-library": "current-library", "previous-watch": "current-watch"},
    )

    def reviewed(library, watch):
        files = {"Library.qml": {"sha256": library}, "Watch.qml": {"sha256": watch}}
        return telemetry_native.reviewed_source_files(
            {"manifest": {"files": files}}, expected
        )

    assert reviewed("previous-library", "previous-watch")
    assert reviewed("current-library", "current-watch")
    assert not reviewed("previous-library", "current-watch")
    assert not reviewed("current-library", "unknown-watch")
    assert not telemetry_native.reviewed_source_files(
        {"manifest": {"files": {}}}, expected
    )


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_native_producer_rules_bind_each_feature_to_its_qt_methods(tmp_path, newline):
    root = Path(__file__).resolve().parents[2]
    manifest = {"files": control_files()}
    name = "yt_downloader/qt_quick/main.py"
    bridge = tmp_path / name
    bridge.parent.mkdir(parents=True)
    original = (root / name).read_text(encoding="utf-8")
    source = {"manifest": manifest}

    def review(text):
        bridge.write_bytes(text.replace("\n", newline).encode())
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
        original.replace("def _inspector_recovery_actions(", "def changedActions(")
    ) == (False, True)
    assert review(
        original.replace("def recordPresentation(", "def changedPlayerAction(")
    ) == (True, False)
    assert reviewed_storage_source(source, root=tmp_path)
    assert review(
        original.replace("def openLibraryStorage(", "def changedStorage(")
    ) == (
        True,
        True,
    )
    assert not reviewed_storage_source(source, root=tmp_path)
    assert reviewed_timeline_source(source, root=tmp_path)
    review(original.replace("def manualPlaybackSeek(", "def renamedSeek("))
    assert not reviewed_timeline_source(source, root=tmp_path)
    manifest["files"][name]["sha256"] = "0" * 64
    assert not reviewed_folder_source(source, root=tmp_path)
    assert not reviewed_visual_source(source, root=tmp_path)
    # A familiar older package digest still needs matching source for this rule.
    manifest["files"][name]["sha256"] = (
        "0ba4433dab2d788336b8f42ef19dc79a58eda4376394b555e6fba6039614a600"
    )
    assert not reviewed_timeline_source(source, root=tmp_path)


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
    files = control_files()
    source = {
        "commit": revision,
        "manifest_sha256": manifest,
        "manifest": {"files": files},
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
        "database_id": SAMPLE_DATABASE_ID,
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
                "drive_capacity_presented": {
                    "at": "2026-01-01T00:00:02Z",
                    "label_hash": "8" * 64,
                },
                "opened_my_files_from_the_capacity_tile": {
                    "at": "2026-01-01T00:00:05Z"
                },
                "saved_video_visible_in_all_media": {"at": "2026-01-01T00:00:09Z"},
                "returned_to_library": {"at": "2026-01-01T00:00:12Z"},
                "show_in_folder": {
                    "native_application": manager,
                    "exact_directory": True,
                    "media_sha256": video,
                    "at": at,
                },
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
        for i, action in enumerate(actions):
            dims = {"build_revision": revision}
            occurred = at
            if case == "opened":
                dims["archive_mode"] = ("folders", "all", "issues")[i]
                occurred = f"2026-01-01T00:00:{(3, 7, 11)[i]:02}Z"
            after["events"].append(
                {
                    "event_name": "feature_used",
                    "feature": feature,
                    "action": action,
                    "app_version": "1.2.3",
                    "platform": platform,
                    "occurred_at": occurred,
                    "dimensions": json.dumps(dims),
                }
            )

    # The publication receipt supplies the shared source. The OS-specific draft
    # archive must match the original packaged journey's own verified receipt.
    publication = {
        "source": source,
        "immutable_archive": {"sha256": archive if platform == "macos" else "9" * 64},
    }
    assert not signed_folder_handoff(data, publication)
    assert not signed_storage_navigation(data, publication)
    data["folder_handoff_evidence"] = proof
    assert signed_folder_handoff(data, publication)
    assert signed_storage_navigation(data, publication)
    capacity_row = after["events"][0]
    for field, altered in (
        ("occurred_at", "2026-01-01T00:00:13Z"),
        ("dimensions", '{"archive_mode":"issues"}'),
    ):
        value = capacity_row[field]
        capacity_row[field] = altered
        assert not signed_storage_navigation(data, publication)
        capacity_row[field] = value
    after["events"].append({**capacity_row, "action": "volume_selected"})
    with pytest.raises(ValueError, match="retired volume selection"):
        signed_storage_navigation(data, publication)
    after["events"].pop()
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


def test_changed_renderer_cannot_be_mixed_into_a_reviewed_collection():
    files = control_files()
    source = {"manifest": {"files": files}}
    assert reviewed_storage_source(source)
    for name in telemetry_native._COLLECTION_CONTROLS:
        entry = files[name]
        files[name] = {"kind": "file", "sha256": "0" * 64}
        assert not reviewed_storage_source(source), name
        files[name] = entry
    track = "yt_downloader/qt_quick/ChapterSeekTrack.qml"
    assert reviewed_timeline_source(source)
    for changed in (None, {"kind": "file", "sha256": "0" * 64}):
        entry = files.pop(track)
        if changed:
            files[track] = changed
        assert not reviewed_timeline_source(source)
        files[track] = entry
    assert routes.reviewed_catalog(source)
    files["yt_downloader/qt_quick/library_window_model.py"]["sha256"] = "1" * 64
    assert not routes.reviewed_catalog(source)


@pytest.mark.parametrize(
    "rule,owner,method",
    [
        (routes.reviewed_catalog, "main", "openSavedPlaylist"),
        (routes.reviewed_catalog, "main", "selectHome"),
        (routes.reviewed_file_browser, "main", "_admit_retry"),
        (routes.reviewed_file_browser, "main", "forgeSelection"),
        (routes.reviewed_file_browser, "main", "forgeSelectedFacts"),
        (routes.reviewed_file_browser, "main", "_focus_admitted_run"),
        (routes.reviewed_playback_handoff, "main", "_owned_playback_sink"),
        (routes.reviewed_relink, "main", "_relink_started"),
        (routes.reviewed_relink, "main", "_follow_relocated_owners"),
        (routes.reviewed_duplicate, "main", "_forge_inputs"),
        (routes.reviewed_duplicate, "main", "submitPlaylistChoices"),
        (routes.reviewed_duplicate, "main", "openChannelChoices"),
        (routes.reviewed_duplicate, "main", "_open_choices"),
        (routes.reviewed_duplicate, "runtime", "prepare_job"),
        (routes.reviewed_annotation, "main", "_download_missing_issue"),
        (routes.reviewed_annotation, "main", "openAnnotation"),
        (routes.reviewed_annotation, "main", "saveAnnotation"),
        (routes.reviewed_annotation, "runtime", "_publish_record"),
        (reviewed_visual_source, "main", "syncPresentationWindow"),
    ],
)
def test_changed_delegate_retires_the_reviewed_control_group(
    tmp_path, rule, owner, method
):
    root = Path(__file__).resolve().parents[2]
    files = control_files()
    source = {"manifest": {"files": files}}
    assert rule(source)
    for module in ("main", "runtime"):
        path = f"yt_downloader/qt_quick/{module}.py"
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        code = (root / path).read_text(encoding="utf-8")
        if owner == module:
            assert f"def {method}(" in code
            code = code.replace(f"def {method}(", "def unreviewedHandler(")
        target.write_text(code, encoding="utf-8")
        files[path]["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    assert not rule(source, root=tmp_path)
