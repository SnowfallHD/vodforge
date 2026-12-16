"""Qt data adapter for the Library and Watch.

Grouping and identity stay with watch_library and history. This module only
serializes those existing projections for QML.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from yt_downloader.channel_artwork import channel_request
from yt_downloader.channel_review import saved_channel_source
from yt_downloader.history import history_annotation_owner, history_archive_owner
from yt_downloader.library_state import format_duration
from yt_downloader.playback_progress import WatchedProgress
from yt_downloader.playlist_review import saved_playlist_source
from yt_downloader.watch_library import (
    WatchChannel,
    WatchRail,
    shared_channel_key,
    unique_watch_videos,
    watch_channels,
    watch_media_kind,
    watch_media_summary,
    watch_rails,
)

Artwork = Callable[[dict[str, Any], tuple[int, int], str], str]


def _group_title(group: WatchChannel | WatchRail | None) -> str:
    if isinstance(group, WatchChannel):
        return group.name
    if isinstance(group, WatchRail):
        return group.title
    return ""


def _defer_artwork(_record: dict[str, Any], _size: tuple[int, int], _role: str) -> str:
    return ""


def saved_playlist_context(item: dict[str, Any]) -> dict[str, str]:
    """Use the Library rail identity even when the playlist spans creators."""
    if not item.get("playlist_id") or not saved_playlist_source((item,)):
        return {}
    rails = watch_rails((item,), playlist_mode=True)
    if len(rails) != 1:
        return {}
    return {
        "title": " ".join(rails[0].title.split()) or "Saved playlist",
        "key": rails[0].key,
    }


def collection_picker(
    records: Sequence[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Expose explicit item and batch identities for the collection editor."""
    videos: dict[str, dict[str, Any]] = {}
    for row in records:
        if not row.get("vodforge_output_dir"):
            continue
        owner = history_annotation_owner(row)
        if owner in videos:
            videos[owner]["exportCount"] += 1
            continue
        videos[owner] = {
            "owner": owner,
            "artworkOwner": history_archive_owner(row),
            "title": str(row.get("title") or "Saved media"),
            "creator": str(row.get("channel") or row.get("uploader") or "Local media"),
            "playlist": str(row.get("playlist_title") or ""),
            "type": str(row.get("vodforge_output_type") or "MP4"),
            "exportCount": 1,
        }

    def groups(
        source: Sequence[WatchRail | WatchChannel], kind: str
    ) -> list[dict[str, Any]]:
        result = []
        for group in source:
            if kind == "playlist" and not group.key.rsplit("\0", 1)[-1]:
                continue
            indices = (index for video in group.videos for index in video.indices)
            owners = list(
                dict.fromkeys(
                    history_annotation_owner(records[index])
                    for index in indices
                    if history_annotation_owner(records[index]) in videos
                )
            )
            if not owners:
                continue
            result.append(
                {
                    "title": _group_title(group),
                    "kind": kind,
                    "owners": owners,
                    "count": len(owners),
                    "artworkOwner": videos[owners[0]]["artworkOwner"],
                }
            )
        return result

    return {
        "videos": list(videos.values()),
        "playlists": groups(watch_rails(records, playlist_mode=True), "playlist"),
        "channels": groups(watch_channels(records), "channel"),
    }


def _media(record: dict[str, Any], index: int, artwork: Artwork) -> dict[str, Any]:
    return {
        "index": index,
        "owner": history_archive_owner(record),
        "title": str(record.get("title") or "Saved media"),
        "creator": str(
            record.get("channel") or record.get("uploader") or "Local media"
        ),
        "type": str(record.get("vodforge_output_type") or "MP4"),
        "duration": format_duration(record.get("duration")),
        "artwork": artwork(record, (320, 180), "media"),
        "category": str(record.get("vodforge_user_category") or ""),
    }


