"""On-demand comparison of a YouTube channel and the saved Library.

Only the canonical uploads playlist can supply a video selection. A channel's
Playlists tab links to separate reviews, never to a bulk download.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Generator, Sequence
from itertools import islice
from typing import Any

from .archive_browser import media_source_identity
from .channel_artwork import channel_request
from .download_service import playlist_choice_rows
from .history import sanitize_durable_text
from .playlist_selection import YouTubeLink, youtube_link

CHANNEL_WINDOW = 100
Row = dict[str, Any]


class ChannelPages:
    """Keep one lazy listing per tab. No network lock or worker waits for a scroll."""

    def __init__(self) -> None:
        self._streams: dict[str, Generator[Row]] = {}
        self._lock = threading.Lock()
        self._closed = False

    @staticmethod
    def _batches(url: str, factory: Callable[..., Any], options: Row) -> Generator[Row]:
        with factory(options) as client:
            try:
                if youtube_link(url).video:
                    # Resolve the owner of a legacy record without opening a feed.
                    owner = client.extract_info(url, download=False)
                    if not isinstance(owner, dict) or owner.get("entries") is not None:
                        raise ValueError("No video owner was returned.")
                    yield {"id": owner.get("id"), "channel_id": owner.get("channel_id")}
                    return
                info = client.extract_info(url, download=False, process=False)
                if (
                    not isinstance(info, dict)
                    or info.get("_type") != "playlist"
                    or "entries" not in info
                ):
                    raise ValueError("No channel listing was returned.")
                entries = iter(info["entries"])
                total = info.get("playlist_count")
                offset = 0
                while True:
                    batch = list(islice(entries, CHANNEL_WINDOW))
                    offset += len(batch)
                    more = len(batch) == CHANNEL_WINDOW and (
                        type(total) is not int or offset < total
                    )
                    yield {**info, "entries": batch, "more": more}
                    if not more:
                        break
            finally:
                # A long-lived, read-only listing must not write an older
                # cookie jar back over the user's file on dismissal.
                if options.get("cookiefile"):
                    client.params["cookiefile"] = None

    def read(
        self, url: str, factory: Callable[..., Any], options: Row, *, more: bool
    ) -> Row:
        # Only the preview worker advances iterators. Dismissal can retire
        # idle iterators immediately, leaving an in-flight one to that worker.
        with self._lock:
            if self._closed:
                raise InterruptedError
            stream = self._streams.pop(url, None)
        if stream is None:
            if more:
                raise RuntimeError("Reopen the channel to refresh its listing.")
            stream = self._batches(url, factory, options)
        try:
            page = next(stream)
            if page.get("more"):
                with self._lock:
                    if not self._closed:
                        self._streams[url] = stream
                        stream = None
            return page
        finally:
            if stream is not None:
                stream.close()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            idle, self._streams = self._streams, {}
        for stream in idle.values():
            stream.close()


def _uploads(channel_id: str) -> str:
    if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel_id):
        raise ValueError("Couldn’t identify the YouTube channel for this video.")
    return YouTubeLink(playlist="UU" + channel_id[2:]).public_url()


def saved_channel_source(row: Row) -> str:
    """Use an authoritative channel ID or resolve an exact legacy video on demand."""
    if not row.get("vodforge_output_dir"):
        return ""
    provider, video = media_source_identity(row)
    link = youtube_link(str(row.get("webpage_url") or row.get("original_url") or ""))
    if provider != "youtube" or len(video) != 11 or video != link.video:
        return ""
    request = channel_request(row)
    if request:
        url, channel_id = request
        if channel_id or "/channel/" in url:
            return _uploads(channel_id or url.rsplit("/", 1)[-1])
    return YouTubeLink(video=video).public_url()


def _playlists(info: Row, channel: str, saved: set[str]) -> list[Row]:
    if info.get("id") != channel or info.get("channel_id", channel) != channel:
        raise ValueError("The listing belongs to a different channel.")
    items = {}
    for entry in info["entries"][:CHANNEL_WINDOW]:
        if not isinstance(entry, dict) or entry.get("ie_key") != "YoutubeTab":
            continue
        link = youtube_link(str(entry.get("url") or ""))
        key = link.playlist
        if (
            not key
            or key.startswith(("RD", "UU"))
            or link.video
            or key != entry.get("id")
            or entry.get("channel_id", channel) != channel
            or key in items
        ):
            continue
        items[key] = {
            "source": link.public_url(),
            "title": sanitize_durable_text(entry.get("title") or key)[:500],
            "saved": key in saved,
        }
    return sorted(items.values(), key=lambda item: item["saved"])


def _videos(
    info: Row, url: str, channel: str, saved: set[str], previous: list[Row]
) -> list[Row]:
    if (
        info.get("id") != youtube_link(url).playlist
        or info.get("channel_id", channel) != channel
    ):
        raise ValueError("The uploads belong to a different channel.")
    # Keep provider positions, including unavailable entries. The full count
    # can exceed the picker cap and should never pad this recent window.
    entries = [
        row
        if isinstance(row, dict) and row.get("channel_id", channel) == channel
        else None
        for row in info["entries"][:CHANNEL_WINDOW]
    ]
    rows = (
        playlist_choice_rows({"id": info["id"], "entries": entries}, url)
        if entries
        else []
    )
    if len(rows) > CHANNEL_WINDOW:
        raise ValueError("Conflicting upload positions.")
    seen = {item["id"] for item in previous if item["id"]}
    for row in rows:
        row["position"] += len(previous)
        video = row["id"]
        state = "unavailable" if not video else "saved" if video in saved else "new"
        row.update(
            state=state,
            repeated=video in seen,
            suggested=state == "new" and video not in seen,
        )
        if video:
            seen.add(video)
    return rows


def review_channel(
    seed: str,
    history: Sequence[Row],
    lookup: Callable[[str], Row],
    *,
    previous: Row | None = None,
    more: str = "",
) -> Row:
    """Compare saved IDs, independent of local file health and output settings."""
    link = youtube_link(seed)
    if (
        link.video
        and len(link.video) == 11
        and seed == YouTubeLink(video=link.video).public_url()
    ):
        video = lookup(seed)
        if video.get("id") != link.video or video.get("entries") is not None:
            raise ValueError(
                "YouTube returned a different video. Try another saved title."
            )
        source = _uploads(str(video.get("channel_id") or ""))
    elif (
        re.fullmatch(r"UU[A-Za-z0-9_-]{22}", link.playlist)
        and seed == link.public_url()
        and not link.video
    ):
        source = seed
    else:
        raise ValueError("Choose a saved YouTube channel.")
    identity = "UC" + youtube_link(source).playlist[2:]
    videos: set[str] = set()
    lists: set[str] = set()
    for row in history:
        provider, identifier = media_source_identity(row)
        if provider == "youtube" and row.get("vodforge_output_dir"):
            videos.add(identifier)
            lists.add(str(row.get("playlist_id") or ""))
    previous = previous or {}
    channel: Row = {"playlists": [], **previous.get("channel", {})}
    rows: list[Row] = previous.get("rows", [])
    title = previous.get("title", "")
    for kind, url in (
        ("videos", source),
        ("playlists", "https://www.youtube.com/channel/" + identity + "/playlists"),
    ):
        if more and more != kind:
            continue
        try:
            info = lookup(url)
            entries = info.get("entries")
            if not isinstance(entries, list):
                raise TypeError("Missing channel listing.")
            if kind == "videos":
                extra = _videos(info, source, identity, videos, rows)
                if entries and not any(row["id"] for row in extra):
                    raise ValueError("No confirmed video links.")
                rows = rows + extra
                title = sanitize_durable_text(info.get("title") or "")[:500]
            else:
                playlists = _playlists(info, identity, lists)
                if entries and not playlists:
                    raise ValueError("No confirmed playlist links.")
                known = {item["source"] for item in channel["playlists"]}
                channel["playlists"] = channel["playlists"] + [
                    item for item in playlists if item["source"] not in known
                ]
            channel[kind + "More"] = bool(info.get("more"))
            if info.get("channel") and not channel.get("name"):
                channel["name"] = sanitize_durable_text(info["channel"])[:160]
        except InterruptedError:
            raise
        except (ValueError, TypeError, RuntimeError, OSError):
            # The other tab is still useful when a channel hides one listing.
            channel[kind + "More"] = False
            channel[kind + "Error"] = (
                f"Couldn’t load more {kind}. Reopen the channel to try again."
                if more
                else f"Couldn’t read this channel’s {kind}. Check access and try again."
            )
    return {
        "source": source,
        "rows": rows,
        "title": title or "Channel uploads",
        "channel": channel,
    }
