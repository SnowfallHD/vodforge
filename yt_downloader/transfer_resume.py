"""Reuse complete, origin-validated HLS segments from a paused attempt's staging."""

from __future__ import annotations

import hashlib
import hmac
import io
import os
import re
import threading
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

from .safe_output import UnsafeOutputPathError, open_staging_file

# The journal owns the transaction. This bounded, disposable index contains only
# hashes and offsets into yt-dlp's existing .part file, never URLs or credentials.
_INDEX = ".vf-hls-v1"
_MAX_INDEX = 4 * 1024 * 1024
_MAX_FRAGMENT = 16 * 1024 * 1024
_STRONG_TAG = re.compile(r'"[!#-~]{1,256}"')
_RECORD = re.compile(
    rb"([0-9a-f]{64}) ([0-9a-f]{64}) ([0-9]{1,18}) ([0-9]{1,8}) ([0-9a-f]{64})\n"
)
_STORAGE_ERRORS = (OSError, UnsafeOutputPathError)


def _hash(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _signature(token: str, stage: Path, row: bytes) -> bytes:
    # The output volume can be shared. Only the private run journal has this key.
    return (
        hmac.digest(token.encode(), os.fsencode(stage.name) + b"\0" + row, "sha256")
        .hex()
        .encode()
    )


def _resource_key(leaf: str, url: str) -> str:
    return _hash(f"{leaf}\0{url}".encode())


def _validator(
    response, url: str, *, first_byte: bool = False
) -> tuple[str, int] | None:
    headers = response.headers
    tag = headers.get("ETag", "")
    control = {
        v.strip().partition("=")[0]
        for v in headers.get("Cache-Control", "").lower().split(",")
    }
    media_type = headers.get("Content-Type", "").partition(";")[0].strip().lower()
    if media_type != "video/mp2t" and not (
        media_type == "application/octet-stream"
        and urlsplit(url).path.lower().endswith(".ts")
    ):
        return None
    if (
        response.status != (206 if first_byte else 200)
        or response.url != url
        or not _STRONG_TAG.fullmatch(tag)
        or headers.get("Content-Encoding", "identity").lower() != "identity"
        or headers.get("Set-Cookie")
        or control & {"private", "no-store"}
        or headers.get("Vary", "").strip() == "*"
    ):
        return None
    size = headers.get("Content-Length", "")
    if first_byte:
        content_range = re.fullmatch(
            r"bytes 0-0/([0-9]{1,8})", headers.get("Content-Range", "")
        )
        if size != "1" or content_range is None:
            return None
        size = content_range[1]
    elif headers.get("Content-Range"):
        return None
    if not re.fullmatch(r"[0-9]{1,8}", size) or not 0 < int(size) <= _MAX_FRAGMENT:
        return None
    return _hash(tag.encode("ascii")), int(size)


class FragmentResume:
    def __init__(
        self, stage: Path, token: str, predecessors: tuple[tuple[Path, str], ...]
    ):
        self.stage = stage
        self._token = token
        self.saved: dict[str, tuple[Path, str, int, int, str]] = {}
        self._partial_leaves: set[str] = set()
        self._lock = threading.Lock()
        self.reused_bytes = 0
        remaining = _MAX_INDEX
        for parent, old_token in reversed(predecessors):
            try:
                with open_staging_file(parent, _INDEX) as handle:
                    size_on_disk = os.fstat(handle.fileno()).st_size
                    if size_on_disk > remaining:
                        continue
                    remaining -= size_on_disk
                    for line in handle.read(size_on_disk).splitlines(keepends=True):
                        signature, _, row = line.partition(b" ")
                        if not hmac.compare_digest(
                            signature, _signature(old_token, parent, row)
                        ):
                            continue
                        if match := _RECORD.fullmatch(row):
                            key, tag, offset, size, digest = match.groups()
                            self.saved.setdefault(
                                key.decode(),
                                (
                                    parent,
                                    tag.decode(),
                                    int(offset),
                                    int(size),
                                    digest.decode(),
                                ),
                            )
            except _STORAGE_ERRORS:
                continue

    @property
    def recorded(self) -> bool:
        return bool(self._partial_leaves)

    def has_partial(self) -> bool:
        for leaf in self._partial_leaves:
            try:
                with open_staging_file(self.stage, leaf) as handle:
                    if os.fstat(handle.fileno()).st_size > 0:
                        return True
            except _STORAGE_ERRORS:
                continue
        return False

    def _local_segment(self, key: str, leaf: str) -> tuple[str, bytes] | None:
        record = self.saved.get(key)
        if record is None:
            return None
        stage, tag, offset, size, digest = record
        if not 0 < size <= _MAX_FRAGMENT:
            return None
        try:
            with open_staging_file(stage, leaf) as handle:
                handle.seek(offset)
                data = handle.read(size)
        except _STORAGE_ERRORS:
            return None
        if len(data) == size and _hash(data) == digest:
            return tag, data
        return None

    def _record(self, leaf, key, validator, offset: int, raw: bytes) -> None:
        tag, size = validator
        if len(raw) != size:
            return
        row = f"{key} {tag} {offset} {size} {_hash(raw)}\n".encode("ascii")
        row = _signature(self._token, self.stage, row) + b" " + row
        try:
            with open_staging_file(self.stage, _INDEX, append=True) as handle:
                if os.fstat(handle.fileno()).st_size + len(row) <= _MAX_INDEX:
                    handle.write(row)
                else:
                    return
            self._partial_leaves.add(leaf)
        except _STORAGE_ERRORS:
            pass  # A full disk or unavailable index never prevents a fresh transfer.

    def _open_segment(self, network, request, key: str, leaf: str):
        from yt_dlp.networking import Response
        from yt_dlp.networking.exceptions import HTTPError

        saved = self._local_segment(key, leaf)
        if saved is not None:
            tag, data = saved
            probe = request.copy()
            probe.headers["Range"] = "bytes=0-0"
            try:
                response = network(probe)
                if response.status == 200 and (
                    validator := _validator(response, request.url)
                ) == (tag, len(data)):
                    # Range was ignored and the entire known representation is present.
                    return response, validator
                with response:
                    if (
                        _validator(response, request.url, first_byte=True)
                        == (tag, len(data))
                        and response.read(1) == data[:1]
                    ):
                        with self._lock:
                            self.reused_bytes += len(data) - 1
                        return Response(
                            io.BytesIO(data),
                            request.url,
                            {
                                "Content-Length": str(len(data)),
                                "Content-Type": response.headers["Content-Type"],
                            },
                        ), (tag, len(data))
            except HTTPError as exc:
                # Only an unsupported range warrants a normal GET. Leave refusals,
                # throttling and transient errors to the downloader's retry policy.
                if exc.status not in {400, 405, 416, 501}:
                    raise
                exc.response.close()
        response = network(request)
        return response, _validator(response, request.url)

    def attach(self, downloader, context, lifetime: ExitStack) -> None:
        """Bind only the pinned native HLS reader and its current HTTP fragment."""
        from yt_dlp.downloader.hls import HlsFD
        from yt_dlp.networking import Request

        if not isinstance(downloader, HlsFD) or context.get("live"):
            return
        partial = Path(context["tmpfilename"])
        if partial.parent != self.stage or partial.suffix != ".part":
            return
        ydl = downloader.ydl
        private_headers = {"range", "authorization", "cookie", "proxy-authorization"}
        if private_headers.intersection(
            h.lower() for h in (ydl.params.get("http_headers") or {})
        ):
            return
        fetch_fragment = downloader._download_fragment
        read_fragment = downloader._read_fragment
        receipts = {}
        current = threading.local()
        network = ydl.urlopen

        # Every worker uses the same YoutubeDL session. Install its dispatcher
        # once; only the worker fetching this exact public segment can reuse it.
        def dispatch(request):
            return getattr(current, "open_segment", network)(request)

        lifetime.callback(setattr, ydl, "urlopen", network)
        ydl.urlopen = dispatch

        def download(ctx, url, *args, **kwargs):
            receipt = None
            parts = urlsplit(url)
            if parts.username is not None or not (
                parts.scheme == "https"
                or (
                    parts.scheme == "http"
                    and parts.hostname in {"localhost", "127.0.0.1", "::1"}
                )
            ):
                return fetch_fragment(ctx, url, *args, **kwargs)
            key = _resource_key(partial.name, url)

            def open_segment(request):
                nonlocal receipt
                receipt = None
                if (
                    not isinstance(request, Request)
                    or request.url != url
                    or request.method != "GET"
                    or request.data is not None
                    or any(
                        h in request.headers
                        for h in (
                            "Range",
                            "Authorization",
                            "Cookie",
                            "Proxy-Authorization",
                        )
                    )
                    or ydl.cookiejar.get_cookie_header(url)
                ):
                    return network(request)
                response, validator = self._open_segment(
                    network, request, key, partial.name
                )
                if validator is not None:
                    receipt = key, validator
                return response

            current.open_segment = open_segment
            try:
                ok = fetch_fragment(ctx, url, *args, **kwargs)
                if ok and receipt is not None:
                    with self._lock:
                        receipts[ctx["fragment_filename_sanitized"]] = receipt
                return ok
            finally:
                del current.open_segment

        def read(ctx):
            raw = read_fragment(ctx)
            # yt-dlp consumes fragment files in playlist order even when they
            # finish out of order. Only this consumer knows the output offset.
            with self._lock:
                receipt = receipts.pop(ctx.get("fragment_filename_sanitized"), None)
            if receipt is not None and raw:
                # Before yt-dlp decrypts, packs or appends it. On a later attempt
                # the bytes at this offset must match the original wire digest.
                self._record(partial.name, *receipt, ctx["dest_stream"].tell(), raw)
            return raw

        downloader._download_fragment = download
        downloader._read_fragment = read