def _group(
    record: dict[str, Any],
    key: str,
    title: str,
    count: int,
    kind: str,
    artwork: Artwork,
) -> dict[str, Any]:
    return {
        "key": key,
        "owner": history_archive_owner(record),
        "title": title,
        "count": count,
        "kind": kind,
        "artwork": artwork(
            record,
            (160, 160) if kind == "channel" else (480, 200),
            "avatar" if kind == "channel" else "playlist",
        ),
    }


def _channel_record(
    records: Sequence[dict[str, Any]], channel: WatchChannel
) -> dict[str, Any]:
    """Prefer a saved copy that can resolve the actual channel artwork."""
    return next(
        (
            records[i]
            for video in channel.videos
            for i in video.indices
            if records[i].get("channel_avatar_path") or channel_request(records[i])
        ),
        records[channel.videos[0].indices[0]],
    )


def _channel_profile(
    records: Sequence[dict[str, Any]], channel: WatchChannel
) -> dict[str, str]:
    return {
        "key": channel.key,
        "title": channel.name,
        "owner": history_archive_owner(_channel_record(records, channel)),
        "initial": channel.name[:1].upper(),
    }


def _library_group(
    group: Any, kind: str, records: Sequence[dict[str, Any]], artwork: Artwork
) -> dict[str, Any]:
    indices = tuple(index for video in group.videos for index in video.indices)
    first = (
        _channel_record(records, group) if kind == "channel" else records[indices[0]]
    )
    audio = sum(watch_media_kind(records[index]) == "audio" for index in indices)
    result = _group(
        first,
        group.key,
        group.name if kind == "channel" else group.title,
        len(indices),
        kind,
        artwork,
    )
    result["videoCount"] = len(indices) - audio
    result["audioCount"] = audio
    result["owners"] = [history_archive_owner(records[index]) for index in indices]
    parts = [f"{len(indices)} item" + ("s" if len(indices) != 1 else "")]
    if len(indices) - audio:
        videos = len(indices) - audio
        parts.append(f"{videos} video" + ("s" if videos != 1 else ""))
    if audio:
        parts.append(f"{audio} audio")
    result["summary"] = " · ".join(parts)
    return result


def _channel_playlists(
    channel: WatchChannel, playlists: Sequence[WatchRail]
) -> tuple[WatchRail, ...]:
    """Named playlists saved entirely from this channel, like the header link."""
    owned = {index for video in channel.videos for index in video.indices}
    return tuple(
        rail
        for rail in playlists
        if rail.videos
        and all(index in owned for video in rail.videos for index in video.indices)
    )


def _playlist_channel(
    records: Sequence[dict[str, Any]],
    group: WatchRail | WatchChannel | None,
    channels: Sequence[WatchChannel],
) -> dict[str, str]:
    if not isinstance(group, WatchRail):
        return {}
    key = shared_channel_key(records, group)
    channel = next((item for item in channels if item.key == key), None)
    if not channel or not channel.videos:
        return {}
    return _channel_profile(records, channel)


