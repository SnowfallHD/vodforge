import hashlib
import json
import re
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from yt_downloader.engagement_state import WELCOME_SLIDES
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
    assert {
        feature.preview
        for feature in (*HIGHLIGHTS, *WELCOME_SLIDES, *DID_YOU_KNOW_HIGHLIGHTS)
    } <= set(NativePreview)


def test_recorded_editorial_assets_are_paired_packaged_basenames():
    with pytest.raises(ValueError, match="demonstration folder"):
        FeatureHighlight(
            "clip", "Clip", "Invalid", NativePreview.PLAYER, media_folder="../outside"
        )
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
FOLDERS = {
    "whats-new": HIGHLIGHTS,
    "onboarding": tuple(h for h in WELCOME_SLIDES if h.media_folder == "onboarding"),
}


@pytest.fixture(params=["macos", "windows"])
def platform_dir(request):
    return Path("windows") if request.param == "windows" else Path()


@pytest.fixture(params=FOLDERS)
def assets(request, platform_dir):
    return ROOT / "assets" / request.param / platform_dir


def test_tour_reuses_the_two_shared_lessons_without_copying_media():
    assert len({h.key for h in WELCOME_SLIDES}) == len(WELCOME_SLIDES) == 6
    shared = [h for h in WELCOME_SLIDES if h.media_folder == "whats-new"]
    assert [h.key for h in shared] == ["playlist-review", "collections"]
    for lesson in shared:
        other = next(h for h in HIGHLIGHTS if h.key == lesson.key)
        assert (lesson.recording, lesson.poster, lesson.still) == (
            other.recording,
            other.poster,
            other.still,
        )
    for step in WELCOME_SLIDES:
        assert step.recording and step.poster and step.still
        assert len(step.description) < 180


def test_recorded_showcase_manifest_integrity_and_explicit_packaging(assets):
    manifest = json.loads((assets / "manifest.json").read_text())
    windows = assets.name == "windows"
    assert manifest["platform"] == ("windows" if windows else "macos")
    folder_name = (assets.parent if windows else assets).name
    highlights = FOLDERS[folder_name]
    entries = manifest["clips"]
    assert len(entries) == len(highlights) == (5 if folder_name == "whats-new" else 4)
    assert {(entry["width"], entry["height"]) for entry in entries} == {(1280, 720)}
    assert {(h.recording, h.poster, h.still) for h in highlights if h.recording} == {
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
        packaged = set(re.findall(rf'"(assets/{folder_name}/[^;"]*);([^"]+)"', script))
    else:
        packaged = {
            pair for pair in DATA if pair[0].startswith(f"assets/{folder_name}/")
        }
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
    "highlight",
    [h for group in FOLDERS.values() for h in group if h.recording],
    ids=lambda item: item.key,
)
@pytest.mark.parametrize("moment", ["first", "last", "still"])
def test_recorded_showcase_returns_to_its_poster(platform_dir, highlight, moment):
    import io
    import shutil
    import subprocess

    from PIL import Image, ImageChops, ImageStat

    assets = ROOT / "assets" / highlight.media_folder / platform_dir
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
