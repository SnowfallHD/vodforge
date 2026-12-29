import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from PIL import Image
from quality_harness.diagnostic_fixtures import diagnostic_context
from quality_harness.telemetry_visual import (
    _artwork_frames,
    _artwork_operations,
    _player_actions,
    _resize_observed,
    _signed_control_recovery,
    _signed_timeline,
)
from test_telemetry_release import SAMPLE_DATABASE_ID

pytestmark = pytest.mark.usefixtures("sample_preview")


@pytest.mark.parametrize(
    "change",
    ["complete", "absent", "later", "other_id", "wrong_screen", "wrong_source"],
)
def test_resize_requires_one_matching_visible_scene_operation(change):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    end = start + timedelta(seconds=3)
    revision = "a" * 40
    rows = []
    for step, action in enumerate(("observed", "settled"), 1):
        context = dict(
            diagnostic_context("presentation_operation", action),
            build_revision=revision,
            instrumentation="diagnostics_v1",
            operation_id=str(UUID(int=1, version=4)),
            operation_step=str(step),
            presentation_trigger="resize",
            presentation_visibility="visible",
            presentation_surface="library",
        )
        when = start + timedelta(seconds=step)
        if step == 2:
            if change == "absent":
                break
            if change == "later":
                when = end + timedelta(seconds=1)
            if change == "other_id":
                context["operation_id"] = str(UUID(int=2, version=4))
            if change == "wrong_screen":
                context["presentation_surface"] = "watch"
            if change == "wrong_source":
                context["build_revision"] = "b" * 40
        rows.append(
            {
                "feature": "presentation_operation",
                "action": action,
                "occurred_at": when.isoformat(),
                "dimensions": json.dumps(context),
            }
        )
    assert _resize_observed(rows, "library", revision, start, end) is (
        change == "complete"
    )
    assert not _resize_observed(rows, "forge", revision, start, end)
    assert _resize_observed([], "activity", revision, start, end)


def test_artwork_qualification_requires_both_terminal_outcomes():
    feature, revision = "presentation_operation", "a" * 40
    rows = []
    for index, sequence in enumerate(
        [("fault", "recovered", "settled"), ("fault", "retired")], 1
    ):
        for step, action in enumerate(sequence, 1):
            detail = dict(
                diagnostic_context(feature, action),
                build_revision=revision,
                instrumentation="diagnostics_v1",
                operation_id=str(UUID(int=index, version=4)),
                operation_step=str(step),
                presentation_surface="library",
            )
            if action in {"fault", "retired"}:
                detail.update(
                    missing_image_bucket="1",
                    missing_image_role="artwork",
                    artwork_state="mixed",
                    artwork_unavailable_bucket="1",
                )
            rows.append(
                {
                    "feature": feature,
                    "action": action,
                    "dimensions": json.dumps(detail),
                    "occurred_at": f"2026-01-01T12:0{index}:0{step}Z",
                }
            )
    assert _artwork_operations(rows, "library", revision)
    assert not _artwork_operations(rows[:-1], "library", revision)
    assert not _artwork_operations(rows[3:], "library", revision)
    assert not _artwork_operations(rows, "watch", revision)
    assert not _artwork_operations(rows, "library", "b" * 40)
    with pytest.raises(ValueError, match="order"):
        _artwork_operations(rows + [rows[0]], "library", revision)


def test_artwork_qualification_checks_marker_pixels_in_each_frame(tmp_path):
    checks = {
        "file_sha256": "a" * 64,
        "unreadable_sha256": "b" * 64,
        "exited_with_asset_offline": True,
    }
    for phase in ("painted", "missing", "restored", "missing-again"):
        show = phase in {"painted", "restored"}
        image = Image.new("RGB", (400, 320))
        if show:
            image.paste((24, 232, 71), (100, 100, 130, 130))
            image.paste((240, 36, 186), (180, 100, 210, 130))
        path = tmp_path / f"Library-{phase}.png"
        image.save(path)
        checks[phase] = {
            "image": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "colors": [900, 900] if show else [0, 0],
        }
    assert _artwork_frames(tmp_path, "library", checks)
    checks["missing"]["colors"] = [900, 900]
    assert not _artwork_frames(tmp_path, "library", checks)
    checks["missing"]["colors"] = [0, 0]
    (tmp_path / "Library-restored.png").write_bytes(
        (tmp_path / "Library-missing.png").read_bytes()
    )
    with pytest.raises(ValueError, match="digest"):
        _artwork_frames(tmp_path, "library", checks)


