"""Bounded parallel downloads using the pinned yt-dlp native fragment reader."""

from __future__ import annotations

import tempfile
import threading
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .private_files import replace_file

FRAGMENT_WORKERS = 4
_MIB = 1024 * 1024


def public_recording(info: dict) -> bool:
    return (
        not info.get("is_live")
        and info.get("live_status") in (None, "not_live", "was_live")
        and info.get("availability") in (None, "public", "unlisted")
    )


def bind_fragment_control(downloader, control_check) -> None:
    from yt_dlp.networking.exceptions import HTTPError

    fetch = downloader._download_fragment
    limited = threading.Event()
    serial = threading.Lock()

    def fetch_one(*args, **kwargs):
        # The native pool may have already queued the rest of the playlist.
        control_check()
        try:
            return fetch(*args, **kwargs)
        except HTTPError as exc:
            if exc.status == 429:
                limited.set()
            raise

    def checked_fetch(*args, **kwargs):
        if limited.is_set():
            with serial:
                return fetch_one(*args, **kwargs)
        return fetch_one(*args, **kwargs)

    downloader._download_fragment = checked_fetch


def _youtube_ranges(info):
    """Use YouTube's native DASH range layout only for known-size CDN tracks."""
    from yt_dlp.utils import update_url_query

    size = info.get("filesize")
    chunk = (info.get("downloader_options") or {}).get("http_chunk_size")
    if (
        info.get("extractor_key") != "Youtube"
        or info.get("protocol") != "https"
        or info.get("has_drm")
        or info.get("request_data")
        or not isinstance(size, int)
        or not isinstance(chunk, int)
        or not _MIB <= chunk <= 16 * _MIB
        or not chunk < size <= 4096 * chunk
    ):
        return {}
    url = info.get("url")
    if not isinstance(url, str):
        return {}
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not (parts.hostname or "").endswith(".googlevideo.com")
        or parts.netloc.lower() != parts.hostname
        or parts.path != "/videoplayback"
        or "range" in parse_qs(parts.query, keep_blank_values=True)
        or any(
            k.lower() in {"range", "authorization", "cookie", "proxy-authorization"}
            for k in (info.get("http_headers") or {})
        )
    ):
        return {}
    ranges = {}
    for start in range(0, size, chunk):
        end = min(start + chunk, size) - 1
        ranges[update_url_query(url, {"range": f"{start}-{end}"})] = (start, end)
    return ranges


class _RangeUnavailable(Exception):
    """The origin did not serve the requested representation."""


def _download_ranges(ydl, name, info, ranges, temporary, control_check):
    from yt_dlp.downloader.dash import DashSegmentsFD
    from yt_dlp.networking import Response
    from yt_dlp.networking.exceptions import HTTPError, TransportError

    network = ydl.urlopen
    stopped = threading.Event()
    state_lock = threading.Lock()
    active_responses = set()
    refused = None
    etag = None
    size = info["filesize"]

    def open_range(request):
        nonlocal refused, etag
        control_check()
        if stopped.is_set():
            raise _RangeUnavailable
        start, end = ranges[request.url]
        try:
            response = network(request)
        except HTTPError as exc:
            with state_lock:
                if exc.status not in {
                    400,
                    403,
                    405,
                    408,
                    416,
                    500,
                    501,
                    502,
                    503,
                    504,
                } or exc.response.headers.get("Retry-After"):
                    refused = exc
                stopped.set()
            exc.close()
            raise _RangeUnavailable from exc
        except TransportError as exc:
            stopped.set()
            raise _RangeUnavailable from exc
        content_range = response.headers.get("Content-Range")
        tag = response.headers.get("ETag")
        with state_lock:
            if tag and not tag.startswith("W/"):
                if etag is not None and etag != tag:
                    stopped.set()
                etag = tag
        if (
            stopped.is_set()
            or response.status not in (200, 206)
            or response.headers.get("Content-Length") != str(end - start + 1)
            or response.headers.get("Content-Encoding", "identity").lower()
            != "identity"
            or (response.status == 206 or content_range is not None)
            and content_range != f"bytes {start}-{end}/{size}"
        ):
            stopped.set()
            response.close()
            raise _RangeUnavailable
        remaining = end - start + 1
        with state_lock:
            active_responses.add(response)

        def checked_read(amount=None):
            nonlocal remaining
            if remaining == 0:
                return b""
            control_check()
            try:
                data = response.read(amount)
            except TransportError as exc:
                response.close()
                stopped.set()
                raise _RangeUnavailable from exc
            remaining -= len(data)
            if remaining < 0 or (not data and amount != 0 and remaining):
                response.close()
                stopped.set()
                raise _RangeUnavailable
            if not remaining:
                response.close()
                with state_lock:
                    active_responses.discard(response)
            return data

        body = Response(
            response, response.url, response.headers, status=response.status
        )
        body.read = checked_read
        return body

    params = {
        **ydl.params,
        "_no_ytdl_file": True,
        "continuedl": False,
        "retries": 0,
        "fragment_retries": 0,
        "skip_unavailable_fragments": False,
    }
    downloader = DashSegmentsFD(ydl, params)
    track = {
        **info,
        "protocol": "http_dash_segments",
        "fragments": [{"url": url} for url in ranges],
    }
    if track.get("http_headers") is None:
        track["http_headers"] = ydl._calc_headers(track)

    def progress(event):
        if event["status"] == "finished":
            control_check()
            if temporary.stat().st_size != size:
                raise _RangeUnavailable
            replace_file(temporary, Path(name))
        public_event = {**event, "filename": name, "info_dict": info}
        for hook in ydl._progress_hooks:
            hook(public_event)

    downloader.add_progress_hook(progress)
    ydl.urlopen = open_range
    try:
        result = downloader.download(str(temporary), track)
        if not result[0]:
            raise _RangeUnavailable
        return result
    except _RangeUnavailable:
        if refused is not None:
            raise refused
        raise
    finally:
        ydl.urlopen = network
        for response in active_responses:
            response.close()


def bind_youtube_ranges(ydl, lifetime: ExitStack, control_check) -> None:
    """Adapt only the chosen media track. All other downloads use yt-dlp as usual."""
    ordinary = ydl.dl
    staging = Path(ydl.params["paths"]["home"])

    def download(name, info, subtitle=False, test=False):
        if (
            not subtitle
            and not test
            and isinstance(name, str)
            and Path(name).parent == staging
        ):
            target = Path(name)
            ranges = _youtube_ranges(info)
            if ranges and not target.exists() and not Path(name + ".part").exists():
                # The native fragment reader can keep a handle until the outer
                # tracked operation unwinds. Keep its scratch separate from both
                # the ordinary fallback and existing resumable bytes on Windows.
                scratch = lifetime.enter_context(
                    tempfile.TemporaryDirectory(prefix="r", dir=staging)
                )
                try:
                    return _download_ranges(
                        ydl, name, info, ranges, Path(scratch) / "track", control_check
                    )
                except _RangeUnavailable:
                    control_check()
                    ydl.report_warning(
                        "The source did not serve the requested ranges. Downloading this track normally."
                    )
        return ordinary(name, info, subtitle=subtitle, test=test)

    ydl.dl = download
    lifetime.callback(setattr, ydl, "dl", ordinary)
