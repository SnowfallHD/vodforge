"""Qualify the current player's controls and the Library and Watch artwork diagnostics."""

import itertools
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from PIL import Image

from yt_downloader.telemetry_features import (
    validate_dimensions,
    validate_operation_fields,
)

from .receipt_composition import read_bound
from .telemetry_native import (
    reviewed_qt_methods,
    reviewed_source_files,
    signed_capture,
    verified_native_cases,
)

PLAYER_ACTIONS = {
    ("player", action)
    for action in ("controls_shown", "controls_hidden", "captions_selected")
}
ARTWORK_ACTIONS = {(feature, "artwork_unavailable") for feature in ("archive", "watch")}
FORMER_TIMELINE_ACTIONS = {("player", "heatmap"), ("player", "preview")}
FORMER_CONTROL_FAILURES = {
    ("player", "control_failed"),
    ("playback_operation", "control_failed"),
}

# Source-bound to the producers and the QML renderers used in the signed trials.
_PRODUCERS = {
    "Main.qml": "34016ce0f85f40cf73e9e99b40794cda1f88fd6e94f415e5d5e336c44e9ed716",
    "PlayerOverlay.qml": "b711250d8c1a4766289853b742db7c563444ba169725af83df2ba388d07f55c3",
    "PlayerScene.qml": "27d8d47d7a752a0669811077a7d840951b99cd41d98d10caa8537f278ec0be00",
    "presentation.py": "759c5775095b20beef52122b74b23040bf2939c5c38b81cb55cc5bb93f16c564",
}


