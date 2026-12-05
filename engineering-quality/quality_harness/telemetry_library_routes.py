"""Match retired Library and player actions to their current signed user journeys."""

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from yt_downloader.telemetry_features import (
    attempt_identifier,
    validate_dimensions,
    validate_operation_fields,
)

from .receipt_composition import read_bound
from .telemetry_native import reviewed_qt_methods, signed_capture, verified_native_cases

# These are the reviewed slots and renderers for the actual controls. A change
# requires another source review before a signed journey can cover an old name.
_MAIN = "34016ce0f85f40cf73e9e99b40794cda1f88fd6e94f415e5d5e336c44e9ed716"
_QT = "yt_downloader/qt_quick/"
_FOLDERS = "b72006f2909d61735fff2051a7735adcc33c05a279d58c165752bdc54d87b34b"


def _files_match(source, expected):
    files = source["manifest"]["files"]
    return all(
        files.get(path, {}).get("sha256") == digest for path, digest in expected.items()
    )


def reviewed_details(source, *, root=None):
    return _files_match(
        source,
        {
            _QT + "Main.qml": _MAIN,
            _QT
            + "PlayerScene.qml": "27d8d47d7a752a0669811077a7d840951b99cd41d98d10caa8537f278ec0be00",
            _QT
            + "WatchScene.qml": "3731fac3cee22372695e6fc46706ea4835f205553320679aaa414f5f369078f2",
            _QT
            + "LibraryDetail.qml": "65112534ec2c9a5fc6e86787809594f29c8506fdea3571d7dcc4e9007b607d1e",
        },
    ) and reviewed_qt_methods(
        source,
        (
            "_record_update_feature",
            "_saved_item_for_owner",
            "backLibrary",
            "detailsPlayerRelated",
            "openLibraryDetails",
            "openWatchDetails",
            "returnLibraryDetails",
            "select",
        ),
        "d5fffe204cf3f13d69e06aec8eeea21c5e115bfa1f48f540b390677ccbf77326",
        root=root,
    )


def reviewed_playback_handoff(source, *, root=None):
    return (
        "yt_downloader/archive_library_ui.py" not in source["manifest"]["files"]
        and reviewed_details(source, root=root)
        and _files_match(
            source,
            {
                "yt_downloader/playback_progress_binding.py": "9463f89ece9f68db549119e7ecf1171f8e1bf1a9697d658c06d76b08cb3aeda2"
            },
        )
        and reviewed_qt_methods(
            source,
            (
                "openLibraryItem",
                "closePlayback",
                "observePlayback",
                "playPlayerRelated",
                "_observe_playback_phase",
            ),
            "ec13fd0000a9634aef52c0584bd20181798f7e85d26472a080bc16af05d5eacb",
            root=root,
        )
    )


def reviewed_catalog(source, *, root=None):
    return _files_match(
        source,
        {
            _QT + "LibraryFolders.qml": _FOLDERS,
            _QT
            + "LibraryScene.qml": "d2931294b61fc28c3e04e7781c75edc51cc9805c8cb3e3ac983b1f780329d565",
            _QT
            + "library_window_model.py": "1c449871bd2421a837b765c5b7a6bbd23178bf7453a93ca06fa4b183ffa11ad2",
        },
    ) and reviewed_qt_methods(
        source,
        (
            "libraryScene",
            "libraryFolders",
            "loadMoreLibraryFolder",
            "navigateLibrary",
            "navigateLibraryFolders",
            "select",
        ),
        "49581676d1f2a512203787aaa6093323e8af6a75d1bfd08eea0949f26420d905",
        root=root,
    )


def reviewed_file_browser(source, *, root=None):
    return _files_match(
        source,
        {
            _QT + "LibraryFolders.qml": _FOLDERS,
            _QT
            + "LibraryFolderInspector.qml": "d28cfc84c3dc0c61ac60e79777d7dae6d4e3fa70a12c8c1c6b48f5537dfbda22",
            _QT
            + "RunDeck.qml": "084e6db5d287a34aafd043d85af2242aad1b01ea357ea7f8cdc6534543df5831",
            "yt_downloader/library_state.py": "6fd99e16e639bb4b706cb8849a00c3087693a03e76795ef9d0d5b668415524db",
        },
    ) and reviewed_qt_methods(
        source,
        (
            "_record_update_feature",
            "libraryFolderInspector",
            "openLibraryFolderComponent",
            "selectLibraryFolderComponent",
            "navigateLibraryFolders",
            "_build_run_deck",
        ),
        "2ab4089fbcc3c8af48845baaed8a28dee05cfadafa9475395a58d1189c3cb979",
        root=root,
    )


