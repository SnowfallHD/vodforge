"""Read-only preview-D1 evidence, bound to a packaged journey and source.

No fixture insertion, production target option, credential export, or provider
success simulation lives here. Snapshots are taken alongside the real UI driver.
"""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from yt_downloader.distribution import GITHUB_REPOSITORY
from yt_downloader.product_telemetry import PRODUCT_EVENT_NAMES
from yt_downloader.telemetry_features import (
    FEATURE_ACTIONS,
    OPERATION_FEATURES,
    validate_dimensions,
    validate_operation_fields,
)
from yt_downloader.whats_new import SHOWCASE_MODE

from .source_identity import bound_source_files
from .telemetry_folder import (
    FORMER_DRIVE_SELECTION,
    FORMER_FOLDER_OPERATIONS,
    signed_folder_handoff,
    signed_storage_navigation,
)
from .telemetry_library_routes import signed_library_actions
from .telemetry_target import (
    PREVIEW_DATABASE_NAME,
    PREVIEW_REPOSITORY,
    PREVIEW_WORKER,
    is_preview_database,
)
from .telemetry_visual import signed_resize, signed_visual_actions

CHECKPOINTS = (
    "first_launch",
    "same_version_reopen",
    "events_complete",
    "denied",
    "disabled",
    "unknown",
)
EVENTS = PRODUCT_EVENT_NAMES

SOURCE_ROOT = Path(__file__).resolve().parents[2]
ANNOUNCEMENT_SOURCE_FILES = (
    "yt_downloader/whats_new.py",
    "yt_downloader/qt_quick/main.py",
    "yt_downloader/qt_quick/EditorialPopup.qml",
    "yt_downloader/qt_quick/Main.qml",
    "yt_downloader/telemetry_features.py",
)


HISTORY_SOURCE_FILES = (
    "yt_downloader/qt_quick/runtime.py",
    "yt_downloader/library_history.py",
)
QT_VOLUME_SOURCE_FILES = (
    "yt_downloader/qt_quick/Main.qml",
    "yt_downloader/qt_quick/PlayerScene.qml",
    "yt_downloader/qt_quick/PlayerOverlay.qml",
)
# Public widget releases can still deliver these actions from their outboxes.
WIDGET_VOLUME_ACTIONS = {
    ("playback_operation", action)
    for action in (
        "volume_pending",
        "volume_applied",
        "volume_failed",
        "volume_unresolved",
    )
}
# Older clients staged Library writes and reported success and failure of that
# boundary. The Qt desktop publishes changes synchronously and can still recover
# staged history made by those clients on startup.
DEFERRED_HISTORY_ACTIONS = {
    ("archive", "history_deferred"),
    ("archive", "history_recovered"),
    ("archive", "history_defer_failed"),
    ("archive", "history_recovery_failed"),
    ("archive_history_operation", "deferred"),
}


def _bound_source_files(manifest, names, revision=None):
    return bound_source_files(SOURCE_ROOT, manifest, names, revision)


def valid_volume_readback(levels, playback_ms) -> bool:
    """Four UI slider values and two QMediaPlayer positions in milliseconds."""
    if not isinstance(levels, list) or len(levels) != 4:
        return False
    if not isinstance(playback_ms, list) or len(playback_ms) != 2:
        return False
    if any(type(v) not in (int, float) for v in (*levels, *playback_ms)):
        return False
    initial, selected, muted, restored = levels
    return (
        0 < initial <= 1
        and 0 < selected <= 1
        and 0 < restored <= 1
        and abs(initial - selected) >= 0.01
        and muted == 0
        and abs(selected - restored) <= 0.001
        and 0 <= playback_ms[0] < playback_ms[1] < 2**63
    )


def _signed_qt_record(journey, source, event):
    records = [
        row
        for row in journey.get("driver_trace", {}).get("events", [])
        if row.get("event") == event
    ]
    if len(records) != 1:
        return None
    record = records[0]
    keys = (
        "launch_id",
        "pid",
        "session_nonce",
        "executable_sha256",
        "bundle_tree_sha256",
    )
    launches = [
        launch
        for launch in journey.get("launches", [])
        if all(record.get(k) and launch.get(k) == record[k] for k in keys)
    ]
    if len(launches) != 1:
        return None
    launch = launches[0]
    attestation = launch.get("attestation", {})
    binding = journey.get("candidate_binding", {})
    if (
        launch.get("verified") is True
        and record.get("recorder") == "quality_harness.e2e_record/1"
        and record.get("window_owner_pid") == launch["pid"]
        and record.get("native_window_identity", {}).get("verified") is True
        and bool(record.get("screenshot_sha256"))
        and attestation.get("renderer") == "qt"
        and attestation.get("telemetry_preview") is True
        and attestation.get("telemetry_production") is False
        and record["bundle_tree_sha256"] == binding.get("bundle_tree_sha256")
        and binding.get("source_commit") == source["commit"]
        and binding.get("source_manifest_sha256") == source["manifest_sha256"]
    ):
        return record
    return None


def _signed_volume_controls(journey, source) -> bool:
    record = _signed_qt_record(journey, source, "player_features_observed")
    readback = (record or {}).get("volume_controls")
    return isinstance(readback, dict) and valid_volume_readback(
        readback.get("levels"), readback.get("playback_ms")
    )


