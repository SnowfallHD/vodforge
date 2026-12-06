from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import secrets
import stat
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from types import TracebackType
from typing import Any, Self
from urllib.parse import urlsplit

from yt_downloader.distribution import MACOS_TEAM_ID
from yt_downloader.quality_e2e import (
    QUALITY_E2E_LIBRARY_BOTTOM_ALIGNMENT_TOLERANCE_PX,
    QUALITY_E2E_LIBRARY_VISIBILITY_PREFIX,
    QUALITY_E2E_MIN_TITLE_VISIBLE_LINES,
)

from .e2e_provenance import (
    attest_owned_launch,
    bundle_tree_receipt,
    owned_group_survivors,
    preexisting_vodforge_processes,
    terminate_owned_group,
)
from .fault_server import (
    SLOW_LIBRARY_DESCRIPTION_STRESS_ROUTE,
    FixtureHTTPServer,
)
from .fixtures import (
    LIBRARY_DESCRIPTION_STRESS_DESCRIPTION,
    LIBRARY_DESCRIPTION_STRESS_SELECTED_TITLE,
    LIBRARY_DESCRIPTION_STRESS_TITLE,
    generate_fixtures,
)
from .metrics import ResourceSampler
from .util import create_quality_workspace, json_dump, run_command, sha256_file, utc_now

EXPECTED_BUNDLE_IDENTIFIER = "com.snowfallhd.vodforge"
EXPECTED_TEAM_IDENTIFIER = MACOS_TEAM_ID

SMOKE_UI_EVENT_ORDER = (
    "app_visible",
    "url_entered",
    "settings_observed",
    "forge_started",
    "progress_observed",
    "completion_observed",
    "library_observed",
    "library_description_observed",
    "shutdown_requested",
    "restart_requested",
    "restart_observed",
)

DEEP_UI_EVENT_ORDER = (
    *SMOKE_UI_EVENT_ORDER[:8],
    "slow_run_started",
    "second_run_queued",
    "cancellation_requested",
    "cancellation_observed",
    "queued_run_started",
    "queued_run_completion_observed",
    *SMOKE_UI_EVENT_ORDER[8:],
)

TELEMETRY_UI_ACTIONS = (
    "mp4_playback_observed",
    "mp3_completion_observed",
    "mp3_playback_observed",
    "original_completion_observed",
    "original_playback_observed",
    "local_conversion_observed",
    "failure_observed",
    "retry_completion_observed",
    "cloud_interest_observed",
    "export_presets_observed",
    "queue_removal_and_skip_observed",
    "local_conversion_failure_stop_observed",
    "library_organization_observed",
    "player_features_observed",
    "missing_media_recovery_observed",
    "announcement_guidance_appearance_observed",
    "update_repair_telemetry_observed",
)
TELEMETRY_UI_EVENT_ORDER = (
    *DEEP_UI_EVENT_ORDER[:8],
    *TELEMETRY_UI_ACTIONS,
    *DEEP_UI_EVENT_ORDER[8:],
    "consent_denied_observed",
    "telemetry_disabled_observed",
)

SMOKE_REQUIRED_UI_EVENTS = set(SMOKE_UI_EVENT_ORDER)
DEEP_REQUIRED_UI_EVENTS = set(DEEP_UI_EVENT_ORDER)

# Relaunch is a harness control transition rather than a visible application state.
# Every actual UI observation/action still requires its own screenshot.
SCREENSHOT_OPTIONAL_EVENTS = {"restart_requested"}


def _required_ui_events(profile: str) -> set[str]:
    return set(_required_ui_event_order(profile))


def _required_ui_event_order(profile: str) -> tuple[str, ...]:
    if profile == "telemetry":
        return TELEMETRY_UI_EVENT_ORDER
    return DEEP_UI_EVENT_ORDER if profile == "deep" else SMOKE_UI_EVENT_ORDER


def _packaged_fixture_session_fields(
    url_for: Callable[[str], str],
) -> dict[str, Any]:
    """Return the exact generated-media contract driven by packaged E2E."""

    return {
        "input_url": url_for(SLOW_LIBRARY_DESCRIPTION_STRESS_ROUTE),
        "slow_input_url": url_for("/slow/page/cancellation"),
        "queued_input_url": url_for("/slow/page/queued-library-description-stress"),
        "library_visibility_expectation": {
            "fixture_id": "generated-library-description-stress",
            "page_title": LIBRARY_DESCRIPTION_STRESS_TITLE,
            "selected_item_title": LIBRARY_DESCRIPTION_STRESS_SELECTED_TITLE,
            "description": LIBRARY_DESCRIPTION_STRESS_DESCRIPTION,
            "description_sha256": hashlib.sha256(
                LIBRARY_DESCRIPTION_STRESS_DESCRIPTION.encode("utf-8")
            ).hexdigest(),
            "selected_item_height_px": 360,
            "path_ellipsized": True,
            "title_ellipsized": True,
        },
    }


def _codesign_value(output: str, key: str) -> str | None:
    prefix = f"{key}="
    for line in output.splitlines():
        if line.startswith(prefix):
            return line[len(prefix) :].strip() or None
    return None