def test_player_qualification_distinguishes_hover_from_caption_behavior(tmp_path):
    def frame(name, shade):
        path = tmp_path / (name + ".png")
        Image.new("RGB", (320, 200), (shade, 0, 0)).save(path)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    pointer = [
        {
            "position": p,
            "controls_visible": visible,
            "sha256": frame("overlay-" + p, idx),
        }
        for idx, (p, visible) in enumerate(
            [("inside", True), ("outside", False), ("returned", True)]
        )
    ]
    checks = {
        "pointer_visibility": pointer,
        "enabled_original_caption_while_framed": frame("captions-on", 40),
        "disabled_original_caption": frame("captions-off", 10),
        "caption_remained_enabled_after_crop_request": True,
    }
    native = {"player_content_checks": checks, "source": "a" * 40}
    rows = [
        {"feature": "player", "action": a, "occurred_at": f"2026-01-01T12:00:0{i}Z"}
        for i, a in enumerate(
            ("caption_fit_applied", "caption_fill_unavailable", "caption_fill_restored")
        )
    ]
    hover = {("player", "controls_shown"), ("player", "controls_hidden")}
    captions = {("player", "captions_selected")}
    assert not _player_actions(tmp_path, native, rows)
    for step, action in enumerate(("requested", "ready", "started"), 1):
        dims = {
            "build_revision": native["source"],
            "instrumentation": "diagnostics_v1",
            "operation_id": str(UUID(int=1, version=4)),
            "operation_step": str(step),
        }
        rows.append(
            {
                "feature": "playback_operation",
                "action": action,
                "dimensions": json.dumps(dims),
                "occurred_at": f"2026-01-01T11:59:0{step}Z",
            }
        )
    assert not _player_actions(tmp_path, native, rows[:-1])
    assert _player_actions(tmp_path, native, rows) == hover | captions
    assert _player_actions(tmp_path, native, rows[1:]) == hover
    pointer[1]["controls_visible"] = True
    assert _player_actions(tmp_path, native, rows) == captions
    checks["enabled_original_caption_while_framed"] = frame("captions-on", 10)
    assert not _player_actions(tmp_path, native, rows)


def test_control_failure_needs_guarded_crop_and_separate_native_recovery(tmp_path):
    def at(second):
        return f"2026-01-01T15:00:{second:02d}Z"

    def event(feature, action, second, **dimensions):
        return {
            "feature": feature,
            "action": action,
            "occurred_at": at(second),
            "dimensions": json.dumps({"build_revision": "a" * 40, **dimensions}),
        }

    image = tmp_path / "resume-failed.png"
    Image.new("RGB", (320, 200)).save(image)
    sha = hashlib.sha256(image.read_bytes()).hexdigest()
    identity = {
        "source": "a" * 40,
        "install_id": "test-install",
        "executable_sha256": "b" * 64,
    }
    frame = tmp_path / "frame.json"
    frame.write_text(
        json.dumps({**identity, "error_frame": sha, "message_visible": True})
    )
    proof = {
        "failed_playback": {
            "native": {"path": str(tmp_path / "native.json")},
            "frames": {
                "path": str(frame),
                "sha256": hashlib.sha256(frame.read_bytes()).hexdigest(),
            },
        }
    }
    crop = {"started_at": at(1), "ended_at": at(3)}
    fault = {
        "started_at": at(12),
        "restored_at": at(17),
        "ended_at": at(25),
        "error_frame_sha256": sha,
        "saved_before_and_after_failure": True,
        "saved_seconds": 10,
        "restored_media_sha256": "c" * 64,
        "elapsed_seconds": 1,
        "recovered_ms": 10200,
        "advanced_ms": 11300,
    }
    native = {
        "player": {
            "started_at": at(0),
            "ended_at": at(8),
            "player_content_checks": {
                "guarded_crop": crop,
                "chapter_seek_ms": [6000, 25000],
            },
        },
        "failed_playback": {
            **identity,
            "started_at": at(10),
            "ended_at": at(28),
            "playback_checks": {
                "failed_resume_retained_position": fault,
                "changed_duration_started_at_valid_position": {
                    "previous_sha256": "c" * 64
                },
            },
        },
    }
    error = event(
        "playback_operation", "failed", 14, operation_id="first", operation_step="2"
    )
    error["failure_detail"] = json.dumps({"stage": "playback"})
    rows = {
        "player": [
            event("player", "caption_fill_unavailable", 2),
            event("player", "chapter", 5),
        ],
        "failed_playback": [
            error,
            event(
                "playback_operation",
                "resume_failed",
                15,
                operation_id="first",
                operation_step="3",
                resume_reason="provider_failed",
            ),
            event(
                "playback_operation",
                "resume_completed",
                20,
                operation_id="second",
                operation_step="4",
            ),
        ],
    }
    assert _signed_control_recovery(proof, native, rows)
    assert not _signed_control_recovery(
        proof, native, dict(rows, player=rows["player"][:1])
    )
    rows["failed_playback"][-1]["dimensions"] = json.dumps(
        {"build_revision": "a" * 40, "operation_id": "first", "operation_step": "4"}
    )
    assert not _signed_control_recovery(proof, native, rows)
    rows["failed_playback"][-1]["dimensions"] = json.dumps(
        {"build_revision": "a" * 40, "operation_id": "second", "operation_step": "4"}
    )
    fault["advanced_ms"] = fault["recovered_ms"]
    assert not _signed_control_recovery(proof, native, rows)


