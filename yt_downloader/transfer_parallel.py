"""Bounded recording transfers with a common version for every part of a direct track."""

from __future__ import annotations

import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from email.utils import parsedate_to_datetime
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .private_files import replace_file

FRAGMENT_WORKERS = 4
_MIB = 1024 * 1024
# Retrying stops once this long passes without a single byte arriving. The
# configured retry count alone would hold a dead connection for eight minutes.
TRANSFER_STALL_SECONDS = 180.0
# A cut full response starts over from zero, so bound how much is fetched again.
WHOLE_TRACK_RESTARTS = 4
_RETRY_POLL_SECONDS = 0.1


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


def _youtube_chunk_size(info):
    """Recognize the selected finite YouTube recording and its provider chunk size."""
    chunk = (info.get("downloader_options") or {}).get("http_chunk_size")
    if (
        info.get("extractor_key") != "Youtube"
        or info.get("protocol") != "https"
        or info.get("has_drm")
        or info.get("request_data")
        or type(chunk) is not int
        or not _MIB <= chunk <= 16 * _MIB
    ):
        return None
    if _googlevideo_query(info.get("url")) is None or any(
        k.lower() in {"range", "authorization", "cookie", "proxy-authorization"}
        for k in (info.get("http_headers") or {})
    ):
        return None
    return chunk


def _googlevideo_query(url):
    if not isinstance(url, str):
        return None
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not (parts.hostname or "").endswith(".googlevideo.com")
        or parts.netloc.lower() != parts.hostname
        or parts.path != "/videoplayback"
    ):
        return None
    query = parse_qs(parts.query, keep_blank_values=True)
    return None if "range" in query else query


def youtube_media_revision(info: dict) -> tuple[str, str, int, int] | None:
    """Identify the CDN edition across a renewed URL using its signed media fields."""
    query = _googlevideo_query(info.get("url"))
    if query is None:
        return None
    # The exact rendition is also compared. Some video URLs sign its media ID,
    # size and microsecond revision without listing itag in sparams.
    required = {"id", "clen", "lmt"}
    if (
        any(
            len(query.get(key, ())) != 1 or not query[key][0]
            for key in (*required, "itag", "sparams")
        )
        or not any(
            len(query.get(k, ())) == 1 and query[k][0] for k in ("sig", "signature")
        )
        or not required <= set(query["sparams"][0].split(","))
        or not re.fullmatch(r"[1-9][0-9]{0,17}", query["clen"][0])
        or not re.fullmatch(r"[0-9]{15,16}", query["lmt"][0])
    ):
        return None
    size = int(query["clen"][0])
    if info.get("filesize") is not None and size != info["filesize"]:
        return None
    return query["id"][0], query["itag"][0], size, int(query["lmt"][0])


def _version_validator(headers, info):
    """Prefer a strong ETag. A CDN date must also match the signed media revision."""
    tag = headers.get("ETag")
    if tag is not None:
        return tag if re.fullmatch(r'"[!#-~]{0,256}"', tag) else None
    modified = headers.get("Last-Modified")
    date = headers.get("Date")
    if not modified or not date:
        return None
    revision = youtube_media_revision(info)
    if not revision:
        return None
    try:
        modified_date = parsedate_to_datetime(modified)
        response_date = parsedate_to_datetime(date)
        if (
            modified_date.tzinfo is not None
            and response_date.tzinfo is not None
            and int(modified_date.timestamp()) == revision[3] // 1_000_000
            and (response_date - modified_date).total_seconds() >= 60
        ):
            return modified
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    return None


class _IncompleteTrack(Exception):
    """A media response ended before its declared extent."""


class _TransferRetries:
    """Apply yt-dlp's configured retry count and waits to one selected track."""

    def __init__(self, params, control_check, on_retry):
        self.limit = params.get("retries") or 0
        self._sleep = (params.get("retry_sleep_functions") or {}).get("http")
        self._control_check = control_check
        self._on_retry = on_retry
        self._lock = threading.Lock()
        self._last_byte = time.monotonic()
        self.count = 0

    def received(self):
        self._last_byte = time.monotonic()

    def wait(self, attempt, stop=None):
        """Wait before retry number ``attempt``. False means stop trying."""
        stalled = time.monotonic() - self._last_byte
        if attempt > self.limit or stalled >= TRANSFER_STALL_SECONDS:
            return False
        with self._lock:
            self.count += 1
        self._on_retry()
        # yt-dlp numbers the first retry zero, which makes it immediate.
        delay = self._sleep(n=attempt - 1) if self._sleep else 0
        deadline = time.monotonic() + (delay or 0)
        while True:
            self._control_check()
            if stop is not None and stop.is_set():
                return False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            time.sleep(min(_RETRY_POLL_SECONDS, remaining))


