"""Local welcome/rating eligibility. Installation state remains the durable owner."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from .cloud_funnel import (
    load_or_create_installation_state,
    record_rating_success,
    update_onboarding,
)
from .whats_new import COLLECTIONS, PLAYLIST_REVIEW, FeatureHighlight, NativePreview

WELCOME_INTRO = FeatureHighlight(
    "welcome",
    "Welcome to VODForge",
    "Paste a link in Forge or import your own files.\n"
    "Organize them in Library and play them offline in Watch.",
    NativePreview.WELCOME,
)
WELCOME_SLIDES = (
    FeatureHighlight(
        "first-download",
        "Save your first video",
        "Paste a link in Forge and choose Download.\n"
        "When it’s ready, select Show in Library to find your video.",
        NativePreview.FIRST_DOWNLOAD,
        recording="first-download.mp4",
        poster="first-download.jpg",
        still="first-download-still.jpg",
        media_folder="onboarding",
    ),
    FeatureHighlight(
        "audio-format",
        "Save just the audio",
        "Choose MP3 from the MP4 menu in Forge.\n"
        "Open Options to set the audio quality.",
        NativePreview.AUDIO_FORMAT,
        recording="audio-format.mp4",
        poster="audio-format.jpg",
        still="audio-format-still.jpg",
        note="Choose Original audio to keep the source format.",
        media_folder="onboarding",
    ),
    replace(
        PLAYLIST_REVIEW,
        title="Pick videos from a playlist",
        description=(
            "Paste a playlist link and choose Review playlist.\n"
            "New and missing videos are already checked."
        ),
    ),
    FeatureHighlight(
        "youtube-access",
        "Use your YouTube sign-in",
        "In Options → YouTube access, choose Browser.\n"
        "Select the browser where you’re signed in to YouTube.",
        NativePreview.YOUTUBE_ACCESS,
        recording="youtube-access.mp4",
        poster="youtube-access.jpg",
        still="youtube-access-still.jpg",
        note=(
            "On Windows, use Firefox or choose a cookies.txt file."
            if sys.platform == "win32"
            else "Your computer may ask for a password. You can also use cookies.txt."
        ),
        media_folder="onboarding",
    ),
    COLLECTIONS,
    FeatureHighlight(
        "mini-player",
        "Keep watching while you browse",
        "Play a video in Watch, then switch to Library.\n"
        "Use the arrow on the mini player to return to Watch.",
        NativePreview.MINI_PLAYER,
        recording="mini-player.mp4",
        poster="mini-player.jpg",
        still="mini-player-still.jpg",
        media_folder="onboarding",
    ),
)


class EngagementState:
    """UI-thread consumer of canonical operation outcomes; never counts playlist children."""

    def __init__(self, path: Path):
        self.path = path

    def snapshot(self) -> dict[str, Any]:
        return load_or_create_installation_state(self.path).onboarding or {}

    @property
    def welcome_pending(self) -> bool:
        state = self.snapshot()
        return state.get("welcome_eligible") is True and not state.get(
            "welcome_presented"
        )

    def presented_welcome(self) -> None:
        update_onboarding(self.path, welcome_presented=True)

    def completed_download(self, run_id: str) -> None:
        record_rating_success(self.path, run_id)

    @property
    def rating_pending(self) -> bool:
        state = self.snapshot()
        ids = state.get("rating_successes", [])
        return (
            isinstance(ids, list)
            and len(ids) >= 3
            and not state.get("rating_presented")
        )

    def presented_rating(self) -> None:
        update_onboarding(self.path, rating_presented=True)