def test_timeline_qualification_requires_a_click_and_both_rendered_states(tmp_path):
    def frame(name, color):
        path = tmp_path / (name + ".png")
        Image.new("RGB", (320, 200), color).save(path)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    source = {"source": "a" * 40, "executable_sha256": "b" * 64}
    observed = {}
    frames = {**source, "frames": {}}
    for name, color, x in (
        ("stable", (240, 60, 0), 120),
        ("changed", (30, 30, 30), 220),
    ):
        digest = frame(name + "-hover", color)
        observed[name] = {
            "same_media_hash": True,
            "input_mtime_changed": name == "changed",
            "paused_ms": 500,
            "after_ms": 500,
            "before": "d" * 64,
            "hover": digest,
            "point": [x, 160],
            "window": [0, 0, 320, 200],
            "hover_fraction": 0.3,
        }
        frames["frames"][name] = {
            "image_sha256": digest,
            "unavailable_label": name == "changed",
            "box": [x - 60, 40, x + 60, 82],
            "colored_fraction": float(name == "stable"),
        }

    def stamp(second):
        return f"2026-01-01T12:00:0{second}Z"

    clicked = {
        "started_at": stamp(2),
        "ended_at": stamp(4),
        "from_ms": 500,
        "to_ms": 25500,
        "duration_ms": 85000,
        "fraction": 0.3,
        "point": [120, 160],
        "paused": True,
        "frame": frame("timeline-seek", (20, 60, 20)),
    }
    native = dict(
        source,
        seek_preview=observed,
        seek_in_same_file=True,
        timeline_seek=clicked,
        started_at=stamp(0),
        ended_at=stamp(6),
    )
    events = [
        {"feature": "player", "action": action, "occurred_at": stamp(second)}
        for action, second in (
            ("hover_preview_shown", 1),
            ("seek", 3),
            ("hover_preview_unavailable", 5),
        )
    ]
    assert _signed_timeline(tmp_path, native, events, frames)
    for i in range(len(events)):
        assert not _signed_timeline(
            tmp_path, native, events[:i] + events[i + 1 :], frames
        )
    assert not _signed_timeline(
        tmp_path,
        native,
        [events[0], dict(events[1], occurred_at=stamp(5)), events[2]],
        frames,
    )
    for change in ({"to_ms": 500}, {"point": [130, 160]}, {"paused": False}):
        assert not _signed_timeline(
            tmp_path,
            dict(native, timeline_seek=dict(clicked, **change)),
            events,
            frames,
        )
    assert not _signed_timeline(
        tmp_path, dict(native, timeline_seek=None), events, frames
    )
    assert not _signed_timeline(
        tmp_path, native, events, dict(frames, executable_sha256="c" * 64)
    )
    frames["frames"]["changed"]["box"][0] -= 1
    assert not _signed_timeline(tmp_path, native, events, frames)
    frames["frames"]["changed"]["box"][0] += 1
    observed["stable"]["after_ms"] += 1100
    assert not _signed_timeline(tmp_path, native, events, frames)


