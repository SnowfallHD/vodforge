"""Curated product demonstrations, independent of release notes and telemetry."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Literal


class NativePreview(str, Enum):
    WELCOME = "welcome"
    FIRST_DOWNLOAD = "first-download"
    AUDIO_FORMAT = "audio-format"
    MINI_PLAYER = "mini-player"
    CAPTION_SEARCH = "caption-search"
    PLAYLIST_UPDATES = "playlist-updates"
    PLAYLIST_REVIEW = "playlist-review"
    COLLECTIONS = "collections"
    APPEARANCE = "appearance"
    YOUTUBE_ACCESS_EXPANDED = "youtube-access-expanded"
    PLAYLISTS = "playlists"
    YOUTUBE_ACCESS = "youtube-access"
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
    still: str = ""
    note: str = ""
    media_folder: Literal["whats-new", "onboarding"] = "whats-new"

    def __post_init__(self) -> None:
        if not isinstance(self.preview, NativePreview):
            raise TypeError("What's New requires a supported native preview")
        if self.media_folder not in {"whats-new", "onboarding"}:
            raise ValueError("Unknown demonstration folder")
        if bool(self.recording) != bool(self.poster) or (
            self.still and not self.recording
        ):
            raise ValueError("Recorded previews require both a clip and poster")
        for name, extension in (
            (self.recording, "mp4"),
            (self.poster, "jpg"),
            (self.still, "jpg"),
        ):
            if name and not re.fullmatch(r"[a-z0-9][a-z0-9-]*\." + extension, name):
                raise ValueError("Recorded previews require a packaged asset basename")


# These recordings teach the same controls in both the welcome tour and 0.4.0.
PLAYLIST_REVIEW = FeatureHighlight(
    "playlist-review",
    "Choose what to download",
    "Review playlist selects new and missing videos. Uncheck any you want to skip.",
    NativePreview.PLAYLIST_REVIEW,
    recording="playlist-review.mp4",
    poster="playlist-review.jpg",
    still="playlist-review-still.jpg",
)
COLLECTIONS = FeatureHighlight(
    "collections",
    "Save to a collection",
    "Open a title in Library and choose Organize. "
    "Find a collection or name a new one, then save.",
    NativePreview.COLLECTIONS,
    recording="collections.mp4",
    poster="collections.jpg",
    still="collections-still.jpg",
)

# Editorial opt-in: change this ID ONLY when intentionally shipping a new
# showcase. A new app version, patch release, or release-note edit is not enough.
# An empty highlights tuple disables the showcase. Keep copy factual and short.
SHOWCASE_ID = "release-0.4.0-local-library"
SHOWCASE_VERSION = "0.4.0"
HIGHLIGHTS = (
    FeatureHighlight(
        "caption-search",
        "Find a moment by its words",
        "Open Transcript in the player. Search saved captions and pick a time "
        "to jump to that line.",
        NativePreview.CAPTION_SEARCH,
        recording="caption-search.mp4",
        poster="caption-search.jpg",
        still="caption-search-still.jpg",
    ),
    FeatureHighlight(
        "playlist-updates",
        "Catch up on a playlist",
        "Open a saved playlist in Library → Playlists.\n"
        "Click Find new videos to pick what to download.",
        NativePreview.PLAYLIST_UPDATES,
        recording="playlist-updates.mp4",
        poster="playlist-updates.jpg",
        still="playlist-updates-still.jpg",
    ),
    COLLECTIONS,
    PLAYLIST_REVIEW,
    FeatureHighlight(
        "appearance",
        "Use your own background",
        "In Settings → Appearance, click Choose image… to add a local photo. "
        "Try it in light or dark mode.",
        NativePreview.APPEARANCE,
        recording="appearance.mp4",
        poster="appearance.jpg",
        still="appearance-still.jpg",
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
