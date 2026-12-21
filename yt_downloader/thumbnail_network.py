from __future__ import annotations

import ipaddress
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from .updates import update_ssl_context

THUMBNAIL_DOWNLOAD_MAX_BYTES = 10 * 1024 * 1024
THUMBNAIL_DOWNLOAD_CHUNK_BYTES = 64 * 1024

# These are the video-thumbnail authorities VODForge reconstructs and the
# yt-dlp metadata used by the application currently exposes. Keep this exact:
# suffix matching would allow attacker-controlled deceptive hostnames.
YOUTUBE_THUMBNAIL_HOSTS = frozenset({"i.ytimg.com", "img.youtube.com"})
YOUTUBE_CHANNEL_ART_HOSTS = frozenset({"yt3.googleusercontent.com", "yt3.ggpht.com"})


def validated_channel_url(url: str) -> str:
    origin = _normalized_origin(url, label="Channel URL")
    parsed = urllib.parse.urlsplit(url)
    if (
        origin.scheme != "https"
        or origin.port != 443
        or origin.host not in {"youtube.com", "www.youtube.com"}
        or parsed.query
        or parsed.fragment
        or not re.fullmatch(
            r"/(?:channel/UC[A-Za-z0-9_-]{22}|@[A-Za-z0-9_.-]{3,40})/?", parsed.path
        )
    ):
        raise RuntimeError("Only a canonical YouTube channel URL is supported")
    return "https://www.youtube.com" + parsed.path.rstrip("/")


@dataclass(frozen=True)
class _Origin:
    scheme: str
    host: str
    port: int


def _normalized_origin(url: str, *, label: str) -> _Origin:
    raw_url = str(url)
    if (
        not raw_url
        or raw_url != raw_url.strip()
        or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in raw_url)
    ):
        raise RuntimeError(f"{label} is malformed")
    try:
        parsed = urllib.parse.urlsplit(raw_url)
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"}:
            raise RuntimeError(f"{label} must use HTTP or HTTPS")
        if parsed.username is not None or parsed.password is not None:
            raise RuntimeError(f"{label} must not contain user information")
        if not parsed.hostname:
            raise RuntimeError(f"{label} must contain a hostname")
        host = parsed.hostname.rstrip(".").encode("idna").decode("ascii").lower()
        port = parsed.port
        if not host or port == 0:
            raise RuntimeError(f"{label} has an invalid hostname or port")
    except (UnicodeError, ValueError) as exc:
        raise RuntimeError(f"{label} has an invalid hostname or port") from exc
    return _Origin(
        scheme=scheme,
        host=host,
        port=port if port is not None else (443 if scheme == "https" else 80),
    )


class ThumbnailRefusedError(RuntimeError):
    """The URL policy refused an address, first or reached by a redirect."""


class UntrustedArtworkError(RuntimeError):
    """None of the artwork offered for embedding is from an allowed host."""

    failure_reason = "unsupported_format"
    message = (
        "VODForge can't safely add this source's artwork, so nothing was saved. "
        "Choose Retry without artwork to save the file without a cover image or a "
        "separate thumbnail file."
    )

    def __init__(self) -> None:
        super().__init__(self.message)