# The reviewed Qt runtime reports theme changes, conversion outcomes and painted
# artwork through the producers below. Earlier clients can still deliver the old names.
# A changed runtime retains the full requirements until its producers are reviewed.
REVIEWED_QT_RUNTIME_DIGESTS = {
    "0633db1ced6855ef330b29c06ed79ac54fde46e59e4a9b2b167908874c33c090",
    "673bb3eb30d492eebfa3d9ae17a6fb9d71f1d214976b96e9ba08d6898cb69c7c",
    "71c7a89eb59ca02d18d7c4cacf0015d2ba99cd922e08832de2c9268e5166e30a",
    "e6cdc93ac552c70e66efc4e68aac72ce04db0156d67657d614c7b5cfc461744c",
    "bc61d987683274041e20be44ca64e944f8dac129f13d0e0e5012d29126aa1664",
    "6faa353363a02165d3f41aa0bc5bb23590afb3b2f22094a3fcd814f037ad8a14",
    "9f5ec0e8bd18863562323ad1a0b34e9472f5f13a192c499379fda3c76b872deb",
    "a6578faaa70d9f7c0433c38d91124375f30840e040f86b869c33003098de57a1",
    "d2176ec6068a3b33f0403788fddcf00f53e61b8b3fbd41436be0d3071d3e6154",
    "5ec258ca4b1ec8566035a4adbca3ce1bb018a884dc820e3a12760eaf5a8bfd81",
    "201810ed9ed39a869ab12e4f5c8c8ab4b39bdcaff41784edb37ad9bc4f822fa2",
    "114e98f6e25959814eee0e28fe929bb489ed9a2dc7123449647d0b6fc700dc0e",
    "a97d7f0fa4a65210e2e2700761208de92e2192cd71834df49815d9d093133595",
}
# 0.4.0 removed the one-time social invitation and the welcome link. Clients up
# to 0.3.1 can still deliver these names; this reviewed source cannot send them.
SOURCES_WITHOUT_SOCIAL_INVITATION = {
    "d2176ec6068a3b33f0403788fddcf00f53e61b8b3fbd41436be0d3071d3e6154",
    "5ec258ca4b1ec8566035a4adbca3ce1bb018a884dc820e3a12760eaf5a8bfd81",
    "201810ed9ed39a869ab12e4f5c8c8ab4b39bdcaff41784edb37ad9bc4f822fa2",
    "114e98f6e25959814eee0e28fe929bb489ed9a2dc7123449647d0b6fc700dc0e",
    "a97d7f0fa4a65210e2e2700761208de92e2192cd71834df49815d9d093133595",
}
RETIRED_SOCIAL_ACTIONS = frozenset(
    {
        ("social", "invitation_shown"),
        ("social", "invitation_followed"),
        ("social", "invitation_dismissed"),
        ("social", "welcome_opened"),
    }
)
QT_THEME_TRANSITIONS = {
    ("appearance", "transition_shown"),
    ("appearance", "transition_skipped"),
}
QT_CONVERSION_OPERATIONS = {
    ("local_conversion_operation", action)
    for action in ("started", "committed", "completed", "failed", "cancelled")
}
QT_ARTWORK_CAPTURES = {
    "library": ("completion_observed", "library_observed"),
    "watch": ("library_organization_observed", "player_features_observed"),
}
QT_LOADED_ARTWORK = {("archive", "artwork_loaded"), ("watch", "artwork_loaded")}
# These records also bind the 22 source cases, two signed feedback
# sessions, a late native Cancel and their original preview event sequences.
REVIEWED_MODAL_SOURCES = frozenset(
    {
        "9be0cc04108c632d8e1cbb9f4710c46495de770e",
        "c23bde984acd6f936998263e1985e14a379e2fe8",
    }
)
MODAL_AND_RETIRED_ACTIONS = {
    ("help_operation", "blocked"),
    ("help_operation", "replaced"),
    ("run_control_operation", "rejected"),
}
FEEDBACK_REQUEST_ID_EVIDENCE = {
    "c23bde984acd6f936998263e1985e14a379e2fe8": {
        "macos": "cef4214733fa87910b786c1771c8b02df4c6fa30581b08a25064d86977cdbe40",
        "windows": "47b21431a881b614768c280b9561bf51becebc0a70459993bcaecf059b972e3f",
    },
    "9be0cc04108c632d8e1cbb9f4710c46495de770e": {
        "macos": "a71d5750123265a427a3588d84fc70b499827922d3762f88d96ba3f39499ee13",
        "windows": "86e31eae8b3f137fdb6e93d0bed0fe29e8dcea0ba6357a0eeb731bcf61d8f7b8",
    },
    "184eba5f726deeb6e0098da2ee57e8fde7b3197e": {
        "macos": "37a05bb84a58223afa167052078eaaf6e1eeac5ba6866f2be1fca902f31ade1a",
        "windows": "716b4b8cf4da286e848155b1d62c16e64d802057b184a652ed754640e019a817",
    },
    "62dd14806bfd73914911b2fd8f9ef5d02d777a2b": {
        "macos": "ca219bc797820f9a23859c933aa5354aec301d666460c9701b20198e1f928b1c",
        "windows": "ef53fad4637d52b24bfc6361e30c9216ff3105124f9104c2fb8e7379fb869139",
    },
    "88e9cdbdf1a1ff38fa7bf4aecd6c80e685e0fe48": {
        "macos": "e7afd957a95a80c3f1de082a4cfb852c41243c0fcf3f493535234c9c9d1deed7",
        "windows": "996aa993d8817456b56ab2473d7890359d4073ef2af965267838112bd2c9db77",
    },
    "e5f6fdbacb2ce49a51c987d566b40c1d262a369f": {
        "macos": "75908094f7f24dc6660820fc767240319aa6443b1fc37c05e1697b7aa49488a4",
        "windows": "979af654645c66b5f461eddb903e7cfbb3cce013e21a32226707320a43665195",
    },
    "fd27f2c6c209211218f02337f1c94edc691a33b1": {
        "macos": "0a084b5a118de24309312224a34678617ebbc06b5cb4a5b7d290b84586018763",
        "windows": "a62cadefce00544a20bc893fc53b31428992a092273915f2afdbe3c268ae768e",
    },
}


def _qt_runtime_digest(manifest):
    files = {
        path: entry
        for path, entry in manifest["files"].items()
        if not path.startswith(
            ("docs/", "engineering-quality/", "tests/", "fine-tuning/")
        )
        and not path.endswith(".md")
    }
    return hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def reviewed_qt_runtime(manifest):
    return _qt_runtime_digest(manifest) in REVIEWED_QT_RUNTIME_DIGESTS


def retired_social_actions(manifest):
    """Names that only older clients send, for source reviewed to lack them."""
    if _qt_runtime_digest(manifest) in SOURCES_WITHOUT_SOCIAL_INVITATION:
        return RETIRED_SOCIAL_ACTIONS
    return frozenset()


def _events_between_captures(data, candidate, first, last):
    journey = data["packaged_e2e"]
    start, end = (
        _signed_qt_record(journey, candidate["source"], name) for name in (first, last)
    )
    if not start or not end or start["launch_id"] != end["launch_id"]:
        return []
    result = []
    begin = datetime.fromisoformat(start["observed_at"])
    finish = datetime.fromisoformat(end["observed_at"])
    for row in data["snapshots"]["events_complete"]["events"]:
        if (
            row.get("platform") == data["platform"]
            and row.get("schema_version") == 2
            and row.get("app_version") == candidate["candidate_version"]
            and begin <= datetime.fromisoformat(row["occurred_at"]) <= finish
        ):
            result.append(row)
    return result


def _qt_conversion_outcomes(rows):
    attempts = defaultdict(list)
    for row in rows:
        name = row["event_name"]
        if (
            name.startswith("local_conversion_")
            and row.get("run_kind") == "local_audio_video"
            and row.get("output_type") == "mp4"
        ):
            attempt = str(uuid.UUID(str(row["attempt_id"])))
            attempts[attempt].append(name.removeprefix("local_conversion_"))
    if any(
        len(sequence) != 2 or sequence[0] != "started" for sequence in attempts.values()
    ):
        return {}
    return {attempt: sequence[1] for attempt, sequence in attempts.items()}


