from __future__ import annotations

import hashlib
import html
import socket
import sys
import threading
import time
import urllib.parse
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Literal, Self

from .fixtures import (
    LIBRARY_DESCRIPTION_STRESS_DESCRIPTION,
    LIBRARY_DESCRIPTION_STRESS_TITLE,
    UNICODE_TITLE,
)

LIBRARY_DESCRIPTION_STRESS_ROUTE = "/page/library-description-stress"
SLOW_LIBRARY_DESCRIPTION_STRESS_ROUTE = "/slow/page/library-description-stress"
CANCELLATION_ROUTE = "/slow/page/cancellation"
QUEUED_LIBRARY_DESCRIPTION_STRESS_ROUTE = "/slow/page/queued-library-description-stress"
MIDDLE_SEGMENT_ROUTE = "/hls/hls-long/segment-001.ts"
SEGMENT_PAGES = {
    "/page/segment-reference": "Uninterrupted segment check",
    "/page/segment-retry": "Recovered segment check",
    "/page/segment-missing": "Missing segment check",
}


class _ExclusiveFixtureServer(ThreadingHTTPServer):
    # Windows SO_REUSEADDR can adopt a live origin instead of rejecting it.
    # POSIX reuse remains necessary for a verified closed-origin continuation.
    allow_reuse_address = sys.platform != "win32"
    allow_reuse_port = False

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class FaultState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self._idle = threading.Condition(self.lock)
        self._active = 0
        self.origin: str | None = None
        self.requests: Counter[str] = Counter()
        self.statuses: Counter[str] = Counter()
        self.responses: list[dict[str, Any]] = []
        self.interruption_trace: list[dict[str, Any]] = []
        self.bytes_sent: Counter[str] = Counter()
        self.retry_failures_remaining = 2
        self.segment_fetches = 0
        self.interruptions_remaining = 1
        self.interruptions_injected = 0

    def record_request(self, route: str) -> None:
        with self.lock:
            self.requests[route] += 1

    @contextmanager
    def active_handler(self) -> Iterator[None]:
        with self.lock:
            self._active += 1
        try:
            yield
        finally:
            with self._idle:
                self._active -= 1
                if not self._active:
                    self._idle.notify_all()

    def wait_for_idle(self, timeout: float) -> None:
        """Wait for handlers to finish recording responses already seen by a client."""
        with self._idle:
            if not self._idle.wait_for(lambda: self._active == 0, timeout):
                raise TimeoutError("Fixture response recording did not finish")

    def record_status(self, status: int, route: str = "") -> None:
        with self.lock:
            self.statuses[str(status)] += 1
            self.responses.append(
                {
                    "observed_at_monotonic": time.monotonic(),
                    "route": route,
                    "status": status,
                }
            )

    def record_interruption(self, route: str, sent: int, length: int) -> None:
        with self.lock:
            self.interruption_trace.append(
                {
                    "observed_at_monotonic": time.monotonic(),
                    "route": route,
                    "sent_bytes": sent,
                    "advertised_bytes": length,
                }
            )

    def record_bytes(self, route: str, size: int) -> None:
        with self.lock:
            self.bytes_sent[route] += size

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {
                "origin": self.origin,
                "requests": dict(self.requests),
                "statuses": dict(self.statuses),
                "responses": [dict(row) for row in self.responses],
                "interruption_trace": [dict(row) for row in self.interruption_trace],
                "retry_failures_remaining": self.retry_failures_remaining,
                "segment_fetches": self.segment_fetches,
                "interruptions_remaining": self.interruptions_remaining,
                "bytes_sent": dict(self.bytes_sent),
                "total_requests": sum(self.requests.values()),
                "total_bytes_sent": sum(self.bytes_sent.values()),
                "interruptions_injected": self.interruptions_injected,
            }


