from copy import deepcopy

import pytest
from quality_harness.diagnostic_fixtures import diagnostic_context
from quality_harness.telemetry_release import (
    CHECKPOINTS,
    PREVIEW_WORKER,
    WIDGET_VOLUME_ACTIONS,
    release_checks,
)
from quality_harness.telemetry_release import (
    validate_journey as validate_unbound_journey,
)

pytestmark = pytest.mark.usefixtures("sample_preview")
SAMPLE_DATABASE_ID = "00000000-0000-4000-8000-000000000123"


def validate_journey(data):
    return validate_unbound_journey(data, candidate=candidate())


def telemetry_fixture(candidate, platform="macos", *, widget_volume=False):
    from quality_harness.packaged_e2e import TELEMETRY_UI_EVENT_ORDER

    archive = candidate["immutable_archive"]["sha256"]
    installation = {
        "install_id": "qa",
        "platform": platform,
        "created_at": "2026-09-10 12:00:00",
        "first_launched_at": "2026-09-10 12:00:00",
        "last_seen_at": "2026-09-10 12:00:00",
        "current_app_version": "0.2.2",
    }
    binding = {
        "verified": True,
        "archive_sha256": archive,
        "artifact_policy": "release",
        "bundle_tree_sha256": "b" * 64,
        "source_commit": candidate["source"]["commit"],
        "source_manifest_sha256": candidate["source"].get("manifest_sha256"),
    }
    first = {
        "install_id": "qa",
        "database_id": SAMPLE_DATABASE_ID,
        "worker": PREVIEW_WORKER,
        "rows_written": 0,
        "installations": [installation],
        "clients": 1,
        "events": [],
        "candidate_binding": binding,
    }
    reopened = deepcopy(first)
    reopened["installations"][0]["last_seen_at"] = "2026-09-10 12:01:00"
    complete = deepcopy(reopened)
    complete["installations"][0].update(
        first_seen_at="2026-09-10 12:01:00", cloud_clicked_at="2026-09-10 12:01:00"
    )
    events = [{"event_name": "app_opened"}, {"event_name": "app_opened"}]
    events += [
        {"event_name": name, "output_type": output}
        for name in ("run_started", "run_completed", "playback_started")
        for output in ("mp4", "mp3", "original")
    ]
    events += [
        {"event_name": name}
        for name in ("run_failed", "run_stopped", "local_conversion_completed")
    ]
    import json
    import uuid

    from quality_harness import telemetry_release

    from yt_downloader.product_telemetry import PRODUCT_EVENT_NAMES
    from yt_downloader.telemetry_features import FEATURE_ACTIONS

    for name in PRODUCT_EVENT_NAMES - {e["event_name"] for e in events}:
        if name != "feature_used":
            events.append({"event_name": name})
    events += [
        {"event_name": "feature_used", "feature": feature, "action": action}
        for feature, actions in FEATURE_ACTIONS.items()
        if feature != "announcement" or telemetry_release.SHOWCASE_MODE != "none"
        for action in actions
        if widget_volume or (feature, action) not in WIDGET_VOLUME_ACTIONS
        if not (
            feature == "announcement"
            and action == "try_it"
            and telemetry_release.SHOWCASE_MODE == "whats-new"
        )
    ]
    first_attempt = str(uuid.uuid4())
    retry_attempt = str(uuid.uuid4())
    for event in events:
        event["schema_version"] = 2
        event["dimensions"] = "{}"
        if event.get("feature") == "application_lifecycle":
            if event["action"] == "unhandled_exception":
                event["dimensions"] = json.dumps(
                    {"exception_kind": "other", "exception_origin": "main_thread"}
                )
            elif event["action"] == "screen_viewed":
                event["dimensions"] = json.dumps({"view": "forge"})
        if str(event.get("feature", "")).endswith("_operation"):
            event["dimensions"] = json.dumps(
                {
                    **diagnostic_context(event["feature"], event["action"]),
                    "instrumentation": "diagnostics_v1",
                    "build_revision": candidate["source"]["commit"],
                    "operation_id": str(uuid.uuid4()),
                    "operation_step": "1",
                }
            )
        if event["event_name"].startswith(("run_", "local_conversion_")):
            event["attempt_id"] = first_attempt
    extra_starts = []
    for event in events:
        name = event["event_name"]
        if name in {
            "run_completed",
            "run_failed",
            "run_stopped",
            "local_conversion_completed",
            "local_conversion_failed",
            "local_conversion_stopped",
        }:
            event["attempt_id"] = str(uuid.uuid4())
            if name == "run_failed":
                first_attempt = event["attempt_id"]
            extra_starts.append(
                {
                    "event_name": "local_conversion_started"
                    if name.startswith("local_")
                    else "run_started",
                    "attempt_id": event["attempt_id"],
                    "schema_version": 2,
                    "dimensions": "{}",
                }
            )
    events.extend(extra_starts)
    events += [
        {
            "event_name": "run_started",
            "attempt_id": retry_attempt,
            "retry_of": first_attempt,
            "schema_version": 2,
            "dimensions": "{}",
        },
        {
            "event_name": "run_completed",
            "attempt_id": retry_attempt,
            "retry_of": first_attempt,
            "schema_version": 2,
            "dimensions": "{}",
        },
    ]
    for preset in ("everyday", "streaming", "editing", "sharing", "ctv", "custom"):
        events.append(
            {
                "event_name": "media_exported",
                "schema_version": 2,
                "attempt_id": first_attempt,
                "dimensions": json.dumps(
                    {
                        "preset": preset,
                        "encoder": "nvidia"
                        if preset == "ctv" and platform == "windows"
                        else "cpu",
                    }
                ),
            }
        )
    for index, event in enumerate(events):
        event["event_id"] = str(index)
        event["app_version"] = installation["current_app_version"]
        event["platform"] = platform
    first["events"] = deepcopy(events[:1])
    reopened["events"] = deepcopy(events[:2])
    complete["events"] = events
    from collections import Counter

    baseline = deepcopy(first)
    baseline["installations"][0]["current_app_version"] = "0.2.1"
    updated = deepcopy(first)
    updated["events"] = [
        {"event_name": "client_update", "from_version": "0.2.1", "to_version": "0.2.2"}
    ]
    for scenario in (("started", "recovered", "completed"), ("started", "failed")):
        operation_id = str(uuid.uuid4())
        for step, action in enumerate(scenario, start=1):
            detail = None
            dims = {
                "operation_id": operation_id,
                "operation_step": str(step),
                "build_revision": candidate["source"]["commit"],
                "instrumentation": "diagnostics_v1",
                "history_boundary": "startup",
            }
            if action == "recovered":
                dims["item_count"] = "1"
            if action == "failed":
                dims.update(history_document="pending", history_phase="parse")
                detail = json.dumps(
                    {
                        "stage": "history",
                        "reason": "validation",
                        "failure_code": "history_malformed_json",
                    }
                )
            updated["events"].append(
                {
                    "event_id": str(uuid.uuid4()),
                    "schema_version": 2,
                    "event_name": "feature_used",
                    "app_version": "0.2.2",
                    "platform": platform,
                    "feature": "archive_history_operation",
                    "action": action,
                    "dimensions": json.dumps(dims),
                    "failure_detail": detail,
                }
            )
    unknown = deepcopy(first)
    unknown.update(installations=[], clients=0, events=[])
    denied = deepcopy(complete)
    denied["consent_choice"] = "denied"
    disabled = deepcopy(complete)
    disabled["launch"] = {"attestation": {"telemetry_preview": False}}
    players = [
        {
            "launch_id": f"launch-{index}",
            "pid": 1000 + index,
            "session_nonce": "fixture-session",
            "executable_sha256": "c" * 64,
            "bundle_tree_sha256": binding["bundle_tree_sha256"],
        }
        for index in range(2)
    ]
    trace = [{"event": name} for name in TELEMETRY_UI_EVENT_ORDER]
    next(row for row in trace if row["event"] == "player_features_observed").update(
        players[1],
        recorder="quality_harness.e2e_record/1",
        window_owner_pid=players[1]["pid"],
        native_window_identity={"verified": True},
        screenshot_sha256="d" * 64,
        volume_controls={"levels": [0.8, 0.3, 0, 0.3], "playback_ms": [100, 800]},
    )
    return {
        "platform": platform,
        "source_commit": candidate["source"]["commit"],
        "telemetry_mode": "preview",
        "packaged_e2e": {
            "scenario": {"status": "passed"},
            "driver_trace": {"events": trace},
            "driver_trace_validation": {"valid": True},
            "telemetry_mode": "preview",
            "process_provenance": {"verified": True},
            "artifact_integrity": {"verified": True},
            "launches": [
                {
                    **player,
                    "verified": True,
                    "attestation": {
                        "renderer": "qt",
                        "telemetry_preview": True,
                        "telemetry_production": False,
                    },
                }
                for player in players
            ],
            "candidate_binding": binding,
        },
        "expected_event_counts": dict(Counter(e["event_name"] for e in events)),
        "snapshots": {
            "first_launch": first,
            "same_version_reopen": reopened,
            "events_complete": complete,
            "denied": denied,
            "disabled": disabled,
            "unknown": unknown,
        },
        "update": {"before": baseline, "after": updated},
    }


