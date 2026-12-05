"""Regression tests for matching current signed journeys to former event names."""

import hashlib
import json
from uuid import UUID

import pytest
from PIL import Image
from quality_harness import telemetry_library_routes as routes
from quality_harness.diagnostic_fixtures import diagnostic_context

from yt_downloader.telemetry_features import attempt_identifier


def stamp(second):
    return f"2026-01-01T15:00:{second:02d}Z"


@pytest.mark.parametrize(
    "change", ["unchanged", "old_reopened", "late_old", "early_switch", "missing_start"]
)
def test_related_playback_retires_only_the_previous_owner(
    tmp_path, monkeypatch, change
):
    monkeypatch.setattr(routes, "_details", lambda *args: True)
    frame = tmp_path / "related-playing.png"
    Image.new("RGB", (360, 240)).save(frame)
    digest = hashlib.sha256(frame.read_bytes()).hexdigest()
    native = {
        "source": "a" * 40,
        "player_content_checks": {
            "related_selected": digest,
            "detail_navigation": {
                "finished_at": stamp(8 if change == "early_switch" else 4)
            },
        },
    }
    order = [
        (1, "requested"),
        (1, "ready"),
        (1, "started"),
        (1, "closed"),
        (2, "requested"),
        (2, "ready"),
        (2, "started"),
    ]
    if change == "old_reopened":
        order = [(1, action) for _, action in order]
    elif change == "late_old":
        order.append((1, "ready"))
    elif change == "missing_start":
        order.pop()
    rows = []
    for i, (owner, action) in enumerate(order, 1):
        detail = dict(
            diagnostic_context("playback_operation", action),
            build_revision=native["source"],
            instrumentation="diagnostics_v1",
            operation_id=str(UUID(int=owner, version=4)),
            operation_step=str(i if owner == 1 else i - 4),
        )
        rows.append(
            {
                "feature": "playback_operation",
                "action": action,
                "dimensions": json.dumps(detail),
                "occurred_at": stamp(i),
            }
        )
    assert routes._playback_handoff(
        tmp_path, native, rows, {"captures": {"related-playing": digest}}
    ) is (change == "unchanged")


def feature(name, action, second):
    return {
        "event_name": "feature_used",
        "feature": name,
        "action": action,
        "occurred_at": stamp(second),
    }


def test_file_inspection_recovery_and_run_deck_require_their_own_views(
    tmp_path, captures
):
    names = (
        "local-file-list",
        "local-file-inspector",
        "library-recovery-list",
        "forge-run-list",
    )
    images = captures(*names)
    visit = {
        "started_at": stamp(1),
        "file_selected_at": stamp(2),
        "file_opened_at": stamp(4),
        "issues_at": stamp(7),
        "finished_at": stamp(8),
        "file_and_history_preserved": True,
        "completed_files_excluded_from_issues": True,
        "completed_entry_visible_in_forge": True,
        "file_hash": hashlib.sha256(b"VODForge QA file details\n").hexdigest(),
        **dict(
            zip(
                ("list_frame", "inspector_frame", "issues_frame", "deck_frame"),
                images.values(),
                strict=True,
            )
        ),
    }
    native = {
        "started_at": stamp(0),
        "ended_at": stamp(9),
        "browse_pages": {"file_and_recovery_views": visit},
    }
    rows = [feature("archive", "inspector_opened", 3), feature("archive", "issues", 6)]
    frames = {"routes": images}
    assert routes._file_browser(tmp_path, native, rows, frames)
    assert not routes._file_browser(tmp_path, native, rows, {})
    assert not routes._file_browser(
        tmp_path, native, [feature("archive", "inspector_opened", 1), rows[1]], frames
    )
    assert not routes._file_browser(
        tmp_path,
        native,
        rows,
        {"routes": dict(images, **{"forge-run-list": images[names[0]]})},
    )
    visit["completed_files_excluded_from_issues"] = False
    assert not routes._file_browser(tmp_path, native, rows, frames)