def _retryable(error):
    """A dropped connection or a server fault, never a refusal."""
    from yt_dlp.networking.exceptions import HTTPError, TransportError

    if isinstance(error, HTTPError):
        return error.status == 408 or error.status >= 500
    return isinstance(error, TransportError)


def _copy_bytes(response, output, count, advance, control_check, stop=None):
    while count:
        control_check()
        if stop is not None and stop.is_set():
            return
        block = response.read(min(count, 256 * 1024))
        if not block or len(block) > count:
            raise _IncompleteTrack
        if output.write(block) != len(block):
            raise OSError("The selected media track could not be written completely.")
        advance(len(block))
        count -= len(block)


def _matches_extent(response, url, start, end, size):
    return (
        response.status == 206
        and response.url == url
        and response.headers.get("Content-Range") == f"bytes {start}-{end}/{size}"
        and response.headers.get("Content-Length") == str(end - start + 1)
        and response.headers.get("Content-Encoding", "identity").lower() == "identity"
    )


def _whole_response(response, size):
    extent = response.headers.get("Content-Range")
    return (
        (response.status == 200 and extent is None)
        or (response.status == 206 and extent == f"bytes 0-{size - 1}/{size}")
    ) and (
        response.headers.get("Content-Length", str(size)) == str(size)
        and response.headers.get("Content-Encoding", "identity").lower() == "identity"
    )


def _download_track(downloader, name, info, *, chunk, control_check):
    from yt_dlp.networking import Request
    from yt_dlp.networking.exceptions import HTTPError, TransportError
    from yt_dlp.utils import DownloadError

    ydl = downloader.ydl
    size = info["filesize"]
    headers = {
        **(info.get("http_headers") or ydl._calc_headers(info)),
        "Accept-Encoding": "identity",
    }
    target = Path(name)
    url = info["url"]
    started = time.monotonic()
    received = 0
    method = "ranges"
    lock = threading.Lock()
    stop = threading.Event()

    def progress(amount=0, *, finished=False):
        nonlocal received
        with lock:
            received += amount
            elapsed = max(time.monotonic() - started, 0.001)
            event = {
                "status": "finished" if finished else "downloading",
                "filename": name,
                "info_dict": info,
                "downloaded_bytes": received,
                "total_bytes": size,
                "elapsed": elapsed,
                "speed": received / elapsed,
                "vodforge_transfer": {"method": method, "retries": retries.count},
            }
            if amount:
                retries.received()
            downloader._hook_progress(event, info)

    retries = _TransferRetries(downloader.params, control_check, progress)

    def read_extent(response, output, count, advance=progress):
        _copy_bytes(response, output, count, advance, control_check, stop)
        if not stop.is_set() and response.read(1):
            raise _IncompleteTrack

    def request(start, end, version=None):
        conditional = {"If-Range": version} if version else {}
        return Request(
            url, headers={**headers, "Range": f"bytes={start}-{end}", **conditional}
        )

    def copy_ranges(temporary, original, version):
        offsets = iter(range(chunk, size, chunk))

        def fetch_extent(part, start, response=None):
            """Fetch one part, keeping the others when its connection drops."""
            nonlocal received
            end = min(start + chunk, size) - 1
            attempt = 0
            while not stop.is_set():
                control_check()
                copied = 0

                def advance(amount):
                    nonlocal copied
                    copied += amount
                    progress(amount)

                try:
                    if response is None:
                        response = ydl.urlopen(request(start, end, version))
                    with response:
                        if not _matches_extent(response, url, start, end, size) or (
                            _version_validator(response.headers, info) != version
                        ):
                            stop.set()
                            return
                        part.seek(start)
                        read_extent(response, part, end - start + 1, advance)
                    return
                except (HTTPError, TransportError) as exc:
                    refused = isinstance(exc, HTTPError)
                    if refused and exc.status in (403, 429):
                        stop.set()
                        raise
                    if refused:
                        exc.close()
                    attempt += 1
                    if not _retryable(exc):
                        stop.set()
                        return
                    with lock:
                        received -= copied
                    response = None
                    if not retries.wait(attempt, stop):
                        stop.set()
                except _IncompleteTrack:
                    stop.set()

        def fetch():
            with temporary.open("r+b", buffering=0) as part:
                while not stop.is_set():
                    with lock:
                        start = next(offsets, None)
                    if start is None:
                        return
                    fetch_extent(part, start)

        workers = max(
            1,
            min(
                FRAGMENT_WORKERS,
                ydl.params.get("concurrent_fragment_downloads", 1),
                (size + chunk - 1) // chunk,
            ),
        )
        with temporary.open("xb", buffering=0) as first, ExitStack() as active:
            pending = []
            if workers > 1:
                pool = active.enter_context(ThreadPoolExecutor(max_workers=workers - 1))
                pending = [pool.submit(fetch) for _ in range(workers - 1)]
            try:
                fetch_extent(first, 0, original)
                fetch()
                for task in pending:
                    task.result()
            finally:
                if received != size:
                    stop.set()

    def copy_whole(response, temporary):
        if not _whole_response(response, size):
            raise DownloadError(
                "The source returned an incomplete full media response."
            )
        with temporary.open("wb", buffering=0) as output:
            read_extent(response, output, size)

    control_check()
    with tempfile.TemporaryDirectory(prefix="r", dir=target.parent) as scratch:
        temporary = Path(scratch) / "track"
        attempt = 0
        while True:
            try:
                first = ydl.urlopen(request(0, chunk - 1))
                break
            except (HTTPError, TransportError) as exc:
                refused = isinstance(exc, HTTPError)
                if refused and not _retryable(exc) and exc.status not in (400, 416):
                    raise
                if refused:
                    exc.close()
                attempt += 1
                if not _retryable(exc) or not retries.wait(attempt):
                    first = None
                    break
        try:
            if first is not None:
                with first:
                    if _whole_response(first, size):
                        method = "whole"
                        copy_whole(first, temporary)
                    elif _matches_extent(first, url, 0, chunk - 1, size):
                        version = _version_validator(first.headers, info)
                        if version:
                            copy_ranges(temporary, first, version)
        except (_IncompleteTrack, TransportError):
            stop.set()

        if received != size or stop.is_set():
            ydl.report_warning(
                "Restarting the selected media track from a single response because its ranges could not be verified."
            )
            stop.clear()
            method = "whole"
            attempt = restarts = 0
            while True:
                control_check()
                received = 0
                try:
                    with ydl.urlopen(Request(url, headers=headers)) as whole:
                        copy_whole(whole, temporary)
                    break
                except (_IncompleteTrack, HTTPError, TransportError) as exc:
                    if isinstance(exc, HTTPError):
                        if not _retryable(exc):
                            raise
                        exc.close()
                    attempt += 1
                    restarts += received > 0
                    if restarts > WHOLE_TRACK_RESTARTS or not retries.wait(attempt):
                        raise DownloadError(
                            "The full media transfer was interrupted before the track could be verified."
                        ) from exc
        control_check()
        if received != size or temporary.stat().st_size != size:
            raise DownloadError(
                "The complete selected media track could not be verified."
            )
        replace_file(temporary, target)
        progress(finished=True)
    return True


