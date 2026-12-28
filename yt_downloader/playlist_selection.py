"""The YouTube videos a user explicitly chose, in their original playlist order."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

MAX_PICKER_ITEMS = 5000


YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
        "www.youtu.be",
    }
)


@dataclass(frozen=True)
class YouTubeLink:
    """Identity shared by input, provider requests and persistence.

    Saved watch links can contain legacy IDs. Only full-length IDs are
    sufficient proof for a provider row or a dynamic playlist seed.
    """

    video: str = ""
    playlist: str = ""
    invalid: bool = False

    def public_url(self) -> str:
        if self.video:
            suffix = f"&list={self.playlist}" if self.playlist else ""
            return f"https://www.youtube.com/watch?v={self.video}{suffix}"
        if self.playlist:
            return f"https://www.youtube.com/playlist?list={self.playlist}"
        return ""


def youtube_link(url: str, *, strip_credentials: bool = False) -> YouTubeLink:
    try:
        parsed = urlsplit(url.strip())
        host = parsed.hostname if strip_credentials else parsed.netloc.lower()
        if parsed.scheme not in {"https", "http"} or host not in YOUTUBE_HOSTS:
            return YouTubeLink()
        query = parse_qs(parsed.query, keep_blank_values=True)
    except ValueError:
        return YouTubeLink(invalid=True)
    path = parsed.path.rstrip("/")
    videos = query.get("v", [])
    playlists = query.get("list", [])
    if host in {"youtu.be", "www.youtu.be"}:
        videos = [path.removeprefix("/"), *videos]
    elif path.startswith(("/shorts/", "/live/", "/embed/")):
        videos = [path.split("/", 2)[2], *videos]
    elif path == "/playlist":
        if videos:
            return YouTubeLink(invalid=True)
    elif path != "/watch":
        # Channel and feed paths have no individual video authority.
        return YouTubeLink(invalid=bool(playlists))
    if any(
        len(values) > 1
        or (values and not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", values[0]))
        for values in (videos, playlists)
    ):
        return YouTubeLink(invalid=True)
    return YouTubeLink(videos[0] if videos else "", playlists[0] if playlists else "")


def has_youtube_source(urls: Iterable[str]) -> bool:
    """Only a recognized video or playlist can use the current YouTube session."""
    return any(youtube_link(url).public_url() for url in urls)


def picker_playlist_id(url: str) -> str:
    link = youtube_link(url)
    if link.video and len(link.video) != 11:
        return ""
    return link.playlist


def playlist_lookup_url(url: str) -> str:
    """A Mix can need the starting video. Never forward unrelated share data."""
    playlist = picker_playlist_id(url)
    if not playlist:
        raise ValueError("Paste a YouTube playlist link first.")
    if playlist.startswith("RD"):
        return youtube_link(url).public_url()
    return YouTubeLink(playlist=playlist).public_url()


@dataclass(frozen=True)
class PlaylistSelection:
    playlist_id: str
    title: str
    items: tuple[tuple[int, str], ...]

    @classmethod
    def from_record(cls, value: object, url: str) -> PlaylistSelection:
        if (
            not isinstance(value, dict)
            or not (expected := picker_playlist_id(url))
            or value.get("playlist_id") != expected
        ):
            raise ValueError("The selected playlist no longer matches its source.")
        rows, title = value.get("items"), value.get("title")
        if (
            not isinstance(title, str)
            or len(title) > 500
            or not isinstance(rows, (list, tuple))
            or not 0 < len(rows) <= MAX_PICKER_ITEMS
        ):
            raise ValueError("Choose at least one video from this playlist.")
        items: list[tuple[int, str]] = []
        last = 0
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) != 2:
                raise ValueError("A selected playlist item is invalid.")
            position, video_id = row
            if (
                type(position) is not int
                or position <= last
                or not isinstance(video_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id)
            ):
                raise ValueError(
                    "A selected playlist item has an invalid position or video ID."
                )
            items.append((position, video_id))
            last = position
        return cls(expected, title, tuple(items))