def candidate():
    import hashlib
    import json

    from quality_harness import telemetry_release

    files = {
        name: {
            "kind": "file",
            "sha256": hashlib.sha256(
                (telemetry_release.SOURCE_ROOT / name).read_bytes()
            ).hexdigest(),
        }
        for name in (
            *telemetry_release.ANNOUNCEMENT_SOURCE_FILES,
            *telemetry_release.HISTORY_SOURCE_FILES,
            *telemetry_release.QT_VOLUME_SOURCE_FILES,
        )
    }
    manifest = {"format": "vodforge-source-files-v1", "files": files}
    digest = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    manifest["sha256"] = digest
    return {
        "source": {"commit": "a" * 40, "manifest": manifest, "manifest_sha256": digest},
        "verification": {"verified": True},
        "immutable_archive": {"sha256": "b" * 64},
    }


def test_valid_preview_readbacks():
    assert validate_journey(telemetry_fixture(candidate())) == []


def test_missing_observations_are_reported_by_action_without_trusting_old_totals():
    bound = candidate()
    data = telemetry_fixture(bound)
    data["feature_coverage"] = {"missing_observation_count": 0}
    complete = data["snapshots"]["events_complete"]
    complete["events"] = [
        row
        for row in complete["events"]
        if (row.get("feature"), row.get("action"))
        not in {("help_operation", "blocked"), ("help_operation", "failed")}
    ]
    mac, absent_windows = release_checks([data], bound)
    assert mac["metrics"] == {
        "missing_observation_count": 2,
        "missing_feature_actions": {"help_operation": ["blocked", "failed"]},
    }
    assert absent_windows["status"] == "failed" and not absent_windows["metrics"]


