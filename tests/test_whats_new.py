import hashlib
import json
import re
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from yt_downloader.whats_new import (
    DID_YOU_KNOW_HIGHLIGHTS,
    HIGHLIGHTS,
    FeatureHighlight,
    NativePreview,
)


def test_catalog_is_curated_immutable_and_native_only():
    assert len({h.key for h in HIGHLIGHTS}) == len(HIGHLIGHTS)
    for feature in HIGHLIGHTS:
        assert isinstance(feature.preview, NativePreview)
        assert len(feature.description) < 180
    with pytest.raises(FrozenInstanceError):
        HIGHLIGHTS[0].title = "changed"


def test_future_slides_cannot_fall_back_to_screenshot_artwork():
    with pytest.raises(TypeError, match="native preview"):
        FeatureHighlight("future", "Future", "A feature", "screenshot.png")
    from yt_downloader.engagement_state import WELCOME_SLIDES

    assert {
        feature.preview
        for feature in (*HIGHLIGHTS, *WELCOME_SLIDES, *DID_YOU_KNOW_HIGHLIGHTS)
    } <= set(NativePreview)


def test_recorded_editorial_assets_are_paired_packaged_basenames():
    slide = FeatureHighlight(
        "clip",
        "Clip",
        "Actual UI",
        NativePreview.PLAYER,
        recording="watch-transfer.mp4",
        poster="watch-transfer.jpg",
    )
    assert slide.recording == "watch-transfer.mp4"
    for name in (
        "../private.mp4",
        "https://example.test/clip.mp4",
        "/tmp/clip.mp4",
        "clip.mov",
    ):
        with pytest.raises(ValueError, match="packaged asset basename"):
            FeatureHighlight(
                "clip",
                "Clip",
                "Actual UI",
                NativePreview.PLAYER,
                recording=name,
                poster="watch-transfer.jpg",
            )
    with pytest.raises(ValueError, match="both a clip and poster"):
        FeatureHighlight(
            "clip",
            "Clip",
            "Actual UI",
            NativePreview.PLAYER,
            recording="watch-transfer.mp4",
        )
    with pytest.raises(ValueError, match="packaged asset basename"):
        FeatureHighlight(
            "clip",
            "Clip",
            "Actual UI",
            NativePreview.PLAYER,
            recording="watch-transfer.mp4",
            poster="watch-transfer.jpg",
            still="../private.jpg",
        )


ROOT = Path(__file__).parents[1]
TOUR = ROOT / "assets/whats-new"


@pytest.fixture(params=[TOUR, TOUR / "windows"], ids=["macos", "windows"])
def assets(request):
    return request.param


def test_recorded_showcase_manifest_integrity_and_explicit_packaging(assets):
    manifest = json.loads((assets / "manifest.json").read_text())
    windows = assets.name == "windows"
    assert manifest["platform"] == ("windows" if windows else "macos")
    entries = manifest["clips"]
    assert len(entries) == len(HIGHLIGHTS) == 4
    assert {(entry["width"], entry["height"]) for entry in entries} == {(1280, 720)}
    assert {(h.recording, h.poster, h.still) for h in HIGHLIGHTS if h.recording} == {
        (entry["recording"], entry["poster"], entry["still"]) for entry in entries
    }
    names = {"manifest.json"}
    for entry in entries:
        assert 12 <= entry["duration_seconds"] <= 24
        assert 0 < entry["still_frame"] < entry["duration_seconds"] * 30
        for field, hash_field in (
            ("recording", "sha256"),
            ("poster", "poster_sha256"),
            ("still", "still_sha256"),
        ):
            name = entry[field]
            assert Path(name).name == name
            payload = (assets / name).read_bytes()
            assert hashlib.sha256(payload).hexdigest() == entry[hash_field]
            names.add(name)
    assert {
        p.name for p in assets.iterdir() if p.suffix in {".mp4", ".jpg"}
    } == names - {"manifest.json"}
    assert sum((assets / name).stat().st_size for name in names) < 12_000_000
    from scripts.macos_package_contents import DATA

    if windows:
        script = (ROOT / "build_windows.ps1").read_text()
        packaged = set(re.findall(r'"(assets/whats-new[^;"]*);([^"]+)"', script))
    else:
        packaged = {pair for pair in DATA if pair[0].startswith("assets/whats-new")}
    folder = assets.relative_to(ROOT).as_posix()
    assert packaged == {(f"{folder}/{name}", folder) for name in names}
    public = (assets / "manifest.json").read_text()
    assert not any(token in public for token in ("/Users/", "\\Users\\", "launch_id"))


def test_tour_films_are_silent_and_match_their_manifest(assets):
    import shutil
    import subprocess

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        pytest.skip("ffprobe is needed to check the recordings")
    for entry in json.loads((assets / "manifest.json").read_text())["clips"]:
        movie = str(assets / entry["recording"])
        info = subprocess.check_output(
            [ffprobe, "-v", "error", "-show_streams", "-of", "json", movie],
            timeout=15,
        )
        (stream,) = json.loads(info)["streams"]
        assert stream["codec_type"] == "video"
        assert (stream["codec_name"], stream["pix_fmt"]) == ("h264", "yuv420p")
        assert stream["avg_frame_rate"] == "30/1"
        assert float(stream["duration"]) == pytest.approx(entry["duration_seconds"])
        assert (stream["width"], stream["height"]) == (entry["width"], entry["height"])


@pytest.mark.parametrize(
    "highlight", [h for h in HIGHLIGHTS if h.recording], ids=lambda item: item.key
)
@pytest.mark.parametrize("moment", ["first", "last", "still"])
def test_recorded_showcase_returns_to_its_poster(assets, highlight, moment):
    import io
    import shutil
    import subprocess

    from PIL import Image, ImageChops, ImageStat

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("Existing FFmpeg is required to compare decoded frames")
    seek = ["-sseof", "-0.12"] if moment == "last" else []
    filters = []
    if moment == "still":
        clips = json.loads((assets / "manifest.json").read_text())["clips"]
        entry = next(c for c in clips if c["recording"] == highlight.recording)
        filters = ["-vf", f"select=eq(n\\,{entry['still_frame']})"]
    frame = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            *seek,
            "-i",
            str(assets / highlight.recording),
            *filters,
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-c:v",
            "png",
            "pipe:1",
        ],
        check=True,
        capture_output=True,
        timeout=15,
    ).stdout
    decoded = Image.open(io.BytesIO(frame)).convert("RGB")
    expected = highlight.still if moment == "still" else highlight.poster
    poster = Image.open(assets / expected).convert("RGB")
    assert poster.size == decoded.size
    # JPEG compression is allowed; a different camera/result frame is not.
    difference = ImageStat.Stat(ImageChops.difference(poster, decoded))
    assert max(difference.mean) < 4
