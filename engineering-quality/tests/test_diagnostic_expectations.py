import pytest
from quality_harness.diagnostic_expectations import verify_scenario_events


def test_visual_fault_requires_recovery_in_order_on_the_same_operation():
    def event(action, step, **dimensions):
        return {
            "feature": "presentation_operation",
            "action": action,
            "dimensions": {
                "presentation_surface": "library",
                "artwork_state": "ready",
                "missing_image_role": "none",
                "operation_id": "scene",
                "operation_step": str(step),
                **dimensions,
            },
        }

    settled = event("settled", 2)
    fault = event("fault", 3, missing_image_role="control")
    recovered = event("recovered", 4)
    verify_scenario_events("qt_control_fault", [settled, fault, recovered])
    for rows in (
        [settled],
        [settled, recovered, fault],
        [settled, fault, event("recovered", 2)],
        [settled, fault, event("recovered", 4, operation_id="other")],
    ):
        with pytest.raises(AssertionError):
            verify_scenario_events("qt_control_fault", rows)
    with pytest.raises(ValueError):
        verify_scenario_events("qt_unknown", [settled])


@pytest.mark.parametrize(
    "mutation", ["missing_failure", "wrong_error", "wrong_operation", "wrong_step"]
)
def test_native_error_requires_one_correlated_failure_and_close(mutation):
    import copy

    events = [
        {
            "feature": "playback_operation",
            "action": action,
            "dimensions": {"operation_id": "player", "operation_step": str(index)},
        }
        for index, action in enumerate(["requested", "failed", "closed"], start=1)
    ]
    events[1]["dimensions"]["qt_media_error"] = "format"
    events[1]["failure_detail"] = {"stage": "playback", "reason": "unsupported_format"}
    verify_scenario_events("qt_player_native_error", events)
    wrong = copy.deepcopy(events)
    if mutation == "missing_failure":
        wrong.pop(1)
    elif mutation == "wrong_error":
        wrong[1]["dimensions"]["qt_media_error"] = "network"
    elif mutation == "wrong_operation":
        wrong[1]["dimensions"]["operation_id"] = "other"
    else:
        wrong[1]["dimensions"]["operation_step"] = "4"
    with pytest.raises(AssertionError):
        verify_scenario_events("qt_player_native_error", wrong)


@pytest.mark.parametrize(
    "mutation",
    ["missing_count", "wrong_count", "wrong_operation", "wrong_step", "wrong_outcome"],
)
def test_relink_evidence_requires_an_attributable_identity_refusal(mutation):
    import copy

    dimensions = {
        "operation_id": "captured-relink",
        "archive_result": "unavailable",
        "item_count": "1",
        "relink_mode": "file",
        "identity_mismatch_count": "1",
        "verified_count": "0",
        "unresolved_count": "1",
        "collision_count": "0",
        "missing_count": "0",
        "unavailable_count": "0",
    }
    events = [
        {
            "feature": "archive_relink_operation",
            "action": action,
            "dimensions": {**dimensions, "operation_step": str(i + 1)},
        }
        for i, action in enumerate(["requested", "failed"])
    ]
    events[1]["failure_detail"] = {"reason": "invalid_input"}
    verify_scenario_events("qt_relink_identity_refusal", events)
    wrong = copy.deepcopy(events)
    if mutation == "missing_count":
        wrong[1]["dimensions"].pop("identity_mismatch_count")
    elif mutation == "wrong_count":
        wrong[1]["dimensions"]["identity_mismatch_count"] = "0"
    elif mutation == "wrong_operation":
        wrong[1]["dimensions"]["operation_id"] = "unrelated"
    elif mutation == "wrong_step":
        wrong[1]["dimensions"]["operation_step"] = "4"
    else:
        wrong[-1]["action"] = "committed"
    with pytest.raises((AssertionError, KeyError)):
        verify_scenario_events("qt_relink_identity_refusal", wrong)


@pytest.mark.parametrize(
    "mutation",
    ["missing_terminal", "wrong_order", "wrong_identity", "wrong_step", "wrong_size"],
)
def test_queue_readback_requires_complete_attributable_outcome(mutation):
    import copy

    dims = {
        "operation_id": "random-operation",
        "queue_kind": "playlist",
        "queue_order": "ordered",
        "item_count_bucket": "2_5",
        "queue_position_bucket": "2_5",
        "queue_completed_bucket": "2_5",
    }
    events = [
        {
            "feature": "watch_queue_operation",
            "action": action,
            "dimensions": {**dims, "operation_step": str(i + 1)},
        }
        for i, action in enumerate(["requested", "started", "advanced", "completed"])
    ]
    for row, position, complete in zip(
        events, ("1", "1", "2_5", "2_5"), ("0", "0", "1", "2_5"), strict=True
    ):
        row["dimensions"].update(
            queue_position_bucket=position, queue_completed_bucket=complete
        )
    verify_scenario_events("qt_watch_queue_ordered", events)
    wrong = copy.deepcopy(events)
    if mutation == "missing_terminal":
        wrong.pop()
    elif mutation == "wrong_order":
        wrong[-1]["dimensions"]["queue_order"] = "shuffle"
    elif mutation == "wrong_identity":
        wrong[-1]["dimensions"]["operation_id"] = "unrelated"
    elif mutation == "wrong_step":
        wrong[-1]["dimensions"]["operation_step"] = "9"
    else:
        wrong[-1]["dimensions"]["item_count_bucket"] = "1"
    with pytest.raises(AssertionError):
        verify_scenario_events("qt_watch_queue_ordered", wrong)


@pytest.mark.parametrize(
    "fault", ["missing_step", "false_success", "inherited_id", "wrong_stage"]
)
def test_file_move_recovery_rejects_incomplete_or_misattributed_evidence(fault):
    import json
    from pathlib import Path

    fixture = json.loads(
        Path(__file__).with_name("aggregate_diagnostic_fixtures.json").read_text()
    )
    events = [
        e for e in fixture["delivered"] if e.get("feature") == "library_file_operation"
    ]
    verify_scenario_events("qt_file_move_recovery", events)
    if fault == "missing_step":
        events.pop(1)
    elif fault == "false_success":
        events[4]["action"] = "completed"
    elif fault == "inherited_id":
        for event in events[5:]:
            event["dimensions"]["operation_id"] = events[2]["dimensions"][
                "operation_id"
            ]
    else:
        events[-1]["dimensions"]["stage"] = "analysis"
    with pytest.raises(AssertionError):
        verify_scenario_events("qt_file_move_recovery", events)