def test_feedback_fault_requires_matching_source_trials_signed_form_and_preview(
    monkeypatch,
):
    import hashlib
    import json
    import uuid

    from quality_harness import telemetry_release as module

    bound = candidate()
    data = telemetry_fixture(bound)
    journey = data["packaged_e2e"]
    binding = journey["candidate_binding"]
    binding["candidate_version"] = "0.2.2"
    for launch in journey["launches"]:
        launch["executable_sha256"] = "c" * 64
    after = data["update"]["after"]
    operation = str(uuid.uuid4())
    for step, action in enumerate(("requested", "dispatched", "shown", "closed"), 1):
        event_id = str(uuid.uuid4())
        dims = {
            "build_revision": bound["source"]["commit"],
            "instrumentation": "diagnostics_v1",
            "operation_id": operation,
            "operation_step": str(step),
            "help_target": "feedback",
        }
        after["events"].append(
            {
                "event_id": event_id,
                "event_name": "feature_used",
                "platform": "macos",
                "app_version": "0.2.2",
                "feature": "help_operation",
                "action": action,
                "dimensions": json.dumps(dims),
                "occurred_at": f"2026-09-10T12:00:0{step}Z",
            }
        )
    proof = {
        "platform": "macos",
        "source_commit": bound["source"]["commit"],
        "archive_sha256": binding["archive_sha256"],
        "source_tests": ["granted case", "declined case"],
        "preview_events": deepcopy(after["events"][-4:]),
        "native_form": {
            "install_id": after["install_id"],
            "executable_sha256": "c" * 64,
            "started_at": "2026-09-10T12:00:00Z",
            "ended_at": "2026-09-10T12:00:05Z",
        },
    }
    data["feedback_request_id_evidence"] = proof

    def qualifies():
        return module._feedback_request_id_qualified(data, bound["source"])

    assert not qualifies()
    digest = hashlib.sha256(
        json.dumps(proof, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    monkeypatch.setitem(
        module.FEEDBACK_REQUEST_ID_EVIDENCE,
        bound["source"]["commit"],
        {"macos": digest},
    )
    assert qualifies()
    failed = ("help_operation", "failed")
    mandatory = {("help_operation", "shown"), ("run_control_operation", "admitted")}
    controls = mandatory | module.MODAL_AND_RETIRED_ACTIONS | {failed}

    def remaining():
        required = controls.copy()
        module._qualify_feedback_controls(data, bound["source"], required)
        return required

    assert remaining() == controls - {failed}
    for commit in module.REVIEWED_MODAL_SOURCES:
        assert set(module.FEEDBACK_REQUEST_ID_EVIDENCE[commit]) == {"macos", "windows"}
    monkeypatch.setattr(module, "REVIEWED_MODAL_SOURCES", {bound["source"]["commit"]})
    assert remaining() == mandatory
    last = after["events"][-1]
    for record, field, wrong in (
        (proof, "source_tests", ["granted case"]),
        (data, "platform", "windows"),
        (bound["source"], "commit", "d" * 40),
        (binding, "source_manifest_sha256", "f" * 64),
        (binding, "candidate_version", "another version"),
        (binding, "archive_sha256", "e" * 64),
        (journey["launches"][0], "executable_sha256", "a" * 64),
        (after, "install_id", "other"),
        (after, "worker", "other"),
        (after, "rows_written", 1),
        (after, "events", after["events"][:-1]),
        (after, "events", [*after["events"], last]),
        (last, "action", "failed"),
        (last, "app_version", "0.2.1"),
        (last, "platform", "windows"),
        (last, "occurred_at", "2026-09-10T12:00:06Z"),
        (last, "dimensions", json.dumps({**dims, "help_target": "review"})),
        (last, "dimensions", json.dumps({**dims, "operation_id": str(uuid.uuid4())})),
        (last, "dimensions", json.dumps({**dims, "operation_step": "1"})),
    ):
        with monkeypatch.context() as altered:
            altered.setitem(record, field, wrong)
            assert not qualifies(), field
            assert remaining() == controls, field


@pytest.mark.parametrize(
    "checkpoint, count",
    [
        ("first_launch", 0),
        ("first_launch", 2),
        ("same_version_reopen", 1),
        ("same_version_reopen", 3),
    ],
)
def test_app_open_must_arrive_at_each_launch_not_only_after_later_features(
    checkpoint, count
):
    data = telemetry_fixture(candidate())
    data["snapshots"][checkpoint]["events"] = [
        {"event_name": "app_opened", "event_id": str(index)} for index in range(count)
    ]
    assert validate_journey(data)


@pytest.mark.parametrize("checkpoint", CHECKPOINTS)
def test_missing_checkpoint_blocks(checkpoint):
    data = telemetry_fixture(candidate())
    del data["snapshots"][checkpoint]
    assert validate_journey(data)


@pytest.mark.parametrize(
    "mutation",
    ["stale", "duplicate", "missing_event", "privacy", "production", "update"],
)
def test_real_metric_mismatches_cannot_be_overridden_by_passed(mutation):
    data = telemetry_fixture(candidate())
    data["status"] = "passed"
    snapshots = data["snapshots"]
    if mutation == "stale":
        snapshots["same_version_reopen"]["installations"][0]["last_seen_at"] = (
            snapshots["first_launch"]["installations"][0]["last_seen_at"]
        )
    elif mutation == "duplicate":
        snapshots["events_complete"]["events"].append(
            snapshots["events_complete"]["events"][0]
        )
    elif mutation == "missing_event":
        snapshots["events_complete"]["events"].pop()
    elif mutation == "privacy":
        snapshots["denied"]["installations"][0]["last_seen_at"] = "2026-09-10 12:30:00"
    elif mutation == "production":
        snapshots["first_launch"]["database_id"] = (
            "00000000-0000-4000-8000-000000000001"
        )
    else:
        data["update"]["after"]["events"] *= 2
    assert validate_journey(data)


def test_both_platforms_and_exact_candidate_are_required():
    c = candidate()
    receipts = [telemetry_fixture(c, p) for p in ("macos", "windows")]
    assert all(check["status"] == "passed" for check in release_checks(receipts, c))
    assert any(check["status"] == "failed" for check in release_checks(receipts[:1], c))
    receipts[0]["source_commit"] = "c" * 40
    assert any(check["status"] == "failed" for check in release_checks(receipts, c))


@pytest.mark.parametrize(
    "field",
    ["worker", "routes", "database_name", "database_id", "missing_id", "duplicate"],
)
def test_snapshot_refuses_non_preview_binding_before_readback(
    tmp_path, monkeypatch, field
):
    import json

    from quality_harness.telemetry_release import read_preview_snapshot
    from quality_harness.telemetry_target import PREVIEW_DATABASE_NAME

    db = {"database_id": SAMPLE_DATABASE_ID, "database_name": PREVIEW_DATABASE_NAME}
    config = {"name": PREVIEW_WORKER, "routes": [], "d1_databases": [db]}
    if field == "worker":
        config["name"] = "example-production"
    elif field == "routes":
        config["routes"] = ["example.test/*"]
    elif field == "duplicate":
        config["d1_databases"].append(db)
    elif field == "missing_id":
        del db["database_id"]
    else:
        db[field] = "00000000-0000-4000-8000-000000000001"
    (tmp_path / "wrangler.preview.jsonc").write_text(json.dumps(config))
    monkeypatch.setattr(
        "quality_harness.telemetry_release.subprocess.run",
        lambda *a, **kw: pytest.fail("must not contact an unexpected target"),
    )
    with pytest.raises(ValueError, match="isolation"):
        read_preview_snapshot(tmp_path, "ca40ed92-c8bb-41d9-a453-b9089a069a56")


def test_snapshot_records_the_verified_binding(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from quality_harness.telemetry_release import read_preview_snapshot
    from quality_harness.telemetry_target import PREVIEW_DATABASE_NAME

    config = {
        "name": PREVIEW_WORKER,
        "routes": [],
        "d1_databases": [
            {"database_id": SAMPLE_DATABASE_ID, "database_name": PREVIEW_DATABASE_NAME}
        ],
    }
    (tmp_path / "wrangler.preview.jsonc").write_text(json.dumps(config))
    output = json.dumps(
        [
            {"success": True, "meta": {"rows_written": 0}, "results": rows}
            for rows in ([], [{"count": 0}], [])
        ]
    )
    monkeypatch.setattr(
        "quality_harness.telemetry_release.subprocess.run",
        lambda *a, **kw: SimpleNamespace(stdout=output),
    )
    result = read_preview_snapshot(tmp_path, "ca40ed92-c8bb-41d9-a453-b9089a069a56")
    assert result["database_id"] == SAMPLE_DATABASE_ID


@pytest.mark.parametrize(
    "field,value",
    [
        ("telemetry_mode", "off"),
        ("process_provenance", {"verified": False}),
        ("artifact_integrity", {"verified": False}),
        ("launches", []),
    ],
)
def test_telemetry_off_or_unattested_journey_blocks_release(field, value):
    c = candidate()
    data = telemetry_fixture(c)
    data["packaged_e2e"][field] = value
    assert release_checks([data], c)[0]["status"] == "failed"


def test_counts_without_the_actual_ui_actions_cannot_pass():
    c = candidate()
    data = telemetry_fixture(c)
    data["packaged_e2e"]["driver_trace"]["events"] = [{"event": "completion_observed"}]
    assert release_checks([data], c)[0]["status"] == "failed"


def test_telemetry_profile_exposes_every_required_producer_action():
    from quality_harness.cli import _parser
    from quality_harness.packaged_e2e import _required_ui_event_order

    args = _parser().parse_args(
        ["packaged-e2e", "--profile", "telemetry", "--telemetry", "preview"]
    )
    events = _required_ui_event_order(args.profile)
    assert len(events) == len(set(events))
    assert {
        "mp4_playback_observed",
        "mp3_completion_observed",
        "mp3_playback_observed",
        "original_completion_observed",
        "original_playback_observed",
        "local_conversion_observed",
        "failure_observed",
        "retry_completion_observed",
        "cloud_interest_observed",
        "consent_denied_observed",
        "telemetry_disabled_observed",
        "restart_observed",
    } <= set(events)


def test_private_development_artifact_cannot_satisfy_release_telemetry():
    c = candidate()
    data = telemetry_fixture(c, "windows")
    data["packaged_e2e"]["candidate_binding"]["artifact_policy"] = "development"
    assert release_checks([data], c)[1]["status"] == "failed"


def test_silent_release_rejects_announcement_event(tmp_path, monkeypatch):
    bound = editorial_candidate(tmp_path, monkeypatch, "none", [])
    data = telemetry_fixture(bound)
    data["snapshots"]["events_complete"]["events"].append(
        {
            "event_id": "unexpected-announcement",
            "event_name": "feature_used",
            "app_version": "0.2.2",
            "platform": data["platform"],
            "feature": "announcement",
            "action": "shown",
            "schema_version": 2,
            "dimensions": "{}",
        }
    )
    assert (
        "Disabled release announcement emitted telemetry"
        in validate_unbound_journey(data, candidate=bound)
    )


def test_operation_release_observations_require_correlation_and_exact_source():
    import json

    candidate = {
        "source": {"commit": "a" * 40},
        "immutable_archive": {"sha256": "b" * 64},
    }
    data = telemetry_fixture(candidate)
    events = data["snapshots"]["events_complete"]["events"]
    event = next(
        event
        for event in events
        if str(event.get("feature", "")).endswith("_operation")
    )
    event["dimensions"] = "{}"
    assert "Operation observation missing correlation" in validate_journey(data)
    event["dimensions"] = json.dumps(
        {
            "instrumentation": "diagnostics_v1",
            "operation_id": "fd2f4067-e5b4-46b2-b9c0-c8707a0523e1",
            "operation_step": "1",
            "build_revision": "unknown",
        }
    )
    assert (
        "Operation build revision does not match packaged source"
        in validate_journey(data)
    )


def test_release_readback_rejects_contradictory_presentation_action():
    import json

    data = telemetry_fixture(candidate())
    event = next(
        e
        for e in data["snapshots"]["events_complete"]["events"]
        if e.get("feature") == "presentation_operation" and e.get("action") == "fault"
    )
    dimensions = json.loads(event["dimensions"])
    dimensions.update(missing_image_bucket="0", missing_image_role="none")
    event["dimensions"] = json.dumps(dimensions)
    assert validate_journey(data)


def test_enabled_release_requires_announcement_observations(tmp_path, monkeypatch):
    c = editorial_candidate(tmp_path, monkeypatch, "whats-new", ["design"])
    data = telemetry_fixture(c)
    assert validate_journey(data) == []
    events = data["snapshots"]["events_complete"]["events"]
    events[:] = [event for event in events if event.get("feature") != "announcement"]
    assert any("Missing feature/action" in error for error in validate_journey(data))


def without_action(data, feature, action):
    for name in ("events_complete", "denied", "disabled"):
        data["snapshots"][name]["events"] = [
            event
            for event in data["snapshots"][name]["events"]
            if (event.get("feature"), event.get("action")) != (feature, action)
        ]
    data["expected_event_counts"]["feature_used"] -= 1


@pytest.mark.parametrize(
    "platform,renderers,required",
    [
        ("windows", ["qt", "qt"], False),
        ("windows", ["tk", "tk"], False),
        ("macos", ["qt", "qt"], False),
        ("macos", ["tk", "tk"], True),
        ("macos", ["qt", "tk"], True),
        ("macos", [None, None], True),
        ("macos", ["unknown", "unknown"], True),
    ],
)
def test_native_fallback_requirement_matches_platform_and_attested_renderer(
    platform, renderers, required
):
    data = telemetry_fixture(candidate(), platform, widget_volume="tk" in renderers)
    for launch, renderer in zip(data["packaged_e2e"]["launches"], renderers):
        if renderer is not None:
            launch["attestation"]["renderer"] = renderer
        else:
            launch["attestation"].pop("renderer", None)
    without_action(data, "player", "controls_fallback")
    errors = validate_journey(data)
    assert bool(errors) is required
    if required:
        assert any("('player', 'controls_fallback')" in error for error in errors)


def test_unverified_renderer_cannot_remove_macos_fallback_requirement():
    data = telemetry_fixture(candidate())
    for launch in data["packaged_e2e"]["launches"]:
        launch["attestation"]["renderer"] = "qt"
    data["packaged_e2e"]["launches"][0]["verified"] = False
    without_action(data, "player", "controls_fallback")
    assert any(
        "('player', 'controls_fallback')" in error for error in validate_journey(data)
    )


@pytest.mark.parametrize("platform", ["macos", "windows"])
def test_applicable_player_action_still_blocks_release(platform):
    data = telemetry_fixture(candidate(), platform)
    for launch in data["packaged_e2e"]["launches"]:
        launch["attestation"]["renderer"] = "qt"
    without_action(data, "player", "controls_fallback")
    without_action(data, "player", "fit")
    assert any("('player', 'fit')" in error for error in validate_journey(data))


QT_LEGACY_ACTIONS = (
    ("help_operation", "popup_returned"),
    ("playback_operation", "focused"),
    ("player", "description_opened"),
    ("player", "description_closed"),
    ("watch", "singleton_shown"),
)


@pytest.mark.parametrize("platform", ["macos", "windows"])
@pytest.mark.parametrize("pair", QT_LEGACY_ACTIONS)
@pytest.mark.parametrize("renderer", ["qt", "tk", "mixed", "unknown", "unverified"])
def test_reviewed_legacy_semantics_require_verified_qt_applicability(
    platform, pair, renderer
):
    data = telemetry_fixture(candidate(), platform)
    for launch in data["packaged_e2e"]["launches"]:
        launch["attestation"]["renderer"] = (
            "qt" if renderer in {"qt", "mixed", "unverified"} else renderer
        )
    if renderer == "mixed":
        data["packaged_e2e"]["launches"][0]["attestation"]["renderer"] = "tk"
    if renderer == "unverified":
        data["packaged_e2e"]["launches"][0]["verified"] = False
    without_action(data, *pair)
    errors = validate_journey(data)
    missing = any(repr(pair) in error for error in errors)
    assert missing is (renderer != "qt")
    if renderer == "qt":
        assert not errors


def test_retired_social_names_are_waived_only_for_the_reviewed_source(monkeypatch):
    from quality_harness import telemetry_release as module

    manifest = {"files": {"yt_downloader/app.py": {"kind": "file", "sha256": "0" * 64}}}
    assert not module.retired_social_actions(manifest)
    monkeypatch.setattr(
        module,
        "SOURCES_WITHOUT_SOCIAL_INVITATION",
        {module._qt_runtime_digest(manifest)},
    )
    assert module.retired_social_actions(manifest) == {
        ("social", "invitation_shown"),
        ("social", "invitation_followed"),
        ("social", "invitation_dismissed"),
        ("social", "welcome_opened"),
    }
    # Any other change to the shipped source needs its own review.
    manifest["files"]["yt_downloader/invitation.py"] = {
        "kind": "file",
        "sha256": "1" * 64,
    }
    assert not module.retired_social_actions(manifest)


@pytest.mark.parametrize("platform", ["macos", "windows"])
@pytest.mark.parametrize(
    "pair",
    [
        ("library", "source_tags_copied"),
        ("library", "thumbnail_url_copied"),
        ("download_operation", "reused"),
        ("help_operation", "replaced"),
        ("player", "hover_preview_shown"),
        ("watch", "rail_scrolled"),
    ],
)
def test_qt_shared_and_supported_actions_remain_required(platform, pair):
    data = telemetry_fixture(candidate(), platform)
    for launch in data["packaged_e2e"]["launches"]:
        launch["attestation"]["renderer"] = "qt"
    for legacy in QT_LEGACY_ACTIONS:
        without_action(data, *legacy)
    without_action(data, "player", "controls_fallback")
    without_action(data, *pair)
    assert any(repr(pair) in error for error in validate_journey(data))


def editorial_candidate(tmp_path, monkeypatch, mode, keys, *, named="", catalog=None):
    """Synthetic candidate source, never a packaged/native evidence fixture."""
    import shutil

    from quality_harness import telemetry_release as module

    for name in {
        *module.ANNOUNCEMENT_SOURCE_FILES,
        *module.HISTORY_SOURCE_FILES,
        *module.QT_VOLUME_SOURCE_FILES,
    }:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(module.SOURCE_ROOT / name, target)
    if catalog is None:
        catalog = "".join(f"FeatureHighlight({key!r})," for key in keys)
    (tmp_path / module.ANNOUNCEMENT_SOURCE_FILES[0]).write_text(
        f"{named}\nSHOWCASE_MODE={mode!r}\nSHOWCASE_ID='synthetic'\n"
        f"HIGHLIGHTS=({catalog})\nDID_YOU_KNOW_HIGHLIGHTS=({catalog})\n"
    )
    monkeypatch.setattr(module, "SOURCE_ROOT", tmp_path)
    monkeypatch.setattr(module, "SHOWCASE_MODE", mode)
    return candidate()


SHARED = "SHARED=FeatureHighlight('output-settings')"


@pytest.mark.parametrize(
    "named,catalog,actions",
    [
        (SHARED, "SHARED,", {"shown", "try_it"}),
        (SHARED, "SHARED,FeatureHighlight('design')", {"shown"}),
        (SHARED + "\nclass Kind:\n    SHARED='kind'", "SHARED,", {"shown", "try_it"}),
        ("", "SHARED,", None),
        (SHARED + "\nfrom elsewhere import SHARED", "SHARED,", None),
        (SHARED + "\ndef SHARED(): pass", "SHARED,", None),
        (SHARED + "\ndef swap():\n    global SHARED", "SHARED,", None),
        (SHARED + "\nSHARED=FeatureHighlight('design')", "SHARED,", None),
        ("if True:\n    " + SHARED, "SHARED,", None),
        ("SHARED=build('output-settings')", "SHARED,", None),
        ("OTHER=FeatureHighlight('design')\nSHARED=OTHER", "SHARED,", None),
        (SHARED, "*SHARED,", None),
    ],
    ids=[
        "single",
        "with-literal",
        "separate-class-scope",
        "undefined",
        "imported",
        "redefined",
        "global",
        "reassigned",
        "conditional",
        "computed",
        "chained",
        "unpacked",
    ],
)
def test_shared_announcement_slides_need_one_literal_assignment(
    tmp_path, monkeypatch, named, catalog, actions
):
    from quality_harness.telemetry_release import candidate_announcement_actions

    bound = editorial_candidate(
        tmp_path, monkeypatch, "whats-new", [], named=named, catalog=catalog
    )
    data = telemetry_fixture(bound)
    if actions is None:
        with pytest.raises(ValueError, match="Unsupported candidate announcement"):
            candidate_announcement_actions(bound, data)
        assert any("Announcement applicability" in e for e in validate_journey(data))
    else:
        assert candidate_announcement_actions(bound, data) == actions


@pytest.mark.parametrize(
    "mode,keys,actions",
    [
        ("whats-new", ["design", "custom-output"], {"shown"}),
        ("whats-new", ["output-settings", "design"], {"shown"}),
        ("whats-new", ["output-settings"], {"shown", "try_it"}),
        ("did-you-know", ["youtube-access-tip"], {"shown", "try_it"}),
        ("none", [], set()),
    ],
)
def test_bound_editorial_action_semantics_and_rejections(
    tmp_path, monkeypatch, mode, keys, actions
):
    from collections import Counter

    from quality_harness.telemetry_release import candidate_announcement_actions

    c = editorial_candidate(tmp_path, monkeypatch, mode, keys)
    data = telemetry_fixture(c)
    assert candidate_announcement_actions(c, data) == actions

    def observed(pairs):
        changed = deepcopy(data)
        events = changed["snapshots"]["events_complete"]["events"]
        events[:] = [e for e in events if e.get("feature") != "announcement"]
        events.extend(
            {
                "event_id": "editorial-" + action,
                "event_name": "feature_used",
                "app_version": "0.2.2",
                "platform": data["platform"],
                "feature": "announcement",
                "action": action,
                "schema_version": 2,
                "dimensions": "{}",
            }
            for action in pairs
        )
        for name in ("denied", "disabled"):
            changed["snapshots"][name]["events"] = deepcopy(events)
        changed["expected_event_counts"] = dict(
            Counter(e["event_name"] for e in events)
        )
        return validate_unbound_journey(changed, candidate=c)

    assert observed(actions) == []
    for action in actions:
        assert any(
            repr(("announcement", action)) in e for e in observed(actions - {action})
        )
    for action in {"shown", "try_it", "done"} - actions:
        assert (
            "Announcement event is unreachable in the bound candidate configuration"
            in observed(actions | {action})
        )


@pytest.mark.parametrize(
    "mutation",
    [
        "source_bytes",
        "manifest_digest",
        "missing_producer",
        "candidate_unverified",
        "different_commit",
        "unverified_launch",
        "unknown_renderer",
        "mixed_renderer",
        "missing_candidate",
    ],
)
def test_announcement_exclusion_cannot_be_supplied_without_source_binding(
    mutation, tmp_path, monkeypatch
):
    from quality_harness import telemetry_release as module

    monkeypatch.setattr(module, "SHOWCASE_MODE", "whats-new")
    c = editorial_candidate(tmp_path, monkeypatch, "whats-new", ["design"])
    data = telemetry_fixture(c)  # Explicit enabled catalog: shown, no Try it.
    if mutation == "source_bytes":
        c["source"]["manifest"]["files"][module.ANNOUNCEMENT_SOURCE_FILES[0]][
            "sha256"
        ] = "0" * 64
    elif mutation == "manifest_digest":
        c["source"]["manifest_sha256"] = "0" * 64
    elif mutation == "missing_producer":
        del c["source"]["manifest"]["files"][module.ANNOUNCEMENT_SOURCE_FILES[1]]
    if mutation in {"source_bytes", "missing_producer"}:
        import hashlib
        import json

        manifest = c["source"]["manifest"]
        payload = {k: v for k, v in manifest.items() if k != "sha256"}
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        manifest["sha256"] = digest
        c["source"]["manifest_sha256"] = digest
    if mutation == "candidate_unverified":
        c["verification"]["verified"] = False
    elif mutation == "different_commit":
        c["source"]["commit"] = "c" * 40
    elif mutation == "unverified_launch":
        data["packaged_e2e"]["launches"][0]["verified"] = False
    elif mutation in {"unknown_renderer", "mixed_renderer"}:
        data["packaged_e2e"]["launches"][0]["attestation"]["renderer"] = (
            "future" if mutation == "unknown_renderer" else "tk"
        )
    elif mutation == "missing_candidate":
        c = None
    # A receipt cannot opt itself out or relabel Done as a separate action.
    data["announcement_actions"] = ["shown"]
    errors = validate_unbound_journey(data, candidate=c)
    assert any("('announcement', 'try_it')" in e for e in errors)
    if c is not None:
        assert any("Announcement" in e for e in errors)


@pytest.mark.parametrize(
    "mode,keys", [("future", ["design"]), ("whats-new", []), ("did-you-know", [])]
)
def test_unknown_or_empty_editorial_configuration_fails_closed(
    tmp_path, monkeypatch, mode, keys
):
    c = editorial_candidate(tmp_path, monkeypatch, mode, keys)
    assert validate_unbound_journey(telemetry_fixture(c), candidate=c)


@pytest.mark.parametrize(
    "mode,keys,try_it",
    [
        ("whats-new", ["design", "custom-output"], False),
        ("whats-new", ["output-settings"], True),
        ("did-you-know", ["tip"], True),
    ],
)
def test_actual_qt_editorial_owner_distinguishes_done_and_try_it(
    monkeypatch, mode, keys, try_it
):
    from types import SimpleNamespace

    from yt_downloader.qt_quick.main import Bridge
    from yt_downloader.whats_new import FeatureHighlight, NativePreview

    observed = []
    owner = SimpleNamespace(
        _editorial_kind=mode,
        _editorial_slides=tuple(
            FeatureHighlight(key, key, key, NativePreview.OUTPUT_SETTINGS)
            for key in keys
        ),
        _settings={},
        _schedule_preferences_save=lambda: None,
        _record_update_feature=lambda feature, action: observed.append(
            (feature, action)
        ),
        _help_observations=SimpleNamespace(panel_closed=lambda: None),
        editorialChanged=SimpleNamespace(emit=lambda: None),
    )
    label = Bridge.editorialFinishLabel.fget(owner)
    assert (label == "Try it") is try_it
    Bridge.dismissEditorial(owner, label == "Try it")
    Bridge.dismissEditorial(owner, True)
    assert observed == ([("announcement", "try_it")] if try_it else [])
    assert not owner._editorial_kind and not owner._editorial_slides


@pytest.mark.parametrize("platform", ["macos", "windows"])
def test_qt_startup_observations_cover_the_retired_history_actions(platform):
    from quality_harness.telemetry_release import DEFERRED_HISTORY_ACTIONS

    data = telemetry_fixture(candidate(), platform)
    for pair in DEFERRED_HISTORY_ACTIONS:
        without_action(data, *pair)
    assert validate_journey(data) == []

    data["packaged_e2e"]["launches"][0]["verified"] = False
    assert any("('archive', 'history_deferred')" in e for e in validate_journey(data))


@pytest.mark.parametrize(
    ("action", "changed"),
    [
        ("recovered", {"item_count": "0"}),
        ("recovered", {"history_boundary": "settlement"}),
        ("failed", {"history_document": "unknown"}),
        ("failed", {"history_phase": "unknown"}),
        ("started", {"operation_step": "3"}),
        ("completed", {"operation_id": "359eb239-e8c4-42c3-a1ca-59984f3c0602"}),
        ("failed", {"build_revision": "c" * 40}),
    ],
)
def test_qt_history_equivalence_needs_the_complete_typed_operation(action, changed):
    import json

    data = telemetry_fixture(candidate())
    rows = data["update"]["after"]["events"]
    event = next(e for e in rows if e.get("action") == action)
    event["dimensions"] = json.dumps({**json.loads(event["dimensions"]), **changed})
    assert any("Signed Qt startup" in e for e in validate_journey(data))


@pytest.mark.parametrize(
    ("field", "other"),
    [("platform", "windows"), ("app_version", "0.2.1"), ("failure_detail", "{}")],
)
def test_qt_history_equivalence_requires_the_current_failure_from_this_platform(
    field, other
):
    data = telemetry_fixture(candidate())
    failed = next(
        e for e in data["update"]["after"]["events"] if e.get("action") == "failed"
    )
    failed[field] = other
    assert any(
        "history qualification" in e or "Signed Qt startup" in e
        for e in validate_journey(data)
    )


def test_reintroduced_deferral_or_unbound_source_retains_original_requirements(
    tmp_path, monkeypatch
):
    from quality_harness import telemetry_release as module

    bound = editorial_candidate(tmp_path, monkeypatch, "none", [])
    data = telemetry_fixture(bound)
    without_action(data, "archive", "history_deferred")
    assert module.validate_journey(data, candidate=bound) == []
    runtime = tmp_path / module.HISTORY_SOURCE_FILES[0]
    runtime.write_text(
        runtime.read_text()
        + "\ndef defer_changes(self):\n    self._history_store.defer()\n"
    )
    assert any(
        "producer source differs" in e
        for e in module.validate_journey(data, candidate=bound)
    )
    rebound = candidate()
    assert any(
        "('archive', 'history_deferred')" in e
        for e in module.validate_journey(data, candidate=rebound)
    )


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        (
            [
                "committed = save_history(self.history_path, records, self.download_history if previous is None else previous)",
                "self.download_history = committed",
            ],
            True,
        ),
        (
            [
                "self.download_history = records",
                "save_history(self.history_path, records)",
            ],
            False,
        ),
        (
            [
                "if previous: save_history(self.history_path, records)",
                "self.download_history = records",
            ],
            False,
        ),
        (
            [
                "save_history(self.history_path, records, self.download_history if previous is None else previous)",
                "self.download_history = records",
            ],
            False,
        ),
        (
            [
                "committed = save_history(self.history_path, records)",
                "self.defer(committed)",
            ],
            False,
        ),
    ],
)
def test_immediate_history_write_checks_the_save_and_its_result(steps, expected):
    import ast

    from quality_harness.telemetry_release import _immediate_history_write

    method = ast.parse(
        "def publish(self, records, previous=None):\n"
        "    if self.blocked: raise HistoryError('blocked')\n"
        + "".join("    " + step + "\n" for step in steps)
    ).body[0]
    assert _immediate_history_write(method) is expected


@pytest.mark.parametrize("platform", ["macos", "windows"])
def test_signed_qt_volume_controls_are_local_and_legacy_clients_keep_their_contract(
    platform,
):
    bound = candidate()
    assert not validate_unbound_journey(
        telemetry_fixture(bound, platform), candidate=bound
    )
    old = telemetry_fixture(bound, platform, widget_volume=True)
    assert (
        "The fresh Qt playback journey sent volume analytics"
        in validate_unbound_journey(old, candidate=bound)
    )
    for launch in old["packaged_e2e"]["launches"]:
        launch["attestation"]["renderer"] = "tk"
    assert not validate_unbound_journey(old, candidate=bound)
    without_action(old, "playback_operation", "volume_unresolved")
    assert any(
        "volume_unresolved" in e for e in validate_unbound_journey(old, candidate=bound)
    )


@pytest.mark.parametrize(
    "mutation",
    [
        "no_controls",
        "no_change",
        "failed_mute",
        "wrong_restore",
        "stopped",
        "nonfinite",
        "different_launch",
        "different_process",
        "different_executable",
        "different_bundle",
        "duplicate",
        "no_preview",
        "foreign_window",
        "missing_capture",
    ],
)
def test_qt_volume_gate_requires_owned_measurements(mutation):
    data = telemetry_fixture(candidate())
    journey = data["packaged_e2e"]
    events = journey["driver_trace"]["events"]
    event = next(row for row in events if row["event"] == "player_features_observed")
    readback = event["volume_controls"]
    if mutation == "no_controls":
        del event["volume_controls"]
    elif mutation == "no_change":
        readback["levels"] = [0.8, 0.8, 0, 0.8]
    elif mutation == "failed_mute":
        readback["levels"][2] = 0.1
    elif mutation == "wrong_restore":
        readback["levels"][3] = 0.8
    elif mutation == "stopped":
        readback["playback_ms"] = [800, 800]
    elif mutation == "nonfinite":
        readback["playback_ms"][1] = float("inf")
    elif mutation == "duplicate":
        events.append(deepcopy(event))
    elif mutation == "no_preview":
        journey["launches"][1]["attestation"]["telemetry_preview"] = False
    elif mutation == "foreign_window":
        event["window_owner_pid"] += 1
    elif mutation == "missing_capture":
        del event["screenshot_sha256"]
    else:
        key = {
            "different_launch": "launch_id",
            "different_process": "pid",
            "different_executable": "executable_sha256",
            "different_bundle": "bundle_tree_sha256",
        }[mutation]
        event[key] = "different"
    assert any("Signed Qt playback must show" in e for e in validate_journey(data))


def test_qt_volume_cannot_qualify_against_changed_provider_source(
    tmp_path, monkeypatch
):
    from quality_harness import telemetry_release as module

    bound = editorial_candidate(tmp_path, monkeypatch, "none", [])
    data = telemetry_fixture(bound)
    overlay = tmp_path / module.QT_VOLUME_SOURCE_FILES[-1]
    overlay.write_text("import QtQuick\nItem {}\n")
    errors = module.validate_journey(data, candidate=bound)
    assert any("Invalid Qt volume qualification" in e for e in errors)
    assert any("volume_applied" in e for e in errors)


@pytest.mark.parametrize(
    "mutation,theme_covered,conversion_covered",
    [
        ("none", True, True),
        ("new_runtime_producer", False, False),
        ("different_source", False, False),
        ("another_window", False, True),
        ("unverified_recording", False, False),
        ("theme_outside_recording", False, True),
        ("two_starts_one_attempt", True, False),
        ("other_platform", True, False),
        ("old_version", True, False),
        ("download_instead_of_conversion", True, False),
        ("missing_stop", True, False),
        ("reused_attempt", True, False),
        ("reversed_terminal", True, False),
    ],
)
def test_qt_theme_and_conversion_require_current_signed_behavior(
    monkeypatch, mutation, theme_covered, conversion_covered
):
    import uuid

    from quality_harness import telemetry_release as module

    c = candidate()
    c["candidate_version"] = "0.2.2"
    data = telemetry_fixture(c, "windows")
    journey = data["packaged_e2e"]
    trace = {r["event"]: r for r in journey["driver_trace"]["events"]}
    reference = trace["player_features_observed"]
    times = {
        "original_playback_observed": 0,
        "local_conversion_observed": 4,
        "queue_removal_and_skip_observed": 5,
        "local_conversion_failure_stop_observed": 12,
        "missing_media_recovery_observed": 14,
        "announcement_guidance_appearance_observed": 16,
    }

    def stamp(second):
        return f"2026-01-01T12:00:{second:02d}Z"

    for name, second in times.items():
        trace[name].update(reference, event=name, observed_at=stamp(second))
    events = []
    for start, terminal in [(1, "completed"), (6, "failed"), (9, "stopped")]:
        attempt = str(uuid.uuid4())
        for when, name in ((start, "started"), (start + 1, terminal)):
            events.append(
                {
                    "event_name": "local_conversion_" + name,
                    "occurred_at": stamp(when),
                    "attempt_id": attempt,
                    "run_kind": "local_audio_video",
                    "output_type": "mp4",
                }
            )
    events.append(
        {
            "event_name": "feature_used",
            "feature": "appearance",
            "action": "changed",
            "dimensions": '{"theme":"jade"}',
            "occurred_at": stamp(15),
        }
    )
    for row in events:
        row.update(platform="windows", app_version="0.2.2", schema_version=2)
    data["snapshots"]["events_complete"]["events"] = events
    manifest = c["source"]["manifest"]
    monkeypatch.setattr(
        module, "REVIEWED_QT_RUNTIME_DIGESTS", {module._qt_runtime_digest(manifest)}
    )

    if mutation == "new_runtime_producer":
        manifest["files"]["yt_downloader/new_producer.py"] = {
            "kind": "file",
            "sha256": "0" * 64,
        }
    elif mutation == "different_source":
        journey["candidate_binding"]["source_manifest_sha256"] = "1" * 64
    elif mutation == "another_window":
        trace["announcement_guidance_appearance_observed"]["window_owner_pid"] += 1
    elif mutation == "unverified_recording":
        journey["artifact_integrity"]["verified"] = False
    elif mutation == "theme_outside_recording":
        events[-1]["occurred_at"] = stamp(13)
    elif mutation == "two_starts_one_attempt":
        events.insert(0, deepcopy(events[0]))
    elif mutation == "other_platform":
        events[1]["platform"] = "macos"
    elif mutation == "old_version":
        events[1]["app_version"] = "0.2.1"
    elif mutation == "download_instead_of_conversion":
        events[1]["run_kind"] = "youtube"
    elif mutation == "missing_stop":
        events.pop(5)
    elif mutation == "reused_attempt":
        for row in events[2:4]:
            row["attempt_id"] = events[0]["attempt_id"]
    elif mutation == "reversed_terminal":
        events[0], events[1] = events[1], events[0]
    required = (
        module.QT_THEME_TRANSITIONS
        | module.QT_CONVERSION_OPERATIONS
        | {("player", "fullscreen")}
    )
    errors = []
    module._qualify_reviewed_qt_actions(data, c, required, errors)
    assert not errors
    assert required.isdisjoint(module.QT_THEME_TRANSITIONS) == theme_covered
    assert required.isdisjoint(module.QT_CONVERSION_OPERATIONS) == conversion_covered
    assert ("player", "fullscreen") in required


@pytest.mark.parametrize(
    "mutation,expected",
    [
        ({}, True),
        ({"artwork_state": "decoded_awaiting_render"}, ValueError),
        ({"artwork_state": "mixed", "artwork_unavailable_bucket": "1"}, False),
        ({"artwork_expected_bucket": "0", "artwork_displayed_bucket": "0"}, False),
        ({"artwork_displayed_bucket": "1"}, False),
        ({"presentation_visibility": "hidden"}, False),
        ({"presentation_surface": "watch"}, False),
        ({"operation_id": "112a007b-4681-5856-86e7-2a1959b39fff"}, False),
        ({"operation_step": "1"}, False),
        ({"build_revision": "a" * 40}, False),
    ],
)
def test_artwork_requires_a_visible_painted_scene_in_one_operation(mutation, expected):
    import json

    from quality_harness.telemetry_release import _qt_painted_artwork

    revision = "b" * 40
    rows = []
    for step, action in enumerate(("observed", "settled"), start=1):
        dims = dict(
            diagnostic_context("presentation_operation", action),
            instrumentation="diagnostics_v1",
            build_revision=revision,
            operation_id="42fd28fb-dcdd-424c-bfd3-2c97d286b7f4",
            operation_step=str(step),
            presentation_surface="library",
            presentation_scene="current",
            presentation_visibility="visible",
        )
        if action == "settled":
            dims.update(mutation)
        rows.append(
            {
                "event_name": "feature_used",
                "feature": "presentation_operation",
                "action": action,
                "occurred_at": f"2026-01-01T12:00:0{step}Z",
                "dimensions": json.dumps(dims),
            }
        )
    if expected is ValueError:
        with pytest.raises(ValueError, match="pending presentation cannot be settled"):
            _qt_painted_artwork(rows, "library", revision)
    else:
        assert _qt_painted_artwork(rows, "library", revision) is expected


@pytest.mark.parametrize(
    "feature,action,old_version,in_baseline,platform,when,counts",
    [
        ("watch", "hero_played", True, False, "macos", "12:01", False),
        ("watch", "hero_played", False, False, "macos", "12:01", True),
        ("watch", "hero_played", False, False, "windows", "12:01", False),
        ("updater_operation", "handoff", True, False, "macos", "12:01", True),
        ("updater_operation", "handoff", True, True, "macos", "12:01", False),
        ("updater_operation", "handoff", True, False, "macos", "11:59", False),
        ("updater_operation", "handoff", True, False, "macos", "12:03", False),
    ],
)
def test_upgrade_only_proves_current_features_or_its_own_updater(
    feature, action, old_version, in_baseline, platform, when, counts
):
    data = telemetry_fixture(candidate())
    data["update"]["before"]["read_at"] = "2026-09-10T12:00:00Z"
    transition = next(
        e
        for e in data["update"]["after"]["events"]
        if e["event_name"] == "client_update"
    )
    transition["occurred_at"] = "2026-09-10T12:02:00Z"
    target = (feature, action)
    for checkpoint in ("events_complete", "denied", "disabled"):
        row = next(
            r
            for r in data["snapshots"][checkpoint]["events"]
            if (r.get("feature"), r.get("action")) == target
        )
        released_row = dict(row)
        row.update(feature="watch", action="opened", dimensions="{}")
    released_row.update(
        app_version="0.2.1" if old_version else "0.2.2",
        platform=platform,
        occurred_at=f"2026-09-10T{when}:00Z",
        event_id="10ee5135-d902-4bb0-a5eb-e2d9c9cd1234",
    )
    data["update"]["after"]["events"].append(released_row)
    if in_baseline:
        data["update"]["before"]["events"].append(released_row)
    errors = validate_journey(data)
    assert (not any(repr(target) in error for error in errors)) == counts


def test_bound_source_can_read_verified_earlier_git_blob_after_checkout_changes(
    monkeypatch,
):
    import hashlib
    import subprocess
    from pathlib import Path

    from quality_harness import telemetry_release as module

    name = "yt_downloader/qt_quick/main.py"
    path = module.SOURCE_ROOT / name
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=module.SOURCE_ROOT, text=True
    ).strip()
    expected = subprocess.check_output(
        ["git", "show", f"{commit}:{name}"], cwd=module.SOURCE_ROOT
    )
    manifest = {
        "files": {
            name: {"kind": "file", "sha256": hashlib.sha256(expected).hexdigest()}
        }
    }
    original = Path.read_bytes
    monkeypatch.setattr(
        Path, "read_bytes", lambda p: b"new checkout" if p == path else original(p)
    )
    assert (
        module._bound_source_files(manifest, [name], commit)[name].encode() == expected
    )
    for unknown in ("0" * 40, "main", None):
        with pytest.raises(ValueError, match="differs"):
            module._bound_source_files(manifest, [name], unknown)
    manifest["files"][name]["sha256"] = "f" * 64
    with pytest.raises(ValueError, match="differs"):
        module._bound_source_files(manifest, [name], commit)