def _artifact_receipt(
    artifact: Path,
    repo_root: Path,
    *,
    artifact_policy: str = "release",
    expected_source_commit: str | None = None,
    retained_source: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if artifact_policy not in {"development", "release"}:
        raise ValueError(f"unsupported artifact policy: {artifact_policy}")
    artifact = artifact.resolve()
    if sys.platform == "win32":
        from .windows_e2e_platform import windows_artifact_receipt

        return windows_artifact_receipt(
            artifact,
            repo_root,
            artifact_policy,
            expected_source_commit=expected_source_commit,
            retained_source=retained_source,
        )
    executable = artifact / "Contents" / "MacOS" / "VODForge"
    ffmpeg = artifact / "Contents" / "Frameworks" / "ffmpeg"
    ffprobe = artifact / "Contents" / "Frameworks" / "ffprobe"
    deno = artifact / "Contents" / "Frameworks" / "deno"
    plist_path = artifact / "Contents" / "Info.plist"
    runtime_version_path = artifact / "Contents" / "Resources" / "VODFORGE_VERSION"
    if (
        not artifact.is_dir()
        or not executable.is_file()
        or not ffmpeg.is_file()
        or not ffprobe.is_file()
        or not deno.is_file()
        or not plist_path.is_file()
        or not runtime_version_path.is_file()
    ):
        raise RuntimeError(f"packaged VODForge artifact is incomplete: {artifact}")
    with plist_path.open("rb") as handle:
        plist = plistlib.load(handle)
    checks = {
        "codesign_strict": run_command(
            [
                "/usr/bin/codesign",
                "--verify",
                "--deep",
                "--strict",
                "--verbose=2",
                str(artifact),
            ],
            cwd=repo_root,
            timeout=60,
        ).as_dict(),
        "gatekeeper": run_command(
            ["/usr/sbin/spctl", "-a", "-t", "exec", "-vv", str(artifact)],
            cwd=repo_root,
            timeout=60,
        ).as_dict(),
        "staple": run_command(
            ["/usr/bin/xcrun", "stapler", "validate", str(artifact)],
            cwd=repo_root,
            timeout=60,
        ).as_dict(),
    }
    codesign_identity = run_command(
        ["/usr/bin/codesign", "-dv", "--verbose=4", str(artifact)],
        cwd=repo_root,
        timeout=60,
    )
    identity_output = f"{codesign_identity.stdout}\n{codesign_identity.stderr}"
    signed_identifier = _codesign_value(identity_output, "Identifier")
    team_identifier = _codesign_value(identity_output, "TeamIdentifier")
    signature_label = _codesign_value(identity_output, "Signature")
    ffprobe_version = run_command([str(ffprobe), "-version"], cwd=repo_root, timeout=30)
    bundle_identifier_verified = (
        plist.get("CFBundleIdentifier") == EXPECTED_BUNDLE_IDENTIFIER
        and signed_identifier == EXPECTED_BUNDLE_IDENTIFIER
    )
    release_identity_verified = (
        bundle_identifier_verified and team_identifier == EXPECTED_TEAM_IDENTIFIER
    )
    strict_signature_verified = checks["codesign_strict"].get("returncode") == 0
    if release_identity_verified and strict_signature_verified:
        signature_state = "developer_id"
    elif (signature_label or "").casefold() == "adhoc" and strict_signature_verified:
        signature_state = "development_ad_hoc"
    elif strict_signature_verified:
        signature_state = "signed_other"
    else:
        signature_state = "invalid_or_unsigned"
    release_eligible = (
        release_identity_verified
        and strict_signature_verified
        and checks["gatekeeper"].get("returncode") == 0
        and checks["staple"].get("returncode") == 0
        and ffprobe_version.returncode == 0
    )
    development_verified = (
        bundle_identifier_verified
        and strict_signature_verified
        and signature_state in {"development_ad_hoc", "developer_id"}
        and ffprobe_version.returncode == 0
    )
    runtime_version = runtime_version_path.read_text(encoding="utf-8").strip()
    expected_bundle_version = runtime_version.split("-", 1)[0]
    version_consistent = (
        plist.get("CFBundleShortVersionString") == expected_bundle_version
    )
    release_eligible = release_eligible and version_consistent
    development_verified = development_verified and version_consistent
    revision_path = artifact / "Contents" / "Resources" / "VODFORGE_BUILD_REVISION"
    revision = revision_path.read_text().strip() if revision_path.is_file() else None
    revision_verified = (
        expected_source_commit is None or revision == expected_source_commit
    )
    release_eligible = release_eligible and revision_verified
    development_verified = development_verified and revision_verified
    policy_verified = (
        release_eligible if artifact_policy == "release" else development_verified
    )
    tree_receipt = bundle_tree_receipt(artifact)
    return {
        "artifact_policy": artifact_policy,
        "artifact": str(artifact),
        "executable": str(executable),
        "executable_sha256": sha256_file(executable),
        "bundle_tree": tree_receipt,
        "info_plist_sha256": sha256_file(plist_path),
        "bundle_identifier": plist.get("CFBundleIdentifier"),
        "bundle_version": plist.get("CFBundleShortVersionString"),
        "runtime_version": runtime_version,
        "runtime_version_sha256": sha256_file(runtime_version_path),
        "build_revision": revision,
        "build_revision_verified": revision_verified,
        "architecture": run_command(
            ["/usr/bin/file", str(executable)], cwd=repo_root, timeout=30
        ).stdout.strip(),
        "signed_identifier": signed_identifier,
        "team_identifier": team_identifier,
        "expected_bundle_identifier": EXPECTED_BUNDLE_IDENTIFIER,
        "expected_team_identifier": EXPECTED_TEAM_IDENTIFIER,
        "bundle_identifier_verified": bundle_identifier_verified,
        "version_consistent": version_consistent,
        "identity_verified": (
            release_identity_verified
            if artifact_policy == "release"
            else bundle_identifier_verified
        ),
        "release_identity_verified": release_identity_verified,
        "signature_state": signature_state,
        "notarization_state": (
            "stapled" if checks["staple"].get("returncode") == 0 else "not_stapled"
        ),
        "gatekeeper_state": (
            "accepted"
            if checks["gatekeeper"].get("returncode") == 0
            else "not_release_accepted"
        ),
        "codesign_identity": codesign_identity.as_dict(),
        "bundled_ffprobe": {
            "path": str(ffprobe),
            "sha256": sha256_file(ffprobe),
            "version": ffprobe_version.as_dict(),
            "runnable": ffprobe_version.returncode == 0,
        },
        "bundled_dependencies": {
            "ffmpeg": {"path": str(ffmpeg), "sha256": sha256_file(ffmpeg)},
            "ffprobe": {"path": str(ffprobe), "sha256": sha256_file(ffprobe)},
            "deno": {"path": str(deno), "sha256": sha256_file(deno)},
        },
        "checks": checks,
        "policy_verified": policy_verified,
        "release_eligible": release_eligible,
        "verified": policy_verified,
    }


def _probe_media(
    paths: list[Path], artifact_receipt: dict[str, Any], *, repo_root: Path
) -> list[dict[str, Any]]:
    ffprobe = Path(str(artifact_receipt["bundled_ffprobe"]["path"])).resolve()
    output: list[dict[str, Any]] = []
    for path in paths:
        entry: dict[str, Any] = {
            "path": str(path),
            "size_bytes": path.stat().st_size,
            "sha256": sha256_file(path),
            "ffprobe_executable": str(ffprobe),
            "ffprobe_sha256": artifact_receipt["bundled_ffprobe"]["sha256"],
        }
        result = run_command(
            [
                str(ffprobe),
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_entries",
                "format=format_name,size,duration:format_tags:stream=codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,bit_rate,pix_fmt,profile,sample_rate,channels:stream_disposition",
                str(path),
            ],
            cwd=repo_root,
            timeout=30,
        )
        entry["ffprobe_command"] = result.as_dict()
        try:
            probe = json.loads(result.stdout) if result.returncode == 0 else None
            if (
                not isinstance(probe, dict)
                or not isinstance(probe.get("format"), dict)
                or not probe.get("streams")
            ):
                raise ValueError("ffprobe returned no format/stream evidence")
            entry["ffprobe"] = probe
            entry["readable"] = True
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            entry["readable"] = False
            entry["error"] = f"{type(exc).__name__}: {exc}"
        output.append(entry)
    return output


def _artifact_integrity_receipt(
    artifact: Path, before: dict[str, Any]
) -> dict[str, Any]:
    """Re-hash the complete bundle and critical executables after the journey."""
    after_tree = bundle_tree_receipt(artifact)
    before_dependencies = before.get("bundled_dependencies") or {}
    critical_files: dict[str, dict[str, Any]] = {}
    paths = {
        "executable": Path(str(before["executable"])),
        **{
            str(name): Path(str(value["path"]))
            for name, value in before_dependencies.items()
            if isinstance(value, dict) and value.get("path")
        },
    }
    expected_hashes = {
        "executable": before.get("executable_sha256"),
        **{
            str(name): value.get("sha256")
            for name, value in before_dependencies.items()
            if isinstance(value, dict)
        },
    }
    for name, path in paths.items():
        observed_hash = sha256_file(path) if path.is_file() else None
        critical_files[name] = {
            "path": str(path),
            "expected_sha256": expected_hashes.get(name),
            "observed_sha256": observed_hash,
            "unchanged": observed_hash == expected_hashes.get(name),
        }
    verified = after_tree["sha256"] == before.get("bundle_tree", {}).get(
        "sha256"
    ) and all(item["unchanged"] for item in critical_files.values())
    return {
        "verified": verified,
        "before_bundle_tree_sha256": before.get("bundle_tree", {}).get("sha256"),
        "after_bundle_tree_sha256": after_tree["sha256"],
        "after_bundle_tree": after_tree,
        "critical_files": critical_files,
    }


def _parse_observed_at(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def pipeline_stage_receipts(diagnostics: str, activity: str) -> dict[str, bool]:
    """Recompute stage evidence from actual diagnostic/activity bytes."""
    return {
        "yt_dlp_or_download": (
            "download and yt-dlp post-processing elapsed_seconds=" in diagnostics
            or ("selected format " in activity and ": downloading" in activity)
        ),
        "ffmpeg_transcode": "transcode elapsed_seconds=" in diagnostics
        or "transcoded staged VODForge output" in activity,
        "ffprobe_validation": "artifact validation elapsed_seconds=" in diagnostics
        or ": validated " in activity,
        "atomic_commit": "atomic output commit elapsed_seconds=" in diagnostics
        or " before atomic commit" in activity,
    }


def _continuation_launch_phases(
    continuations: list[dict[str, Any]] | None,
    *,
    session_dir: Path,
    session_nonce: str | None,
    profile: str,
    launches: list[dict[str, Any]],
    events_payload: dict[str, Any],
) -> tuple[dict[int, int], list[str]]:
    phases = {
        int(item.get("launch_sequence") or 0): index + 1
        for index, item in enumerate(launches)
    }
    if not continuations:
        return phases, []
    counts: set[int] = set()
    try:
        if not isinstance(continuations, list):
            raise TypeError("continuations must be an ordered list")
        previous_count = 0
        for entry in continuations:
            count = entry["prior_launch_count"]
            if type(count) is not int or not previous_count < count < len(launches):
                raise ValueError("continuation launch counts are not ordered")
            archive = session_dir / f"continuation-{count}"
            receipt_path = archive / "e2e-result.json"
            files = [
                receipt_path,
                archive / "session.json",
                archive / "driver-events.json",
            ]
            if archive.is_symlink() or any(
                p.is_symlink() or not p.is_file() for p in files
            ):
                raise ValueError(
                    "continuation originals are not regular retained files"
                )
            if entry["prior_receipt"] != str(receipt_path.resolve()) or entry[
                "prior_receipt_sha256"
            ] != sha256_file(receipt_path):
                raise ValueError("continuation original receipt identity changed")
            prior = json.loads(files[1].read_text(encoding="utf-8"))
            trace = json.loads(files[2].read_text(encoding="utf-8"))
            if (
                prior.get("session_nonce") != session_nonce
                or prior.get("e2e_profile") != profile
                or prior.get("current_launch")
                or prior.get("driver_ready")
                or prior.get("launches") != launches[:count]
                or any(
                    item.get("verified") is not True
                    or item.get("returncode") != 0
                    or item.get("group_survivors_after_exit")
                    for item in prior["launches"]
                )
            ):
                raise ValueError(
                    "continuation prior process identity or clean exit changed"
                )
            prior_events = trace.get("events")
            if (
                not isinstance(prior_events, list)
                or events_payload.get("events", [])[: len(prior_events)] != prior_events
            ):
                raise ValueError("continuation prior observations changed")
            validation = _validate_driver_trace(
                trace,
                profile=profile,
                session_dir=session_dir,
                session_nonce=session_nonce,
                launches=prior["launches"],
                continuations=prior.get("continuations"),
            )
            if not validation["structural_valid"]:
                raise ValueError("continuation prior provenance is invalid")
            counts.add(count)
            previous_count = count
        phase = 1
        for index, item in enumerate(launches):
            sequence = item.get("launch_sequence")
            if type(sequence) is not int or sequence != index + 1:
                raise ValueError("continuation launch sequence changed")
            if index and index not in counts:
                phase += 1
            phases[sequence] = phase
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return phases, [str(exc)]
    return phases, []


def _validate_driver_trace(
    events_payload: dict[str, Any],
    *,
    profile: str,
    session_dir: Path,
    session_nonce: str | None = None,
    launches: list[dict[str, Any]] | None = None,
    continuations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    required_order = _required_ui_event_order(profile)
    required = set(required_order)
    raw_events = events_payload.get("events")
    events = raw_events if isinstance(raw_events, list) else []
    named_events = [
        event
        for event in events
        if isinstance(event, dict) and isinstance(event.get("event"), str)
    ]
    event_names = [str(event["event"]) for event in named_events]
    counts = {name: event_names.count(name) for name in required}
    duplicates = sorted(name for name, count in counts.items() if count > 1)
    missing_events = [name for name in required_order if counts.get(name, 0) == 0]
    observed_required_order = [name for name in event_names if name in required]
    expected_present_order = [
        name for name in required_order if name in observed_required_order
    ]
    order_valid = observed_required_order == expected_present_order and not duplicates

    timestamps: list[datetime] = []
    invalid_timestamp_events: list[str] = []
    for event in named_events:
        parsed = _parse_observed_at(event.get("observed_at"))
        if parsed is None:
            invalid_timestamp_events.append(str(event["event"]))
        else:
            timestamps.append(parsed)
    timestamps_monotonic = all(
        current >= previous for previous, current in pairwise(timestamps)
    )

    launch_by_sequence = {
        int(item.get("launch_sequence") or 0): item for item in (launches or [])
    }
    provenance_required = session_nonce is not None and launches is not None
    launch_phases, invalid_continuations = _continuation_launch_phases(
        continuations,
        session_dir=session_dir,
        session_nonce=session_nonce,
        profile=profile,
        launches=launches or [],
        events_payload=events_payload,
    )
    invalid_provenance_events: list[str] = []
    provenance_receipts: list[dict[str, Any]] = []
    for event in named_events:
        name = str(event["event"])
        if name not in required or not provenance_required:
            continue
        expected_sequence = {
            "restart_observed": 2,
            "consent_denied_observed": 3,
            "telemetry_disabled_observed": 4,
        }.get(name, 1)
        phase_sequences = [
            sequence
            for sequence, phase in launch_phases.items()
            if phase == expected_sequence
        ]
        observed_sequence = event.get("launch_sequence")
        if observed_sequence in phase_sequences:
            expected_sequence = observed_sequence
        elif phase_sequences:
            expected_sequence = phase_sequences[0]
        launch = launch_by_sequence.get(expected_sequence)
        errors: list[str] = []
        if launch is None:
            errors.append(f"required launch {expected_sequence} is missing")
        else:
            expected = {
                "session_nonce": session_nonce,
                "launch_id": launch.get("launch_id"),
                "launch_sequence": expected_sequence,
                "pid": launch.get("pid"),
                "process_create_time": launch.get("create_time"),
                "executable_sha256": launch.get("executable_sha256"),
                "bundle_tree_sha256": launch.get("bundle_tree_sha256"),
                "window_owner_pid": launch.get("pid"),
                "window_title_token": launch.get("window_token"),
            }
            for key, value in expected.items():
                if event.get(key) != value:
                    errors.append(f"{key} mismatch")
            if name == "telemetry_disabled_observed":
                attestation = launch.get("attestation", {})
                if not isinstance(attestation, dict) or any(
                    attestation.get(key) is not False
                    for key in ("telemetry_preview", "telemetry_production")
                ):
                    errors.append(
                        "disabled launch must attest no preview or production telemetry"
                    )
        window_id = event.get("window_id")
        if not isinstance(window_id, int) or window_id <= 0:
            errors.append("window_id is missing or invalid")
        native_window = event.get("native_window_identity")
        if (
            not isinstance(native_window, dict)
            or native_window.get("verified") is not True
            or native_window.get("window_id") != window_id
            or native_window.get("owner_pid") != event.get("window_owner_pid")
        ):
            errors.append("native_window_identity is missing or invalid")
        if "capture_window_identity" in event:
            capture = event["capture_window_identity"]
            if (
                not isinstance(capture, dict)
                or capture.get("verified") is not True
                or capture.get("owner_pid") != event.get("window_owner_pid")
                or not isinstance(capture.get("window_id"), int)
                or capture.get("window_id", 0) <= 0
                or not capture.get("title")
                or event.get("capture_method")
                not in (
                    # The bounds method identifies previously recorded Windows evidence.
                    {"win32-print-window", "win32-window-bounds"}
                    if capture.get("inspection_method") == "win32-window-identity"
                    else {"screencapture-window-id"}
                )
            ):
                errors.append("capture_window_identity is missing or invalid")
        if errors:
            invalid_provenance_events.append(name)
        provenance_receipts.append(
            {"event": name, "valid": not errors, "errors": errors}
        )

    ui_root = (session_dir / "ui").resolve()
    raw_declared_screenshots = events_payload.get("screenshots")
    screenshot_items = (
        raw_declared_screenshots if isinstance(raw_declared_screenshots, list) else []
    )
    declared_screenshots = {
        str(Path(item).resolve())
        for item in screenshot_items
        if isinstance(item, str) and item
    }
    invalid_screenshot_events: list[str] = []
    screenshot_receipts: list[dict[str, Any]] = []
    for event in named_events:
        name = str(event["event"])
        if name not in required or name in SCREENSHOT_OPTIONAL_EVENTS:
            continue
        raw_path = event.get("screenshot")
        valid = False
        reason = None
        screenshot_path: Path | None = None
        if not isinstance(raw_path, str) or not raw_path:
            reason = "missing screenshot path"
        else:
            screenshot_path = Path(raw_path).resolve()
            try:
                screenshot_path.relative_to(ui_root)
            except ValueError:
                reason = "screenshot is outside the session UI directory"
            else:
                if str(screenshot_path) not in declared_screenshots:
                    reason = "screenshot is not declared in the trace"
                elif screenshot_path.suffix.lower() not in {".jpeg", ".jpg", ".png"}:
                    reason = "unsupported screenshot extension"
                elif (
                    not screenshot_path.is_file() or screenshot_path.stat().st_size <= 0
                ):
                    reason = "screenshot is missing or empty"
                else:
                    valid = True
        if not valid:
            invalid_screenshot_events.append(name)
        screenshot_receipts.append(
            {
                "event": name,
                "path": str(screenshot_path) if screenshot_path else None,
                "valid": valid,
                "reason": reason,
                "sha256": sha256_file(screenshot_path)
                if valid and screenshot_path
                else None,
            }
        )

    structural_valid = (
        isinstance(raw_events, list)
        and order_valid
        and not invalid_timestamp_events
        and timestamps_monotonic
        and not invalid_screenshot_events
        and not invalid_provenance_events
        and not invalid_continuations
    )
    return {
        "valid": structural_valid and not missing_events,
        "structural_valid": structural_valid,
        "event_names": event_names,
        "required_order": list(required_order),
        "observed_required_order": observed_required_order,
        "missing_events": missing_events,
        "duplicate_events": duplicates,
        "order_valid": order_valid,
        "invalid_timestamp_events": invalid_timestamp_events,
        "timestamps_monotonic": timestamps_monotonic,
        "invalid_screenshot_events": invalid_screenshot_events,
        "screenshot_receipts": screenshot_receipts,
        "provenance_required": provenance_required,
        "invalid_provenance_events": invalid_provenance_events,
        "invalid_continuations": invalid_continuations,
        "provenance_receipts": provenance_receipts,
    }


def _exported_media_paths(home: Path) -> list[Path]:
    # Original audio currently preserves Opus or AAC in these two containers.
    return sorted(
        path
        for path in (home / "Downloads").rglob("*")
        if path.is_file() and path.suffix.lower() in {".mp4", ".mp3", ".opus", ".m4a"}
    )


def _persisted_state_snapshot(home: Path) -> dict[str, Any]:
    history_path = _application_data_path(home) / "download-history.json"
    media = []
    for path in _exported_media_paths(home):
        media.append(
            {
                "path": str(path.resolve()),
                "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    return {
        "captured_at": utc_now(),
        "history_path": str(history_path),
        "history_sha256": sha256_file(history_path) if history_path.is_file() else None,
        "media": media,
    }


def _history_persistence_receipt(
    home: Path,
    media_probes: list[dict[str, Any]],
    launches: list[dict[str, Any]],
    activity: str,
    restart_baseline: dict[str, Any] | None,
    *,
    expected_output_type: str | None,
    expected_description: str | None = None,
    expected_description_title: str | None = None,
    qt_restart_visibility_verified: bool | None = None,
) -> dict[str, Any]:
    history_path = _application_data_path(home) / "download-history.json"
    history_error = None
    payload: dict[str, Any] = {}
    if history_path.is_file():
        try:
            candidate = json.loads(history_path.read_text(encoding="utf-8"))
            if not isinstance(candidate, dict):
                raise TypeError("history root is not an object")
            payload = candidate
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            history_error = f"{type(exc).__name__}: {exc}"
    else:
        history_error = "history file is missing"
    items = payload.get("items") if isinstance(payload.get("items"), list) else []
    final_by_path = {
        str(Path(str(item["path"])).resolve()): item for item in media_probes
    }
    history_output_paths: list[str] = []
    matching_items: list[dict[str, Any]] = []
    matching_types: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        summary = item.get("vodforge_encoding_summary")
        output = summary.get("output") if isinstance(summary, dict) else None
        raw_path = output.get("Output file path") if isinstance(output, dict) else None
        if isinstance(raw_path, str) and raw_path:
            resolved = str(Path(raw_path).resolve())
            history_output_paths.append(resolved)
            if resolved in final_by_path:
                matching_items.append(item)
                matching_types[resolved] = str(
                    item.get("vodforge_output_type") or ""
                ).upper()
    baseline_media = {
        str(item.get("path")): item
        for item in (restart_baseline or {}).get("media", [])
        if isinstance(item, dict) and item.get("path")
    }
    media_stable = (
        bool(baseline_media)
        and set(baseline_media) == set(final_by_path)
        and all(
            baseline_media[path].get("sha256") == final_by_path[path].get("sha256")
            for path in baseline_media
        )
    )
    history_hash_stable = bool(
        restart_baseline and restart_baseline.get("history_sha256")
    ) and (
        restart_baseline.get("history_sha256")
        == (sha256_file(history_path) if history_path.is_file() else None)
    )
    loaded_after_restart = (
        qt_restart_visibility_verified
        if qt_restart_visibility_verified is not None
        else f"Loaded download history: {history_path}" in activity
    )
    restart_launches = [
        item
        for item in launches[1:]
        if item.get("reason") == "driver_requested_restart"
    ]
    allowed_suffixes = {
        "MP4": {".mp4"},
        "MP3": {".mp3"},
        "ORIGINAL AUDIO": {".opus", ".m4a"},
    }
    output_type_matches = bool(matching_items) and (
        all(
            str(item.get("vodforge_output_type") or "").upper()
            == expected_output_type.upper()
            for item in matching_items
        )
        if expected_output_type is not None
        else set(matching_types.values()) == set(allowed_suffixes)
    )
    media_extensions_match = bool(final_by_path) and all(
        Path(path).suffix.lower()
        in allowed_suffixes.get(matching_types.get(path, ""), set())
        for path in final_by_path
    )
    description_items = [
        item
        for item in matching_items
        if expected_description_title is None
        or item.get("title") == expected_description_title
    ]
    description_matches = expected_description is None or (
        bool(description_items)
        and all(
            str(item.get("description") or "") == expected_description
            for item in description_items
        )
    )
    verified = (
        len(launches) >= 2
        and bool(restart_launches)
        and history_error is None
        and bool(matching_items)
        and output_type_matches
        and media_extensions_match
        and description_matches
        and media_stable
        and history_hash_stable
        and loaded_after_restart
    )
    return {
        "verified": verified,
        "history_path": str(history_path),
        "history_error": history_error,
        "history_item_count": len(items),
        "matching_history_item_count": len(matching_items),
        "history_output_paths": history_output_paths,
        "expected_output_type": expected_output_type,
        "output_type_matches": output_type_matches,
        "media_extensions_match": media_extensions_match,
        "expected_description_sha256": hashlib.sha256(
            (expected_description or "").encode("utf-8")
        ).hexdigest()
        if expected_description is not None
        else None,
        "matching_item_description_matches": description_matches,
        "launch_count_at_least_two": len(launches) >= 2,
        "driver_requested_restart_launch_count": len(restart_launches),
        "loaded_after_restart": loaded_after_restart,
        "qt_restart_visibility_verified": qt_restart_visibility_verified,
        "media_hashes_stable_across_restart": media_stable,
        "history_hash_stable_across_restart": history_hash_stable,
        "pre_restart_snapshot": restart_baseline,
    }


def _library_description_visibility_receipt(
    *,
    state_paths: dict[str, str],
    driver_trace: dict[str, Any],
    launches: list[dict[str, Any]],
    session_nonce: str,
    expected_description: str,
    event_name: str = "library_description_observed",
) -> dict[str, Any]:
    """Validate the owned visibility receipt against UI and launch provenance."""

    events = driver_trace.get("events")
    events = events if isinstance(events, list) else []
    event = next(
        (
            item
            for item in events
            if isinstance(item, dict) and item.get("event") == event_name
        ),
        None,
    )
    errors: list[str] = []
    if event is None:
        return {
            "verified": False,
            "errors": [f"{event_name} event is missing"],
            "receipt_path": None,
        }
    launch = next(
        (item for item in launches if item.get("launch_id") == event.get("launch_id")),
        None,
    )
    if launch is None:
        errors.append("event launch is not one of the attested owned launches")
        window_token = str(event.get("window_title_token") or "")
    else:
        window_token = str(launch.get("window_token") or "")
    filename = (
        f"{QUALITY_E2E_LIBRARY_VISIBILITY_PREFIX}{session_nonce}-{window_token}.json"
    )
    receipt_path = Path(state_paths["tmp"]) / filename
    payload: dict[str, Any] = {}
    if receipt_path.parent.resolve() != Path(state_paths["tmp"]).resolve():
        errors.append("Library visibility receipt escapes the isolated tmp directory")
    elif receipt_path.is_symlink() or not receipt_path.is_file():
        errors.append("Library visibility receipt is missing or not a regular file")
    else:
        file_stat = receipt_path.stat(follow_symlinks=False)
        if os.name != "nt" and stat.S_IMODE(file_stat.st_mode) != 0o600:
            errors.append("Library visibility receipt permissions are not 0600")
        try:
            loaded = json.loads(receipt_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise TypeError("receipt root is not an object")
            payload = loaded
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            errors.append(
                f"Library visibility receipt could not be read: {type(exc).__name__}"
            )

    expected_description_sha256 = hashlib.sha256(
        expected_description.encode("utf-8")
    ).hexdigest()
    expected_title_sha256 = hashlib.sha256(
        LIBRARY_DESCRIPTION_STRESS_SELECTED_TITLE.encode("utf-8")
    ).hexdigest()
    renderer = (
        launch.get("attestation", {}).get("renderer", "tk")
        if isinstance(launch, dict) and isinstance(launch.get("attestation"), dict)
        else "tk"
    )
    if renderer == "qt":
        return _qt_library_description_visibility_receipt(
            payload=payload,
            errors=errors,
            event=event,
            receipt_path=receipt_path,
            session_nonce=session_nonce,
            window_token=window_token,
            expected_description=expected_description,
            expected_description_sha256=expected_description_sha256,
            expected_title_sha256=expected_title_sha256,
        )
    if renderer != "tk":
        errors.append("owned launch renderer is invalid")
    if payload.get("renderer", "tk") != "tk":
        errors.append("Library visibility receipt renderer does not match Tk launch")
    expected_values = {
        "session_nonce": session_nonce,
        "launch_id": event.get("launch_id"),
        "window_token": event.get("window_title_token"),
        "pid": event.get("pid"),
        "description_sha256": expected_description_sha256,
        "full_title_sha256": expected_title_sha256,
        "details_configured_height_px": 360,
        "expected_details_height_px": 360,
        "minimum_displayed_title_visible_lines": (QUALITY_E2E_MIN_TITLE_VISIBLE_LINES),
        "description_table_bottom_tolerance_px": (
            QUALITY_E2E_LIBRARY_BOTTOM_ALIGNMENT_TOLERANCE_PX
        ),
    }
    for key, expected in expected_values.items():
        if payload.get(key) != expected:
            errors.append(
                f"Library visibility receipt {key} mismatch: "
                f"expected={expected!r} observed={payload.get(key)!r}"
            )
    required_true = (
        "verified",
        "fixed_height_preserved",
        "description_heading_mapped_and_viewable",
        "description_body_mapped_and_viewable",
        "library_table_mapped_and_viewable",
        "tags_body_mapped_and_viewable",
        "description_heading_fully_inside_details",
        "tags_body_fully_inside_details",
        "description_body_fully_inside_details",
        "description_bottom_aligned_with_library_table",
        "description_body_larger_than_tags_body",
        "description_first_line_visible",
        "path_ellipsized",
        "title_ellipsized",
        "title_minimum_visible_lines_preserved",
        "library_projection_invariants_clean",
    )
    for key in required_true:
        if payload.get(key) is not True:
            errors.append(f"Library visibility receipt {key} is not true")

    displayed_title_visible_lines = payload.get("displayed_title_visible_lines")
    if isinstance(displayed_title_visible_lines, bool) or not isinstance(
        displayed_title_visible_lines, int
    ):
        errors.append(
            "Library visibility receipt displayed_title_visible_lines is invalid"
        )
    elif displayed_title_visible_lines < QUALITY_E2E_MIN_TITLE_VISIBLE_LINES:
        errors.append(
            "Library visibility receipt displayed title has fewer than "
            f"{QUALITY_E2E_MIN_TITLE_VISIBLE_LINES} measured visible lines"
        )

    geometry: dict[str, int] = {}
    for bounds_name in (
        "description_bounds",
        "library_table_bounds",
        "tags_body_bounds",
    ):
        bounds = payload.get(bounds_name)
        if not isinstance(bounds, dict):
            errors.append(f"Library visibility receipt {bounds_name} is invalid")
            continue
        for coordinate in ("x", "y", "width", "height"):
            value = bounds.get(coordinate)
            field_name = f"{bounds_name}.{coordinate}"
            if isinstance(value, bool) or not isinstance(value, int):
                errors.append(f"Library visibility receipt {field_name} is invalid")
                continue
            if coordinate in {"width", "height"} and value <= 0:
                errors.append(f"Library visibility receipt {field_name} is invalid")
                continue
            geometry[field_name] = value
    if len(geometry) == 12:
        observed_description_bottom = (
            geometry["description_bounds.y"] + geometry["description_bounds.height"]
        )
        observed_table_bottom = (
            geometry["library_table_bounds.y"] + geometry["library_table_bounds.height"]
        )
        observed_delta = observed_description_bottom - observed_table_bottom
        observed_description_height = geometry["description_bounds.height"]
        observed_tags_height = geometry["tags_body_bounds.height"]
        observed_description_tags_delta = (
            observed_description_height - observed_tags_height
        )
        expected_geometry_values = {
            "description_bottom_px": observed_description_bottom,
            "library_table_bottom_px": observed_table_bottom,
            "description_table_bottom_delta_px": observed_delta,
            "description_body_height_px": observed_description_height,
            "tags_body_height_px": observed_tags_height,
            "description_tags_height_delta_px": observed_description_tags_delta,
        }
        for key, expected in expected_geometry_values.items():
            if payload.get(key) != expected:
                errors.append(
                    f"Library visibility receipt {key} mismatch: "
                    f"expected={expected!r} observed={payload.get(key)!r}"
                )
        if abs(observed_delta) > QUALITY_E2E_LIBRARY_BOTTOM_ALIGNMENT_TOLERANCE_PX:
            errors.append(
                "Library visibility receipt Description bottom is not aligned with "
                "the Library table bottom"
            )
        if observed_description_tags_delta <= 0:
            errors.append(
                "Library visibility receipt Description body is not larger than "
                "the Tags body"
            )
    if event.get("observed_text") != expected_description:
        errors.append("UI event did not record the exact visible fixture description")
    canonical_run_ids = payload.get("library_projection_canonical_run_ids")
    projected_run_ids = payload.get("library_projection_projected_run_ids")
    violation_codes = payload.get("library_projection_violation_codes")
    statuses = payload.get("library_projection_statuses")
    if not isinstance(canonical_run_ids, list) or any(
        not isinstance(value, str) for value in canonical_run_ids
    ):
        errors.append("Library invariant canonical run IDs are invalid")
    if not isinstance(projected_run_ids, list) or any(
        not isinstance(value, str) for value in projected_run_ids
    ):
        errors.append("Library invariant projected run IDs are invalid")
    if not isinstance(violation_codes, list) or any(
        not isinstance(value, str) for value in violation_codes
    ):
        errors.append("Library invariant violation codes are invalid")
    if not isinstance(statuses, list) or any(
        not isinstance(value, str) for value in statuses
    ):
        errors.append("Library invariant statuses are invalid")
    if isinstance(canonical_run_ids, list) and isinstance(projected_run_ids, list):
        if canonical_run_ids != projected_run_ids:
            errors.append("Library invariant canonical/projected run IDs differ")
        if len(canonical_run_ids) != len(set(canonical_run_ids)):
            errors.append("Library invariant canonical run IDs are not unique")
        if len(projected_run_ids) != len(set(projected_run_ids)):
            errors.append("Library invariant projected run IDs are not unique")
    if violation_codes:
        errors.append("Library invariant receipt contains violation codes")
    return {
        "verified": not errors,
        "fixture_id": "generated-library-description-stress",
        "expected_description_sha256": expected_description_sha256,
        "expected_title_sha256": expected_title_sha256,
        "observed_description_sha256": payload.get("description_sha256"),
        "event_observed_text_matches": event.get("observed_text")
        == expected_description,
        "library_projection_invariants_clean": payload.get(
            "library_projection_invariants_clean"
        )
        is True,
        "receipt_path": str(receipt_path),
        "receipt_sha256": sha256_file(receipt_path)
        if receipt_path.is_file() and not receipt_path.is_symlink()
        else None,
        "receipt": payload,
        "errors": errors,
    }


def _qt_library_description_visibility_receipt(
    *,
    payload: dict[str, Any],
    errors: list[str],
    event: dict[str, Any],
    receipt_path: Path,
    session_nonce: str,
    window_token: str,
    expected_description: str,
    expected_description_sha256: str,
    expected_title_sha256: str,
) -> dict[str, Any]:
    """Recompute Qt's visible geometry from its private, owned launch receipt."""
    expected = {
        "schema_version": "1.0.0",
        "renderer": "qt",
        "session_nonce": session_nonce,
        "launch_id": event.get("launch_id"),
        "window_token": window_token,
        "pid": event.get("pid"),
        "description_sha256": expected_description_sha256,
        "full_title_sha256": expected_title_sha256,
        "details_configured_height_px": 360,
        "minimum_displayed_title_visible_lines": QUALITY_E2E_MIN_TITLE_VISIBLE_LINES,
        "description_table_bottom_tolerance_px": QUALITY_E2E_LIBRARY_BOTTOM_ALIGNMENT_TOLERANCE_PX,
    }
    for key, value in expected.items():
        if payload.get(key) != value:
            errors.append(f"Qt Library visibility receipt {key} mismatch")
    for key in (
        "verified",
        "rail_mapped_and_viewable",
        "description_heading_mapped_and_viewable",
        "description_body_mapped_and_viewable",
        "library_table_mapped_and_viewable",
        "description_heading_fully_inside_details",
        "description_viewport_fully_inside_details",
        "description_first_line_visible",
        "title_ellipsized",
        "path_ellipsized",
        "library_projection_invariants_clean",
    ):
        if payload.get(key) is not True:
            errors.append(f"Qt Library visibility receipt {key} is not true")
    pinned_footer = payload.get("layout_contract") == "qt_reader_with_pinned_footer"
    bounds: dict[str, dict[str, int]] = {}
    required_bounds = (
        "rail_bounds",
        "details_bounds",
        "library_table_bounds",
        "description_heading_bounds",
        "description_viewport_bounds",
        "description_text_bounds",
    ) + (("footer_bounds", "footer_action_bounds") if pinned_footer else ())
    for key in required_bounds:
        value = payload.get(key)
        if not isinstance(value, dict) or any(
            type(value.get(axis)) is not int
            or (axis in {"width", "height"} and value[axis] <= 0)
            for axis in ("x", "y", "width", "height")
        ):
            errors.append(f"Qt Library visibility receipt {key} is invalid")
        else:
            bounds[key] = value
    if len(bounds) == len(required_bounds):
        rail = bounds["rail_bounds"]
        details = bounds["details_bounds"]
        table = bounds["library_table_bounds"]
        heading = bounds["description_heading_bounds"]
        viewport = bounds["description_viewport_bounds"]
        body = bounds["description_text_bounds"]

        def inside(inner: dict[str, int], outer: dict[str, int]) -> bool:
            return (
                inner["x"] >= outer["x"]
                and inner["y"] >= outer["y"]
                and inner["x"] + inner["width"] <= outer["x"] + outer["width"]
                and inner["y"] + inner["height"] <= outer["y"] + outer["height"]
            )

        bottom = viewport["y"] + viewport["height"]
        table_bottom = table["y"] + table["height"]
        delta = bottom - table_bottom
        minimum_details_height = 360
        alignment_delta = delta
        if pinned_footer:
            footer = bounds["footer_bounds"]
            action = bounds["footer_action_bounds"]
            details_bottom = details["y"] + details["height"]
            alignment_delta = footer["y"] + footer["height"] - table_bottom
            gap_delta = footer["y"] - details_bottom - 8
            # The rail pins actions to the table bottom and gives the reader
            # the remaining height. Recompute this contract, never trust flags.
            minimum_details_height = min(
                360, table_bottom - footer["height"] - 8 - details["y"]
            )
            if (
                not inside(footer, rail)
                or not inside(action, footer)
                or payload.get("footer_mapped_and_viewable") is not True
                or payload.get("footer_action_mapped_and_viewable") is not True
                or viewport["height"] < 120
                or abs(gap_delta) > QUALITY_E2E_LIBRARY_BOTTOM_ALIGNMENT_TOLERANCE_PX
                or abs(bottom - details_bottom)
                > QUALITY_E2E_LIBRARY_BOTTOM_ALIGNMENT_TOLERANCE_PX
            ):
                errors.append("Qt Library pinned footer geometry is invalid")
            for key, value in (
                ("footer_table_bottom_delta_px", alignment_delta),
                ("reader_footer_gap_delta_px", gap_delta),
                ("details_minimum_available_height_px", minimum_details_height),
                ("minimum_description_viewport_height_px", 120),
            ):
                if payload.get(key) != value:
                    errors.append(f"Qt Library visibility receipt {key} mismatch")
        if details["height"] < minimum_details_height or not inside(details, rail):
            errors.append("Qt Library details panel geometry is invalid")
        if not inside(heading, details) or not inside(viewport, details):
            errors.append("Qt Library description geometry is invalid")
        if not (viewport["y"] <= body["y"] < bottom):
            errors.append("Qt Library first description line is outside the viewport")
        if abs(alignment_delta) > QUALITY_E2E_LIBRARY_BOTTOM_ALIGNMENT_TOLERANCE_PX:
            errors.append("Qt Library description/footer bottom is not table aligned")
        for key, value in (
            ("details_height_px", details["height"]),
            ("description_bottom_px", bottom),
            ("library_table_bottom_px", table_bottom),
            ("description_table_bottom_delta_px", delta),
        ):
            if payload.get(key) != value:
                errors.append(f"Qt Library visibility receipt {key} mismatch")
    lines = payload.get("displayed_title_visible_lines")
    if type(lines) is not int or lines < QUALITY_E2E_MIN_TITLE_VISIBLE_LINES:
        errors.append("Qt Library visible title has too few lines")
    if event.get("observed_text") != expected_description:
        errors.append("UI event did not record the exact visible fixture description")
    selected_owner_hash = payload.get("selected_owner_sha256")
    if (
        not isinstance(selected_owner_hash, str)
        or len(selected_owner_hash) != 64
        or any(char not in "0123456789abcdef" for char in selected_owner_hash)
        or selected_owner_hash != payload.get("projected_owner_sha256")
    ):
        errors.append("Qt Library selected owner differs from projected owner")
    canonical = payload.get("library_projection_canonical_run_ids")
    projected = payload.get("library_projection_projected_run_ids")
    violations = payload.get("library_projection_violation_codes")
    if (
        not isinstance(canonical, list)
        or not isinstance(projected, list)
        or any(not isinstance(value, str) for value in canonical + projected)
        or canonical != projected
        or len(canonical) != len(set(canonical))
        or violations != []
    ):
        errors.append("Qt Library projection invariants are invalid")
    return {
        "verified": not errors,
        "fixture_id": "generated-library-description-stress",
        "expected_description_sha256": expected_description_sha256,
        "expected_title_sha256": expected_title_sha256,
        "observed_description_sha256": payload.get("description_sha256"),
        "event_observed_text_matches": event.get("observed_text")
        == expected_description,
        "library_projection_invariants_clean": not errors,
        "receipt_path": str(receipt_path),
        "receipt_sha256": sha256_file(receipt_path)
        if receipt_path.is_file() and not receipt_path.is_symlink()
        else None,
        "receipt": payload,
        "errors": errors,
    }


def _finding(evidence: list[str], *, evidence_gap_only: bool) -> dict[str, Any]:
    if evidence_gap_only:
        return {
            "id": "E2E-PACKAGED-EVIDENCE-GAP-001",
            "title": "Packaged VODForge journey lacks complete automatable UI evidence",
            "classification": "maintainability risk",
            "severity": "medium",
            "area": "packaged UI accessibility and end-to-end testability",
            "reproduction": [
                "Run ./engineering-quality/run packaged-e2e --profile smoke --artifact dist/VODForge.app.",
                "Drive the listed journey through the visible packaged UI.",
                "Inspect the missing UI events and saved accessibility/screenshot receipts.",
            ],
            "evidence": evidence,
            "suggested_fix": "Check accessible names and keyboard activation for the navigation and run controls. Repeat the signed journey with the corrected input.",
            "scenario_id": "packaged_app_e2e.full_journey",
        }
    return {
        "id": "E2E-PACKAGED-JOURNEY-001",
        "title": "Packaged VODForge did not complete the required UI-to-committed-media journey",
        "classification": "reliability defect",
        "severity": "high",
        "area": "packaged VODForge application UI-to-media journey",
        "reproduction": [
            "Run ./engineering-quality/run packaged-e2e --artifact dist/VODForge.app.",
            "Drive the listed UI journey and write driver-events.json through the UI driver protocol.",
            "Inspect e2e-result.json and packaged diagnostics.",
        ],
        "evidence": evidence,
        "suggested_fix": "Repair the first missing artifact/UI/worker/output/cleanup receipt; do not substitute the headless layer for this full-app failure.",
        "scenario_id": "packaged_app_e2e.full_journey",
    }


def _launch(
    executable: Path,
    env: dict[str, str],
    stdout_path: Path,
    stderr_path: Path,
) -> tuple[subprocess.Popen[bytes], Any, Any]:
    stdout_handle = stdout_path.open("ab")
    stderr_handle = stderr_path.open("ab")
    try:
        if sys.platform == "win32":
            from .windows_e2e_platform import launch_owned_windows

            process = launch_owned_windows(
                executable, env, stdout_handle, stderr_handle
            )
        else:
            process = subprocess.Popen(
                [str(executable)],
                env=env,
                cwd=executable.parents[3],
                stdin=subprocess.DEVNULL,
                stdout=stdout_handle,
                stderr=stderr_handle,
                start_new_session=True,
            )
    except Exception:
        stdout_handle.close()
        stderr_handle.close()
        raise
    return process, stdout_handle, stderr_handle


class _OwnedLaunchRegistry:
    """Own only process groups created and attested by this E2E session."""

    def __init__(self, sampler: ResourceSampler) -> None:
        self._runtimes: list[
            tuple[subprocess.Popen[bytes], dict[str, Any], Any, Any]
        ] = []
        self._sampler = sampler
        self.resources: dict[str, Any] | None = None
        self.cleanup_receipts: list[dict[str, Any]] = []

    def __enter__(self) -> Self:
        return self

    def register(
        self,
        process: subprocess.Popen[bytes],
        launch: dict[str, Any],
        stdout_handle: Any,
        stderr_handle: Any,
    ) -> None:
        self._runtimes.append((process, launch, stdout_handle, stderr_handle))

    def cleanup(self) -> None:
        for process, launch, stdout_handle, stderr_handle in self._runtimes:
            survivors = owned_group_survivors(launch)
            if survivors:
                self.cleanup_receipts.append(terminate_owned_group(process, launch))
            launch["group_survivors_after_exit"] = owned_group_survivors(launch)
            if sys.platform == "win32" and not launch["group_survivors_after_exit"]:
                from .windows_e2e_platform import close_owned_windows_job

                close_owned_windows_job(launch)
            stdout_handle.close()
            stderr_handle.close()

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        try:
            self.cleanup()
        finally:
            self.resources = self._sampler.stop()


def _application_data_path(home: Path) -> Path:
    if sys.platform == "win32":
        return home / "AppData" / "Local" / "VODForge"
    return home / "Library" / "Application Support" / "VODForge"


def _isolated_state_paths(workspace: Path) -> dict[str, str]:
    root = workspace.resolve()
    home = (root / "home").resolve()
    tmp = (root / "tmp").resolve()
    application_data = _application_data_path(home)
    diagnostics = (
        application_data / "logs"
        if sys.platform == "win32"
        else home / "Library" / "Logs" / "VODForge"
    )
    return {
        "isolation_root": str(root),
        "home": str(home),
        "xdg_data": str((home / ".local" / "share").resolve()),
        "local_app_data": str((home / "AppData" / "Local").resolve()),
        "application_data": str(application_data.resolve()),
        "history": str((application_data / "download-history.json").resolve()),
        "diagnostics": str(diagnostics.resolve()),
        "diagnostics_log": str((diagnostics / "latest.log").resolve()),
        "output": str((home / "Downloads").resolve()),
        "tmp": str(tmp),
    }


def _write_session(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    json_dump(temporary, payload)
    temporary.chmod(0o600)
    os.replace(temporary, path)


def _launch_and_attest(
    *,
    executable: Path,
    base_environment: dict[str, str],
    receipt: dict[str, Any],
    state_paths: dict[str, str],
    session_nonce: str,
    launch_sequence: int,
    stdout_path: Path,
    stderr_path: Path,
) -> tuple[subprocess.Popen[bytes], Any, Any, dict[str, Any], dict[str, str]]:
    launch_id = uuid.uuid4().hex
    window_token = f"VFQ-{session_nonce[:12]}-L{launch_sequence}"
    attestation_path = (
        Path(state_paths["tmp"]) / f"vodforge-e2e-attestation-{session_nonce}.json"
    )
    if attestation_path.exists() or attestation_path.is_symlink():
        attestation_path.unlink()
    environment = base_environment.copy()
    environment.update(
        {
            "VODFORGE_QUALITY_E2E_SESSION_NONCE": session_nonce,
            "VODFORGE_QUALITY_E2E_WINDOW_TOKEN": window_token,
            "VODFORGE_QUALITY_E2E_LAUNCH_ID": launch_id,
        }
    )
    process, stdout_handle, stderr_handle = _launch(
        executable, environment, stdout_path, stderr_path
    )
    try:
        launch = attest_owned_launch(
            process,
            expected_executable=executable,
            expected_executable_sha256=str(receipt["executable_sha256"]),
            expected_bundle_tree_sha256=str(receipt["bundle_tree"]["sha256"]),
            expected_app_version=str(receipt["runtime_version"]),
            expected_environment=environment,
            state_paths=state_paths,
            session_nonce=session_nonce,
            launch_id=launch_id,
            launch_sequence=launch_sequence,
            window_token=window_token,
            attestation_path=attestation_path,
        )
    except Exception:
        provisional = {
            "pid": process.pid,
            "pgid": process.pid,
            # The launch created a new process group whose id is this direct
            # child's pid. Zero allows cleanup of only that newly-created group
            # even when live attestation failed before psutil exposed a time.
            "create_time": 0.0,
        }
        if sys.platform == "win32":
            from .windows_e2e_platform import close_owned_windows_job, job_token

            provisional["windows_job_token"] = job_token(process.pid)
        terminate_owned_group(process, provisional)
        if sys.platform == "win32":
            close_owned_windows_job(provisional)
        stdout_handle.close()
        stderr_handle.close()
        raise
    if sys.platform == "win32":
        from .windows_e2e_platform import job_token

        launch["windows_job_token"] = job_token(process.pid)
    return process, stdout_handle, stderr_handle, launch, environment


def _continuation_fixture_port(session: dict[str, Any] | None) -> int:
    if session is None:
        return 0
    parsed = urlsplit(str(session.get("input_url") or ""))
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path != SLOW_LIBRARY_DESCRIPTION_STRESS_ROUTE
        or parsed.port is None
        or parsed.port == 0
    ):
        raise ValueError("Resume requires its original loopback fixture origin")
    return parsed.port


def _continuation_restart_baseline(
    launches: list[dict[str, Any]],
) -> dict[str, Any] | None:
    # A battery pause before exports finish is not the journey's history baseline.
    # Preserve the original baseline only after an actual requested restart.
    return next(
        (
            before.get("pre_restart_state")
            for before, after in pairwise(launches)
            if after.get("reason") == "driver_requested_restart"
            and before.get("pre_restart_state")
        ),
        None,
    )


def _load_resumable_session(
    path: Path, args: argparse.Namespace, *, preserve: bool = True
) -> dict[str, Any]:
    """Resume evidence, never adopt a live process or replace an earlier receipt."""
    from .candidate_artifact import load_and_verify_candidate

    path = path.resolve()
    session = json.loads(path.read_text(encoding="utf-8"))
    directory = path.parent
    if args.output_dir is not None and args.output_dir.resolve() != directory:
        raise ValueError("Resume output must be the original session directory")
    if session.get("session_dir") != str(directory):
        raise ValueError("Resume session directory does not match its receipt")
    if (
        session.get("e2e_profile") != args.profile
        or session.get("telemetry_mode") != args.telemetry
    ):
        raise ValueError("Resume must retain the original journey and telemetry mode")
    if session.get("current_launch") or session.get("driver_ready"):
        raise ValueError("Resume requires a finalized session")
    launches = session.get("launches") or []
    if not launches or any(
        item.get("verified") is not True
        or item.get("returncode") != 0
        or item.get("group_survivors_after_exit")
        for item in launches
    ):
        raise ValueError("Resume requires verified clean exits for every prior launch")
    paths = session["state_paths"]
    root = Path(paths["isolation_root"])
    if (
        not root.is_absolute()
        or root.is_symlink()
        or not root.is_dir()
        or root != root.resolve()
        or paths != _isolated_state_paths(root)
    ):
        raise ValueError("Resume requires the original isolated state layout")
    if root.parent.name != ".runs":
        # Current workspaces use a short private temp root. Its retained receipt
        # must identify that exact root; a directory name alone is not ownership.
        workspace_receipt = directory / "workspace.json"
        try:
            if workspace_receipt.is_symlink() or not workspace_receipt.is_file():
                raise ValueError("Resume workspace receipt is not a regular file")
            workspace = json.loads(workspace_receipt.read_text(encoding="utf-8"))
            owned = (
                root.name.startswith("vfq-")
                and isinstance(workspace, dict)
                and workspace.get("run_root") == str(root)
                and workspace.get("retained_for_evidence") is True
                and isinstance(workspace.get("run_id"), str)
                and bool(workspace["run_id"])
            )
        except (OSError, ValueError) as exc:
            raise ValueError("Resume requires its retained workspace receipt") from exc
        if not owned:
            raise ValueError("Resume workspace receipt does not identify its root")
    binding = session.get("candidate_binding") or {}
    if args.candidate is None or binding.get("verified") is not True:
        raise ValueError("Resume requires a frozen verified candidate")
    candidate = load_and_verify_candidate(args.candidate.resolve())
    readback = candidate.get("readback_verification") or {}
    if (
        readback.get("verified") is not True
        or candidate["candidate_id"] != binding.get("candidate_id")
        or readback.get("archive_sha256") != binding.get("archive_sha256")
        or readback.get("bundle_tree_sha256") != binding.get("bundle_tree_sha256")
        or not isinstance(binding.get("source_commit"), str)
        or candidate.get("source", {}).get("commit") != binding.get("source_commit")
    ):
        raise ValueError("Resume candidate differs from the original candidate")
    artifact = Path(binding["artifact_path"])
    if not artifact.resolve().is_relative_to(root.resolve() / "candidate-artifact"):
        raise ValueError("Resume artifact escaped its isolation root")
    if not _artifact_integrity_receipt(artifact, session["artifact_receipt"])[
        "verified"
    ]:
        raise ValueError("Resume extracted artifact has changed")
    trace = json.loads((directory / "driver-events.json").read_text(encoding="utf-8"))
    validation = _validate_driver_trace(
        trace,
        profile=args.profile,
        session_dir=directory,
        session_nonce=session["session_nonce"],
        launches=launches,
        continuations=session.get("continuations"),
    )
    if not validation["structural_valid"]:
        raise ValueError("Resume prior evidence has invalid provenance or screenshots")
    _continuation_fixture_port(session)
    if not preserve:
        return session
    # Preserve the failed/partial wrapper and its exact trace before appending.
    archive = directory / f"continuation-{len(launches)}"
    originals: dict[str, bytes] = {}
    for name in (
        "session.json",
        "e2e-result.json",
        "driver-events.json",
        "summary.md",
        "app.stdout.log",
        "app.stderr.log",
    ):
        source = directory / name
        if source.is_symlink() or (source.exists() and not source.is_file()):
            raise ValueError("retained continuation source is not a regular file")
        if source.is_file():
            originals[name] = source.read_bytes()
    if archive.is_symlink() or (archive.exists() and not archive.is_dir()):
        raise ValueError("retained continuation archive is not a real directory")
    if archive.exists():
        # A refused preflight may already have preserved these originals.
        # Reuse only their exact names and bytes; never replace a prior archive.
        entries = list(archive.iterdir())
        if {entry.name for entry in entries} != set(originals) or any(
            entry.is_symlink()
            or not entry.is_file()
            or entry.read_bytes() != originals[entry.name]
            for entry in entries
        ):
            raise ValueError("retained continuation originals have changed")
    else:
        archive.mkdir(exist_ok=False)
        for name, data in originals.items():
            (archive / name).write_bytes(data)
    session["continuation_receipt"] = str(archive / "e2e-result.json")
    session["continuation_receipt_sha256"] = sha256_file(archive / "e2e-result.json")
    return session


def continuation_plan(args: argparse.Namespace) -> dict[str, Any]:
    """Inspect retained candidate-bound coverage without archiving or launching.

    This is a continuation plan, never release acceptance or cross-candidate
    substitution. Original partial/failed receipts retain their actual status.
    """
    if args.resume is None:
        raise ValueError("A continuation plan requires --resume")
    session = _load_resumable_session(args.resume, args, preserve=False)
    directory = Path(session["session_dir"])
    trace = json.loads((directory / "driver-events.json").read_text(encoding="utf-8"))
    validation = _validate_driver_trace(
        trace,
        profile=args.profile,
        session_dir=directory,
        session_nonce=session["session_nonce"],
        launches=session["launches"],
        continuations=session.get("continuations"),
    )
    remaining = validation["missing_events"]
    return {
        "kind": "candidate_bound_continuation_plan",
        "release_acceptance": False,
        "candidate_binding": session["candidate_binding"],
        "session": str(args.resume.resolve()),
        "original_receipts": [
            {"path": str(directory / name), "sha256": sha256_file(directory / name)}
            for name in ("session.json", "e2e-result.json", "driver-events.json")
        ],
        "retained_observations": validation["observed_required_order"],
        "remaining_observations": remaining,
        "next_observation": remaining[0] if remaining else None,
        "fixture_port": _continuation_fixture_port(session),
        "launch_readiness": "not checked; no process, fixture or telemetry access started",
        "limits": "Same candidate/profile only. Independent updater or older-source receipts require separate reconciliation; missing observations remain required.",
    }


def run_packaged_e2e_session(
    args: argparse.Namespace, *, repo_root: Path, harness_root: Path
) -> int:
    if getattr(args, "plan_only", False):
        print(json.dumps(continuation_plan(args), indent=2))
        return 0
    if sys.platform not in {"darwin", "win32"}:
        print(
            "[e2e] packaged E2E requires macOS or Windows; no headless result is substituted",
            file=sys.stderr,
        )
        return 2
    # Validate launch prerequisites before archiving or rewriting a resumed
    # session. A refused launch must leave the previous evidence resumable.
    telemetry_mode = getattr(args, "telemetry", "off")
    if args.profile == "telemetry" and telemetry_mode != "preview":
        raise ValueError("The telemetry journey requires --telemetry preview")
    if telemetry_mode == "preview":
        key = os.environ.get("VODFORGE_QA_ACCESS_KEY", "")
        if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("Preview E2E requires the private QA access key")
    resumed: dict[str, Any] | None = None
    resume_path = getattr(args, "resume", None)
    if resume_path is not None:
        resumed = _load_resumable_session(resume_path, args)
    timestamp = (
        time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        + f"{time.time_ns() % 1_000_000_000:09d}Z"
    )
    session_dir = (
        Path(resumed["session_dir"])
        if resumed
        else (
            args.output_dir or (harness_root / "reports" / f"{timestamp}-packaged-e2e")
        ).resolve()
    )
    session_dir.mkdir(parents=True, exist_ok=True)
    workspace = (
        Path(resumed["state_paths"]["isolation_root"])
        if resumed
        else create_quality_workspace(session_dir, f"{timestamp}-packaged-e2e")
    )
    workspace.mkdir(parents=True, exist_ok=True)
    candidate_path: Path | None = None
    candidate_binding: dict[str, Any]
    if resumed:
        candidate_path = args.candidate.resolve()
        artifact = Path(resumed["candidate_binding"]["artifact_path"])
        candidate_binding = resumed["candidate_binding"].copy()
        artifact_policy = str(candidate_binding["artifact_policy"])
    elif args.candidate is not None:
        from .candidate_artifact import materialize_candidate_for_e2e

        candidate_path = (
            (repo_root / args.candidate).resolve()
            if not args.candidate.is_absolute()
            else args.candidate.resolve()
        )
        artifact, candidate_binding = materialize_candidate_for_e2e(
            candidate_path, workspace / "candidate-artifact"
        )
        artifact_policy = str(candidate_binding["artifact_policy"])
    else:
        requested_artifact = args.artifact or Path("dist/VODForge.app")
        artifact = (
            (repo_root / requested_artifact).resolve()
            if not requested_artifact.is_absolute()
            else requested_artifact.resolve()
        )
        artifact_policy = args.artifact_policy
        candidate_binding = {
            "verified": False,
            "status": "unproven",
            "reason": "direct app bundle was not materialized from a frozen candidate receipt",
            "artifact_path": str(artifact),
        }
    state_paths = _isolated_state_paths(workspace)
    home = Path(state_paths["home"])
    tmp = Path(state_paths["tmp"])
    fixtures = workspace / "fixtures"
    for path in (home, tmp, fixtures, home / "Downloads", session_dir / "ui"):
        path.mkdir(parents=True, exist_ok=True)
    receipt = _artifact_receipt(
        artifact,
        repo_root,
        artifact_policy=artifact_policy,
        expected_source_commit=(
            candidate_binding.get("source_commit")
            if candidate_binding.get("verified") is True
            else None
        ),
        retained_source=candidate_binding.get("retained_source"),
    )
    if candidate_binding.get("verified") is True and (
        candidate_binding.get("bundle_tree_sha256")
        != receipt.get("bundle_tree", {}).get("sha256")
    ):
        raise RuntimeError(
            "fresh candidate extraction does not match the inspected app bundle"
        )
    if not receipt["verified"]:
        raise RuntimeError(
            "packaged E2E refused to launch because the artifact does not satisfy "
            f"the {artifact_policy} identity policy"
        )
    preexisting_processes = preexisting_vodforge_processes(
        Path(str(receipt["executable"]))
    )
    if preexisting_processes:
        raise RuntimeError(
            "packaged E2E refused to launch because another VODForge process is "
            f"already running; no process was changed: {preexisting_processes}"
        )
    fixture_manifest = (
        resumed["fixture_manifest"]
        if resumed
        else generate_fixtures(
            fixtures,
            deep=False,
            ffmpeg_path=str(receipt["bundled_dependencies"]["ffmpeg"]["path"]),
            ffprobe_path=str(receipt["bundled_ffprobe"]["path"]),
        )
    )
    driver_events_path = session_dir / "driver-events.json"
    control_path = session_dir / "control.json"
    if not resumed:
        json_dump(driver_events_path, {"events": [], "screenshots": [], "notes": []})
    json_dump(control_path, {"action": "running"})
    env = os.environ.copy()
    if sys.platform == "win32":
        env.update(
            {
                "USERPROFILE": state_paths["home"],
                "APPDATA": str(home / "AppData" / "Roaming"),
            }
        )
    env.update(
        {
            "HOME": state_paths["home"],
            "XDG_DATA_HOME": state_paths["xdg_data"],
            "LOCALAPPDATA": state_paths["local_app_data"],
            "TMPDIR": state_paths["tmp"],
            "TMP": state_paths["tmp"],
            "TEMP": state_paths["tmp"],
            "VODFORGE_QUALITY_E2E": "1",
            "VODFORGE_QUALITY_E2E_ISOLATION_ROOT": state_paths["isolation_root"],
        }
    )
    if telemetry_mode == "preview":
        env.pop("VODFORGE_DISABLE_TELEMETRY", None)
        env["VODFORGE_QA_PREVIEW_TELEMETRY"] = "1"
        env["VODFORGE_QA_PROFILE"] = state_paths["application_data"]
    else:
        env["VODFORGE_DISABLE_TELEMETRY"] = "1"
        env.pop("VODFORGE_QA_PREVIEW_TELEMETRY", None)
    session_nonce = resumed["session_nonce"] if resumed else secrets.token_hex(16)
    started_at = utc_now()
    started = time.monotonic()
    sampler = ResourceSampler(workspace).start()
    launches: list[dict[str, Any]] = list(resumed["launches"]) if resumed else []
    restart_baseline = _continuation_restart_baseline(launches)
    timed_out = False
    with (
        _OwnedLaunchRegistry(sampler) as owned_registry,
        FixtureHTTPServer(
            fixtures,
            slow_chunk_delay=0.25,
            listen_port=_continuation_fixture_port(resumed),
        ) as server,
    ):
        required_ui_events = _required_ui_events(args.profile)
        journey = [
            "Observe the packaged VODForge window and record app_visible.",
            "Paste input_url into the visible URL field and record url_entered.",
            "Open Settings, inspect/change a real setting, close it, and record settings_observed.",
            "Start Forge and record forge_started.",
            "Observe real progress/status from the worker and record progress_observed.",
            "Wait for a truthful completion state and record completion_observed.",
            "Use Command+2 to open Library, observe the completed item, then record library_observed.",
            "For Qt, open Library → Folders, select the canonical export, and open the Description tab; All Media details alone do not create the Folder Inspector geometry receipt. Verify the DESCRIPTION heading and exact fixture description, then record library_description_observed.",
            "Request normal app shutdown, set control action to relaunch, and record shutdown_requested plus restart_requested.",
            "After restart, reopen Library → Folders → saved export → Description so this launch writes its own visibility receipt. Verify history/output, then record restart_observed with --observed-text set to the exact visible fixture description.",
            "Quit normally again and set control action to finish.",
        ]
        if args.profile in {"deep", "telemetry"}:
            journey[8:8] = [
                "Start slow_input_url and record slow_run_started once transfer is active.",
                "Submit queued_input_url while the slow run remains active; observe a real queued card and record second_run_queued. These dedicated URLs must not be used for earlier preset exports.",
                "Cancel the active run through the visible UI and record cancellation_requested.",
                "Observe a clean stopped/cancelled state with no committed partial and record cancellation_observed.",
                "Observe the queued run advance into active work and record queued_run_started.",
                "Wait for the queued run to complete and record queued_run_completion_observed.",
            ]
        if args.profile == "telemetry":
            journey.insert(
                8,
                "Record the telemetry profile actions in required_ui_events: MP4/MP3/Original playback, MP3/Original/local conversion, controlled failure/retry, and Cloud interest. Capture preview D1 checkpoints alongside the actual UI actions.",
            )
            journey.extend(
                [
                    "After restart (launch 2), disable analytics in Settings, quit normally and relaunch (launch 3); exercise actions, record consent_denied_observed and capture denied.json.",
                    "Quit normally, set control to {action: relaunch, telemetry: off}, then record telemetry_disabled_observed in that owned disabled launch; capture disabled.json and finish.",
                ]
            )
        session = {
            "schema_version": "1.0.0",
            "e2e_profile": args.profile,
            "telemetry_mode": telemetry_mode,
            "session_dir": str(session_dir),
            "session_nonce": session_nonce,
            "driver_ready": False,
            "driver_block_reason": "waiting_for_owned_process_attestation",
            "artifact_receipt": receipt,
            "candidate_binding": candidate_binding,
            "state_paths": state_paths,
            "preexisting_vodforge_processes": preexisting_processes,
            "fixture_manifest": fixture_manifest,
            "expected_output_root": str(home / "Downloads"),
            "expected_output_type": "MP4",
            **_packaged_fixture_session_fields(server.url),
            "view_shortcuts": {
                "forge": "Command+1",
                "library": "Command+2",
                "activity": "Command+3",
            },
            "driver_events_path": str(driver_events_path),
            "control_path": str(control_path),
            "required_ui_events": sorted(required_ui_events),
            "journey": journey,
        }
        session_path = session_dir / "session.json"
        if resumed:
            session["continuations"] = [
                *resumed.get("continuations", []),
                {
                    "recorded_at": utc_now(),
                    "prior_launch_count": len(launches),
                    "prior_receipt": resumed["continuation_receipt"],
                    "prior_receipt_sha256": resumed["continuation_receipt_sha256"],
                },
            ]
        _write_session(session_path, session)
        print(f"[e2e] session={session_path}", flush=True)
        print("[e2e] driver_ready=false; do not drive the app", flush=True)
        executable = Path(receipt["executable"])
        process, stdout_handle, stderr_handle, launch, _launch_environment = (
            _launch_and_attest(
                executable=executable,
                base_environment=env,
                receipt=receipt,
                state_paths=state_paths,
                session_nonce=session_nonce,
                launch_sequence=len(launches) + 1,
                stdout_path=session_dir / "app.stdout.log",
                stderr_path=session_dir / "app.stderr.log",
            )
        )
        launch["started_at"] = utc_now()
        launches.append(launch)
        owned_registry.register(process, launch, stdout_handle, stderr_handle)
        session.update(
            {
                "driver_ready": True,
                "driver_block_reason": None,
                "current_launch": launch,
                "launches": launches,
            }
        )
        _write_session(session_path, session)
        print(
            f"[e2e] driver_ready=true pid={launch['pid']} "
            f"launch_id={launch['launch_id']} window={launch['window_title']}",
            flush=True,
        )
        print(f"[e2e] input_url={session['input_url']}", flush=True)
        print(f"[e2e] driver_events={driver_events_path}", flush=True)
        deadline = time.monotonic() + int(args.timeout)
        last_notice = 0.0
        while time.monotonic() < deadline:
            action = "running"
            try:
                action = str(
                    json.loads(control_path.read_text(encoding="utf-8")).get("action")
                    or "running"
                )
            except (AttributeError, json.JSONDecodeError, OSError, TypeError):
                pass
            returncode = process.poll()
            if returncode is not None:
                launches[-1].update(
                    {"completed_at": utc_now(), "returncode": returncode}
                )
                session.update(
                    {
                        "driver_ready": False,
                        "driver_block_reason": "current_launch_exited",
                        "current_launch": None,
                        "launches": launches,
                    }
                )
                _write_session(session_path, session)
                stdout_handle.close()
                stderr_handle.close()
                if action == "relaunch":
                    control = json.loads(control_path.read_text(encoding="utf-8"))
                    if control.get("telemetry") == "off":
                        env["VODFORGE_DISABLE_TELEMETRY"] = "1"
                    pre_restart_state = _persisted_state_snapshot(home)
                    if restart_baseline is None:
                        restart_baseline = pre_restart_state
                    launches[-1]["pre_restart_state"] = pre_restart_state
                    json_dump(control_path, {"action": "running"})
                    (
                        process,
                        stdout_handle,
                        stderr_handle,
                        launch,
                        _launch_environment,
                    ) = _launch_and_attest(
                        executable=executable,
                        base_environment=env,
                        receipt=receipt,
                        state_paths=state_paths,
                        session_nonce=session_nonce,
                        launch_sequence=len(launches) + 1,
                        stdout_path=session_dir / "app.stdout.log",
                        stderr_path=session_dir / "app.stderr.log",
                    )
                    launch.update(
                        {
                            "started_at": utc_now(),
                            "reason": "driver_requested_restart",
                        }
                    )
                    launches.append(launch)
                    owned_registry.register(
                        process, launch, stdout_handle, stderr_handle
                    )
                    session.update(
                        {
                            "driver_ready": True,
                            "driver_block_reason": None,
                            "current_launch": launch,
                            "launches": launches,
                        }
                    )
                    _write_session(session_path, session)
                    print(
                        f"[e2e] driver_ready=true pid={launch['pid']} "
                        f"launch_id={launch['launch_id']} window={launch['window_title']}",
                        flush=True,
                    )
                    continue
                break
            if time.monotonic() - last_notice >= 15:
                print(
                    f"[e2e] app pid={process.pid} elapsed={time.monotonic() - started:.0f}s action={action}",
                    flush=True,
                )
                last_notice = time.monotonic()
            time.sleep(0.25)
        else:
            timed_out = True
            owned_registry.cleanup_receipts.append(
                terminate_owned_group(process, launches[-1])
            )
            launches[-1].update(
                {
                    "completed_at": utc_now(),
                    "returncode": process.poll(),
                    "timed_out": True,
                }
            )
            stdout_handle.close()
            stderr_handle.close()
        server_receipt = server.state.snapshot()
    cleanup_receipts = owned_registry.cleanup_receipts
    session.update(
        {
            "driver_ready": False,
            "driver_block_reason": "session_finalized",
            "current_launch": None,
            "launches": launches,
        }
    )
    _write_session(session_path, session)
    resources = owned_registry.resources
    if resources is None:
        raise RuntimeError("packaged E2E resource sampler did not finalize")
    if candidate_path is not None:
        from .candidate_artifact import load_and_verify_candidate

        try:
            verified_candidate = load_and_verify_candidate(candidate_path)
        except (json.JSONDecodeError, OSError, RuntimeError, TypeError) as exc:
            candidate_binding.update(
                {
                    "verified": False,
                    "status": "failed",
                    "post_e2e_verification_error": type(exc).__name__,
                }
            )
        else:
            readback = verified_candidate.get("readback_verification") or {}
            unchanged = readback.get("archive_sha256") == candidate_binding.get(
                "archive_sha256"
            ) and readback.get("bundle_tree_sha256") == candidate_binding.get(
                "bundle_tree_sha256"
            )
            candidate_binding.update(
                {
                    "verified": bool(
                        candidate_binding.get("verified")
                        and readback.get("verified")
                        and unchanged
                    ),
                    "status": "passed" if unchanged else "failed",
                    "post_e2e_verification": readback,
                    "archive_and_reference_tree_unchanged": unchanged,
                }
            )
    artifact_integrity = _artifact_integrity_receipt(artifact, receipt)
    try:
        loaded_events = json.loads(driver_events_path.read_text(encoding="utf-8"))
        events_payload = loaded_events if isinstance(loaded_events, dict) else {}
    except (json.JSONDecodeError, OSError) as exc:
        events_payload = {
            "events": [],
            "screenshots": [],
            "notes": [f"invalid driver trace: {type(exc).__name__}: {exc}"],
        }
    trace_validation = _validate_driver_trace(
        events_payload,
        profile=args.profile,
        session_dir=session_dir,
        session_nonce=session_nonce,
        launches=launches,
        continuations=session.get("continuations"),
    )
    library_description_visibility = _library_description_visibility_receipt(
        state_paths=state_paths,
        driver_trace=events_payload,
        launches=launches,
        session_nonce=session_nonce,
        expected_description=LIBRARY_DESCRIPTION_STRESS_DESCRIPTION,
    )
    renderer = (
        launches[0].get("attestation", {}).get("renderer", "tk")
        if launches and isinstance(launches[0].get("attestation"), dict)
        else "tk"
    )
    qt_restart_visibility = (
        _library_description_visibility_receipt(
            state_paths=state_paths,
            driver_trace=events_payload,
            launches=launches,
            session_nonce=session_nonce,
            expected_description=LIBRARY_DESCRIPTION_STRESS_DESCRIPTION,
            event_name="restart_observed",
        )
        if renderer == "qt"
        else None
    )
    required_ui_events = _required_ui_events(args.profile)
    missing_events = trace_validation["missing_events"]
    media_paths = _exported_media_paths(home)
    media_probes = _probe_media(media_paths, receipt, repo_root=repo_root)
    diagnostic_path = Path(state_paths["diagnostics_log"])
    activity_path = Path(state_paths["diagnostics"]) / "activity.log"
    diagnostics = (
        diagnostic_path.read_text(encoding="utf-8", errors="replace")
        if diagnostic_path.is_file()
        else ""
    )
    activity = (
        activity_path.read_text(encoding="utf-8", errors="replace")
        if activity_path.is_file()
        else ""
    )
    history_persistence = _history_persistence_receipt(
        home,
        media_probes,
        launches,
        activity,
        restart_baseline,
        expected_output_type=None if args.profile == "telemetry" else "MP4",
        expected_description=LIBRARY_DESCRIPTION_STRESS_DESCRIPTION,
        expected_description_title=(
            LIBRARY_DESCRIPTION_STRESS_SELECTED_TITLE
            if args.profile == "telemetry"
            else None
        ),
        qt_restart_visibility_verified=(
            qt_restart_visibility["verified"]
            if qt_restart_visibility is not None
            else None
        ),
    )
    archived_diagnostics = []
    for path in sorted(session_dir.glob("diagnostics-*.log")):
        archived_diagnostics.append(path.read_text(encoding="utf-8", errors="replace"))
    all_diagnostics = "\n".join([*archived_diagnostics, diagnostics])
    stage_receipts = pipeline_stage_receipts(all_diagnostics, activity)
    staging_residue = [
        str(path)
        for path in (home / "Downloads").rglob("*")
        if ".vfstage" in path.parts
    ]
    clean_exit = bool(launches) and all(
        item.get("returncode") == 0 for item in launches
    )
    surviving_owned_processes = [
        survivor
        for launch in launches
        for survivor in launch.get("group_survivors_after_exit", [])
    ]
    cleanup_verified = all(
        item.get("verified_owned") is True and not item.get("survivors_after")
        for item in cleanup_receipts
    )
    process_provenance = {
        "verified": (
            bool(launches)
            and not preexisting_processes
            and all(item.get("verified") is True for item in launches)
            and not surviving_owned_processes
            and cleanup_verified
        ),
        "session_nonce": session_nonce,
        "preexisting_processes": preexisting_processes,
        "launch_count": len(launches),
        "attested_launch_count": sum(item.get("verified") is True for item in launches),
        "surviving_owned_processes": surviving_owned_processes,
        "cleanup_receipts": cleanup_receipts,
        "isolated_state_paths": state_paths,
    }
    unexpected_process_exit = any(
        item.get("returncode") not in {0, None} and not item.get("timed_out")
        for item in launches
    )
    observed_event_names = set(trace_validation["event_names"])
    expected_jobs_attempted = (
        7 if args.profile == "telemetry" else 3 if args.profile == "deep" else 1
    )
    jobs_completed = int(
        "completion_observed" in observed_event_names
        and bool(media_probes)
        and all(stage_receipts.values())
    )
    if args.profile in {"deep", "telemetry"}:
        jobs_completed += int("queued_run_completion_observed" in observed_event_names)
    if args.profile == "telemetry":
        jobs_completed += sum(
            name in observed_event_names
            for name in (
                "mp3_completion_observed",
                "original_completion_observed",
                "retry_completion_observed",
            )
        )
    jobs_cancelled = int(
        args.profile in {"deep", "telemetry"}
        and "cancellation_observed" in observed_event_names
    )
    jobs_failed = max(0, expected_jobs_attempted - jobs_completed - jobs_cancelled)
    passed = (
        receipt["verified"]
        and artifact_integrity["verified"]
        and process_provenance["verified"]
        and not timed_out
        and trace_validation["valid"]
        and library_description_visibility["verified"]
        and bool(media_probes)
        and all(item.get("readable") for item in media_probes)
        and all(stage_receipts.values())
        and not staging_residue
        and history_persistence["verified"]
        and clean_exit
        and resources.get("peak_zombie_processes", 0) == 0
    )
    visibility_geometry = library_description_visibility.get("receipt")
    visibility_geometry = (
        visibility_geometry if isinstance(visibility_geometry, dict) else {}
    )
    description_visibility_evidence = (
        "Library Description visibility: "
        f"verified={library_description_visibility['verified']}; fixed_height=360; "
        "table_bottom_delta_px="
        f"{visibility_geometry.get('description_table_bottom_delta_px')}; "
        f"description_height_px={visibility_geometry.get('description_body_height_px')}; "
        f"tags_height_px={visibility_geometry.get('tags_body_height_px')}; "
        "title_visible_lines="
        f"{visibility_geometry.get('displayed_title_visible_lines')}; "
        f"errors={library_description_visibility['errors']}"
    )
    evidence = [
        f"Artifact executable SHA-256: {receipt['executable_sha256']} bundle-tree SHA-256: {receipt['bundle_tree']['sha256']} version={receipt['bundle_version']} policy={receipt['artifact_policy']} verified={receipt['verified']}",
        f"Artifact remained byte/layout identical after E2E: {artifact_integrity['verified']}",
        f"Immutable candidate binding: verified={candidate_binding.get('verified')} candidate_id={candidate_binding.get('candidate_id')} archive_sha256={candidate_binding.get('archive_sha256')}",
        f"Process provenance/isolation verified: {process_provenance['verified']}; launches={len(launches)}; preexisting={len(preexisting_processes)}; survivors={len(surviving_owned_processes)}",
        f"UI driver trace valid: {trace_validation['valid']}; provenance events valid: {not trace_validation['invalid_provenance_events']}; ordered events: {trace_validation['observed_required_order']}; missing: {missing_events}; invalid screenshots: {trace_validation['invalid_screenshot_events']}",
        description_visibility_evidence,
        f"Packaged pipeline stage receipts: {stage_receipts}",
        f"Packaged Library projection invariants: clean={library_description_visibility.get('library_projection_invariants_clean')}",
        f"Final media count: {len(media_probes)}; all independently readable using bundled ffprobe {receipt['bundled_ffprobe']['sha256']}: {bool(media_probes) and all(item.get('readable') for item in media_probes)}",
        f"Launch/exit receipts: {launches}; clean_exit={clean_exit}",
        f"Restart/history persistence: verified={history_persistence['verified']}; history_items={history_persistence['history_item_count']}; matching_items={history_persistence['matching_history_item_count']}; media_hashes_stable={history_persistence['media_hashes_stable_across_restart']}",
        f"Staging residue: {staging_residue}; peak zombies: {resources.get('peak_zombie_processes')}",
    ]
    scenario = {
        "id": "packaged_app_e2e.full_journey",
        "evidence_tier": "packaged_app_e2e",
        "category": "full application E2E",
        "status": "passed" if passed else "failed",
        "duration_seconds": round(time.monotonic() - started, 4),
        "metrics": {
            "jobs_attempted": expected_jobs_attempted,
            "jobs_completed": jobs_completed,
            "jobs_failed": jobs_failed,
            "jobs_cancelled": jobs_cancelled,
            "e2e_profile": args.profile,
            "required_ui_events": sorted(required_ui_events),
            "artifact_observed": True,
            "artifact_verified": receipt["verified"],
            "artifact_integrity_verified": artifact_integrity["verified"],
            "candidate_binding_verified": candidate_binding.get("verified"),
            "process_provenance_verified": process_provenance["verified"],
            "preexisting_vodforge_process_count": len(preexisting_processes),
            "surviving_owned_process_count": len(surviving_owned_processes),
            "ui_interaction_observed": trace_validation["valid"],
            "library_description_visibility_verified": library_description_visibility[
                "verified"
            ],
            "library_projection_invariants_clean": library_description_visibility.get(
                "library_projection_invariants_clean"
            ),
            "missing_ui_events": missing_events,
            "driver_trace_structural_valid": trace_validation["structural_valid"],
            "driver_event_order_valid": trace_validation["order_valid"],
            "driver_event_timestamps_monotonic": trace_validation[
                "timestamps_monotonic"
            ],
            "invalid_screenshot_event_count": len(
                trace_validation["invalid_screenshot_events"]
            ),
            "final_output_probed": bool(media_probes),
            "media_output_count": len(media_probes),
            "pipeline_stage_receipts": stage_receipts,
            "launch_count": len(launches),
            "restart_history_persistence_verified": history_persistence["verified"],
            "clean_exit": clean_exit,
            "peak_rss_bytes": resources.get("peak_rss_bytes"),
            "peak_cpu_percent": resources.get("peak_cpu_percent"),
            "peak_zombie_processes": resources.get("peak_zombie_processes"),
            "staging_residue_count": len(staging_residue),
            "unexpected_process_exit": unexpected_process_exit,
            "harness_forced_termination": timed_out,
        },
        "evidence": evidence,
        "artifacts": [
            str(artifact),
            str(driver_events_path),
            str(diagnostic_path),
            str(activity_path),
            *(
                [str(library_description_visibility["receipt_path"])]
                if library_description_visibility.get("receipt_path")
                else []
            ),
            *[item["path"] for item in media_probes],
        ],
        "error": "session timed out" if timed_out else None,
    }
    evidence_gap_only = (
        receipt["verified"]
        and artifact_integrity["verified"]
        and process_provenance["verified"]
        and bool(media_probes)
        and all(item.get("readable") for item in media_probes)
        and all(stage_receipts.values())
        and not staging_residue
        and not unexpected_process_exit
        and clean_exit
        and history_persistence["verified"]
        and trace_validation["structural_valid"]
        and missing_events == ["library_observed"]
    )
    findings = (
        [] if passed else [_finding(evidence, evidence_gap_only=evidence_gap_only)]
    )
    payload = {
        "schema_version": "1.0.0",
        "started_at": started_at,
        "telemetry_mode": telemetry_mode,
        "completed_at": utc_now(),
        "artifact_receipt": receipt,
        "candidate_binding": candidate_binding,
        "artifact_integrity": artifact_integrity,
        "process_provenance": process_provenance,
        "fixture_server_receipt": server_receipt,
        "driver_trace": events_payload,
        "driver_trace_validation": trace_validation,
        "library_description_visibility": library_description_visibility,
        "qt_restart_visibility": qt_restart_visibility,
        "launches": launches,
        "media_probes": media_probes,
        "history_persistence": history_persistence,
        "diagnostics_path": str(diagnostic_path),
        "activity_path": str(activity_path),
        "pipeline_observation_refs": [
            {"path": str(path), "sha256": sha256_file(path), "kind": kind}
            for kind, paths in (
                (
                    "diagnostics",
                    [diagnostic_path, *sorted(session_dir.glob("diagnostics-*.log"))],
                ),
                ("activity", [activity_path]),
            )
            for path in paths
            if path.is_file()
        ],
        "resource_metrics": resources,
        "scenario": scenario,
        "findings": findings,
    }
    if candidate_path is not None:
        payload["candidate_receipt_ref"] = {
            "path": str(candidate_path),
            "sha256": sha256_file(candidate_path),
        }
    json_dump(session_dir / "e2e-result.json", payload)
    (session_dir / "summary.md").write_text(
        "# Packaged VODForge E2E\n\n"
        f"Status: **{scenario['status'].upper()}**\n\n"
        + "\n".join(f"- {item}" for item in evidence)
        + "\n",
        encoding="utf-8",
    )
    print(
        f"[e2e] result={session_dir / 'e2e-result.json'} status={scenario['status']}",
        flush=True,
    )
    return 0 if passed else 1