def reviewed_relink(source, *, root=None):
    return _files_match(
        source,
        {
            _QT + "Main.qml": _MAIN,
            _QT
            + "relink.py": "a3182e3454ae3cc7c3010b5f90415a8e3e680cb28629ce1094c9f57228b6b091",
            "yt_downloader/archive_relink.py": "295c232a5989f025cb3ccace3aaf81990dd32069a198f4436404110373ca2f55",
        },
    ) and reviewed_qt_methods(
        source,
        ("_pump", "beginRelink", "acceptRelink", "relinkInfo", "cancelRelink"),
        "7d42273e27df89ba5898acfe3e478372413e86d91fcd51e609e5c37a8aca0b70",
        root=root,
    )


def reviewed_duplicate(source, *, root=None):
    return (
        _files_match(
            source,
            {
                "yt_downloader/run_identity.py": "8efd879880646b74f7eb7938299f3efb93bed095ec524b52e7f93263138681e7",
                "yt_downloader/library_diagnostics.py": "d9493a36353c316db2c0baf8828569a624ae671aa22cafeac8e20aeec3d2ab1a",
            },
        )
        and reviewed_qt_methods(
            source,
            ("submit", "_submit", "_record"),
            "bd47fc5233ff50ce5649ce818ce3c5a649bc24d7b857b27188750bc70661f9ca",
            root=root,
        )
        and reviewed_qt_methods(
            source,
            ("start", "start_job", "_check_download_admission"),
            "e993bc5d15d5172ad2e30665c51af8096f54c226ec6878ed55c0c863dc75c6f9",
            root=root,
            runtime=True,
        )
    )


def reviewed_annotation(source, *, root=None):
    return (
        _files_match(
            source,
            {
                _QT + "Main.qml": _MAIN,
                "yt_downloader/library_annotations.py": "4cbb3cab251f31e6070ee2045ac73bb5c903f1da9e8c2ffa45029b210996d778",
                "yt_downloader/library_media_recovery.py": "2308b3bd7fdd36c903c4844191c67ea12c875dcb66321bfe986ffbed90e20326",
            },
        )
        and reviewed_qt_methods(
            source,
            (
                "redownloadMissingTo",
                "_download_missing_issue",
                "openAnnotationOwner",
                "annotationValues",
                "_detail_annotation_owner",
            ),
            "c70915dfbae4f673e7b03eb76013376f335039ef164ec4b9e184d4435997883a",
            root=root,
        )
        and reviewed_qt_methods(
            source,
            ("_record_history",),
            "2a8c1af36ec97da447d058fa5e3177f0c29b85b748b1267624fc51178217d8bd",
            root=root,
            runtime=True,
        )
    )


def _times(record, *keys):
    return [datetime.fromisoformat(record[key]) for key in keys]


def _in_trial(native, start, end):
    begin, finish = _times(native, "started_at", "ended_at")
    return begin <= start < end <= finish


def _captures(directory, expected, measured):
    if len(set(expected.values())) != len(expected):
        return False
    for name, digest in expected.items():
        if measured.get(name) != digest:
            return False
        signed_capture(directory, name, digest)
    return True


def _details(directory, native, rows, frames):
    checks = native["player_content_checks"]
    route = checks.get("detail_navigation")
    if not route:
        return False
    start, related, back, current, finish = _times(
        route, "started_at", "related_at", "back_at", "current_at", "finished_at"
    )
    if not (
        _in_trial(native, start, finish) and start < related < back < current < finish
    ):
        return False
    # Feature usage is recorded once per session. The two later visits are
    # distinguished by the painted item titles and the return to the player.
    entered = {
        (r.get("feature"), r.get("action"))
        for r in rows
        if start <= datetime.fromisoformat(r["occurred_at"]) <= related
    }
    return (
        {("watch", "details"), ("player", "related_details")} <= entered
        and route["related_and_current_identities_confirmed"] is True
        and frames["back_shows_player"] is True
        and frames["detail_owners"]
        == {"related-details": 2, "related-current-owner": 1}
        and _captures(
            directory,
            {
                "related-details": checks["related_details"],
                "related-back": route["back_frame"],
                "related-current-owner": route["current_frame"],
            },
            frames["captures"],
        )
    )