class FixtureHTTPServer:
    def __init__(
        self,
        fixture_dir: Path,
        *,
        slow_chunk_delay: float = 0.02,
        listen_port: int = 0,
        strong_hls_etags: bool = False,
        segment_outage: Literal["once", "permanent"] | None = None,
        direct_media_etag: str | None = None,
        before_media_body: Callable[[str, int, int, int, str, str], None] | None = None,
    ) -> None:
        if type(listen_port) is not int or not 0 <= listen_port <= 65535:
            raise ValueError("listen_port must be an integer between 0 and 65535")
        self.listen_port = listen_port
        if not 0 <= slow_chunk_delay <= 1:
            raise ValueError("slow_chunk_delay must be between 0 and 1 second")
        self.fixture_dir = fixture_dir
        self.strong_hls_etags = strong_hls_etags
        self.segment_outage = segment_outage
        self.direct_media_etag = direct_media_etag
        self.before_media_body = before_media_body
        self.slow_chunk_delay = slow_chunk_delay
        self.state = FaultState()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("fixture server has not started")
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def start(self) -> FixtureHTTPServer:
        fixture_dir = self.fixture_dir
        if not fixture_dir.is_dir():
            raise NotADirectoryError(f"Fixture media directory is unavailable: {fixture_dir}")
        state = self.state
        slow_chunk_delay = self.slow_chunk_delay
        strong_hls_etags = self.strong_hls_etags
        segment_outage = self.segment_outage
        direct_etag = self.direct_media_etag
        before_media_body = self.before_media_body

        class Handler(BaseHTTPRequestHandler):
            server_version = "VODForgeQualityOrigin/1.0"
            protocol_version = "HTTP/1.1"

            def log_message(self, _format: str, *_args: Any) -> None:
                return

            def do_HEAD(self) -> None:
                self._dispatch(send_body=False)

            def do_GET(self) -> None:
                self._dispatch(send_body=True)

            def _dispatch(self, *, send_body: bool) -> None:
                with state.active_handler():
                    self._respond(send_body=send_body)

            def _respond(self, *, send_body: bool) -> None:
                route = urllib.parse.urlsplit(self.path).path
                state.record_request(route)
                if send_body and route == MIDDLE_SEGMENT_ROUTE:
                    with state.lock:
                        state.segment_fetches += 1
                        attempt = state.segment_fetches
                    if segment_outage == "permanent" or (
                        segment_outage == "once" and attempt == 1
                    ):
                        self._bytes_response(
                            b"Segment unavailable\n",
                            "text/plain",
                            status=503,
                            send_body=True,
                        )
                        return
                if route == "/health":
                    self._bytes_response(
                        b"ok\n", "text/plain; charset=utf-8", send_body=send_body
                    )
                    return
                if route == "/status/404":
                    self._bytes_response(
                        b"not found\n",
                        "text/plain; charset=utf-8",
                        status=404,
                        send_body=send_body,
                    )
                    return
                if route == "/status/500":
                    self._bytes_response(
                        b"injected server error\n",
                        "text/plain; charset=utf-8",
                        status=500,
                        send_body=send_body,
                    )
                    return
                if route == "/redirect/thumbnail":
                    target = urllib.parse.parse_qs(
                        urllib.parse.urlsplit(self.path).query
                    ).get("to", [""])[0]
                    if not target:
                        self._bytes_response(
                            b"missing redirect target\n",
                            "text/plain; charset=utf-8",
                            status=400,
                            send_body=send_body,
                        )
                        return
                    self._bytes_response(
                        b"",
                        "text/plain; charset=utf-8",
                        status=302,
                        headers={"Location": target},
                        send_body=send_body,
                    )
                    return
                if route == "/fault/retry/page":
                    with state.lock:
                        should_fail = state.retry_failures_remaining > 0
                        if should_fail:
                            state.retry_failures_remaining -= 1
                    if should_fail:
                        self._bytes_response(
                            b"retry later\n",
                            "text/plain; charset=utf-8",
                            status=503,
                            headers={"Retry-After": "0"},
                            send_body=send_body,
                        )
                        return
                    self._page_response(send_body=send_body)
                    return
                if (
                    route
                    in {
                        LIBRARY_DESCRIPTION_STRESS_ROUTE,
                        SLOW_LIBRARY_DESCRIPTION_STRESS_ROUTE,
                        CANCELLATION_ROUTE,
                        QUEUED_LIBRARY_DESCRIPTION_STRESS_ROUTE,
                        "/page/unicode",
                        "/page/normal",
                        "/page/long",
                        "/page/multi",
                        "/slow/page",
                        "/fault/interrupt/page",
                    }
                    or route in SEGMENT_PAGES
                ):
                    self._page_response(
                        slow=route.startswith("/slow/"),
                        long=route == "/page/long" or route in SEGMENT_PAGES,
                        title=SEGMENT_PAGES.get(route),
                        multi=route == "/page/multi",
                        interrupt=route == "/fault/interrupt/page",
                        library_description_stress=(
                            route
                            in {
                                LIBRARY_DESCRIPTION_STRESS_ROUTE,
                                SLOW_LIBRARY_DESCRIPTION_STRESS_ROUTE,
                                QUEUED_LIBRARY_DESCRIPTION_STRESS_ROUTE,
                            }
                        ),
                        send_body=send_body,
                    )
                    return
                if route.startswith(("/hls/", "/slow/hls/", "/fault/interrupt/hls/")):
                    self._hls_response(route, send_body=send_body)
                    return
                if route == "/thumbnail.jpg":
                    self._file_response(
                        fixture_dir / "thumbnail.jpg",
                        route,
                        "image/jpeg",
                        send_body=send_body,
                    )
                    return
                if route in {"/media/short-av.mp4", "/slow/media/short-av.mp4"}:
                    self._file_response(
                        fixture_dir / "short-av.mp4",
                        route,
                        "video/mp4",
                        slow=route.startswith("/slow/"),
                        send_body=send_body,
                    )
                    return
                if route in {
                    "/media/long-av.mp4",
                    "/slow/media/long-av.mp4",
                    "/fault/interrupt/media/long-av.mp4",
                }:
                    self._file_response(
                        fixture_dir / "long-av.mp4",
                        route,
                        "video/mp4",
                        slow=route.startswith("/slow/"),
                        interrupt=route.startswith("/fault/interrupt/"),
                        send_body=send_body,
                    )
                    return
                self._bytes_response(
                    b"unknown harness route\n",
                    "text/plain; charset=utf-8",
                    status=404,
                    send_body=send_body,
                )

            def _page_response(
                self,
                *,
                slow: bool = False,
                long: bool = False,
                multi: bool = False,
                interrupt: bool = False,
                library_description_stress: bool = False,
                title: str | None = None,
                send_body: bool,
            ) -> None:
                if interrupt:
                    media = "/fault/interrupt/hls/hls-long/master.m3u8"
                elif slow:
                    media = "/slow/hls/hls-long/master.m3u8"
                elif long:
                    media = "/hls/hls-long/master.m3u8"
                elif multi:
                    media = "/hls/hls-multi/master.m3u8"
                else:
                    media = "/hls/hls-short/master.m3u8"
                title = (
                    LIBRARY_DESCRIPTION_STRESS_TITLE
                    if library_description_stress
                    else title or UNICODE_TITLE
                )
                description = (
                    LIBRARY_DESCRIPTION_STRESS_DESCRIPTION
                    if library_description_stress
                    else "Synthetic metadata-rich VODForge fixture with a thumbnail and tags."
                )
                document = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(description, quote=True)}">
  <meta name="keywords" content="quality, reliability, unicode, punctuation, harness">
  <meta property="og:title" content="{html.escape(title, quote=True)}">
  <meta property="og:description" content="{html.escape(description, quote=True)}">
  <meta property="og:image" content="{self._origin()}/thumbnail.jpg">
  <meta property="og:video" content="{self._origin()}{media}">
  <meta property="og:video:type" content="application/x-mpegURL">