@pytest.mark.parametrize(
    "change",
    [
        "none",
        "wrong_install",
        "changed_event",
        "duplicate",
        "private_value",
        "wrong_clipboard",
        "early",
    ],
)
def test_clipboard_requires_the_correct_native_value_and_a_fresh_empty_payload(
    tmp_path, monkeypatch, change
):
    import hashlib

    from quality_harness import telemetry_native
    from quality_harness.aggregate_observation import ref
    from quality_harness.telemetry_target import PREVIEW_WORKER

    def at(second):
        return f"2026-01-01T00:00:{second:02d}+00:00"

    def saved(name, value):
        p = tmp_path / name
        p.write_text(json.dumps(value), encoding="utf-8")
        return ref(p)

    labels = {
        "Copy tags to clipboard": ("library", "personal_tags_copied"),
        "Copy displayed note to clipboard": ("library", "personal_note_copied"),
        "Copy original description": ("library", "source_description_copied"),
        "Copy source tags": ("library", "source_tags_copied"),
        "Copy thumbnail URL": ("library", "thumbnail_url_copied"),
        "Copy media path": ("archive", "location_copied"),
        "Player source URL": ("library", "youtube_url_copied"),
    }
    expected = {
        label: hashlib.sha256(label.encode()).hexdigest()
        for label in [*labels, "Copy saved location"]
    }
    expected["Copy source URL"] = expected["Player source URL"]
    checks = {
        label: {"at": at(6), "matched_sha256": value}
        for label, value in expected.items()
    }
    checks.update(
        clipboard_after={"empty": True}, all_values_verified={"media_sha256": "a" * 64}
    )
    events = [
        {
            "event_id": str(i),
            "feature": f,
            "action": a,
            "occurred_at": at(5),
            "dimensions": "{}",
        }
        for i, (f, a) in enumerate(labels.values())
    ]
    previous = {"event_id": "old", "feature": "archive"}
    common = {
        "install_id": "test",
        "installations": [{"install_id": "test", "platform": "macos"}],
        "worker": PREVIEW_WORKER,
        "database_id": SAMPLE_DATABASE_ID,
        "clients": 1,
        "rows_written": 0,
    }
    before = dict(common, events=[dict(previous)], read_at=at(0))
    if change == "wrong_install":
        before["install_id"] = "different"
    if change == "changed_event":
        previous["feature"] = "library"
    if change == "duplicate":
        events.append(events[0])
    if change == "private_value":
        events[0]["dimensions"] = json.dumps({"text": "private"})
    if change == "wrong_clipboard":
        checks["Copy media path"]["matched_sha256"] = expected["Copy saved location"]
    if change == "early":
        events[0]["occurred_at"] = at(0)
    proof = {
        "before": saved("before.json", before),
        "after": saved(
            "after.json", dict(common, events=[previous, *events], read_at=at(9))
        ),
        "expected_value_hashes": expected,
    }
    native = {"copy_checks": checks, "started_at": at(2)}
    monkeypatch.setattr(
        telemetry_native,
        "verified_native_cases",
        lambda *args, **kwargs: ([], {"copy": native}, {"copy": events}),
    )
    if change == "none":
        assert telemetry_native.signed_clipboard_actions(
            {"platform": "macos"}, {}, proof
        ) == set(labels.values())
    else:
        with pytest.raises(ValueError):
            telemetry_native.signed_clipboard_actions({"platform": "macos"}, {}, proof)


