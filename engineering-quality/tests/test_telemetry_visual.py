import hashlib
import json
from uuid import UUID

import pytest
from PIL import Image
from quality_harness.diagnostic_fixtures import diagnostic_context
from quality_harness.telemetry_visual import (
    _artwork_frames,
    _artwork_operations,
    _player_actions,
)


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