def _artwork_frames(directory, surface, checks):
    if (
        checks["exited_with_asset_offline"] is not True
        or checks["file_sha256"] == checks["unreadable_sha256"]
    ):
        return False
    for phase in ("painted", "missing", "restored", "missing-again"):
        record = checks[phase]
        name = surface.title() + "-" + phase
        if record["image"] != name + ".png":
            return False
        with Image.open(signed_capture(directory, name, record["sha256"])) as image:
            body = image.convert("RGB").crop(
                (0, image.height // 8, image.width, image.height)
            )
            sample = body.resize((400, max(1, round(400 * body.height / body.width))))
            histogram = sample.getcolors(sample.width * sample.height)
        counts = [
            sum(
                n
                for n, rgb in histogram
                if max(abs(a - b) for a, b in zip(rgb, marker)) <= 12
            )
            for marker in ((24, 232, 71), (240, 36, 186))
        ]
        if counts != record["colors"]:
            return False
        if phase in {"painted", "restored"}:
            if min(counts) <= 220:
                return False
        elif max(counts) >= 34:
            return False
    return True


def _artwork_operations(rows, surface, revision):
    operations = defaultdict(list)
    for row in rows:
        if row["feature"] != "presentation_operation":
            continue
        dims = validate_dimensions(json.loads(row["dimensions"]))
        validate_operation_fields(row["feature"], dims, row["action"])
        if (
            dims.get("presentation_surface") == surface
            and dims.get("build_revision") == revision
        ):
            operations[dims["operation_id"]].append(
                (
                    int(dims["operation_step"]),
                    row["action"],
                    dims,
                    datetime.fromisoformat(row["occurred_at"]),
                )
            )
    outcomes = set()
    for events in operations.values():
        events.sort(key=lambda event: event[0])
        if len({step for step, *_ in events}) != len(events) or any(
            a[3] > b[3] for a, b in itertools.pairwise(events)
        ):
            raise ValueError("Invalid presentation operation order")
        fault = recovered = False
        for _, action, d, _ in events:
            if action == "fault":
                fault = (
                    d["missing_image_role"] == "artwork"
                    and d["artwork_unavailable_bucket"] != "0"
                    and d["artwork_expected_bucket"] != "0"
                    and d["presentation_visibility"] == "visible"
                    and d["presentation_scene"] == "current"
                )
                recovered = False
            elif fault and action == "recovered":
                recovered = d["missing_image_role"] == "none"
        _, action, d, _ = events[-1]
        if (
            recovered
            and action == "settled"
            and d["artwork_state"] == "ready"
            and d["presentation_visibility"] == "visible"
            and d["presentation_scene"] == "current"
            and d["artwork_displayed_bucket"] == d["artwork_expected_bucket"] != "0"
        ):
            outcomes.add("recovered")
        if (
            fault
            and not recovered
            and action == "retired"
            and d["presentation_scene"] == "retired"
            and d["missing_image_role"] == "artwork"
            and d["artwork_unavailable_bucket"] != "0"
        ):
            outcomes.add("retired")
    return outcomes == {"recovered", "retired"}


def _player_actions(directory, native, rows):
    playback = defaultdict(list)
    stages = ("requested", "ready", "started")
    for row in sorted(rows, key=lambda r: datetime.fromisoformat(r["occurred_at"])):
        if row["feature"] == "playback_operation" and row["action"] in stages:
            dims = validate_dimensions(json.loads(row["dimensions"]))
            validate_operation_fields(row["feature"], dims, row["action"])
            if dims["build_revision"] == native["source"]:
                playback[dims["operation_id"]].append(
                    (int(dims["operation_step"]), row["action"])
                )
    if not any(steps == list(enumerate(stages, 1)) for steps in playback.values()):
        return set()
    checks = native["player_content_checks"]
    qualified = set()
    pointers = checks["pointer_visibility"]
    if [(p["position"], p["controls_visible"]) for p in pointers] == [
        ("inside", True),
        ("outside", False),
        ("returned", True),
    ]:
        for p in pointers:
            signed_capture(directory, "overlay-" + p["position"], p["sha256"])
        if len({p["sha256"] for p in pointers}) == 3:
            qualified.update(
                {("player", "controls_shown"), ("player", "controls_hidden")}
            )
    enabled = checks["enabled_original_caption_while_framed"]
    disabled = checks["disabled_original_caption"]
    signed_capture(directory, "captions-on", enabled)
    signed_capture(directory, "captions-off", disabled)
    framing = [
        "caption_fit_applied",
        "caption_fill_unavailable",
        "caption_fill_restored",
    ]
    actions = [
        r["action"]
        for r in sorted(rows, key=lambda e: datetime.fromisoformat(e["occurred_at"]))
        if r["feature"] == "player" and r["action"] in framing
    ]
    if (
        enabled != disabled
        and checks["caption_remained_enabled_after_crop_request"] is True
        and actions == framing
    ):
        qualified.add(("player", "captions_selected"))
    return qualified


def reviewed_visual_source(source, *, root=None):
    files = source["manifest"]["files"]
    # The signed source uses a pointer-driven QML overlay, the subtitle session
    # and presentation_operation. Earlier Qt clients had different producers.
    return (
        reviewed_source_files(
            source,
            {
                "yt_downloader/qt_quick/" + name: digest
                for name, digest in _PRODUCERS.items()
            },
        )
        and all(
            name not in files
            for name in (
                "yt_downloader/archive_artwork.py",
                "yt_downloader/media_player_ui.py",
            )
        )
        and reviewed_qt_methods(
            source,
            (
                "_refresh_library_for_artwork",
                "_flush_artwork_view",
                "playbackCaptions",
                "_clear_artwork_records",
                "_artwork_record_for_owner",
                "mediaArtwork",
                "artworkRevision",
                "mediaArtworkState",
                "sizedMediaArtworkState",
                "watchGroupArtwork",
                "groupArtworkState",
                "libraryGroupArtwork",
                "_group_artwork",
                "runDeckArtwork",
                "syncPresentationWindow",
                "recordPresentation",
                "_record_player_feature",
                "_observe_playback_phase",
            ),
            "dda464a8798470f0b4b66b617f166a5ecfb01bd1295fa0e6984cd7f34a77083f",
            root=root,
        )
    )


def reviewed_timeline_source(source, *, root=None):
    """The Qt timeline uses a chapter track, hover frames and a slider to seek."""
    renderers = {
        "PlayerOverlay.qml": _PRODUCERS["PlayerOverlay.qml"],
        "PlayerScene.qml": _PRODUCERS["PlayerScene.qml"],
        "ChapterSeekTrack.qml": "25b1502a5243ebc8d57ce2e2b25467c1d47a2ba63da1464d7ba1f65d692ce746",
        "previews.py": "c00da5726b6ca47bdeaff3ff30b139472ea1cbcaa4acda15bd8781f6e15ce9ab",
    }
    return reviewed_source_files(
        source,
        {
            "yt_downloader/qt_quick/" + name: digest
            for name, digest in renderers.items()
        },
    ) and reviewed_qt_methods(
        source,
        (
            "playbackChapters",
            "manualPlaybackSeek",
            "hoverPlaybackPreview",
            "playbackPreviewPresented",
            "seekPlaybackChapter",
            "_record_player_feature",
        ),
        "30befed6cb9d41e8811638e015e4109935be4b67a750bf9e390a6e29da2bdd4f",
        root=root,
    )


def _timeline_card(directory, name, observed, measured):
    unavailable = name == "changed"
    if not (
        observed["same_media_hash"] is True
        and observed["input_mtime_changed"] is unavailable
        and abs(observed["paused_ms"] - observed["after_ms"]) < 100
        and observed["before"] != observed["hover"] == measured["image_sha256"]
        and measured["unavailable_label"] is unavailable
    ):
        return False
    with Image.open(
        signed_capture(directory, name + "-hover", observed["hover"])
    ) as image:
        left, top, width, height = observed["window"]
        x, y = observed["point"]
        if width <= 0 or height <= 0:
            return False
        sx, sy = image.width / width, image.height / height
        x, y = x - left, y - top
        box = [
            round((x - 60) * sx),
            round((y - 120) * sy),
            round((x + 60) * sx),
            round((y - 78) * sy),
        ]
        if box != measured["box"] or not (
            0 <= box[0] < box[2] <= image.width and 0 <= box[1] < box[3] <= image.height
        ):
            return False
        region = image.crop(tuple(box)).convert("RGB")
        pixels = region.width * region.height
        count = sum(
            n
            for n, rgb in region.getcolors(pixels)
            if max(rgb) - min(rgb) > 40 and max(rgb) > 85
        )
    fraction = count / pixels
    return fraction == measured["colored_fraction"] and (
        fraction < 0.15 if unavailable else fraction > 0.6
    )


def _signed_timeline(directory, native, rows, frames):
    """Match the visible preview, clicked time and changed-file refusal to one trial."""
    clicked = native.get("timeline_seek")
    if not clicked or native.get("seek_in_same_file") is not True:
        return False
    if (frames["source"], frames["executable_sha256"]) != (
        native["source"],
        native["executable_sha256"],
    ):
        return False
    preview = native["seek_preview"]
    if not all(
        _timeline_card(directory, name, preview[name], frames["frames"][name])
        for name in ("stable", "changed")
    ):
        return False
    stable = preview["stable"]
    duration, at, target = clicked["duration_ms"], clicked["to_ms"], clicked["fraction"]
    if not (
        clicked["point"] == stable["point"]
        and clicked["paused"] is True
        and clicked["from_ms"] == stable["paused_ms"]
        and 0 < target == stable["hover_fraction"] < 1
        and 15000 < duration
        and 0 <= at <= duration
        and abs(at - clicked["from_ms"]) > 5000
        and abs(at - target * duration) <= max(1500, duration * 0.025)
    ):
        return False
    signed_capture(directory, "timeline-seek", clicked["frame"])
    start, end = (
        datetime.fromisoformat(clicked[key]) for key in ("started_at", "ended_at")
    )
    if (
        not datetime.fromisoformat(native["started_at"])
        <= start
        <= end
        <= datetime.fromisoformat(native["ended_at"])
    ):
        return False
    events = [
        (r["action"], datetime.fromisoformat(r["occurred_at"]))
        for r in rows
        if r["feature"] == "player"
    ]
    return (
        any(action == "hover_preview_shown" and t <= start for action, t in events)
        and any(action == "seek" and start <= t <= end for action, t in events)
        and any(
            action == "hover_preview_unavailable" and end <= t for action, t in events
        )
    )


def reviewed_playback_failures(source, *, root=None):
    files = source["manifest"]["files"]
    return (
        "yt_downloader/player_presentation_ui.py" not in files
        and files.get("yt_downloader/playback_progress_binding.py", {}).get("sha256")
        == "9463f89ece9f68db549119e7ecf1171f8e1bf1a9697d658c06d76b08cb3aeda2"
        and reviewed_visual_source(source, root=root)
        and reviewed_qt_methods(
            source,
            ("observePlayback", "_observe_playback_phase", "_record_player_feature"),
            "d277b2d1fd63eb1efcc7c91c902a5a6ef02b4260dd5919cc701c1719db8469c9",
            root=root,
        )
    )


def _signed_control_recovery(proof, native, coverage):
    player = native["player"]
    controls = player["player_content_checks"]
    crop = controls.get("guarded_crop")
    failed = native["failed_playback"]
    fault = failed["playback_checks"].get("failed_resume_retained_position")
    if not crop or not fault or not fault.get("restored_at"):
        return False
    before, after = (
        datetime.fromisoformat(crop[key]) for key in ("started_at", "ended_at")
    )
    if (
        not datetime.fromisoformat(player["started_at"])
        <= before
        < after
        <= datetime.fromisoformat(player["ended_at"])
    ):
        return False
    player_rows = [
        (r["action"], datetime.fromisoformat(r["occurred_at"]))
        for r in coverage["player"]
        if r["feature"] == "player"
    ]
    first, second = controls["chapter_seek_ms"]
    if not (
        any(
            a == "caption_fill_unavailable" and before <= t <= after
            for a, t in player_rows
        )
        and any(a == "chapter" and t >= after for a, t in player_rows)
        and 0 <= first < 24000
        and 24500 <= second <= 34000
    ):
        return False
    start, restored, end = (
        datetime.fromisoformat(fault[k])
        for k in ("started_at", "restored_at", "ended_at")
    )
    if (
        not datetime.fromisoformat(failed["started_at"])
        <= start
        < restored
        < end
        <= datetime.fromisoformat(failed["ended_at"])
    ):
        return False
    rows = [
        (r, datetime.fromisoformat(r["occurred_at"]), json.loads(r["dimensions"]))
        for r in coverage["failed_playback"]
        if r["feature"] == "playback_operation"
    ]
    operation = [
        (r, d) for r, t, d in rows if start <= t < restored and r["action"] == "failed"
    ]
    if len(operation) != 1:
        return False
    error, dimensions = operation[0]
    related = [
        (r["action"], d)
        for r, t, d in rows
        if start <= t < restored and d["operation_id"] == dimensions["operation_id"]
    ]
    if not (
        dimensions["build_revision"] == failed["source"]
        and json.loads(error["failure_detail"]).get("stage") == "playback"
        and any(
            a == "resume_failed"
            and d.get("resume_reason") == "provider_failed"
            and int(d["operation_step"]) > int(dimensions["operation_step"])
            for a, d in related
        )
        and not any(a in ("resume_completed", "progress_saved") for a, _ in related)
        and any(
            r["action"] == "resume_completed"
            and restored <= t <= end
            and d["operation_id"] != dimensions["operation_id"]
            and d["build_revision"] == failed["source"]
            for r, t, d in rows
        )
    ):
        return False
    recorded = proof["failed_playback"]
    frame = read_bound(recorded["frames"])
    if not (
        frame["message_visible"] is True
        and all(
            frame[k] == failed[k] for k in ("source", "install_id", "executable_sha256")
        )
        and frame["error_frame"] == fault["error_frame_sha256"]
    ):
        return False
    signed_capture(
        Path(recorded["native"]["path"]).parent, "resume-failed", frame["error_frame"]
    )
    return (
        fault["saved_before_and_after_failure"] is True
        and fault["restored_media_sha256"]
        == failed["playback_checks"]["changed_duration_started_at_valid_position"][
            "previous_sha256"
        ]
        and fault["advanced_ms"]
        > fault["recovered_ms"]
        > fault["elapsed_seconds"] * 1000 + 2600
        and (fault["saved_seconds"] - 2) * 1000
        <= fault["recovered_ms"]
        <= (fault["saved_seconds"] + 8) * 1000
    )


def _resize_observed(rows, surface, revision, start, end):
    operations = defaultdict(list)
    for row in rows:
        if row["feature"] != "presentation_operation":
            continue
        at = datetime.fromisoformat(row["occurred_at"])
        if not start <= at <= end:
            continue
        fields = validate_dimensions(json.loads(row["dimensions"]))
        if fields.get("presentation_trigger") != "resize":
            continue
        validate_operation_fields(row["feature"], fields, row["action"])
        if (
            fields.get("build_revision") != revision
            or fields.get("presentation_surface") != surface
            or fields.get("presentation_visibility") != "visible"
        ):
            return False
        operations[fields["operation_id"]].append(
            (at, int(fields["operation_step"]), row["action"])
        )
    if surface in {"forge", "activity"}:
        return not operations
    return any(
        [(step, action) for _, step, action in sorted(events)]
        == [(1, "observed"), (2, "settled")]
        for events in operations.values()
    )


def signed_resize(data, candidate):
    proof = data.get("resize_evidence")
    if not proof or not reviewed_visual_source(candidate["source"]):
        return False
    surfaces = {
        "catalogs": ["library", "watch"],
        "other_screens": ["forge", "activity"],
    }
    observed = verified_native_cases(data, candidate, proof, surfaces)
    if observed is None:
        return False
    current, natives, rows = observed
    if any(r["feature"] == "resize_operation" for r in current):
        return False
    for case, expected in surfaces.items():
        trial = natives[case]
        changes = trial["resize_checks"]
        if [r["surface"] for r in changes] != expected:
            return False
        directory = Path(proof[case]["native"]["path"]).parent
        previous = datetime.fromisoformat(trial["started_at"])
        for change in changes:
            surface = change["surface"]
            start, end = (
                datetime.fromisoformat(change[k]) for k in ("from_utc", "to_utc")
            )
            before, after = change["before"], change["after"]
            if not (
                previous <= start < end <= datetime.fromisoformat(trial["ended_at"])
                and before == change["restored"]
                and all(
                    len(size) == 2 and all(type(v) is int and v > 0 for v in size)
                    for size in (before, after)
                )
                and abs(before[0] - after[0]) >= 90
            ):
                return False
            previous = end
            scale = None
            for phase, dimensions, digest in (
                ("before", before, change["before_sha256"]),
                ("resized", after, change["after_sha256"]),
            ):
                frame = signed_capture(directory, surface + "-" + phase, digest)
                with Image.open(frame) as image:
                    if scale is None:
                        scale = image.width / dimensions[0]
                    if not (
                        0.5 <= scale <= 4
                        and all(
                            abs(pixel - logical * scale) <= 1
                            for pixel, logical in zip(
                                image.size, dimensions, strict=True
                            )
                        )
                    ):
                        return False
            if not _resize_observed(
                rows[case], surface, candidate["source"]["commit"], start, end
            ):
                return False
    return True


def signed_visual_actions(data, candidate):
    proof = data.get("visual_evidence")
    if not proof:
        return set()
    source = candidate["source"]
    cases = []
    if reviewed_visual_source(source):
        cases.extend(case for case in ("player", "artwork") if case in proof)
    if "timeline" in proof and reviewed_timeline_source(source):
        cases.append("timeline")
    if (
        "player" in cases
        and "failed_playback" in proof
        and reviewed_playback_failures(source)
    ):
        cases.append("failed_playback")
    if not cases:
        return set()
    observed = verified_native_cases(data, candidate, proof, cases)
    if observed is None:
        return set()
    current, native, rows = observed
    qualified = set()
    for case in cases:
        if case == "failed_playback":
            continue
        directory = Path(proof[case]["native"]["path"]).parent
        old = {
            "player": PLAYER_ACTIONS,
            "artwork": ARTWORK_ACTIONS,
            "timeline": FORMER_TIMELINE_ACTIONS,
        }[case]
        if any((r["feature"], r["action"]) in old for r in rows[case]):
            raise ValueError("The signed visual trial emitted a retired action")
        if case == "player":
            qualified.update(_player_actions(directory, native[case], rows[case]))
        elif case == "timeline":
            if _signed_timeline(
                directory, native[case], rows[case], read_bound(proof[case]["frames"])
            ):
                qualified.update(FORMER_TIMELINE_ACTIONS)
        else:
            for surface, feature in (("library", "archive"), ("watch", "watch")):
                if _artwork_operations(
                    rows[case], surface, source["commit"]
                ) and _artwork_frames(
                    directory, surface, native[case]["artwork_checks"][surface]
                ):
                    qualified.add((feature, "artwork_unavailable"))
    if "failed_playback" in cases:
        if any(
            (r.get("feature"), r.get("action")) in FORMER_CONTROL_FAILURES
            for r in current
        ):
            raise ValueError("The current player emitted a retired control failure")
        if ("player", "captions_selected") in qualified and _signed_control_recovery(
            proof, native, rows
        ):
            qualified.update(FORMER_CONTROL_FAILURES)
    return qualified
