"""Audio intent across preview, transfer, saved files and recovery."""

from dataclasses import replace

import pytest

from tests.test_run_identity import make_job
from yt_downloader import download_service as service
from yt_downloader.audio_tracks import audio_track_key, track_formats
from yt_downloader.failure_diagnostics import SourceSelectionError
from yt_downloader.models import OutputType
from yt_downloader.run_identity import (
    job_attempt_signature,
    job_output_profile,
    job_output_variant,
)
from yt_downloader.run_state import (
    RunStateError,
    deserialize_download_job,
    serialize_download_job,
)
from yt_downloader.transfer_refresh import TransferRefreshError, TransferRestartRefresh

URL = "https://www.youtube.com/watch?v=abcdefghijk"


def multitrack():
    return {
        "id": "abcdefghijk",
        "webpage_url": URL,
        "title": "On the river",
        "duration": 120,
        "vodforge_output_type": "MP4",
        "formats": [
            {
                "format_id": "137",
                "width": 1920,
                "height": 1080,
                "fps": 30,
                "vcodec": "avc1",
                "acodec": "none",
                "vbr": 1800,
                "filesize": 8 * 1024**2,
            },
            {
                "format_id": "251-1",
                "language": "es",
                "language_preference": 10,
                "format_note": "Spanish (original)",
                "acodec": "opus",
                "vcodec": "none",
                "abr": 140,
                "filesize_approx": 2 * 1024**2,
            },
            {
                "format_id": "251-2",
                "language": "en",
                "language_preference": 5,
                "format_note": "English (dubbed)",
                "acodec": "opus",
                "vcodec": "none",
                "abr": 164,
                "filesize": 1024**2,
                "url": "https://example.invalid/private?token=secret",
            },
            {
                "format_id": "251-3",
                "language": "en-desc",
                "language_preference": -10,
                "acodec": "opus",
                "vcodec": "none",
                "abr": 182,
            },
            {
                "format_id": "22",
                "width": 1280,
                "height": 720,
                "vcodec": "avc1",
                "acodec": "mp4a.40.2",
                "language": "es",
                "format_note": "720p (original)",
                "filesize": 4 * 1024**2,
            },
        ],
    }


@pytest.mark.parametrize("output", list(OutputType))
def test_choice_changes_stream_identity_and_survives_reopening(tmp_path, output):
    info = multitrack()
    auto = replace(make_job(tmp_path), url=URL, urls=[URL], output_type=output)
    dub = replace(auto, audio_track="en:dubbed")
    assert "audio_track" not in serialize_download_job(auto)
    assert audio_track_key(info["formats"][3]) == "en:descriptive"
    assert job_output_variant(auto) != job_output_variant(dub)
    assert job_attempt_signature(auto) != job_attempt_signature(dub)
    assert "EN · Dubbed" in job_output_profile(dub)
    restored = deserialize_download_job(serialize_download_job(dub))
    assert restored.audio_track == "en:dubbed"
    for job, expected in ((auto, "251-1"), (restored, "251-2")):
        plan = service._build_download_item_plan(job, info, max_height=1080)
        assert plan.audio_format_id == expected
        summary = service.build_encoding_summary_metadata(info, plan)[
            "vodforge_encoding_summary"
        ]["source"]
        assert summary["Audio language"] == ("es" if job is auto else "en")
        assert summary["Audio track"] == (
            "Marked original" if job is auto else "Dubbed"
        )
        size = summary["File size estimate"]
        if output == OutputType.MP4:
            assert size == ("About 10.0 MB" if job is auto else "9.0 MB")
        else:
            assert size == ("About 2.0 MB" if job is auto else "1.0 MB")


def test_count_combined_output_once_and_never_show_a_partial_size(tmp_path):
    info = multitrack()
    job = replace(make_job(tmp_path), audio_track="es:original")
    plan = service._build_download_item_plan(job, info, max_height=720)
    assert plan.format_selector == "22"
    assert (
        service.build_encoding_summary_metadata(info, plan)[
            "vodforge_encoding_summary"
        ]["source"]["File size estimate"]
        == "4.0 MB"
    )
    del info["formats"][1]["filesize_approx"]
    plan = service._build_download_item_plan(job, info, max_height=1080)
    assert (
        service.build_encoding_summary_metadata(info, plan)[
            "vodforge_encoding_summary"
        ]["source"]["File size estimate"]
        == "Unknown"
    )
    with pytest.raises(SourceSelectionError):
        service._build_download_item_plan(
            replace(job, audio_track="en:dubbed"), info, max_height=720
        )


@pytest.mark.parametrize(
    "change", ["absent", "drm", "duplicate", "role", "default", "malformed"]
)
def test_unavailable_or_ambiguous_stream_is_never_silently_replaced(change):
    info = multitrack()
    row = info["formats"][2]
    if change == "absent":
        del info["formats"][2]
    elif change == "drm":
        row["has_drm"] = True
    elif change == "duplicate":
        info["formats"][1]["format_id"] = row["format_id"]
    elif change == "role":
        row["format_note"] = "English (original)"
    elif change == "default":
        row["format_note"] = "English (default)"
        assert audio_track_key(row) == "en:unknown"
    else:
        row["language"] = "en?token=secret"
        assert not audio_track_key(row)
    with pytest.raises(SourceSelectionError):
        track_formats(info, "en:dubbed")


def test_refresh_cannot_switch_a_dub_under_the_same_format_id():
    info = multitrack()
    guard = TransferRestartRefresh(info, "137+251-2")
    fresh = multitrack()
    fresh["formats"][2].update(
        format_note="English (original)", url="https://example.invalid/fresh"
    )
    with pytest.raises(TransferRefreshError, match="Selected formats changed"):
        guard.checked_refresh(fresh)


@pytest.mark.parametrize(
    "bad",
    ["en:secret", "en:dubbed:private", "en:*", "und:original", None, 17, False, {}],
)
def test_bad_track_binding_rejected(tmp_path, bad):
    job = replace(make_job(tmp_path), url=URL, urls=[URL])
    record = serialize_download_job(job)
    with pytest.raises(RunStateError):
        deserialize_download_job({**record, "audio_track": bad})


@pytest.mark.parametrize(
    "change",
    [
        {"single_video_only": False},
        {"batch_mode": True},
        {"urls": [URL, URL]},
        {"url": "https://example.invalid/"},
    ],
)
def test_track_binding_requires_one_youtube_source(tmp_path, change):
    job = replace(make_job(tmp_path), url=URL, urls=[URL], audio_track="en:dubbed")
    with pytest.raises(RunStateError):
        deserialize_download_job({**serialize_download_job(job), **change})


def test_copy_preview_names_the_codec_and_preserves_the_selected_dub():
    from yt_downloader.qt_quick.metadata_preview import preview_source_facts

    record = {"type": "MP4", "source": URL, "audioTrack": "en:dubbed"}
    info = multitrack()
    facts = preview_source_facts(info, record, "1080p Full HD", "Source copy")
    assert facts["usable"] and "H.264" in facts["transfer"]
    assert "English" in facts["audio"] and "Dubbed" in facts["audio"]
    info["formats"][0]["dynamic_range"] = "HDR10"
    blocked = preview_source_facts(info, record, "1080p Full HD", "Source copy")
    assert not blocked["usable"] and "Everyday" in blocked["transfer"]