def bind_youtube_ranges(ydl, lifetime: ExitStack, control_check) -> None:
    ordinary = ydl.dl
    staging = Path(ydl.params["paths"]["home"])

    def download(name, info, subtitle=False, test=False):
        if (
            not subtitle
            and not test
            and isinstance(name, str)
            and Path(name).parent == staging
        ):
            chunk = _youtube_chunk_size(info)
            if chunk:
                from yt_dlp.downloader.http import HttpFD

                selected = ydl._copy_infodict(info)
                if selected.get("http_headers") is None:
                    selected["http_headers"] = ydl._calc_headers(selected)
                size = selected.get("filesize")
                params = ydl.params
                if type(size) is not int or size <= 0:
                    # Keep native streaming for unknown extents without ever joining
                    # unverified chunks or an old partial from a different response.
                    params = {
                        **params,
                        "http_chunk_size": 0,
                        "continuedl": False,
                        "retries": 0,
                    }
                    selected["downloader_options"] = {
                        **selected["downloader_options"],
                        "http_chunk_size": 0,
                    }
                fd = HttpFD(ydl, params)
                if type(size) is int and size > 0:
                    fd.real_download = partial(
                        _download_track,
                        fd,
                        chunk=min(chunk, size),
                        control_check=control_check,
                    )
                for hook in ydl._progress_hooks:
                    fd.add_progress_hook(hook)
                # FileDownloader.download owns the provider's available_at timestamp,
                # configured waits and existing-file policy before opening any request.
                return fd.download(name, selected)
        return ordinary(name, info, subtitle=subtitle, test=test)

    ydl.dl = download
    lifetime.callback(setattr, ydl, "dl", ordinary)
