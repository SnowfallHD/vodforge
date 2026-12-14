"""Curated feature announcements, independent of release notes and telemetry."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class NativePreview(str, Enum):
    CAPTION_SEARCH = "caption-search"
    PLAYLIST_REVIEW = "playlist-review"
    COLLECTIONS = "collections"
    APPEARANCE = "appearance"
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
SHOWCASE_ID = "release-0.4.0-local-library"
SHOWCASE_VERSION = "0.4.0"
HIGHLIGHTS = (
    FeatureHighlight(
        "caption-search",
        "Find a moment by its words",
        "Open Transcript in the player to search saved captions. "
        "Select a timestamp to jump straight to that line.",
        NativePreview.CAPTION_SEARCH,
        recording="caption-search.mp4",
        poster="caption-search.jpg",
        play_label="Play caption search demo",
    ),
    FeatureHighlight(
        "playlist-review",
        "See what’s missing",
        "Review playlist checks your Library and selects new and missing videos. "
        "You confirm the count before downloading.",
        NativePreview.PLAYLIST_REVIEW,
        recording="playlist-review.mp4",
        poster="playlist-review.jpg",
        play_label="Play playlist review demo",
    ),
    FeatureHighlight(
        "collections",
        "Sort videos into collections",
        "Choose Organize in Library and type to filter your collections. "
        "Pick a match or enter a new name, then choose Save.",
        NativePreview.COLLECTIONS,
        recording="collections.mp4",
        poster="collections.jpg",
        play_label="Play collections demo",
    ),
    FeatureHighlight(
        "appearance",
        "Make VODForge yours",
        "In Settings → Appearance, pair a theme or custom accent "
        "with artwork, a solid color or your own image.",
        NativePreview.APPEARANCE,
        recording="appearance.mp4",
        poster="appearance.jpg",
        play_label="Play appearance demo",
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