@pytest.mark.parametrize(
    "change",
    [
        "none",
        "wrong_package",
        "wrong_install",
        "healthy_shell",
        "missing_close",
        "changed_capture",
        "same_session",
        "other_event",
        "unbounded_data",
        "early_event",
        "locally_queued",
        "delivered_after_withdrawal",
    ],
)
def test_signed_windows_browser_refusal_observes_both_consent_choices(
    tmp_path, monkeypatch, change
):
    from quality_harness import telemetry_native
    from quality_harness.aggregate_observation import ref
    from quality_harness.telemetry_target import PREVIEW_WORKER

    def at(second):
        return f"2026-01-01T00:00:{second:02d}+00:00"

    def saved(path, value):
        path.write_text(json.dumps(value), encoding="utf-8")
        return ref(path)

    revision, exe = "a" * 40, "b" * 64
    data = {
        "source_commit": revision,
        "platform": "windows",
        "packaged_e2e": {
            "artifact_receipt": {"executable_sha256": exe},
            "candidate_binding": {"candidate_version": "1.0"},
        },
    }
    proof = {
        "shell": saved(
            tmp_path / "shell.json",
            {
                "healthy": 42,
                "restricted": 42 if change == "healthy_shell" else 5,
                "restored": True,
                "healthyAfter": 42,
            },
        )
    }
    dimensions = {"build_revision": revision, "update_trigger": "manual"}
    if change == "unbounded_data":
        dimensions["url"] = "https://example.invalid/private"
    event = {
        "event_name": "feature_used",
        "feature": "updater_operation",
        "action": "manual_failed",
        "event_id": "original",
        "platform": "windows",
        "app_version": "1.0",
        "dimensions": json.dumps(dimensions),
        "occurred_at": at(5),
    }
    common = {
        "worker": PREVIEW_WORKER,
        "database_id": SAMPLE_DATABASE_ID,
        "clients": 1,
        "rows_written": 0,
        "install_id": "guest",
        "installations": [{"install_id": "guest", "platform": "windows"}],
    }
    for choice, offset in (("granted", 0), ("denied", 20)):
        directory = tmp_path / choice
        directory.mkdir()
        on = choice == "granted"
        rows = [event]
        if not on and change == "delivered_after_withdrawal":
            rows.append(dict(event, event_id="later", occurred_at=at(25)))
        proof[choice] = saved(
            directory / "preview.json",
            dict(common, read_at=at(offset + 10), events=rows),
        )
        launch = saved(
            directory / "launch.json",
            {
                "session_nonce": ("d" if on or change == "same_session" else "e") * 32,
                "pid": 123,
                "renderer": "qt",
                "app_version": "1.0",
                "recorded_at": at(offset + 1),
                "telemetry_preview": True,
                "telemetry_production": False,
            },
        )
        native = {
            "source": revision,
            "exe_sha256": exe,
            "attestation_sha256": launch["sha256"],
            "pid": 123,
            "install_id": "other" if change == "wrong_install" else "guest",
            "consent": choice,
            "pressed": ["Download page"]
            if change == "missing_close"
            else ["Download page", "Close"],
            "started": at(offset),
            "pressed_at": at(offset + 4),
            "linkReturnedAt": at(offset + 6),
            "finished": at(offset + 7),
            "success": True,
            "userConsentControlUsed": True,
            "sameWindow": True,
            "verifiedFeed503": True,
            "browserRestricted": True,
            "browserPolicyRestored": True,
            "unsentOptionalEvents": int(not on and change == "locally_queued"),
            "localObservations": [
                {
                    "event_id": "other" if change == "other_event" else "original",
                    "occurred_at": at(3 if change == "early_event" else 5),
                    "action": "manual_failed",
                }
            ]
            if on
            else [],
        }
        for name, key, color in (
            ("before", "beforeImage", "red"),
            ("after-link", "afterImage", "blue"),
            ("after-close", "closedImage", "green"),
        ):
            path = directory / (name + ".png")
            Image.new("RGB", (320, 200), color).save(path)
            native[key] = hashlib.sha256(path.read_bytes()).hexdigest()
        if not on and change == "changed_capture":
            (directory / "before.png").write_bytes(b"changed")
        proof[choice + "_trial"] = {
            "native": saved(directory / "native.json", native),
            "attestation": launch,
        }

    monkeypatch.setattr(
        telemetry_native,
        "verified_native_cases",
        lambda *a, **kw: None if change == "wrong_package" else ([], {}, {}),
    )
    if change == "none":
        assert telemetry_native.signed_browser_refusal(data, {}, proof) == {
            ("updater_operation", "manual_failed")
        }
    else:
        with pytest.raises(ValueError):
            telemetry_native.signed_browser_refusal(data, {}, proof)
