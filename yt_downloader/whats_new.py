"""Curated feature announcements, independent of release notes and telemetry."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class NativePreview(str, Enum):
    PARALLEL = "parallel-downloads"
    PLAYLIST_SELECTION = "playlist-selection"
    SUBTITLE_RETRY = "subtitle-retry"
    YOUTUBE_ACCESS_EXPANDED = "youtube-access-expanded"
    PLAYLISTS = "playlists"
    YOUTUBE_ACCESS = "youtube-access"
    WELCOME_ACTIVITY = "welcome-activity"
    ACTIVITY = "ui-activity"
    SETTINGS = "ui-settings"
    OUTPUT_SETTINGS = "output-settings"
    TRANSPORT = "ui-player"
    ACTIVITY_MODE = "activity-mode"
    LOCAL_VIDEO = "local-video"
    ORIGINAL_AUDIO = "original-audio"
    LIBRARY = "library"
    PLAYER = "player"


@dataclass(frozen=True, slots=True)
class FeatureHighlight:
    key: str
    title: str
    description: str
    preview: NativePreview
    recording: str = ""
    poster: str = ""
    play_label: str = ""
    note: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.preview, NativePreview):
            raise TypeError("What's New requires a supported native preview")
        if bool(self.recording) != bool(self.poster):
            raise ValueError("Recorded previews require both a clip and poster")
        for name, extension in ((self.recording, "mp4"), (self.poster, "jpg")):
            if name and not re.fullmatch(r"[a-z0-9][a-z0-9-]*\." + extension, name):
                raise ValueError("Recorded previews require a packaged asset basename")


# Editorial opt-in: change this ID ONLY when intentionally shipping a new
# showcase. A new app version, patch release, or release-note edit is not enough.
# An empty highlights tuple disables the showcase. Keep copy factual and short.
SHOWCASE_ID = "release-0.3.1-parallel-downloads"
SHOWCASE_VERSION = "0.3.1"
HIGHLIGHTS = (
    FeatureHighlight(
        "parallel-downloads",
        "Parallel downloads",
        "VODForge can fetch up to four parts of a supported download at once. "
        "How much time you save depends on your connection.",
        NativePreview.PARALLEL,
        play_label="Play comparison",
        note="Measured on one YouTube video with 80 ms of added latency. Times cover the transfer only.",
    ),
    FeatureHighlight(
        "playlist-selection",
        "Choose videos from a playlist",
        "Paste a playlist link, select Choose videos, and check the ones you want. "
        "VODForge remembers your picks when you resume or retry.",
        NativePreview.PLAYLIST_SELECTION,
        recording="playlist-selection.mp4",
        poster="playlist-selection.jpg",
        play_label="Play selection",
    ),
    FeatureHighlight(
        "subtitle-retry",
        "Change subtitles for one retry",
        "If subtitles hold up an MP4, open Retry → Change settings. Pick another translation "
        "or turn it off for that download. Your usual settings stay saved.",
        NativePreview.SUBTITLE_RETRY,
        recording="subtitle-retry.mp4",
        poster="subtitle-retry.jpg",
        play_label="Play subtitle change",
    ),
)

# A release chooses one editorial surface. A version change alone never reopens it.
SHOWCASE_MODE = "whats-new"
DID_YOU_KNOW_HIGHLIGHTS = (
    FeatureHighlight(
        "youtube-access-tip",
        "Age-restricted & sign-in-required videos",
        "Did you know? YouTube access can help download videos your account "
        "can access. In Settings → YouTube access, choose Browser and select "
        "the browser where you are signed in to YouTube.",
        NativePreview.YOUTUBE_ACCESS_EXPANDED,
    ),
)
