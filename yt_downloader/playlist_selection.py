"""The YouTube videos a user explicitly chose, in their original playlist order."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

MAX_PICKER_ITEMS = 5000


def picker_playlist_id(url: str) -> str:
    try:
        parsed = urlsplit(url.strip())
        if parsed.scheme not in {"https", "http"} or parsed.netloc.lower() not in {
            "youtube.com",
            "www.youtube.com",
            "m.youtube.com",
            "music.youtube.com",
            "youtu.be",
        }:
            return ""
        if parsed.netloc.lower() == "youtu.be":
            if not re.fullmatch(r"/[A-Za-z0-9_-]{11}/?", parsed.path):
                return ""
        elif parsed.path.rstrip("/") not in {
            "/playlist",
            "/watch",
        } and not re.fullmatch(
            r"/(?:shorts|live|embed)/[A-Za-z0-9_-]{11}/?", parsed.path
        ):
            return ""
        values = parse_qs(parsed.query).get("list", [])
    except ValueError:
        return ""
    return (
        values[0]
        if len(values) == 1 and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", values[0])
        else ""
    )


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