def test_relink_conflicts_need_two_distinct_failed_commits_and_preserved_edits(
    tmp_path, captures
):
    images = captures("history_changed", "destination_changed")
    history, media = "3" * 64, "4" * 64
    checks = {
        "committed_selected_location_for_same_media": True,
        "missing_parent": {"history_sha256": history},
        "stopped_pending_update": {"media_sha256": media},
    }
    rows = []
    source = "c" * 40
    for index, (case, original) in enumerate(
        (("history_changed", history), ("destination_changed", media))
    ):
        start = 1 + index * 10
        checks[case] = {
            "initial": original,
            "external_edit_preserved": "5" * 64,
            "started_at": stamp(start),
            "ended_at": stamp(start + 6),
            "refusal": images[case],
        }
        for step, action in enumerate(
            ("requested", "verified", "commit_requested", "failed"), 1
        ):
            row = feature("archive_relink_operation", action, start + step)
            row["dimensions"] = json.dumps(
                {
                    "operation_id": f"qa-{index}",
                    "operation_step": str(step),
                    "build_revision": source,
                }
            )
            row["failure_detail"] = json.dumps(
                {"stage": "commit"} if action == "failed" else {}
            )
            rows.append(row)
    native = {
        "source": source,
        "started_at": stamp(0),
        "ended_at": stamp(20),
        "relink_checks": checks,
    }
    frames = {"captures": images}
    assert routes._relink_conflicts(tmp_path, native, list(reversed(rows)), frames)
    assert not routes._relink_conflicts(tmp_path, native, rows[:-1], frames)
    rows[-1]["failure_detail"] = json.dumps({"stage": "validation"})
    assert not routes._relink_conflicts(tmp_path, native, rows, frames)
    rows[-1]["failure_detail"] = json.dumps({"stage": "commit"})
    for row in rows[4:]:
        value = json.loads(row["dimensions"])
        row["dimensions"] = json.dumps({**value, "operation_id": "qa-0"})
    assert not routes._relink_conflicts(tmp_path, native, rows, frames)