def _playback_handoff(directory, native, rows, frames):
    """The Qt player retires one generation before the selected item starts."""
    checks = native["player_content_checks"]
    if not _details(directory, native, rows, frames) or not _captures(
        directory, {"related-playing": checks["related_selected"]}, frames["captures"]
    ):
        return False
    selected = datetime.fromisoformat(checks["detail_navigation"]["finished_at"])
    changes = []
    for row in sorted(rows, key=lambda r: datetime.fromisoformat(r["occurred_at"])):
        if row.get("feature") != "playback_operation":
            continue
        fields = validate_dimensions(json.loads(row["dimensions"]))
        validate_operation_fields("playback_operation", fields, row["action"])
        if fields.get("build_revision") != native["source"]:
            return False
        changes.append(
            (
                fields["operation_id"],
                row["action"],
                datetime.fromisoformat(row["occurred_at"]),
            )
        )
    requests = [(who, at) for who, action, at in changes if action == "requested"]
    if len(requests) != 2:
        return False
    (former, first), (current, second) = requests
    if former == current or not first < selected <= second:
        return False
    previous = [(action, at) for who, action, at in changes if who == former]
    next_phases = [
        action
        for who, action, _ in changes
        if who == current and action in {"requested", "ready", "started"}
    ]
    return (
        {who for who, _, _ in changes} == {former, current}
        and [action for action, _ in previous].count("closed") == 1
        and previous[-1][0] == "closed"
        and selected <= previous[-1][1] <= second
        and next_phases == ["requested", "ready", "started"]
    )


def _catalog(directory, native, rows, frames):
    browse = native["browse_pages"]
    scroll, page = browse["catalog_scroll"], browse["library"]
    initial, later = scroll["initial"], scroll["later"]
    for positions in (initial, later):
        if not positions or any(
            not re.fullmatch(r"0[1-9]|[1-4][0-9]|5[0-4]", item)
            or type(y) is not int
            or y <= 0
            for item, y in positions.items()
        ):
            return False
    shared = initial.keys() & later.keys()
    if (
        max(later) <= max(initial)
        or not (initial.keys() - later.keys())
        or (shared and not any(initial[i] - later[i] >= 20 for i in shared))
    ):
        return False
    start, end = _times(scroll, "started_at", "ended_at")
    if not _in_trial(native, start, end):
        return False
    events = sorted(
        (datetime.fromisoformat(r["occurred_at"]), r.get("feature"), r.get("action"))
        for r in rows
        if r["event_name"] == "feature_used"
    )
    opened = any(t <= start and (f, a) == ("library", "opened") for t, f, a in events)
    pagination = [
        a
        for t, f, a in events
        if t >= end and f == "archive" and a in {"folders", "all_media", "scene_paged"}
    ]
    titles = frames["visible_titles"]
    before, after = (
        set(titles["library-catalog-" + phase]) for phase in ("before", "after")
    )
    first, last = (
        titles["library-" + phase + "-page"] for phase in ("first", "second")
    )
    return (
        opened
        and pagination == ["folders", "all_media", "scene_paged"]
        and bool(before & initial.keys())
        and bool((after - before) & later.keys())
        and page["last_visible"] == 54
        and "QA page 54" in page["new_items"]
        and set(page["initial_items"]).isdisjoint(page["new_items"])
        and bool(first)
        and all(1 <= int(i) <= 48 for i in first)
        and any(48 < int(i) <= 54 for i in last)
        and _captures(
            directory,
            {
                "library-catalog-before": scroll["first"],
                "library-catalog-after": scroll["second"],
                "library-first-page": page["first"],
                "library-second-page": page["second"],
            },
            frames["captures"],
        )
    )