@dataclass(frozen=True)
class ThumbnailUrlPolicy:
    """Authority policy applied to an initial thumbnail URL and every redirect."""

    source_origin: _Origin | None = None
    channel_artwork: bool = False

    @classmethod
    def for_source(cls, source_url: str | None = None) -> ThumbnailUrlPolicy:
        origin = None
        if source_url:
            candidate = _normalized_origin(source_url, label="Thumbnail source URL")
            # An HTTPS origin remains bound by certificate validation. Plain HTTP
            # hostnames can DNS-rebind between the source and thumbnail requests,
            # so only an exact IP literal is acceptable for HTTP. This preserves
            # explicitly requested local fixtures without granting provider
            # metadata new network authority.
            if candidate.scheme == "https":
                origin = candidate
            elif candidate.scheme == "http":
                try:
                    ipaddress.ip_address(candidate.host)
                except ValueError:
                    pass
                else:
                    origin = candidate
        return cls(source_origin=origin)

    @classmethod
    def for_youtube_channel(cls, channel_url: str) -> ThumbnailUrlPolicy:
        validated_channel_url(channel_url)
        return cls(channel_artwork=True)

    def validate(self, url: str) -> str:
        try:
            return self._checked(url)
        except RuntimeError as exc:
            raise ThumbnailRefusedError(str(exc)) from exc

    def _checked(self, url: str) -> str:
        raw_url = str(url)
        # First, because it also refuses an address that cannot be read at all.
        origin = _normalized_origin(raw_url, label="Thumbnail URL")
        if urllib.parse.urlsplit(raw_url).fragment:
            raise RuntimeError("Thumbnail URLs must not contain fragments")
        if origin.host in YOUTUBE_THUMBNAIL_HOSTS or (
            self.channel_artwork and origin.host in YOUTUBE_CHANNEL_ART_HOSTS
        ):
            if origin.scheme != "https" or origin.port != 443:
                raise RuntimeError(
                    "YouTube thumbnail URLs must use the standard HTTPS authority"
                )
            return raw_url
        if self.source_origin is not None and origin == self.source_origin:
            return raw_url
        raise RuntimeError("Thumbnail URL authority is not trusted for this source")


class _PolicyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, policy: ThumbnailUrlPolicy) -> None:
        super().__init__()
        self._policy = policy

    def http_error_302(
        self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any
    ) -> Any:
        # urllib reads the new address before redirect_request can check it.
        try:
            urllib.parse.urlsplit(headers.get("location") or headers.get("uri") or "")
        except ValueError as exc:
            raise ThumbnailRefusedError("Thumbnail redirect is malformed") from exc
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_302
    http_error_307 = http_error_308 = http_error_302

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        self._policy.validate(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_bounded_url_bytes(
    url: str,
    *,
    source_url: str | None = None,
    timeout_seconds: float = 30,
    max_bytes: int = THUMBNAIL_DOWNLOAD_MAX_BYTES,
    policy: ThumbnailUrlPolicy | None = None,
) -> bytes:
    """Download a thumbnail with strict authority, redirect, time, and memory bounds."""
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")

    policy = policy or ThumbnailUrlPolicy.for_source(source_url)
    requested_url = policy.validate(url)
    # Frozen Python may not have a usable system CA path. Reuse the same
    # shipped public roots + platform trust as updates, retaining strict TLS.
    opener = urllib.request.build_opener(
        _PolicyRedirectHandler(policy),
        urllib.request.HTTPSHandler(context=update_ssl_context()),
    )
    request = urllib.request.Request(
        requested_url, headers={"User-Agent": "VODForge thumbnail fetcher"}
    )
    # The initial authority, each redirect, and the reported final URL are all validated.
    with opener.open(request, timeout=timeout_seconds) as response:  # nosec B310
        geturl = getattr(response, "geturl", None)
        final_url = geturl() if callable(geturl) else requested_url
        policy.validate(str(final_url))

        headers = getattr(response, "headers", None)
        content_length = headers.get("Content-Length") if headers is not None else None
        if content_length:
            try:
                if int(content_length) > max_bytes:
                    raise RuntimeError(
                        f"Thumbnail response exceeds the {max_bytes}-byte safety limit"
                    )
            except ValueError:
                pass

        payload = bytearray()
        while True:
            chunk = response.read(
                min(THUMBNAIL_DOWNLOAD_CHUNK_BYTES, max_bytes + 1 - len(payload))
            )
            if not chunk:
                break
            payload.extend(chunk)
            if len(payload) > max_bytes:
                raise RuntimeError(
                    f"Thumbnail response exceeds the {max_bytes}-byte safety limit"
                )
        return bytes(payload)