def _qt_painted_artwork(rows, surface, revision):
    observations = defaultdict(list)
    settled = []
    for row in rows:
        if (
            row.get("feature") != "presentation_operation"
            or row["event_name"] != "feature_used"
        ):
            continue
        dims = validate_dimensions(json.loads(row["dimensions"]))
        validate_operation_fields(row["feature"], dims, row["action"])
        if (
            dims.get("build_revision") != revision
            or dims.get("presentation_surface") != surface
            or dims.get("presentation_scene") != "current"
            or dims.get("presentation_visibility") != "visible"
        ):
            continue
        operation = dims["operation_id"]
        step = int(dims["operation_step"])
        at = datetime.fromisoformat(row["occurred_at"])
        if row["action"] == "observed":
            observations[operation].append((step, at))
        elif (
            row["action"] == "settled"
            and dims["artwork_state"] == "ready"
            and dims["artwork_expected_bucket"] != "0"
            and dims["artwork_displayed_bucket"] == dims["artwork_expected_bucket"]
            and dims["artwork_unavailable_bucket"] == "0"
        ):
            settled.append((operation, step, at))
    return any(
        earlier < step and first <= at
        for operation, step, at in settled
        for earlier, first in observations[operation]
    )


def _feedback_request_id_qualified(data, source):
    proof = data.get("feedback_request_id_evidence")
    if not isinstance(proof, dict):
        return False
    platform = data["platform"]
    digest = hashlib.sha256(
        json.dumps(proof, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if digest != FEEDBACK_REQUEST_ID_EVIDENCE.get(source["commit"], {}).get(platform):
        return False

    journey = data["packaged_e2e"]
    binding = journey["candidate_binding"]
    after = data["update"]["after"]
    form = proof["native_form"]
    launches = journey["launches"]
    if not (
        proof["platform"] == platform
        and proof["source_commit"] == source["commit"] == binding["source_commit"]
        and binding["source_manifest_sha256"] == source["manifest_sha256"]
        and binding["verified"] is True
        and binding["artifact_policy"] == "release"
        and binding["candidate_version"] == proof["preview_events"][0]["app_version"]
        and proof["archive_sha256"] == binding["archive_sha256"]
        and after["install_id"] == form["install_id"]
        and is_preview_database(after["database_id"])
        and after["worker"] == PREVIEW_WORKER
        and after["rows_written"] == 0
        and launches
        and all(
            launch["verified"]
            and launch["executable_sha256"] == form["executable_sha256"]
            for launch in launches
        )
    ):
        return False

    # Compare every recorded field. Later activity may share this installation.
    expected = {row["event_id"]: row for row in proof["preview_events"]}
    events = [row for row in after["events"] if row.get("event_id") in expected]
    return (
        len(events) == len(expected)
        and {row["event_id"]: row for row in events} == expected
    )


def _qualify_reviewed_qt_actions(data, candidate, required, errors) -> bool:
    if not reviewed_qt_runtime(candidate["source"]["manifest"]):
        return False
    journey = data["packaged_e2e"]
    if (
        journey.get("scenario", {}).get("status") != "passed"
        or journey.get("driver_trace_validation", {}).get("valid") is not True
        or journey.get("artifact_integrity", {}).get("verified") is not True
        or journey.get("process_provenance", {}).get("verified") is not True
    ):
        return False
    events = data["snapshots"]["events_complete"]["events"]
    if any(
        (r.get("feature"), r.get("action"))
        in (QT_THEME_TRANSITIONS | QT_CONVERSION_OPERATIONS | QT_LOADED_ARTWORK)
        for r in events
    ):
        errors.append(
            "Fresh Qt journey emitted an action unreachable in its reviewed source"
        )
    theme = _events_between_captures(
        data,
        candidate,
        "missing_media_recovery_observed",
        "announcement_guidance_appearance_observed",
    )
    if any(
        r["event_name"] == "feature_used"
        and r.get("feature") == "appearance"
        and r.get("action") == "changed"
        and validate_dimensions(json.loads(r["dimensions"])).get("theme")
        for r in theme
    ):
        required.difference_update(QT_THEME_TRANSITIONS)
    conversion = _qt_conversion_outcomes(
        _events_between_captures(
            data, candidate, "original_playback_observed", "local_conversion_observed"
        )
    )
    interrupted = _qt_conversion_outcomes(
        _events_between_captures(
            data,
            candidate,
            "queue_removal_and_skip_observed",
            "local_conversion_failure_stop_observed",
        )
    )
    if (
        list(conversion.values()) == ["completed"]
        and sorted(interrupted.values()) == ["failed", "stopped"]
        and conversion.keys().isdisjoint(interrupted)
    ):
        required.difference_update(QT_CONVERSION_OPERATIONS)
    for surface, captures in QT_ARTWORK_CAPTURES.items():
        rows = _events_between_captures(data, candidate, *captures)
        if _qt_painted_artwork(rows, surface, candidate["source"]["commit"]):
            required.discard(
                ("archive" if surface == "library" else surface, "artwork_loaded")
            )
    required.difference_update(signed_visual_actions(data, candidate))
    if signed_resize(data, candidate):
        required.discard(("resize_operation", "settled"))
    required.difference_update(signed_library_actions(data, candidate))
    if signed_folder_handoff(data, candidate):
        required.difference_update(FORMER_FOLDER_OPERATIONS)
    if signed_storage_navigation(data, candidate):
        required.discard(FORMER_DRIVE_SELECTION)
    return _qualify_feedback_controls(data, candidate["source"], required)


def _qualify_feedback_controls(data, source, required) -> bool:
    if not _feedback_request_id_qualified(data, source):
        return False
    required.discard(("help_operation", "failed"))
    # Older reviewed digests only cover the feedback request-ID fault.
    if source["commit"] in REVIEWED_MODAL_SOURCES:
        required.difference_update(MODAL_AND_RETIRED_ACTIONS)
    return True


def _module_bindings(tree: ast.Module) -> Counter[str]:
    """Count what binds each module name. Class and function bodies have their own."""
    bound: Counter[str] = Counter()
    pending: list[ast.AST] = list(tree.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            bound[node.name] += 1
            for inner in ast.walk(node):
                if isinstance(inner, ast.Global):
                    bound.update(inner.names)
            continue
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            bound[node.id] += 1
        elif isinstance(node, ast.alias):
            bound[node.asname or node.name] += 1
        pending.extend(ast.iter_child_nodes(node))
    return bound


def candidate_announcement_actions(candidate, data) -> set[str]:
    """Read editorial applicability only from manifest-bound producer source."""
    from .source_identity import validate_manifest

    source = candidate.get("source", {})
    manifest = source.get("manifest", {})
    binding = data.get("packaged_e2e", {}).get("candidate_binding", {})
    launches = data.get("packaged_e2e", {}).get("launches", [])
    renderers = {launch.get("attestation", {}).get("renderer") for launch in launches}
    if (
        candidate.get("verification", {}).get("verified") is not True
        or source.get("commit") != data.get("source_commit")
        or not validate_manifest(manifest, source.get("manifest_sha256", ""))
        or binding.get("verified") is not True
        or binding.get("artifact_policy") != "release"
        or not binding.get("archive_sha256")
        or not launches
        or any(launch.get("verified") is not True for launch in launches)
        or len(renderers) != 1
        or not renderers <= {"qt", "tk"}
    ):
        raise ValueError(
            "Announcement applicability requires verified candidate source and renderer"
        )
    contents = _bound_source_files(
        manifest, ANNOUNCEMENT_SOURCE_FILES, source["commit"]
    )
    tree = ast.parse(contents[ANNOUNCEMENT_SOURCE_FILES[0]])
    values = {
        target.id: node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    mode = ast.literal_eval(values["SHOWCASE_MODE"])
    if mode == "none":
        return set()
    if mode not in {"whats-new", "did-you-know"}:
        raise ValueError("Unknown candidate announcement mode")
    if not ast.literal_eval(values["SHOWCASE_ID"]):
        raise ValueError("Enabled candidate announcement has no showcase identity")
    catalog = values[
        "DID_YOU_KNOW_HIGHLIGHTS" if mode == "did-you-know" else "HIGHLIGHTS"
    ]
    if not isinstance(catalog, ast.Tuple) or not catalog.elts:
        raise ValueError("Unsupported or empty candidate announcement catalog")
    assigned = _module_bindings(tree)
    keys = []
    for slide in catalog.elts:
        # A slide shared with the welcome tour is named once in the same module.
        if isinstance(slide, ast.Name) and assigned[slide.id] == 1:
            slide = values.get(slide.id)
        if (
            not isinstance(slide, ast.Call)
            or not isinstance(slide.func, ast.Name)
            or slide.func.id != "FeatureHighlight"
            or not slide.args
        ):
            raise ValueError("Unsupported candidate announcement slide")
        keys.append(ast.literal_eval(slide.args[0]))
    # Current Qt finish-label semantics; no retired widget producer dependency.
    return (
        {"shown", "try_it"}
        if mode == "did-you-know" or keys == ["output-settings"]
        else {"shown"}
    )


# These describe distinct Tk behavior, not names for vaguely similar Qt actions:
# synchronous popup return, focusing an existing player, description expand or
# collapse, and the dedicated lone-episode
# Watch presentation. Qt Help replacement and shared download reuse remain
# required because their actual production owners support those semantics.
QT_LEGACY_ACTIONS = frozenset(
    {
        ("help_operation", "popup_returned"),
        ("playback_operation", "focused"),
        ("player", "description_opened"),
        ("player", "description_closed"),
        ("watch", "singleton_shown"),
    }
)


def _immediate_history_write(method: ast.FunctionDef) -> bool:
    """Require a synchronous write before publishing the successfully saved rows."""
    body = method.body[1:] if ast.get_docstring(method) is not None else method.body
    if not body or not isinstance(body[0], ast.If):
        return False
    guard = body[0]
    if (
        ast.unparse(guard.test) != "self.blocked"
        or guard.orelse
        or len(guard.body) != 1
        or not isinstance(guard.body[0], ast.Raise)
    ):
        return False
    saved_names = set()
    wrote = published = False
    for statement in body[1:]:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
        elif isinstance(statement, ast.Expr):
            target = None
        else:
            return False
        value = statement.value
        if isinstance(value, ast.Call):
            args = [ast.unparse(arg) for arg in value.args]
            if (
                wrote
                or ast.unparse(value.func) != "save_history"
                or value.keywords
                or args[:2] != ["self.history_path", "records"]
                or args[2:]
                not in ([], ["self.download_history if previous is None else previous"])
            ):
                return False
            wrote = True
            if len(args) == 2:
                saved_names.add("records")
        elif not isinstance(value, ast.Name) or value.id not in saved_names:
            return False
        if isinstance(target, ast.Name):
            saved_names.add(target.id)
        elif target is not None:
            if ast.unparse(target) != "self.download_history" or published:
                return False
            published = True
    return wrote and published


def _qt_publishes_history_immediately(manifest, revision=None) -> bool:
    sources = _bound_source_files(manifest, HISTORY_SOURCE_FILES, revision)
    runtime = ast.parse(sources[HISTORY_SOURCE_FILES[0]])
    members = set()
    for parent in ast.walk(runtime):
        for child in ast.iter_child_nodes(parent):
            if (
                isinstance(child, ast.Attribute)
                and child.attr == "_history_store"
                and isinstance(child.ctx, ast.Load)
            ):
                # Passing the store to an unknown caller also needs a fresh review.
                if not isinstance(parent, ast.Attribute):
                    return False
                members.add(parent.attr)
    # 0.4.1 added two reads for a damaged or unreadable list; neither can write.
    members -= {"repair_notice", "unreadable"}
    if members != {"load", "publish", "blocked", "download_history", "notice"}:
        return False
    history = ast.parse(sources[HISTORY_SOURCE_FILES[1]])
    for cls in history.body:
        if isinstance(cls, ast.ClassDef) and cls.name == "LibraryHistory":
            for method in cls.body:
                if isinstance(method, ast.FunctionDef) and method.name == "publish":
                    return _immediate_history_write(method)
    return False


def _history_startup_outcomes(snapshot, revision, platform):
    """Require ordered observations from one operation and isolated installation."""
    from yt_downloader.failure_diagnostics import validate_failure_detail

    installations = snapshot.get("installations", [])
    if (
        len(installations) != 1
        or installations[0].get("install_id") != snapshot.get("install_id")
        or installations[0].get("platform") != platform
        or not installations[0].get("current_app_version")
        or snapshot.get("worker") != PREVIEW_WORKER
        or not is_preview_database(snapshot.get("database_id"))
        or snapshot.get("rows_written") != 0
    ):
        return set()
    version = installations[0].get("current_app_version")
    operations = defaultdict(list)
    for row in snapshot.get("events", []):
        if (
            row.get("event_name") != "feature_used"
            or row.get("feature") != "archive_history_operation"
            or row.get("app_version") != version
            or row.get("platform") != platform
            or row.get("schema_version") != 2
        ):
            continue
        dimensions = validate_dimensions(json.loads(row.get("dimensions") or "{}"))
        validate_operation_fields(row["feature"], dimensions, row.get("action"))
        if (
            dimensions.get("build_revision") != revision
            or dimensions.get("history_boundary") != "startup"
        ):
            continue
        action = row["action"]
        if action == "recovered" and int(dimensions.get("item_count", "0")) <= 0:
            continue
        if action == "failed":
            diagnostic = validate_failure_detail(
                json.loads(row.get("failure_detail") or "{}")
            )
            if (
                diagnostic.stage != "history"
                or dimensions.get("history_document") not in {"main", "pending"}
                or dimensions.get("history_phase") in {None, "unknown"}
            ):
                continue
        operations[dimensions["operation_id"]].append(
            (int(dimensions["operation_step"]), action)
        )
    sequences = {tuple(sorted(steps)) for steps in operations.values()}
    return {
        outcome
        for outcome, sequence in [
            ("recovered", ((1, "started"), (2, "recovered"), (3, "completed"))),
            ("failed", ((1, "started"), (2, "failed"))),
        ]
        if sequence in sequences
    }


def read_preview_snapshot(site: Path, install_id: str) -> dict[str, Any]:
    install_id = str(uuid.UUID(install_id))
    if PREVIEW_REPOSITORY.casefold() != GITHUB_REPOSITORY.casefold():
        raise ValueError(
            "Set this distribution’s independent QA readback target before accessing the receiver"
        )
    config = json.loads((site / "wrangler.preview.jsonc").read_text())
    databases = config.get("d1_databases", [])
    if (
        config.get("name") != PREVIEW_WORKER
        or config.get("routes") != []
        or len(databases) != 1
        or not is_preview_database(databases[0].get("database_id"))
        or databases[0].get("database_name") != PREVIEW_DATABASE_NAME
    ):
        raise ValueError("Preview Worker/database isolation configuration mismatch")
    # The only interpolated value is a parsed UUID. Never select bearer secrets,
    # email, feedback text, browser capabilities, or another installation's rows.
    statements = [
        f"SELECT install_id,platform,first_app_version,current_app_version,created_at,first_launched_at,last_seen_at,first_seen_at,cloud_clicked_at,source FROM installations WHERE install_id='{install_id}'",
        f"SELECT COUNT(*) AS count FROM telemetry_clients WHERE install_id='{install_id}'",
        f"SELECT event_id,event_name,occurred_at,received_at,app_version,platform,release_channel,run_kind,output_type,failure_reason,failure_detail,from_version,to_version,schema_version,attempt_id,retry_of,feature,action,dimensions FROM product_events WHERE install_id='{install_id}' ORDER BY occurred_at,event_id",
    ]
    command = [
        "node",
        str(site / "node_modules/wrangler/bin/wrangler.js"),
        "d1",
        "execute",
        PREVIEW_DATABASE_NAME,
        "--remote",
        "--config",
        "wrangler.preview.jsonc",
        "--command",
        ";".join(statements),
        "--json",
    ]
    completed = subprocess.run(
        command, cwd=site, capture_output=True, text=True, timeout=90, check=True
    )
    data = json.loads(completed.stdout)
    if len(data) != 3 or any(
        row.get("success") is not True or row.get("meta", {}).get("rows_written") != 0
        for row in data
    ):
        raise ValueError("Preview D1 readback failed or wrote rows")
    return {
        "database_id": databases[0]["database_id"],
        "worker": PREVIEW_WORKER,
        "read_at": datetime.now(UTC).isoformat(),
        "install_id": install_id,
        "installations": data[0]["results"],
        "clients": data[1]["results"][0]["count"],
        "events": data[2]["results"],
        "rows_written": 0,
    }


def _predecessor_updater_actions(before, after, platform, version):
    installations = before.get("installations", [])
    if len(installations) != 1:
        return set()
    prior = installations[0].get("current_app_version")
    transitions = [
        e
        for e in after.get("events", [])
        if e.get("event_name") == "client_update"
        and e.get("from_version") == prior
        and e.get("to_version") == version
    ]
    if not prior or prior == version or len(transitions) != 1:
        return set()
    try:
        start = datetime.fromisoformat(before["read_at"])
        end = datetime.fromisoformat(transitions[0]["occurred_at"])
    except (KeyError, TypeError, ValueError):
        return set()
    if start.utcoffset() is None or end.utcoffset() is None or end < start:
        return set()
    baseline_ids = {e.get("event_id") for e in before.get("events", [])}
    actions = set()
    for e in after.get("events", []):
        if (
            e.get("event_name") != "feature_used"
            or e.get("feature") not in {"updater", "updater_operation"}
            or e.get("platform") != platform
            or e.get("app_version") != prior
            or not e.get("event_id")
            or e["event_id"] in baseline_ids
        ):
            continue
        try:
            at = datetime.fromisoformat(e["occurred_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if at.utcoffset() is not None and start <= at <= end:
            actions.add((e["feature"], e.get("action")))
    return actions


def validate_journey(
    data: dict[str, Any], *, candidate=None, coverage=None
) -> list[str]:
    """Recompute assertions from readbacks; never trust a supplied passed flag."""
    errors: list[str] = []
    snapshots = data.get("snapshots", {})
    if set(snapshots) != set(CHECKPOINTS):
        return ["Every launch/events/privacy checkpoint is required"]
    for name, snapshot in snapshots.items():
        if (
            not is_preview_database(snapshot.get("database_id"))
            or snapshot.get("worker") != PREVIEW_WORKER
            or snapshot.get("rows_written") != 0
        ):
            errors.append(f"{name}: invalid preview readback")
    identities = {s.get("install_id") for s in snapshots.values()}
    if len(identities) != 1 or None in identities:
        errors.append("Checkpoints must use the same isolated installation")
    first, reopened, complete = (snapshots[n] for n in CHECKPOINTS[:3])
    unknown = snapshots["unknown"]
    if (
        unknown.get("installations") != []
        or unknown.get("clients") != 0
        or unknown.get("events") != []
    ):
        errors.append("Unknown-consent launch must not create optional telemetry rows")
    if any(
        len(s.get("installations", [])) != 1 or s.get("clients") != 1
        for name, s in snapshots.items()
        if name != "unknown"
    ):
        return errors + ["Expected one installation and one credential throughout"]
    initial, second, last = (s["installations"][0] for s in (first, reopened, complete))
    for name, snapshot, expected_opens in (
        ("first_launch", first, 1),
        ("same_version_reopen", reopened, 2),
    ):
        if (
            sum(
                event.get("event_name") == "app_opened"
                for event in snapshot.get("events", [])
            )
            != expected_opens
        ):
            errors.append(
                f"{name}: expected {expected_opens} app-open events before later feature activity"
            )
    if (
        not initial.get("last_seen_at")
        or not second.get("last_seen_at")
        or second["last_seen_at"] <= initial["last_seen_at"]
    ):
        errors.append("Same-version reopen did not advance last seen")
    for field in ("first_launched_at", "current_app_version", "created_at"):
        if not initial.get(field) or second.get(field) != initial[field]:
            errors.append(f"Reopen changed or omitted {field}")
    if any(e["event_name"] == "client_update" for e in reopened.get("events", [])):
        errors.append("Same-version reopen created an update event")
    actual = Counter(e["event_name"] for e in complete.get("events", []))
    expected = data.get("expected_event_counts", {})
    if not EVENTS <= set(expected) or any(
        type(n) is not int or n < 1 for n in expected.values()
    ):
        errors.append(
            "Explicit positive expected counts for every product event required"
        )
    if actual != Counter(expected):
        errors.append("D1 event counts disagree with observed journey actions")
    if actual["app_opened"] < 2:
        errors.append("Two app-open events are required")
    events = complete.get("events", [])
    if len({e["event_id"] for e in events}) != len(events):
        errors.append("Duplicate event IDs")
    for output in ("mp4", "mp3", "original"):
        for name in ("run_started", "run_completed", "playback_started"):
            if not any(
                e["event_name"] == name and e.get("output_type") == output
                for e in events
            ):
                errors.append(f"Missing {name}/{output or 'Original audio'} journey")
    update = data.get("update", {})
    before, after = update.get("before", {}), update.get("after", {})
    version = last.get("current_app_version")
    platform = data.get("platform")
    observed_actions = {
        (e.get("feature"), e.get("action"))
        for e in [*events, *after.get("events", [])]
        if e.get("event_name") == "feature_used"
        and e.get("app_version") == version
        and e.get("platform") == platform
    }
    # The installed predecessor legitimately downloads and hands off its upgrade.
    # Only new updater observations from that side of the transition qualify.
    observed_actions.update(
        _predecessor_updater_actions(before, after, platform, version)
    )
    if "repair_completion" in data:
        from .update_release import repair_completion_actions

        try:
            if candidate is None or not isinstance(platform, str):
                raise ValueError("Repair observation needs a signed platform candidate")
            observed_actions.update(
                repair_completion_actions(
                    data["repair_completion"],
                    data["packaged_e2e"],
                    platform,
                    candidate["source"]["commit"],
                )
            )
        except (KeyError, OSError, TypeError, ValueError) as error:
            errors.append(f"Invalid signed Repair observation: {error}")
    if any(
        key in data
        for key in ("active_work_update", "clipboard_evidence", "browser_refusal")
    ):
        from .telemetry_native import signed_browser_refusal, signed_clipboard_actions
        from .update_release import active_work_actions

        try:
            if candidate is None:
                raise ValueError("Supplemental observations need the signed candidate")
            if "active_work_update" in data:
                observed_actions.update(
                    active_work_actions(
                        data["active_work_update"],
                        data["packaged_e2e"],
                        platform,
                        candidate["source"]["commit"],
                    )
                )
            if "browser_refusal" in data:
                observed_actions.update(
                    signed_browser_refusal(data, candidate, data["browser_refusal"])
                )
            if "clipboard_evidence" in data:
                observed_actions.update(
                    signed_clipboard_actions(
                        data, candidate, data["clipboard_evidence"]
                    )
                )
        except (KeyError, OSError, TypeError, ValueError) as error:
            errors.append(f"Invalid signed feature observation: {error}")
    required_actions = {
        (feature, action)
        for feature, actions in FEATURE_ACTIONS.items()
        if feature != "announcement" or SHOWCASE_MODE != "none"
        for action in actions
    }
    announcement_disabled = candidate is None and SHOWCASE_MODE == "none"
    source_verified = False
    feedback_fault_qualified = False
    if candidate is not None:
        try:
            announcement_actions = candidate_announcement_actions(candidate, data)
        except (
            KeyError,
            OSError,
            UnicodeError,
            TypeError,
            ValueError,
            SyntaxError,
        ) as error:
            errors.append(f"Announcement applicability: {error}")
            # Failure to prove applicability never removes a vocabulary action.
            required_actions.update(
                ("announcement", a) for a in FEATURE_ACTIONS["announcement"]
            )
        else:
            source_verified = True
            announcement_disabled = not announcement_actions
            required_actions.difference_update(
                ("announcement", a) for a in FEATURE_ACTIONS["announcement"]
            )
            required_actions.update(("announcement", a) for a in announcement_actions)
            if any(
                feature == "announcement" and action not in announcement_actions
                for feature, action in observed_actions
            ):
                errors.append(
                    "Announcement event is unreachable in the bound candidate configuration"
                )
    # Applicability comes from verified launch attestations and actual producer
    # semantics. Unknown, unverified and mixed renderers keep the full vocabulary.
    launches = data.get("packaged_e2e", {}).get("launches", [])
    verified_qt = bool(launches) and all(
        launch.get("verified") is True
        and launch.get("attestation", {}).get("renderer") == "qt"
        for launch in launches
    )
    if data.get("platform") == "windows" or (
        data.get("platform") == "macos" and verified_qt
    ):
        # Tk embedded Mac fallback is unreachable on Windows and Qt.
        required_actions.discard(("player", "controls_fallback"))
    if data.get("platform") in {"macos", "windows"} and verified_qt:
        required_actions.difference_update(QT_LEGACY_ACTIONS)
        if source_verified:
            manifest = candidate["source"]["manifest"]
            required_actions.difference_update(retired_social_actions(manifest))
            try:
                feedback_fault_qualified = _qualify_reviewed_qt_actions(
                    data, candidate, required_actions, errors
                )
            except (KeyError, OSError, TypeError, ValueError) as error:
                errors.append(f"Invalid signed Qt observation: {error}")
            if "yt_downloader/media_player_ui.py" not in manifest["files"]:
                try:
                    _bound_source_files(
                        manifest, QT_VOLUME_SOURCE_FILES, candidate["source"]["commit"]
                    )
                except (OSError, UnicodeError, ValueError) as error:
                    errors.append(f"Invalid Qt volume qualification: {error}")
                else:
                    required_actions.difference_update(WIDGET_VOLUME_ACTIONS)
                    if not _signed_volume_controls(
                        data["packaged_e2e"], candidate["source"]
                    ):
                        errors.append(
                            "Signed Qt playback must show the volume change, mute and restore"
                        )
                    if any(
                        (e.get("feature"), e.get("action")) in WIDGET_VOLUME_ACTIONS
                        for e in events
                    ):
                        errors.append(
                            "The fresh Qt playback journey sent volume analytics"
                        )
            try:
                if _qt_publishes_history_immediately(
                    candidate["source"]["manifest"], candidate["source"]["commit"]
                ):
                    outcomes = _history_startup_outcomes(
                        complete, data["source_commit"], data["platform"]
                    )
                    outcomes.update(
                        _history_startup_outcomes(
                            data.get("update", {}).get("after", {}),
                            data["source_commit"],
                            data["platform"],
                        )
                    )
                    if outcomes == {"recovered", "failed"}:
                        required_actions.difference_update(DEFERRED_HISTORY_ACTIONS)
                    else:
                        errors.append(
                            "Signed Qt startup must recover real pending history and report a typed Library read failure"
                        )
            except (KeyError, OSError, SyntaxError, TypeError, ValueError) as error:
                errors.append(f"Invalid Qt history qualification: {error}")
    if announcement_disabled and any(
        feature == "announcement" for feature, _ in observed_actions
    ):
        errors.append("Disabled release announcement emitted telemetry")
    missing = sorted(required_actions - observed_actions)
    if coverage is not None:
        pending: dict[str, list[str]] = {}
        for feature, action in missing:
            pending.setdefault(feature, []).append(action)
        coverage["missing_feature_actions"] = pending
        coverage["missing_observation_count"] = len(missing)
        if (
            feedback_fault_qualified
            and ("help_operation", "failed") not in observed_actions
        ):
            coverage["feedback_request_id_evidence"] = "source fault and signed form"
        if (
            feedback_fault_qualified
            and candidate["source"]["commit"] in REVIEWED_MODAL_SOURCES
        ):
            coverage["source_and_signed_controls"] = sorted(
                f"{feature}.{action}"
                for feature, action in MODAL_AND_RETIRED_ACTIONS - observed_actions
            )
    if missing:
        errors.append("Missing feature/action preview-D1 observations: " + str(missing))
    attempts: dict[str, set[str]] = {}
    presets: set[str] = set()
    encoders: set[str] = set()
    for event in events:
        if event.get("schema_version") != 2:
            errors.append("Current candidate must emit schema v2")
        try:
            dimensions = validate_dimensions(
                json.loads(event.get("dimensions") or "{}")
            )
        except (ValueError, TypeError):
            errors.append("Invalid or private telemetry dimensions")
            continue
        try:
            validate_operation_fields(
                event.get("feature"), dimensions, event.get("action")
            )
        except ValueError:
            errors.append("Operation observation missing correlation")
        if event.get("feature") in OPERATION_FEATURES and (
            dimensions.get("build_revision") == "unknown"
            or dimensions.get("build_revision") != data.get("source_commit")
        ):
            errors.append("Operation build revision does not match packaged source")
        if dimensions.get("preset"):
            presets.add(dimensions["preset"])
        if dimensions.get("encoder"):
            encoders.add(dimensions["encoder"])
        attempt = event.get("attempt_id")
        if event["event_name"].startswith(("run_", "local_conversion_")):
            try:
                uuid.UUID(attempt)
            except (ValueError, TypeError, AttributeError):
                errors.append("Lifecycle event missing opaque attempt identifier")
            else:
                attempts.setdefault(attempt, set()).add(event["event_name"])
    for attempt, names in attempts.items():
        if (
            len(names & {"run_completed", "run_failed", "run_stopped"}) > 1
            or len(
                names
                & {
                    "local_conversion_completed",
                    "local_conversion_failed",
                    "local_conversion_stopped",
                }
            )
            > 1
        ):
            errors.append("An attempt has conflicting terminal outcomes")
        if (
            names & {"run_completed", "run_failed", "run_stopped"}
            and "run_started" not in names
        ):
            errors.append("Run outcome has no matching start")
        if (
            names
            & {
                "local_conversion_completed",
                "local_conversion_failed",
                "local_conversion_stopped",
            }
            and "local_conversion_started" not in names
        ):
            errors.append("Local conversion outcome has no matching start")
    if not any(
        event.get("retry_of") in attempts
        and event.get("retry_of") != event.get("attempt_id")
        and event["event_name"] == "run_completed"
        for event in events
    ):
        errors.append("A successful retry must link to its earlier attempt")
    if not {"everyday", "streaming", "editing", "sharing", "ctv", "custom"} <= presets:
        errors.append("All six export presets require observed telemetry")
    if "cpu" not in encoders or (
        data.get("platform") == "windows" and "nvidia" not in encoders
    ):
        errors.append("Actual CPU and Windows NVIDIA export observations required")
    if not last.get("first_seen_at") or not last.get("cloud_clicked_at"):
        errors.append("Settings impression and Cloud-interest observations required")
    for name in ("denied", "disabled"):
        for field in ("installations", "clients", "events"):
            if snapshots[name].get(field) != complete.get(field):
                errors.append(f"{name}: telemetry changed D1 {field}")
    if snapshots["denied"].get("consent_choice") != "denied":
        errors.append("Denied checkpoint must retain the actual saved refusal")
    if (
        snapshots["disabled"]
        .get("launch", {})
        .get("attestation", {})
        .get("telemetry_preview")
        is not False
    ):
        errors.append("Disabled checkpoint requires an attested disabled launch")
    if not before or not after:
        errors.append("Real old-to-candidate version update readbacks required")
    else:
        for snapshot in (before, after):
            if (
                not is_preview_database(snapshot.get("database_id"))
                or snapshot.get("rows_written") != 0
            ):
                errors.append("Update evidence must be read-only preview D1")
        old_rows, new_rows = (
            before.get("installations", []),
            after.get("installations", []),
        )
        if len(old_rows) != 1 or len(new_rows) != 1:
            errors.append("Update installation missing")
        else:
            old, new = old_rows[0], new_rows[0]
            updates = [
                e
                for e in after.get("events", [])
                if e["event_name"] == "client_update"
                and e.get("to_version") == new.get("current_app_version")
            ]
            if (
                old.get("install_id") != new.get("install_id")
                or old.get("current_app_version") == new.get("current_app_version")
                or new.get("current_app_version") != last.get("current_app_version")
                or len(updates) != 1
                or updates[0].get("from_version") != old.get("current_app_version")
            ):
                errors.append(
                    "Update must preserve installation and emit exactly one correct transition"
                )
    return errors


def release_checks(receipts, candidate):
    """Require both shipping platforms; a telemetry-off E2E cannot satisfy this."""
    from .release_gate import _check

    checks = []
    for platform in ("macos", "windows"):
        matching = [r for r in receipts if r.get("platform") == platform]
        errors = []
        coverage = {}
        if len(matching) != 1:
            errors.append("Exactly one preview journey receipt required")
        else:
            data = matching[0]
            errors.extend(
                validate_journey(data, candidate=candidate, coverage=coverage)
            )
            if data.get("source_commit") != candidate.get("source", {}).get("commit"):
                errors.append("Telemetry source does not match release candidate")
            journey = data.get("packaged_e2e", {})
            binding = journey.get("candidate_binding", {})
            composed_native = False
            if data.get("native_composition") is not None:
                from .native_composition import release_checks as native_checks

                composition = data["native_composition"]
                if not isinstance(composition, dict):
                    composition = {}
                composition_binding = composition.get("candidate_binding", {})
                scoped = (
                    composition.get("platform") == platform
                    and composition_binding.get("source_commit")
                    == candidate.get("source", {}).get("commit")
                    and composition_binding.get("source_manifest_sha256")
                    == candidate.get("source", {}).get("manifest_sha256")
                    and composition_binding.get("archive_sha256")
                    == binding.get("archive_sha256")
                )
                evaluated = native_checks(composition) if scoped else []
                composed_native = bool(evaluated) and all(
                    check["status"] == "passed" for check in evaluated
                )
                if not composed_native:
                    errors.append(
                        "Native composition scope or independent qualification failed"
                    )
            if (
                (
                    journey.get("scenario", {}).get("status") != "passed"
                    and not composed_native
                )
                or binding.get("verified") is not True
                or binding.get("artifact_policy") != "release"
                or not binding.get("archive_sha256")
                or data.get("telemetry_mode") != "preview"
                or journey.get("telemetry_mode") != "preview"
                or journey.get("process_provenance", {}).get("verified") is not True
                or journey.get("artifact_integrity", {}).get("verified") is not True
            ):
                errors.append("Passed exact-artifact packaged preview journey required")
            from .packaged_e2e import TELEMETRY_UI_EVENT_ORDER

            trace = journey.get("driver_trace", {}).get("events", [])
            if not composed_native and (
                not set(TELEMETRY_UI_EVENT_ORDER)
                <= {event.get("event") for event in trace}
                or journey.get("driver_trace_validation", {}).get("valid") is not True
            ):
                errors.append(
                    "All telemetry UI actions require verified native driver evidence"
                )
            launches = journey.get("launches", [])
            if sum(
                launch.get("attestation", {}).get("telemetry_preview") is True
                for launch in launches
            ) < 2 or any(
                launch.get("verified") is not True
                or launch.get("attestation", {}).get("telemetry_production")
                is not False
                for launch in launches
            ):
                errors.append("Two attested preview-only launches required")
            for snapshot in data.get("snapshots", {}).values():
                if snapshot.get("candidate_binding", {}).get(
                    "archive_sha256"
                ) != binding.get("archive_sha256"):
                    errors.append("Snapshot belongs to a different artifact")
            if platform == "macos" and binding.get("archive_sha256") != candidate.get(
                "immutable_archive", {}
            ).get("sha256"):
                errors.append(
                    "Mac telemetry artifact does not match publication artifact"
                )
        checks.append(
            _check(
                "telemetry.preview_d1." + platform,
                label=platform + " packaged preview D1 telemetry",
                status="failed" if errors else "passed",
                required=True,
                evidence=errors
                or [
                    "All product events, same-version reopen, update, funnel and privacy readbacks agree"
                ],
                metrics=coverage,
            )
        )
    return checks


def snapshot_command(args) -> int:
    session = json.loads(args.session.read_text())
    if session.get("candidate_binding", {}).get(
        "verified"
    ) is not True or not session.get("launches"):
        raise ValueError("Snapshot requires an attested immutable-candidate session")
    profile = Path(session["state_paths"]["application_data"])
    state = json.loads((profile / "installation.json").read_text())
    snapshot = read_preview_snapshot(args.site.resolve(), state["install_id"])
    from yt_downloader.settings_store import load_settings

    snapshot["consent_choice"] = (
        load_settings(profile / "settings.json")
        .get("analytics_consent", {})
        .get("choice")
    )
    snapshot["launch"] = session.get("current_launch") or session["launches"][-1]
    snapshot["session_nonce"] = session["session_nonce"]
    snapshot["candidate_binding"] = session["candidate_binding"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(snapshot, indent=2) + "\n")
    print(f"Preview D1 checkpoint saved: {args.output}")
    return 0


def verify_command(args) -> int:
    candidate = json.loads(args.candidate.read_text())
    journey = json.loads(args.e2e_result.read_text())
    data = {
        "platform": args.platform,
        "source_commit": candidate["source"]["commit"],
        "telemetry_mode": "preview",
        "packaged_e2e": journey,
        "expected_event_counts": json.loads(args.expected_counts.read_text()),
        "snapshots": {
            name: json.loads((args.snapshots / (name + ".json")).read_text())
            for name in CHECKPOINTS
        },
        "update": {
            name: json.loads(
                (args.snapshots / ("update_" + name + ".json")).read_text()
            )
            for name in ("before", "after")
        },
    }
    if args.feedback_request_id_evidence:
        data["feedback_request_id_evidence"] = json.loads(
            args.feedback_request_id_evidence.read_text()
        )
    for key in (
        "folder_handoff_evidence",
        "visual_evidence",
        "resize_evidence",
        "active_work_update",
        "clipboard_evidence",
        "browser_refusal",
    ):
        path = getattr(args, key, None)
        if path:
            data[key] = json.loads(path.read_text(encoding="utf-8"))
    if getattr(args, "repair_completion", None):
        from .util import sha256_file

        paths = [path.absolute() for path in args.repair_completion]
        if any(path.is_symlink() or not path.is_file() for path in paths):
            raise ValueError("Repair inputs must be regular files")
        data["repair_completion"] = {
            name: {"path": str(path), "sha256": sha256_file(path)}
            for name, path in zip(("journey", "helper", "snapshot"), paths, strict=True)
        }
    checks = release_checks([data], candidate)
    check = next(check for check in checks if check["id"].endswith(args.platform))
    data["status"] = check["status"]
    data["feature_coverage"] = check["metrics"]
    data["errors"] = check["evidence"] if check["status"] != "passed" else []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")
    print(f"Preview telemetry {data['status']}: {args.output}")
    return 0 if data["status"] == "passed" else 1