def library_scene(
    records: Sequence[dict[str, Any]],
    route: str,
    group_key: str = "",
    group_kind: str = "",
    artwork: Artwork = lambda _record, _size, _role: "",
    query: str = "",
    category: str = "",
    sort: str = "recent",
    *,
    defer_media_artwork: bool = False,
    defer_group_artwork: bool = False,
    media_type: str = "All",
) -> dict[str, Any]:
    """Group saved items by channel, playlist and collection."""
    saved = [
        (index, record)
        for index, record in enumerate(records)
        if record.get("vodforge_output_dir")
    ]
    audio = [
        (index, record)
        for index, record in saved
        if str(record.get("vodforge_output_type") or "").casefold()
        in {"mp3", "m4a", "original audio"}
    ]
    audio_indices = {index for index, _ in audio}
    # A title filter applies to the list below the header. It cannot change
    # a group's source or turn a mixed playlist into a single creator.
    group_query = "" if route == "group" else query
    channels = watch_channels(records, query=group_query)
    playlists = watch_rails(records, query=group_query, playlist_mode=True)
    named_playlists = tuple(rail for rail in playlists if rail.key.rsplit("\0", 1)[-1])
    collections = watch_rails(records, collection_mode=True, query=query)
    counts = {
        "all": len(saved),
        "channels": len(channels),
        "playlists": len(named_playlists),
        "videos": len(saved) - len(audio),
        "audio": len(audio),
    }
    groups: list[dict[str, Any]] = []
    group_image = _defer_artwork if defer_group_artwork else artwork
    if route == "channels":
        groups = [
            _library_group(channel, "channel", records, group_image)
            for channel in channels
            if channel.videos
        ]
    elif route in {"playlists", "collections", "home"}:
        chosen = collections if route == "collections" else named_playlists
        if route == "home":
            chosen = collections or named_playlists
        groups = [
            _library_group(
                rail,
                "collection" if chosen is collections else "playlist",
                records,
                group_image,
            )
            for rail in chosen
            if rail.videos
        ]
    group_title = ""
    playlist_source = ""
    playlist_channel = {}
    channel_profile = {}
    channel_owner = ""
    media_heading = ""
    if route == "audio":
        media = audio
    elif route == "videos":
        media = [
            (index, record) for index, record in saved if index not in audio_indices
        ]
    elif route == "group":
        candidates = (
            channels
            if group_kind == "channel"
            else collections
            if group_kind == "collection"
            else playlists
        )
        selected = next((group for group in candidates if group.key == group_key), None)
        group_title = _group_title(selected)
        indices = (
            {index for video in selected.videos for index in video.indices}
            if selected is not None
            else set()
        )
        media = [(index, record) for index, record in saved if index in indices]
        if group_kind == "playlist":
            playlist_source = saved_playlist_source([record for _, record in media])
            playlist_channel = _playlist_channel(records, selected, channels)
        elif isinstance(selected, WatchChannel):
            channel_profile = _channel_profile(records, selected)
            media_heading = watch_media_summary(records, selected.videos).heading
            # Type and collection filters describe individual saved files.
            if media_type == "All" and not category:
                words = query.casefold().split()
                groups = [
                    _library_group(rail, "playlist", records, group_image)
                    for rail in _channel_playlists(selected, named_playlists)
                    if all(word in rail.title.casefold() for word in words)
                ]
            # Pass just a local owner to QML. Re-resolve it against current
            # history before starting a provider request.
            profile_record = _channel_record(records, selected)
            if saved_channel_source(profile_record):
                channel_owner = channel_profile["owner"]
            else:
                channel_owner = next(
                    (
                        history_archive_owner(row)
                        for _, row in media
                        if saved_channel_source(row)
                    ),
                    "",
                )
    elif route in {"channels", "playlists", "collections"}:
        media = []
    else:
        media = saved
    if media_type != "All":
        audio_types = {"mp3", "m4a", "original audio"}
        media = [
            (index, record)
            for index, record in media
            if (
                media_type == "Audio"
                and str(record.get("vodforge_output_type") or "").casefold()
                in audio_types
            )
            or (
                media_type == "Videos"
                and str(record.get("vodforge_output_type") or "").casefold()
                not in audio_types
            )
            or str(record.get("vodforge_output_type") or "MP4") == media_type
        ]
    if query:
        terms = query.casefold().split()
        media = [
            (index, record)
            for index, record in media
            if all(
                term
                in " ".join(
                    str(record.get(field) or "")
                    for field in (
                        "title",
                        "channel",
                        "uploader",
                        "description",
                        "vodforge_user_note",
                        "vodforge_user_tags",
                        "vodforge_user_category",
                    )
                ).casefold()
                for term in terms
            )
        ]
    if category:
        media = [
            (index, record)
            for index, record in media
            if str(record.get("vodforge_user_category") or "") == category
        ]
    if sort == "title":
        media.sort(key=lambda pair: str(pair[1].get("title") or "").casefold())
    elif sort == "playlist" and route == "group" and group_kind == "playlist":

        def position(pair: tuple[int, dict[str, Any]]) -> int:
            value = pair[1].get("playlist_index")
            return value if type(value) is int and value > 0 else 2**63

        media.sort(key=position)
    media_image = _defer_artwork if defer_media_artwork else artwork
    return {
        "route": route,
        "recordCount": len(records),
        "counts": counts,
        "groups": groups,
        "media": [_media(record, index, media_image) for index, record in media],
        "groupTitle": group_title,
        "groupKey": group_key,
        "mediaHeading": media_heading,
        "playlistSource": playlist_source,
        "playlistChannel": playlist_channel,
        "channelProfile": channel_profile,
        "channelOwner": channel_owner,
        "isPlaylist": route == "group" and group_kind == "playlist",
    }


