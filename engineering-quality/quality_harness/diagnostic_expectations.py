"""Required diagnostic outcomes; transport success alone is insufficient."""

from __future__ import annotations

QT_PRESENTATION_CASES = (
    "qt_artwork_ready",
    "qt_control_fault",
    "qt_artwork_fault",
    "qt_surface_fault",
    "qt_resize",
)
QT_COVERAGE_FEATURES = {
    "qt_file_navigation": "archive",
    "qt_file_move_recovery": "library_file_operation",
    "qt_metadata_failure": "library_action_operation",
    "qt_player_resume": "playback_operation",
    "qt_player_resume_timeout": "playback_operation",
    "qt_update_choice": "updater_operation",
    "qt_update_failure": "updater_operation",
    "qt_player_native_error": "playback_operation",
    "qt_relink_identity_refusal": "archive_relink_operation",
    "qt_watch_queue_ordered": "watch_queue_operation",
    "qt_watch_queue_missing": "watch_queue_operation",
}


def _operation(events: list[dict], feature: str, actions: list[str]) -> list[dict]:
    rows = [event for event in events if event.get("feature") == feature]
    assert [row["action"] for row in rows] == actions
    ids = {row["dimensions"]["operation_id"] for row in rows}
    assert len(ids) == 1 and all(ids)
    assert [row["dimensions"]["operation_step"] for row in rows] == [
        str(index) for index in range(1, len(rows) + 1)
    ]
    return rows


