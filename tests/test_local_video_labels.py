"""Presentation rename preserves actual converter profiles and saved records."""

import copy
from pathlib import Path

import pytest

from yt_downloader.local_audio_video import (
    LocalVideoProfile,
    build_local_audio_command,
    build_local_audio_video_command,
    new_local_audio_video_request,
)
from yt_downloader.local_video_labels import (
    local_video_profile_label,
    local_video_profile_text,
    local_video_profile_value,
)
from yt_downloader.run_identity import (
    metadata_output_profile,
)


@pytest.mark.parametrize(
    "profile,label",
    [
        (LocalVideoProfile.STANDARD, "Everyday"),
        (LocalVideoProfile.UHD, "4K"),
        (LocalVideoProfile.STRICT_CBR, "Broadcast"),
        (LocalVideoProfile.COMPACT, "Smaller File"),
    ],
)
def test_display_selection_roundtrip_uses_the_same_audio_and_picture_settings(
    profile, label
):
    assert local_video_profile_label(profile.value) == label
    assert local_video_profile_value(label) == profile.value
    commands = []
    for choice in (profile.value, label):
        request = new_local_audio_video_request(
            Path("input.mp3"), Path("still.png"), Path("."), profile=choice
        )
        assert request.profile is profile
        commands.append(
            (
                build_local_audio_command(
                    "ffmpeg", request.audio_path, Path("audio.m4a"), choice
                ),
                build_local_audio_video_command(
                    "ffmpeg",
                    audio_path=Path("audio.m4a"),
                    image_path=request.image_path,
                    output_path=Path("output.mp4"),
                    frame_count=90,
                    profile=choice,
                ),
            )
        )
    assert commands[0] == commands[1]


@pytest.mark.parametrize(
    "old,new",
    [
        ("1080p • Standard", "1080p • Everyday"),
        ("2160p • 4K", "2160p • 4K"),
        ("1080p • Strict 2 Mbps CBR", "1080p • Broadcast"),
        ("720p • Compact", "720p • Smaller File"),
    ],
)
def test_old_saved_profile_projects_new_label_without_rewriting_raw_metadata(old, new):
    info = {
        "vodforge_output_profile": f"MP4 • {old} • Static image",
        "vodforge_output_profile_details": f"MP4 • {old} • Static image\nOutput video codec: H.264\nOutput file path: /private/Standard.mp4",
    }
    before = copy.deepcopy(info)
    assert metadata_output_profile(info) == f"MP4 • {new} • Static image"
    assert info == before


def test_activity_projection_changes_only_known_converter_generated_line():
    assert (
        local_video_profile_text(
            "Static-image MP4 encoded with 720p Compact and validated."
        )
        == "Static-image MP4 encoded with Smaller File and validated."
    )
    arbitrary = "User note: 720p Compact; committed /Standard.mp4"
    assert local_video_profile_text(arbitrary) == arbitrary
    assert local_video_profile_value("unknown") == "unknown"