@pytest.fixture
def captures(tmp_path):
    def draw(*names):
        images = {}
        for index, name in enumerate(names):
            path = tmp_path / (name + ".png")
            Image.new("RGB", (320, 200), (20, 40, 1 + index)).save(path)
            images[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        return images

    return draw


def test_details_need_the_related_and_original_items_in_the_right_order(
    tmp_path, captures
):
    images = captures("related-details", "related-back", "related-current-owner")
    transitions = dict(
        zip(
            ("started_at", "related_at", "back_at", "current_at", "finished_at"),
            map(stamp, (1, 3, 4, 5, 6)),
            strict=True,
        )
    )
    route = dict(
        transitions,
        related_and_current_identities_confirmed=True,
        back_frame=images["related-back"],
        current_frame=images["related-current-owner"],
    )
    native = {
        "started_at": stamp(0),
        "ended_at": stamp(8),
        "player_content_checks": {
            "detail_navigation": route,
            "related_details": images["related-details"],
        },
    }
    frames = {
        "captures": images,
        "detail_owners": {"related-details": 2, "related-current-owner": 1},
        "back_shows_player": True,
    }
    rows = [feature("watch", "details", 2), feature("player", "related_details", 2)]
    assert routes._details(tmp_path, native, rows, frames)
    assert not routes._details(tmp_path, native, rows[:-1], frames)
    assert not routes._details(
        tmp_path, native, rows[:-1] + [feature("player", "related_details", 4)], frames
    )
    assert not routes._details(
        tmp_path, native, rows, dict(frames, back_shows_player=False)
    )
    assert not routes._details(
        tmp_path,
        native,
        rows,
        dict(frames, detail_owners={"related-details": 1, "related-current-owner": 1}),
    )
    route["back_at"] = stamp(6)
    assert not routes._details(tmp_path, native, rows, frames)


def test_catalog_needs_painted_scroll_and_a_separate_incremental_page(
    tmp_path, captures
):
    images = captures(
        "library-catalog-before",
        "library-catalog-after",
        "library-first-page",
        "library-second-page",
    )
    scroll = {
        "initial": {"01": 120, "02": 220},
        "later": {"02": 100, "03": 180},
        "started_at": stamp(2),
        "ended_at": stamp(4),
        "first": images["library-catalog-before"],
        "second": images["library-catalog-after"],
    }
    page = {
        "first": images["library-first-page"],
        "second": images["library-second-page"],
        "last_visible": 54,
        "initial_items": ["QA page 01"],
        "new_items": ["QA page 54"],
    }
    native = {
        "started_at": stamp(0),
        "ended_at": stamp(9),
        "browse_pages": {"catalog_scroll": scroll, "library": page},
    }
    titles = dict(
        zip(images, (["01", "02"], ["03"], ["01", "02"], ["53", "54"]), strict=True)
    )
    frame = {"captures": images, "visible_titles": titles}
    rows = [
        feature("library", "opened", 1),
        feature("archive", "folders", 5),
        feature("archive", "all_media", 6),
        feature("archive", "scene_paged", 7),
    ]
    assert routes._catalog(tmp_path, native, rows, frame)
    assert not routes._catalog(tmp_path, native, rows[:-1], frame)
    assert not routes._catalog(
        tmp_path,
        native,
        [*rows[:2], feature("archive", "all_media", 3), rows[3]],
        frame,
    )
    assert not routes._catalog(
        tmp_path,
        native,
        rows,
        dict(frame, visible_titles={**titles, "library-catalog-after": ["01"]}),
    )
    assert not routes._catalog(
        tmp_path,
        native,
        rows,
        dict(frame, visible_titles={**titles, "library-second-page": ["48"]}),
    )
    scroll["later"]["02"] = 215
    assert not routes._catalog(tmp_path, native, rows, frame)


def test_duplicate_refusal_belongs_to_one_active_run(tmp_path, captures):
    images = captures("duplicate-refused")
    install = "00000000-0000-4000-b000-000000000001"
    attempt = attempt_identifier(install, "completed")
    stopped = attempt_identifier(install, "stopped")

    def event(name, ident, second):
        return {"event_name": name, "attempt_id": ident, "occurred_at": stamp(second)}

    rows = [
        event("run_started", stopped, 1),
        event("run_stopped", stopped, 2),
        event("run_started", attempt, 3),
        event("run_completed", attempt, 8),
    ]
    duplicate = {
        "run_id": "completed",
        "same_execution": True,
        "extra_source_requests": 0,
        "waiting_jobs": 0,
        "started_at": stamp(4),
        "ended_at": stamp(6),
    }
    native = {
        "started_at": stamp(0),
        "ended_at": stamp(9),
        "install_id": install,
        "signed_run_menu": {
            **images,
            "completed_run": "completed",
            "cancelled_before_export": True,
            "export_sha256": "a" * 64,
            "duplicate": duplicate,
        },
    }
    frame = {
        "image": "duplicate-refused",
        "sha256": images["duplicate-refused"],
        "text_sha256": hashlib.sha256(b"already active or queued").hexdigest(),
    }
    assert routes._duplicate(tmp_path, native, rows, frame)
    assert not routes._duplicate(tmp_path, native, rows[:-1], frame)
    assert not routes._duplicate(tmp_path, native, rows + [rows[2]], frame)
    assert not routes._duplicate(
        tmp_path, native, [*rows[:3], event("run_completed", attempt, 5)], frame
    )
    duplicate["extra_source_requests"] = 1
    assert not routes._duplicate(tmp_path, native, rows, frame)


def test_recovery_retains_the_displayed_note_and_one_completed_replacement(
    tmp_path, captures
):
    images = captures("retained-retry-note")
    install = "00000000-0000-4000-b000-000000000001"
    note = {
        "original_run": "previous",
        "replacement_run": "replacement",
        "ledger_sha256": "a" * 64,
        "owner_sha256": "b" * 64,
        "note_sha256": "c" * 64,
        "frame": images["retained-retry-note"],
        "visible_after_recovery": True,
        "protected_from_atomic_replace": True,
    }
    native = {
        "install_id": install,
        "retained_annotation": note,
        "legacy_preset_recovery": {
            "one_replacement": True,
            "streams": {"video": "h264", "audio": "aac"},
            "duration": 6,
            "original_profile": "Strict Compliance",
            "recovered_profile": "Everyday",
        },
    }
    frame = {
        "image": "retained-retry-note",
        "sha256": note["frame"],
        "text_sha256": note["note_sha256"],
    }
    completed = {
        "event_name": "run_completed",
        "output_type": "mp4",
        "attempt_id": attempt_identifier(install, "replacement"),
    }
    rows = [
        feature("missing_media", action, sec)
        for sec, action in enumerate(("offered", "preset_migrated", "accepted"))
    ] + [completed]
    assert routes._annotation(tmp_path, native, rows, frame)
    assert not routes._annotation(tmp_path, native, rows + [completed], frame)
    assert not routes._annotation(
        tmp_path,
        native,
        [
            *rows[:-1],
            dict(completed, attempt_id=attempt_identifier(install, "previous")),
        ],
        frame,
    )
    assert not routes._annotation(
        tmp_path, native, rows, dict(frame, text_sha256="d" * 64)
    )
    note["protected_from_atomic_replace"] = False
    assert not routes._annotation(tmp_path, native, rows, frame)