def _file_browser(directory, native, rows, frames):
    route = native["browse_pages"].get("file_and_recovery_views")
    if not route or not frames.get("routes"):
        return False
    start, selected, opened, issues, end = _times(
        route,
        "started_at",
        "file_selected_at",
        "file_opened_at",
        "issues_at",
        "finished_at",
    )
    if not (_in_trial(native, start, end) and start < selected < opened < issues < end):
        return False
    for action, first, last in (
        ("inspector_opened", selected, opened),
        ("issues", opened, issues),
    ):
        # The receiver stores milliseconds. Both actions happen inside the signed visit.
        first = first.replace(microsecond=first.microsecond // 1000 * 1000)
        if not any(
            r["event_name"] == "feature_used"
            and r.get("feature") == "archive"
            and r.get("action") == action
            and first <= datetime.fromisoformat(r["occurred_at"]) <= last
            for r in rows
        ):
            return False
    return (
        route["file_and_history_preserved"] is True
        and route["completed_files_excluded_from_issues"] is True
        and route["completed_entry_visible_in_forge"] is True
        and route["file_hash"]
        == hashlib.sha256(b"VODForge QA file details\n").hexdigest()
        and _captures(
            directory,
            {
                "local-file-list": route["list_frame"],
                "local-file-inspector": route["inspector_frame"],
                "library-recovery-list": route["issues_frame"],
                "forge-run-list": route["deck_frame"],
            },
            frames["routes"],
        )
    )


def _relink_conflicts(directory, native, rows, frames):
    checks = native["relink_checks"]
    if not frames.get("captures") or not checks.get(
        "committed_selected_location_for_same_media"
    ):
        return False
    operations = set()
    for case in ("history_changed", "destination_changed"):
        changed = checks.get(case, {})
        if not changed.get("started_at"):
            return False
        start, end = _times(changed, "started_at", "ended_at")
        if not _in_trial(native, start, end):
            return False
        events = sorted(
            (
                r
                for r in rows
                if r["event_name"] == "feature_used"
                and r.get("feature") == "archive_relink_operation"
                and start <= datetime.fromisoformat(r["occurred_at"]) <= end
            ),
            key=lambda r: int(json.loads(r["dimensions"])["operation_step"]),
        )
        if [r["action"] for r in events] != [
            "requested",
            "verified",
            "commit_requested",
            "failed",
        ]:
            return False
        dimensions = [json.loads(r["dimensions"]) for r in events]
        ids = {d["operation_id"] for d in dimensions}
        if (
            len(ids) != 1
            or operations & ids
            or [int(d["operation_step"]) for d in dimensions] != [1, 2, 3, 4]
            or any(d["build_revision"] != native["source"] for d in dimensions)
            or json.loads(events[-1]["failure_detail"]).get("stage") != "commit"
            or changed["initial"] == changed["external_edit_preserved"]
            or not all(
                re.fullmatch("[a-f0-9]{64}", changed[key])
                for key in ("initial", "external_edit_preserved")
            )
            or not _captures(directory, {case: changed["refusal"]}, frames["captures"])
        ):
            return False
        operations.update(ids)
    return (
        checks["history_changed"]["initial"]
        == checks["missing_parent"]["history_sha256"]
        and checks["destination_changed"]["initial"]
        == checks["stopped_pending_update"]["media_sha256"]
    )


def _run_attempts(rows, event):
    return [r.get("attempt_id") for r in rows if r["event_name"] == event]


def _duplicate(directory, native, rows, frame):
    record = native["signed_run_menu"]
    duplicate = record["duplicate"]
    started = _run_attempts(rows, "run_started")
    completed = _run_attempts(rows, "run_completed")
    stopped = _run_attempts(rows, "run_stopped")
    attempt = attempt_identifier(native["install_id"], record["completed_run"])
    start, end = _times(duplicate, "started_at", "ended_at")
    if not (
        _in_trial(native, start, end)
        and completed == [attempt]
        and len(stopped) == 1
        and stopped[0] != attempt
        and sorted(started) == sorted([attempt, stopped[0]])
    ):
        return False
    active = [r for r in rows if r.get("attempt_id") == attempt]
    return (
        any(
            r["event_name"] == "run_started"
            and datetime.fromisoformat(r["occurred_at"]) <= start
            for r in active
        )
        and any(
            r["event_name"] == "run_completed"
            and end <= datetime.fromisoformat(r["occurred_at"])
            for r in active
        )
        and duplicate["run_id"] == record["completed_run"]
        and duplicate["same_execution"] is True
        and duplicate["waiting_jobs"] == duplicate["extra_source_requests"] == 0
        and record["cancelled_before_export"] is True
        and bool(re.fullmatch("[a-f0-9]{64}", record["export_sha256"]))
        and frame["image"] == "duplicate-refused"
        and frame["text_sha256"]
        == hashlib.sha256(b"already active or queued").hexdigest()
        and _captures(
            directory,
            {"duplicate-refused": record["duplicate-refused"]},
            {frame["image"]: frame["sha256"]},
        )
    )


def _annotation(directory, native, rows, frame):
    note = native["retained_annotation"]
    export = native["legacy_preset_recovery"]
    attempt = attempt_identifier(native["install_id"], note["replacement_run"])
    actions = {r.get("action") for r in rows if r.get("feature") == "missing_media"}
    return (
        note["original_run"] != note["replacement_run"]
        and _run_attempts(rows, "run_completed") == [attempt]
        and any(
            r["event_name"] == "run_completed" and r["output_type"] == "mp4"
            for r in rows
        )
        and {"offered", "accepted", "preset_migrated"} <= actions
        and note["visible_after_recovery"] is True
        and note["protected_from_atomic_replace"] is True
        and all(
            re.fullmatch("[a-f0-9]{64}", note[k])
            for k in ("ledger_sha256", "owner_sha256")
        )
        and export["one_replacement"] is True
        and export["streams"] == {"video": "h264", "audio": "aac"}
        and export["duration"] > 1
        and export["original_profile"] != export["recovered_profile"] == "Everyday"
        and frame["image"] == "retained-retry-note"
        and frame["text_sha256"] == note["note_sha256"]
        and bool(re.fullmatch("[a-f0-9]{64}", note["note_sha256"]))
        and _captures(
            directory,
            {"retained-retry-note": note["frame"]},
            {frame["image"]: frame["sha256"]},
        )
    )


# The preflight and the signed release decision must review the same controls.
LIBRARY_ROUTES = (
    (
        "player",
        "Retiring the previous playback selection",
        {("playback_operation", "cancelled")},
        reviewed_playback_handoff,
        _playback_handoff,
    ),
    (
        "player",
        "Player detail navigation",
        {("player", a) for a in ("detail_viewed", "details_opened", "details_closed")},
        reviewed_details,
        _details,
    ),
    (
        "catalog",
        "Library catalog scrolling",
        {("archive", "scene_scrolled")},
        reviewed_catalog,
        _catalog,
    ),
    (
        "duplicate",
        "Duplicate download refusal",
        {("library_action_operation", "duplicate_focused")},
        reviewed_duplicate,
        _duplicate,
    ),
    (
        "annotation",
        "Recovery note ownership",
        {("library_action_operation", "annotation_retained")},
        reviewed_annotation,
        _annotation,
    ),
    (
        "catalog",
        "Local file inspection and recovery views",
        {("archive", "file_opened"), ("archive", "activity")},
        reviewed_file_browser,
        _file_browser,
    ),
    (
        "relink",
        "Changed files during Library relinking",
        {("archive_relink_operation", "stale")},
        reviewed_relink,
        _relink_conflicts,
    ),
)


def signed_library_actions(data, candidate):
    proof = data.get("visual_evidence") or {}
    applicable = [
        (case, actions, inspect)
        for case, _, actions, review, inspect in LIBRARY_ROUTES
        if case in proof and "frames" in proof[case] and review(candidate["source"])
    ]
    if not applicable:
        return set()
    verified = verified_native_cases(
        data, candidate, proof, dict.fromkeys(case for case, _, _ in applicable)
    )
    if verified is None:
        return set()
    events, native, _ = verified
    qualified = set()
    for case, actions, inspect in applicable:
        record = native[case]
        start, end = _times(record, "started_at", "ended_at")
        rows = [
            r
            for r in events
            if start <= datetime.fromisoformat(r["occurred_at"]) <= end
        ]
        if any((r.get("feature"), r.get("action")) in actions for r in rows):
            raise ValueError("The signed Library trial emitted a retired action")
        frames = read_bound(proof[case]["frames"])
        if any(
            frames.get(k) != record[k]
            for k in ("source", "executable_sha256", "install_id")
        ):
            continue
        directory = Path(proof[case]["native"]["path"]).parent
        if inspect(directory, record, rows, frames):
            qualified.update(actions)
    return qualified