def verify_scenario_events(case: str, events: list[dict]) -> None:
    if case == "qt_file_move_recovery":
        feature = QT_COVERAGE_FEATURES[case]
        rows = [e for e in events if e.get("feature") == feature]
        cancelled = _operation(rows[:2], feature, ["requested", "cancelled"])
        interrupted = _operation(
            rows[2:5], feature, ["requested", "started", "needs_attention"]
        )
        recovery = _operation(rows[5:], feature, ["started", "completed"])
        assert (
            len(
                {
                    group[0]["dimensions"]["operation_id"]
                    for group in (cancelled, interrupted, recovery)
                }
            )
            == 3
        )
        assert [r["dimensions"]["file_action"] for r in rows] == ["move"] * 5 + [
            "recovery"
        ] * 2
        assert [r["dimensions"]["stage"] for r in rows] == ["analysis"] * 3 + [
            "commit"
        ] * 4
        assert all(
            group[0]["dimensions"]["item_count"] == "1"
            for group in (cancelled, interrupted)
        )
        return
    if case in {"qt_update_choice", "qt_update_failure"}:
        actual = [e for e in events if e.get("feature") == "updater_operation"]
        assert [e["action"] for e in actual] == (
            ["check_started", "available", "shown", "deferred"]
            if case.endswith("choice")
            else ["check_started", "failed"]
        )
        assert len({e["dimensions"]["operation_id"] for e in actual}) == 1
        assert [e["dimensions"]["operation_step"] for e in actual] == [
            str(i + 1) for i in range(len(actual))
        ]
        assert actual[0]["dimensions"]["update_trigger"] == "automatic"
        if case.endswith("failure"):
            assert actual[-1]["failure_detail"]["reason"] == "network"
            assert actual[-1]["failure_detail"]["error_type"] == "TimeoutError"
        else:
            assert actual[-1]["dimensions"]["update_target"] == "0.2.3"
        return
    if case == "qt_player_native_error":
        actual = _operation(
            events, "playback_operation", ["requested", "failed", "closed"]
        )
        assert actual[1]["failure_detail"]["stage"] == "playback"
        assert actual[1]["dimensions"]["qt_media_error"] == "format"
        assert actual[1]["failure_detail"]["reason"] == "unsupported_format"
        return
    if case == "qt_file_navigation":
        actual = [e for e in events if e.get("feature") == "archive"]
        assert [e["action"] for e in actual] == [
            "folders",
            "folder_opened",
            "all_media",
            "issues",
        ]
        assert actual[-1]["dimensions"]["archive_mode"] == "issues"
        visits = [e for e in events if e.get("feature") == "navigation_operation"]
        assert [e["dimensions"]["navigation_action"] for e in visits] == [
            "folders",
            "folder_opened",
            "all_media",
            "issues",
        ]
        return
    if case == "qt_metadata_failure":
        actual = [e for e in events if e.get("feature") == "library_action_operation"]
        assert [e["action"] for e in actual] == ["requested", "admitted", "rejected"]
        assert len({e["dimensions"]["operation_id"] for e in actual}) == 1
        assert [e["dimensions"]["operation_step"] for e in actual] == ["1", "2", "3"]
        assert actual[-1]["failure_detail"]["failure_code"] == "timeout"
        assert actual[-1]["failure_detail"]["stage"] == "analysis"
        return
    if case in {"qt_player_resume", "qt_player_resume_timeout"}:
        actual = [e for e in events if e.get("feature") == "playback_operation"]
        actions = [e["action"] for e in actual]
        assert actions[:4] == ["requested", "ready", "started", "resume_requested"]
        expected = "resume_failed" if case.endswith("timeout") else "resume_completed"
        assert actions.count(expected) == actions.count("closed") == 1
        assert "completed" not in actions
        assert len({e["dimensions"]["operation_id"] for e in actual}) == 1
        assert [e["dimensions"]["operation_step"] for e in actual] == [
            str(i + 1) for i in range(len(actual))
        ]
        if case.endswith("timeout"):
            assert (
                next(e for e in actual if e["action"] == expected)["dimensions"][
                    "resume_reason"
                ]
                == "seek_timeout"
            )
        return
    if case == "qt_relink_identity_refusal":
        rows = _operation(events, "archive_relink_operation", ["requested", "failed"])
        assert rows[0]["dimensions"]["relink_mode"] == "file"
        failed = rows[-1]
        assert failed["failure_detail"]["reason"] == "invalid_input"
        assert all(
            failed["dimensions"].get(key) == value
            for key, value in {
                "archive_result": "unavailable",
                "identity_mismatch_count": "1",
                "verified_count": "0",
                "unresolved_count": "1",
                "item_count": "1",
                "collision_count": "0",
                "missing_count": "0",
                "unavailable_count": "0",
            }.items()
        )
        return
    if case in {"qt_watch_queue_ordered", "qt_watch_queue_missing"}:
        missing = case == "qt_watch_queue_missing"
        rows = _operation(
            events,
            "watch_queue_operation",
            ["requested", "started", "advanced", "failed" if missing else "completed"],
        )
        dims = [row["dimensions"] for row in rows]
        assert all(
            d["queue_kind"] == "playlist"
            and d["queue_order"] == "ordered"
            and d["item_count_bucket"] == "2_5"
            for d in dims
        )
        assert [d["queue_completed_bucket"] for d in dims] == [
            "0",
            "0",
            "1",
            "1" if missing else "2_5",
        ]
        assert [d["queue_position_bucket"] for d in dims] == ["1", "1", "2_5", "2_5"]
        if missing:
            assert dims[-1]["queue_failure_boundary"] == "resolve"
            assert dims[-1]["queue_failure_reason"] == "saved_output_missing"
            assert rows[-1]["failure_detail"]["reason"] == "filesystem"
        return
    if case in QT_PRESENTATION_CASES:
        qt_events = [
            event
            for event in events
            if event.get("feature") == "presentation_operation"
            and event["dimensions"].get("presentation_surface") == "library"
        ]
        assert qt_events, (case, "Qt scene produced no presentation events")
        assert any(
            event["action"] == "settled"
            and event["dimensions"]["artwork_state"] == "ready"
            for event in qt_events
        ), (case, "Qt artwork never settled visibly")
        if case.endswith("_fault"):
            role = case.removeprefix("qt_").removesuffix("_fault")
            faults = [
                (index, event)
                for index, event in enumerate(qt_events)
                if event["action"] == "fault"
                and event["dimensions"]["missing_image_role"] == role
            ]
            assert faults, (case, "Qt did not observe the actual image error")
            assert any(
                event["action"] == "recovered"
                and event["dimensions"]["operation_id"]
                == fault["dimensions"]["operation_id"]
                and int(event["dimensions"]["operation_step"])
                > int(fault["dimensions"]["operation_step"])
                for index, fault in faults
                for event in qt_events[index + 1 :]
            ), (case, "Qt image recovery lost operation identity")
        if case == "qt_resize":
            assert any(
                event["dimensions"]["presentation_trigger"] == "resize"
                for event in qt_events
            ), (case, "Qt resize transition was not observed")
        return
    raise ValueError(f"Unknown diagnostic scenario {case!r}")