def watch_progress(progress: WatchedProgress | None) -> dict[str, Any]:
    """Project the ledger's observed position without selecting a new hero."""
    resume = bool(progress and progress.can_resume())
    return {
        "resume": resume,
        "progress": progress.fraction if resume and progress else 0.0,
        "progressLabel": (
            format_duration(progress.position)
            + " / "
            + format_duration(progress.duration)
            if resume and progress
            else ""
        ),
    }


def watch_scene(
    records: Sequence[dict[str, Any]],
    route: str,
    artwork: Artwork = lambda _record, _size, _role: "",
    group_key: str = "",
    group_kind: str = "",
    query: str = "",
    progress_for: Callable[[dict[str, Any]], Any] | None = None,
    *,
    defer_media_artwork: bool = False,
    defer_group_artwork: bool = False,
    defer_hero_artwork: bool = False,
    channel_profile: Callable[[dict[str, Any]], dict[str, str]] | None = None,
) -> dict[str, Any]:
    query = query.strip()
    effective_route = "videos" if query else route
    channels = watch_channels(records, query=query)
    playlists = watch_rails(records, query=query, playlist_mode=True)
    named_playlists = tuple(rail for rail in playlists if rail.key.rsplit("\0", 1)[-1])
    collections = watch_rails(records, collection_mode=True, query=query)
    selected = None
    if effective_route == "group":
        candidates = (
            channels
            if group_kind == "channel"
            else collections
            if group_kind == "collection"
            else playlists
        )
        selected = next((group for group in candidates if group.key == group_key), None)
    source_videos = (
        selected.videos
        if selected is not None
        else ()
        if effective_route == "group"
        else tuple(video for rail in playlists for video in rail.videos)
    )
    videos = unique_watch_videos(records, source_videos)
    if effective_route != "group":
        # History is newest first. Rail construction sorts by playlist position
        # and title; restore recency for Recently Added and its See All view.
        # Use every variant for recency while retaining playback preference.
        videos = tuple(sorted(videos, key=lambda video: min(video.indices)))
    media_image = _defer_artwork if defer_media_artwork else artwork
    group_image = _defer_artwork if defer_group_artwork else artwork
    hero_image = _defer_artwork if defer_hero_artwork else artwork
    media = [
        {
            **_media(records[video.indices[0]], video.indices[0], media_image),
            "queueKey": video.key,
        }
        for video in videos
        if video.indices
    ]
    resumable = [
        (video, progress)
        for video in videos
        if progress_for is not None
        and (progress := progress_for(records[video.indices[0]])) is not None
        and progress.can_resume()
    ]
    featured = (
        max(resumable, key=lambda item: item[1].updated_at)[0]
        if resumable
        else videos[0]
        if videos
        else None
    )
    hero_record = records[featured.indices[0]] if featured is not None else None
    hero_progress = (
        progress_for(hero_record)
        if hero_record is not None and progress_for is not None
        else None
    )
    hero = (
        {
            **_media(hero_record, featured.indices[0], hero_image),
            "description": str(hero_record.get("description") or ""),
            "duration": format_duration(hero_record.get("duration")),
            "kind": watch_media_kind(hero_record),
            "playlist": next(
                (rail.title for rail in named_playlists if featured in rail.videos), ""
            ),
            **watch_progress(hero_progress),
            # The dim backdrop can reuse the card asset. A second high-resolution
            # request would sit ahead of visible cards in the serialized lane.
            "backdrop": hero_image(hero_record, (320, 180), "media"),
        }
        if hero_record is not None and featured is not None
        else {}
    )
    group_record = (
        _channel_record(records, selected)
        if isinstance(selected, WatchChannel)
        else records[selected.videos[0].indices[0]]
        if selected is not None and selected.videos
        else None
    )
    group_playlists = (
        _channel_playlists(selected, named_playlists)
        if isinstance(selected, WatchChannel)
        else ()
    )
    group_playlist_count = len(group_playlists)
    group_summary = (
        watch_media_summary(records, selected.videos).label
        if selected is not None
        else ""
    )
    group_creators = (
        {
            str(
                records[video.indices[0]].get("channel")
                or records[video.indices[0]].get("uploader")
                or ""
            )
            for video in selected.videos
            if video.indices
        }
        - {""}
        if selected is not None and group_kind != "channel"
        else set()
    )
    return {
        "route": effective_route,
        "query": query,
        "groupKind": group_kind,
        "groupTitle": _group_title(selected),
        "playlistChannel": _playlist_channel(records, selected, channels)
        if group_kind == "playlist"
        else {},
        "groupDescription": (
            str(
                group_record.get("channel_description")
                or (
                    channel_profile(group_record).get("description")
                    if channel_profile
                    else ""
                )
                or ""
            )
            if group_record is not None and group_kind == "channel"
            else ""
        ),
        "groupCount": len(videos),
        "groupPlaylists": [
            _group(
                records[rail.videos[0].indices[0]],
                rail.key,
                rail.title,
                len(rail.videos),
                "playlist",
                group_image,
            )
            for rail in group_playlists
        ],
        "groupSubtitle": (
            (next(iter(group_creators)) + "  ·  " if len(group_creators) == 1 else "")
            + group_summary
            + " saved"
            if selected is not None and group_kind != "channel"
            else ""
        ),
        "groupCountLabel": (
            group_summary
            + (
                f"  ·  {group_playlist_count} playlist"
                + ("s" if group_playlist_count != 1 else "")
                if group_playlist_count
                else ""
            )
            if selected is not None and group_kind == "channel"
            else ""
        ),
        "groupAvatar": hero_image(group_record, (150, 150), "avatar")
        if group_record is not None and group_kind == "channel"
        else "",
        "groupBanner": hero_image(group_record, (1100, 350), "banner")
        if group_record is not None and group_kind == "channel"
        else "",
        "groupFirstOwner": history_archive_owner(group_record)
        if group_record is not None
        else "",
        "hero": hero,
        "channels": [
            _group(
                _channel_record(records, channel),
                channel.key,
                channel.name,
                len(channel.videos),
                "channel",
                group_image,
            )
            for channel in channels
            if channel.videos
        ],
        "playlists": [
            _group(
                records[rail.videos[0].indices[0]],
                rail.key,
                rail.title,
                len(rail.videos),
                "playlist",
                group_image,
            )
            for rail in named_playlists
            if rail.videos
        ],
        "collections": [
            _group(
                records[rail.videos[0].indices[0]],
                rail.key,
                rail.title,
                len(rail.videos),
                "collection",
                group_image,
            )
            for rail in collections
            if rail.videos
        ],
        "videos": media,
        "queueKeys": [video.key for video in videos],
        "queueKind": "channel" if group_kind == "channel" else "playlist",
    }