</head>
<body><video controls src="{media}" poster="/thumbnail.jpg"></video></body>
</html>
""".encode()
                self._bytes_response(
                    document, "text/html; charset=utf-8", send_body=send_body
                )

            def _hls_response(self, route: str, *, send_body: bool) -> None:
                slow = route.startswith("/slow/")
                interrupt = route.startswith("/fault/interrupt/")
                relative = (
                    route.removeprefix("/slow/")
                    .removeprefix("/fault/interrupt/")
                    .removeprefix("/")
                )
                # URL path hls/hls-short/... maps directly below fixture_dir.
                parts = relative.split("/")
                if len(parts) < 3 or parts[0] != "hls":
                    self._bytes_response(
                        b"bad hls route\n",
                        "text/plain",
                        status=404,
                        send_body=send_body,
                    )
                    return
                path = fixture_dir.joinpath(*parts[1:])
                if path.suffix == ".mpd":
                    self._file_response(
                        path, route, "application/dash+xml", send_body=send_body
                    )
                    return
                if path.suffix == ".m3u8":
                    if not path.is_file():
                        self._bytes_response(
                            b"playlist missing\n",
                            "text/plain",
                            status=404,
                            send_body=send_body,
                        )
                        return
                    body = path.read_text(encoding="utf-8")
                    if slow or interrupt:
                        prefix_root = "/slow/hls" if slow else "/fault/interrupt/hls"
                        prefix = f"{prefix_root}/{parts[1]}/"
                        rewritten = []
                        for line in body.splitlines():
                            rewritten.append(
                                prefix + line
                                if line and not line.startswith("#")
                                else line
                            )
                        body = "\n".join(rewritten) + "\n"
                    self._bytes_response(
                        body.encode("utf-8"),
                        "application/vnd.apple.mpegurl",
                        send_body=send_body,
                    )
                    return
                self._file_response(
                    path,
                    route,
                    "video/mp2t",
                    slow=slow,
                    interrupt=interrupt,
                    send_body=send_body,
                )

            def _origin(self) -> str:
                host = (
                    self.headers.get("Host")
                    or f"127.0.0.1:{self.server.server_address[1]}"
                )
                return f"http://{host}"

            def _bytes_response(
                self,
                body: bytes,
                content_type: str,
                *,
                status: int = 200,
                headers: dict[str, str] | None = None,
                send_body: bool,
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                state.record_status(status, urllib.parse.urlsplit(self.path).path)
                if send_body:
                    try:
                        self.wfile.write(body)
                        self.wfile.flush()
                        state.record_bytes(
                            urllib.parse.urlsplit(self.path).path, len(body)
                        )
                    except (BrokenPipeError, ConnectionResetError):
                        pass

            def _file_response(
                self,
                path: Path,
                route: str,
                content_type: str,
                *,
                slow: bool = False,
                interrupt: bool = False,
                send_body: bool,
            ) -> None:
                if not path.is_file():
                    self._bytes_response(
                        b"fixture missing\n",
                        "text/plain",
                        status=500,
                        send_body=send_body,
                    )
                    return
                size = path.stat().st_size
                start = 0
                end = size - 1
                range_header = self.headers.get("Range") or ""
                if_range = self.headers.get("If-Range") or ""
                etag = direct_etag if route == "/media/long-av.mp4" else None
                use_range = bool(range_header) and not (
                    etag and if_range and if_range != etag
                )
                if use_range and range_header.startswith("bytes="):
                    raw = range_header[6:].split(",", 1)[0]
                    left, _, right = raw.partition("-")
                    try:
                        if left:
                            start = min(int(left), size - 1)
                        if right:
                            end = min(int(right), size - 1)
                    except ValueError:
                        self._bytes_response(
                            b"bad range\n",
                            "text/plain",
                            status=416,
                            send_body=send_body,
                        )
                        return
                length = max(0, end - start + 1)
                status = HTTPStatus.PARTIAL_CONTENT if use_range else HTTPStatus.OK
                should_interrupt = False
                if interrupt and send_body:
                    with state.lock:
                        should_interrupt = state.interruptions_remaining > 0
                        if should_interrupt:
                            state.interruptions_remaining -= 1
                            state.interruptions_injected += 1
                self.send_response(status)
                if etag:
                    self.send_header("ETag", etag)
                if strong_hls_etags and path.suffix == ".ts":
                    with path.open("rb") as source:
                        digest = hashlib.file_digest(source, "sha256").hexdigest()
                    self.send_header("ETag", f'"{digest}"')
                self.send_header("Content-Type", content_type)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(length))
                if status == HTTPStatus.PARTIAL_CONTENT:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Connection", "close")
                self.end_headers()
                state.record_status(int(status), route)
                if not send_body:
                    return
                remaining = length
                if before_media_body is not None:
                    before_media_body(
                        route, start, end, int(status), range_header, if_range
                    )
                sent = 0
                interrupt_after = max(1, length // 3)
                try:
                    with path.open("rb") as handle:
                        handle.seek(start)
                        while remaining > 0:
                            chunk = handle.read(min(16 * 1024, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            self.wfile.flush()
                            remaining -= len(chunk)
                            sent += len(chunk)
                            state.record_bytes(route, len(chunk))
                            if should_interrupt and sent >= interrupt_after:
                                state.record_interruption(route, sent, length)
                                try:
                                    self.connection.shutdown(socket.SHUT_RDWR)
                                except OSError:
                                    pass
                                self.connection.close()
                                return
                            if slow:
                                time.sleep(slow_chunk_delay)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return

        self._server = _ExclusiveFixtureServer(("127.0.0.1", self.listen_port), Handler)
        self._server.daemon_threads = True
        with state.lock:
            state.origin = self.base_url
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="vodforge-quality-http-origin",
            daemon=True,
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._server = None
        self._thread = None

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *_args: object) -> None:
        self.stop()
