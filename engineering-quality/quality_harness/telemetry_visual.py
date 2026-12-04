"""Qualify the current player's controls and the Library and Watch artwork diagnostics."""

import itertools
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from struct import unpack

from PIL import Image

from yt_downloader.telemetry_features import (
    validate_dimensions,
    validate_operation_fields,
)

from .telemetry_native import reviewed_bridge_methods, verified_native_cases
from .util import sha256_file

PLAYER_ACTIONS = {
    ("player", action)
    for action in ("controls_shown", "controls_hidden", "captions_selected")
}
ARTWORK_ACTIONS = {(feature, "artwork_unavailable") for feature in ("archive", "watch")}

# Source-bound to the producers and the QML renderers used in the signed trials.
_PRODUCERS = {
    "Main.qml": "34016ce0f85f40cf73e9e99b40794cda1f88fd6e94f415e5d5e336c44e9ed716",
    "PlayerOverlay.qml": "b711250d8c1a4766289853b742db7c563444ba169725af83df2ba388d07f55c3",
    "PlayerScene.qml": "27d8d47d7a752a0669811077a7d840951b99cd41d98d10caa8537f278ec0be00",
    "presentation.py": "759c5775095b20beef52122b74b23040bf2939c5c38b81cb55cc5bb93f16c564",
}


def _capture(directory, name, digest):
    path = directory / (name + ".png")
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > 32 * 1024 * 1024
    ):
        raise ValueError("Missing or invalid signed window capture")
    if sha256_file(path) != digest:
        raise ValueError("Signed window capture digest changed")
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
        raise ValueError("Invalid signed window PNG")
    width, height = unpack(">II", header[16:])
    if not (
        320 <= width <= 8192 and 200 <= height <= 8192 and width * height <= 36_000_000
    ):
        raise ValueError("Invalid signed window image dimensions")
    return path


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
        with Image.open(_capture(directory, name, record["sha256"])) as image:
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
            _capture(directory, "overlay-" + p["position"], p["sha256"])
        if len({p["sha256"] for p in pointers}) == 3:
            qualified.update(
                {("player", "controls_shown"), ("player", "controls_hidden")}
            )
    enabled = checks["enabled_original_caption_while_framed"]
    disabled = checks["disabled_original_caption"]
    _capture(directory, "captions-on", enabled)
    _capture(directory, "captions-off", disabled)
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
        all(
            files.get("yt_downloader/qt_quick/" + name, {}).get("sha256") == digest
            for name, digest in _PRODUCERS.items()
        )
        and all(
            name not in files
            for name in (
                "yt_downloader/archive_artwork.py",
                "yt_downloader/media_player_ui.py",
            )
        )
        and reviewed_bridge_methods(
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


def signed_visual_actions(data, candidate):
    proof = data.get("visual_evidence")
    if not proof:
        return set()
    source = candidate["source"]
    if not reviewed_visual_source(source):
        return set()
    cases = [case for case in ("player", "artwork") if case in proof]
    observed = verified_native_cases(data, candidate, proof, cases)
    if observed is None:
        return set()
    _, native, rows = observed
    qualified = set()
    for case in cases:
        directory = Path(proof[case]["native"]["path"]).parent
        old = PLAYER_ACTIONS if case == "player" else ARTWORK_ACTIONS
        if any((r["feature"], r["action"]) in old for r in rows[case]):
            raise ValueError("The signed visual trial emitted a retired action")
        if case == "player":
            qualified.update(_player_actions(directory, native[case], rows[case]))
        else:
            for surface, feature in (("library", "archive"), ("watch", "watch")):
                if _artwork_operations(
                    rows[case], surface, source["commit"]
                ) and _artwork_frames(
                    directory, surface, native[case]["artwork_checks"][surface]
                ):
                    qualified.add((feature, "artwork_unavailable"))
    return qualified
