"""Immutable machine-readable failure facts. Raw diagnostics stay local."""

import errno
import os
import re
import socket
import ssl

# Used only to classify exceptions, never to execute a process.
import subprocess  # nosec B404
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath, PureWindowsPath
from typing import Literal

from .safe_output import UnsafeOutputPathError


class QuietLogger:
    """Exclude optional provider requests from the media log and failure reports."""

    def debug(self, *_args: object) -> None:
        pass

    info = warning = error = debug


FAILURE_STAGES = frozenset(
    {
        "preparation",
        "processing",
        "batch",
        "unknown",
        "analysis",
        "reuse",
        "staging",
        "download",
        "image_preparation",
        "transcode",
        "validation",
        "commit",
        "sidecars",
        "history",
        "dispatch",
        "playback",
    }
)
ERROR_TYPES = frozenset(
    {
        "TimeoutError",
        "ConnectionError",
        "PermissionError",
        "FileNotFoundError",
        "OSError",
        "CalledProcessError",
        "DownloadError",
        "ExtractorError",
        "HTTPError",
        "URLError",
        "RuntimeError",
        "HistoryError",
        "JSONDecodeError",
        "UnicodeDecodeError",
        "UnsafeOutputPathError",
        "ValueError",
        "TypeError",
        "AttributeError",
        "KeyError",
        "IndexError",
        "AssertionError",
        "UnboundLocalError",
        "RecursionError",
        "ZeroDivisionError",
        # Leaf causes that otherwise show as "other" in production chains.
        "PostProcessingError",
        "UnsupportedError",
        "GeoRestrictedError",
        "ContentTooShortError",
        "TransportError",
        "SSLError",
        "SSLCertVerificationError",
        "CertificateVerifyError",
        "gaierror",
        "ConnectionResetError",
        "ConnectionRefusedError",
        "ConnectionAbortedError",
        "BrokenPipeError",
        "RemoteDisconnected",
        "IncompleteRead",
    }
)


# Last shipped frame is an observed location, not proof that the cause originated
# there. Traceback messages, locals and absolute filenames are never inspected.
FIRST_PARTY_MODULES = frozenset(
    {
        "app",
        "archive_library_ui",
        "archive_relink",
        "download_service",
        "engagement_ui",
        "history",
        "library_annotations",
        "libvlc_backend",
        "local_audio_video",
        "local_audio_video_ui",
        "media_player",
        "media_player_ui",
        "output_validation",
        "process_lifecycle",
        "product_telemetry",
        "run_identity",
        "run_state",
        "safe_output",
        "settings_store",
        "telemetry_features",
        "updates",
        "export_planning",
        "original_audio",
        "media_preview",
        "playback_surface",
        "player_presentation_ui",
        "player_overlay_macos",
        "qt_quick.analytics",
        "qt_quick.artwork",
        "qt_quick.library_files",
        "qt_quick.local_conversion",
        "qt_quick.main",
        "qt_quick.metadata_preview",
        "qt_quick.previews",
        "qt_quick.relink",
        "qt_quick.runtime",
        "qt_quick.scene_projection",
        "qt_quick.support",
        "qt_quick.update_session",
    }
)


def _first_party_location(error: BaseException) -> dict[str, str | int]:
    location: dict[str, str | int] = {}
    trace: list[str] = []
    frame = error.__traceback__
    depth = 0
    while frame is not None and depth < 64:
        name = frame.tb_frame.f_globals.get("__name__", "")
        if isinstance(name, str) and name.startswith("yt_downloader."):
            module = name.removeprefix("yt_downloader.")
            if module in FIRST_PARTY_MODULES and 1 <= frame.tb_lineno <= 100000:
                trace.append(f"{module}:{frame.tb_lineno}")
                location = {
                    "source_module": module,
                    "source_line": frame.tb_lineno,
                    "source_scope": "first_party_frame",
                }
        frame = frame.tb_next
        depth += 1
    if trace:
        location["source_trace"] = ">".join(trace[-8:])
    return location


COOKIE_FAILURES = frozenset(
    {
        "database_missing",
        "database_access_denied",
        "database_locked",
        "decryption_failed",
        "invalid_cookie_file",
        "expired",
        "unknown",
    }
)


def cookie_failure(message: str) -> str | None:
    """Observed provider symptom only; never infer expired cookies from a 403."""
    text = message[:16384].casefold()
    if "cookie" not in text:
        return None
    for result, needles in (
        (
            "decryption_failed",
            ("failed to decrypt", "cannot decrypt", "could not decrypt"),
        ),
        (
            "database_locked",
            ("database is locked", "database locked", "used by another process"),
        ),
        (
            "database_access_denied",
            ("permission denied", "access is denied", "could not copy chrome cookie"),
        ),
        ("database_missing", ("could not find", "no such file", "not found")),
        (
            "invalid_cookie_file",
            ("does not look like a netscape", "invalid cookie file"),
        ),
        (
            "expired",
            (
                "cookies have expired",
                "cookies are expired",
                "cookies are no longer valid",
            ),
        ),
    ):
        if any(needle in text for needle in needles):
            return result
    return "unknown"


def path_failure_facts(value: object) -> dict[str, str | int]:
    """Measure the actual failing pathname without retaining any of its text or IO."""
    if not isinstance(value, (str, bytes, os.PathLike)):
        return {}
    try:
        text = os.fsdecode(value)
        windows = bool(re.match(r"^[A-Za-z]:[\\/]", text) or text.startswith("\\\\"))
        path = PureWindowsPath(text) if windows else PurePosixPath(text)
        parts = [part for part in path.parts if part != path.anchor]
        return {
            "path_style": "windows" if windows else "posix",
            "path_units": min(
                len(text.encode("utf-16-le", errors="surrogatepass")) // 2
                if windows
                else len(os.fsencode(text)),
                100000,
            ),
            "path_component_count": min(len(parts), 10000),
            "path_longest_component_bytes": min(
                max((len(os.fsencode(p)) for p in parts), default=0), 100000
            ),
        }
    except (TypeError, ValueError, UnicodeError):
        return {}


_DOWNLOAD_ARTIFACT_CODES = frozenset(
    {"download_metadata_missing", "staged_output_missing"}
)


class DownloadArtifactError(RuntimeError):
    """Local message and the exact missing fact, not an inferred provider cause."""

    def __init__(
        self,
        message: str,
        *,
        code: Literal["download_metadata_missing", "staged_output_missing"],
    ) -> None:
        if code not in _DOWNLOAD_ARTIFACT_CODES:
            raise ValueError("unsupported download artifact failure code")
        super().__init__(message)
        self.failure_code = code


OUTPUT_CHECK_CODES = frozenset(
    {
        "output_changed",
        "output_incomplete",
        "output_mismatch",
        "output_audio_mismatch",
        "output_bitrate_mismatch",
        "output_codec_mismatch",
        "output_size_mismatch",
    }
)


class OutputCheckError(RuntimeError):
    """A finished file failed its final check, and which check that was."""

    def __init__(self, message: str, *, code: str = "output_mismatch") -> None:
        if code not in OUTPUT_CHECK_CODES:
            raise ValueError("unsupported output check failure code")
        super().__init__(message)
        self.failure_code = code


FAILURE_CODES = (
    _DOWNLOAD_ARTIFACT_CODES
    | OUTPUT_CHECK_CODES
    | frozenset(
        {
            "history_malformed_json",
            "history_unsupported_schema",
            "history_invalid_structure",
            "history_limit_exceeded",
            "history_invalid_encoding",
            "no_video_stream",
            "no_audio_stream",
            "format_unavailable",
            "selector_invalid",
            "login_required",
            "bot_challenge",
            "cookies_unavailable",
            "drm_protected",
            "tls_certificate",
            "tls_handshake",
            "dns_lookup",
            "timeout",
            "connection_refused",
            "connection_reset",
            "http_error",
            "http_forbidden",
            "encoder_unavailable",
            "disk_full",
            "age_restricted",
            "private_video",
            "premium_only",
            "members_only",
            "geo_restricted",
            "live_not_started",
            "video_unavailable",
            "unsupported_url",
        }
    )
)

# yt-dlp warnings seen during a job, as a closed vocabulary (never the text).
# Ordered by how much each explains a failure; the first match is reported.
EXTRACTOR_WARNINGS = (
    (
        "challenge_solving_failed",
        (
            "signature solving failed",
            "challenge solving failed",
            "nsig extraction failed",
            "sig extraction failed",
            "n challenge",
            "js challenge",
        ),
    ),
    ("po_token_required", ("po token", "potoken", "po_token")),
    ("sabr_only", ("sabr",)),
    ("drm", ("drm",)),
    ("bot_challenge", ("not a bot",)),
    (
        "rate_limited",
        ("http error 429", "too many requests", "rate-limit", "rate limit"),
    ),
    ("images_only", ("only images are available",)),
    ("requested_format_unavailable", ("requested format is not available",)),
    ("formats_missing", ("some formats may be missing", "no video formats")),
)
EXTRACTOR_WARNING_CODES = frozenset(code for code, _ in EXTRACTOR_WARNINGS) | {
    "unrecognized",
    "none",
}
FORMAT_LIST_STATES = frozenset({"missing", "invalid", "empty", "populated"})
LIVE_STATUSES = frozenset(
    {"is_live", "is_upcoming", "was_live", "not_live", "post_live"}
)
AVAILABILITIES = frozenset(
    {"private", "premium_only", "subscriber_only", "needs_auth", "unlisted", "public"}
)


def extractor_warning_code(message: str) -> str | None:
    text = message.lower()
    for code, needles in EXTRACTOR_WARNINGS:
        if any(needle in text for needle in needles):
            return code
    return "unrecognized" if text.strip() else None


def most_telling_warning(codes) -> str | None:
    """The warning that best explains a failure, from those a job observed."""
    for code, _ in EXTRACTOR_WARNINGS:
        if code in codes:
            return code
    return "unrecognized" if "unrecognized" in codes else None


def _typed_extractor_tls_code(error: BaseException) -> str | None:
    # Exact upstream type identities, including subclasses; no dependency import
    # or classification based on arbitrary exception messages/class names alone.
    types = {(cls.__module__, cls.__name__) for cls in type(error).__mro__}
    if ("yt_dlp.networking.exceptions", "CertificateVerifyError") in types:
        return "tls_certificate"
    if ("yt_dlp.networking.exceptions", "SSLError") in types:
        return "tls_handshake"
    return None


def failure_code(error: BaseException) -> str | None:
    if isinstance(error, (DownloadArtifactError, OutputCheckError)):
        return error.failure_code
    if isinstance(error, UnsafeOutputPathError):
        # Its typed refusal is authoritative; its local message may contain paths.
        return None
    extractor_tls = _typed_extractor_tls_code(error)
    if extractor_tls is not None:
        return extractor_tls
    if isinstance(error, ssl.SSLCertVerificationError):
        return "tls_certificate"
    if isinstance(error, ssl.SSLError):
        return "tls_handshake"
    if isinstance(error, socket.gaierror):
        return "dns_lookup"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, ConnectionRefusedError):
        return "connection_refused"
    if isinstance(error, ConnectionResetError):
        return "connection_reset"
    forbidden = any(
        type(value) is int and value == 403
        for value in (getattr(error, "status", None), getattr(error, "code", None))
    )
    text = str(error).lower()
    if "sslcertverificationerror" in text or "certificate_verify_failed" in text:
        return "tls_certificate"
    if "gaierror" in text:
        return "dns_lookup"
    for code, needles in (
        (
            "age_restricted",
            (
                "confirm your age",
                "age-restricted",
                "age restricted",
                "inappropriate for some users",
            ),
        ),
        (
            "members_only",
            (
                "members-only",
                "members only",
                "join this channel",
                "available to this channel's members",
            ),
        ),
        ("premium_only", ("premium members",)),
        ("private_video", ("private video", "video is private")),
        (
            "geo_restricted",
            (
                "not available in your country",
                "geo restricted",
                "geo-restricted",
                "not made this video available in your country",
            ),
        ),
        (
            "live_not_started",
            (
                "premieres in",
                "live event will begin",
                "this live event",
                "is upcoming",
                "will begin in",
            ),
        ),
        ("unsupported_url", ("unsupported url",)),
        ("no_video_stream", ("no usable video source", "no video formats")),
        ("no_audio_stream", ("no usable audio source",)),
        ("format_unavailable", ("requested format is not available",)),
        ("selector_invalid", ("could not build a safe video+audio selector",)),
        ("bot_challenge", ("confirm you're not a bot", "sign in to confirm")),
        (
            "cookies_unavailable",
            (
                "could not copy chrome cookie",
                "failed to decrypt",
                "could not find cookies",
            ),
        ),
        (
            "login_required",
            (
                "login required",
                "authentication required",
                "sign in",
            ),
        ),
        (
            "drm_protected",
            (
                "drm protected",
                "drm-protected",
            ),
        ),
        (
            "encoder_unavailable",
            (
                "unknown encoder",
                "no capable devices",
                "cannot load nvcuda",
            ),
        ),
        ("disk_full", ("no space left",)),
        (
            "video_unavailable",
            (
                "video unavailable",
                "video is unavailable",
                "no longer available",
                "has been removed",
                "this video is not available",
            ),
        ),
    ):
        if any(needle in text for needle in needles):
            return code
    return "http_forbidden" if forbidden else None


class SourceSelectionError(RuntimeError):
    """Local error text plus bounded format-selection evidence."""

    def __init__(
        self,
        message: str,
        formats: list[dict],
        *,
        selection_dimensions: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.selection_dimensions = dict(selection_dimensions or {})
        self.alternative_quality: str = ""
        # Set by the caller from the extractor's info (closed values only).
        self.live_status: str | None = None
        self.availability: str | None = None
        self.format_list_state: str | None = None
        self.raw_format_count: int | None = None
        self.format_count = min(len(formats), 10000)
        self.video_format_count = min(
            sum(f.get("vcodec") not in (None, "none", "") for f in formats), 10000
        )
        self.audio_format_count = min(
            sum(f.get("acodec") not in (None, "none", "") for f in formats), 10000
        )

    def observe_extractor_info(self, info: dict) -> None:
        self.live_status = info.get("live_status")
        self.availability = info.get("availability")
        raw = info.get("formats")
        if isinstance(raw, (list, tuple)):
            self.format_list_state = "populated" if raw else "empty"
            self.raw_format_count = min(len(raw), 10000)
        else:
            self.format_list_state = "invalid" if "formats" in info else "missing"
            self.raw_format_count = None


@dataclass(frozen=True)
class FailureDiagnostic:
    failure_code: str | None = None
    format_count: int | None = None
    format_list_state: str | None = None
    raw_format_count: int | None = None
    video_format_count: int | None = None
    audio_format_count: int | None = None
    tls_verify_code: int | None = None
    reason: str = "unknown"
    stage: str = "unknown"
    error_type: str | None = None
    http_status: int | None = None
    os_error: int | None = None
    windows_error: int | None = None
    error_chain: str | None = None
    extractor_expected: str | None = None
    tool_exit_code: int | None = None
    source_module: str | None = None
    source_line: int | None = None
    source_scope: str | None = None
    source_trace: str | None = None
    cookie_failure: str | None = None
    path_style: str | None = None
    path_units: int | None = None
    path_component_count: int | None = None
    path_longest_component_bytes: int | None = None
    extractor_warning: str | None = None
    live_status: str | None = None
    availability: str | None = None

    def payload(self) -> dict[str, str | int]:
        return {key: value for key, value in asdict(self).items() if value is not None}


def validate_failure_detail(value: dict) -> FailureDiagnostic:
    if set(value) - {
        "failure_code",
        "format_count",
        "format_list_state",
        "raw_format_count",
        "video_format_count",
        "audio_format_count",
        "tls_verify_code",
        "reason",
        "stage",
        "error_type",
        "http_status",
        "os_error",
        "windows_error",
        "error_chain",
        "extractor_expected",
        "tool_exit_code",
        "source_module",
        "source_line",
        "source_scope",
        "source_trace",
        "cookie_failure",
        "path_style",
        "path_units",
        "path_component_count",
        "path_longest_component_bytes",
        "extractor_warning",
        "live_status",
        "availability",
    }:
        raise ValueError("unsupported failure detail")
    for key, allowed in (
        ("extractor_warning", EXTRACTOR_WARNING_CODES),
        ("format_list_state", FORMAT_LIST_STATES),
        ("live_status", LIVE_STATUSES),
        ("availability", AVAILABILITIES),
    ):
        if value.get(key) is not None and (
            not isinstance(value[key], str) or value[key] not in allowed
        ):
            raise ValueError("unsupported failure detail")
    if (
        value.get("reason", "unknown") not in FAILURE_REASONS
        or value.get("stage", "unknown") not in FAILURE_STAGES
    ):
        raise ValueError("unsupported failure detail")
    if value.get("error_type") is not None and value["error_type"] not in ERROR_TYPES:
        raise ValueError("unsupported error type")
    if (
        value.get("failure_code") is not None
        and value["failure_code"] not in FAILURE_CODES
    ):
        raise ValueError("unsupported failure code")
    if (
        value.get("cookie_failure") is not None
        and value["cookie_failure"] not in COOKIE_FAILURES
    ):
        raise ValueError("unsupported cookie failure")
    if value.get("path_style") is not None and value["path_style"] not in {
        "windows",
        "posix",
    }:
        raise ValueError("unsupported path style")
    path_keys = {
        "path_style",
        "path_units",
        "path_component_count",
        "path_longest_component_bytes",
    }
    if path_keys.intersection(value) and not path_keys.issubset(value):
        raise ValueError("incomplete path facts")
    chain = value.get("error_chain")
    if chain is not None and (
        not isinstance(chain, str)
        or not 1 <= len(chain.split(">")) <= 8
        or any(label not in ERROR_TYPES | {"other"} for label in chain.split(">"))
    ):
        raise ValueError("unsupported error chain")
    if value.get("extractor_expected") not in (None, "yes", "no"):
        raise ValueError("unsupported extractor expectation")
    trace = value.get("source_trace")
    if trace is not None:
        if not isinstance(trace, str) or not 1 <= len(trace.split(">")) <= 8:
            raise ValueError("unsupported source trace")
        for item in trace.split(">"):
            module, separator, line = item.partition(":")
            if (
                module not in FIRST_PARTY_MODULES
                or not separator
                or not re.fullmatch(r"[1-9][0-9]{0,5}", line)
                or int(line) > 100000
            ):
                raise ValueError("unsupported source trace")
    location = {
        key
        for key in ("source_module", "source_line", "source_scope")
        if value.get(key) is not None
    }
    if location and (
        location != {"source_module", "source_line", "source_scope"}
        or value["source_module"] not in FIRST_PARTY_MODULES
        or value["source_scope"] != "first_party_frame"
    ):
        raise ValueError("unsupported source location")
    for key, low, high in (
        ("source_line", 1, 100000),
        ("path_units", 0, 100000),
        ("path_component_count", 0, 10000),
        ("path_longest_component_bytes", 0, 100000),
        ("format_count", 0, 10000),
        ("raw_format_count", 0, 10000),
        ("video_format_count", 0, 10000),
        ("audio_format_count", 0, 10000),
        ("tls_verify_code", 0, 65535),
        ("http_status", 100, 599),
        ("os_error", 0, 65535),
        ("windows_error", 0, 65535),
        ("tool_exit_code", -(2**31), 2**32 - 1),
    ):
        numeric_value = value.get(key)
        if numeric_value is not None and (
            type(numeric_value) is not int or not low <= numeric_value <= high
        ):
            raise ValueError("unsupported failure code")
    return FailureDiagnostic(**value)


def capture_failure(
    error: BaseException,
    *,
    stage: str = "unknown",
    inspect_text: bool = True,
    context: Literal["media", "updater"] = "media",
    extractor_warnings=None,
) -> FailureDiagnostic:
    """Extract scalar machine facts; never serialize args, commands or messages."""
    facts: dict = {
        "reason": "unknown",
        "stage": stage if stage in FAILURE_STAGES else "unknown",
    }
    warning = most_telling_warning(extractor_warnings or ())
    if warning is not None:
        facts["extractor_warning"] = warning
    pending = [error]
    seen: set[int] = set()
    text_reason = "unknown"
    error_chain: list[str] = []
    extractor_seen = False
    storage_lost = False
    while pending and len(seen) < 8:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        facts.update(_first_party_location(current))
        artifact_error = isinstance(current, (DownloadArtifactError, OutputCheckError))
        inspect_message = inspect_text and not isinstance(
            current, (DownloadArtifactError, OutputCheckError, UnsafeOutputPathError)
        )
        code = failure_code(current) if artifact_error or inspect_message else None
        if code is not None:
            facts["failure_code"] = code
        if inspect_message:
            observed_cookie_failure = cookie_failure(str(current))
            if observed_cookie_failure is not None and (
                observed_cookie_failure != "unknown" or "cookie_failure" not in facts
            ):
                facts["cookie_failure"] = observed_cookie_failure
                if observed_cookie_failure != "unknown":
                    facts["failure_code"] = "cookies_unavailable"
        if isinstance(current, SourceSelectionError):
            for key in (
                "format_count",
                "video_format_count",
                "audio_format_count",
                "format_list_state",
                "raw_format_count",
            ):
                facts[key] = getattr(current, key)
            if warning is None and extractor_warnings is not None:
                facts["extractor_warning"] = "none"
            if (
                isinstance(current.live_status, str)
                and current.live_status in LIVE_STATUSES
            ):
                facts["live_status"] = current.live_status
            if (
                isinstance(current.availability, str)
                and current.availability in AVAILABILITIES
            ):
                facts["availability"] = current.availability
        if isinstance(current, ssl.SSLCertVerificationError):
            value = getattr(current, "verify_code", None)
            if type(value) is int and 0 <= value <= 65535:
                facts["tls_verify_code"] = value
        if isinstance(
            current, (ssl.SSLError, socket.gaierror)
        ) or _typed_extractor_tls_code(current):
            facts["reason"] = "network"
        # Preserve the existing wire type for these RuntimeError guards.
        name = "RuntimeError" if artifact_error else type(current).__name__
        error_chain.append(name if name in ERROR_TYPES else "other")
        expected = getattr(current, "expected", None)
        if name == "ExtractorError" and type(expected) is bool:
            facts["extractor_expected"] = "yes" if expected else "no"
        native_error = getattr(current, "winerror", None)
        if (
            isinstance(current, OSError)
            and type(native_error) is int
            and 0 <= native_error <= 65535
        ):
            facts["windows_error"] = native_error
            storage_lost = storage_lost or _windows_storage_lost(current, native_error)
        if isinstance(current, UnsafeOutputPathError):
            facts["reason"] = "output_conflict"
            facts.pop("failure_code", None)
            facts["error_type"] = "UnsafeOutputPathError"
        elif name in ERROR_TYPES and name != "UnsafeOutputPathError":
            facts["error_type"] = name
            extractor_seen |= name == "ExtractorError"
        # First-party errors can carry a closed reason (e.g. UpdateError), so
        # the cause is known without reading the message.
        typed_reason = getattr(current, "failure_reason", None)
        if typed_reason in FAILURE_REASONS and facts["reason"] == "unknown":
            facts["reason"] = typed_reason
        if isinstance(current, TimeoutError):
            facts["reason"] = "network"
        elif isinstance(current, PermissionError):
            facts["reason"] = "permission_denied"
        elif isinstance(current, FileNotFoundError):
            facts["reason"] = "filesystem"
        if inspect_message and text_reason == "unknown":
            text_reason = classify_failure(str(current))
        for attribute in ("status", "code"):
            value = getattr(current, attribute, None)
            if type(value) is int and 100 <= value <= 599:
                facts["http_status"] = value
        if (
            isinstance(current, OSError)
            and not isinstance(current, (ssl.SSLError, socket.gaierror))
            and type(current.errno) is int
            and 0 <= current.errno <= 65535
        ):
            facts["os_error"] = current.errno
            facts.update(path_failure_facts(current.filename))
        if (
            isinstance(current, subprocess.CalledProcessError)
            and type(current.returncode) is int
            and -(2**31) <= current.returncode < 2**32
        ):
            facts["tool_exit_code"] = current.returncode
        for attribute in ("__cause__", "__context__", "cause", "reason"):
            nested = getattr(current, attribute, None)
            if isinstance(nested, BaseException):
                pending.append(nested)
        # yt-dlp also preserves the underlying exception in an exc_info tuple.
        exc_info = getattr(current, "exc_info", None)
        if (
            isinstance(exc_info, tuple)
            and len(exc_info) == 3
            and isinstance(exc_info[1], BaseException)
        ):
            pending.append(exc_info[1])
    os_reason = {
        errno.ENOSPC: "disk_full",
        errno.EACCES: "permission_denied",
        errno.EPERM: "permission_denied",
        errno.EROFS: "permission_denied",
        errno.ENOENT: "filesystem",
        errno.EIO: "filesystem",
        errno.ENOMEM: "resource_exhausted",
        errno.EMFILE: "resource_exhausted",
        errno.ENFILE: "resource_exhausted",
        errno.ETIMEDOUT: "network",
        errno.ECONNRESET: "network",
        errno.ECONNREFUSED: "network",
    }.get(facts.get("os_error", -1))
    if os_reason in {None, "permission_denied"} and storage_lost:
        os_reason = "filesystem"
    http_reason = {
        401: "authentication_required",
        403: "provider_extraction" if context == "media" else None,
        404: "source_unavailable",
        410: "source_unavailable",
        429: "rate_limited",
        408: "network",
        500: "network",
        502: "network",
        503: "network",
        504: "network",
    }.get(facts.get("http_status", -1))
    # A 403 proves the provider denied the request, not why it did so.
    facts["reason"] = (
        os_reason
        or http_reason
        or (facts["reason"] if facts["reason"] != "unknown" else text_reason)
    )
    if facts["reason"] == "unknown" and extractor_seen:
        facts["reason"] = "provider_extraction"
    # A specific failure code says more than a generic reason, or one guessed
    # from other words in the message (age-restricted read as sign-in needed).
    coded = CODE_REASONS.get(facts.get("failure_code", ""))
    if coded is not None and facts["reason"] in GENERIC_REASONS:
        facts["reason"] = coded
    if not inspect_text and facts.get("os_error") == errno.ENOSPC:
        facts["failure_code"] = "disk_full"
    if len(error_chain) > 1 or "ExtractorError" in error_chain:
        facts["error_chain"] = ">".join(error_chain)
    return FailureDiagnostic(**facts)


# Windows codes for storage that drops out mid-use. Python maps 21 to a
# permission error and the rest to EINVAL, which says nothing about the cause.
WINDOWS_DEVICE_LOST = frozenset(
    {
        21,  # drive empty or ejected
        433,  # device does not exist
        1005,  # unrecognized file system
        1117,  # device I/O error
        1167,  # device not connected
        1392,  # corrupted or unreadable folder
    }
)
# Shared folders and ordinary connections both use these, so they count as
# storage only when the failed call named a file or folder.
WINDOWS_SHARE_LOST = frozenset(
    {
        51,  # remote computer unavailable
        55,  # network resource no longer available
        59,  # unexpected network error
        64,  # network name no longer available
        1231,  # network location unreachable
        1232,  # host unreachable
    }
)


def _windows_storage_lost(error: OSError, native: int) -> bool:
    return native in WINDOWS_DEVICE_LOST or (
        native in WINDOWS_SHARE_LOST
        and isinstance(error.filename, (str, bytes))
        and bool(error.filename)
    )


GENERIC_REASONS = frozenset(
    {"unknown", "provider_extraction", "authentication_required"}
)
CODE_REASONS = {
    "age_restricted": "source_restricted",
    "members_only": "source_restricted",
    "geo_restricted": "source_restricted",
    "premium_only": "source_restricted",
    "private_video": "source_restricted",
    "drm_protected": "source_restricted",
    "login_required": "authentication_required",
    "bot_challenge": "authentication_required",
    "cookies_unavailable": "authentication_required",
    "video_unavailable": "source_unavailable",
    "live_not_started": "source_unavailable",
    "format_unavailable": "unsupported_format",
    "no_video_stream": "unsupported_format",
    "no_audio_stream": "unsupported_format",
    "tls_certificate": "network",
    "tls_handshake": "network",
    "dns_lookup": "network",
    "timeout": "network",
    "connection_refused": "network",
    "connection_reset": "network",
    "encoder_unavailable": "dependency_missing",
    "staged_output_missing": "validation",
    **dict.fromkeys(sorted(OUTPUT_CHECK_CODES), "validation"),
    "unsupported_url": "invalid_input",
    "disk_full": "disk_full",
}

FAILURE_REASONS = frozenset(
    {
        "network",
        "rate_limited",
        "authentication_required",
        "source_unavailable",
        "disk_full",
        "permission_denied",
        "transcoding",
        "validation",
        "unknown",
        "dependency_missing",
        "unsupported_format",
        "invalid_input",
        "output_conflict",
        "source_restricted",
        "provider_extraction",
        "filesystem",
        "resource_exhausted",
    }
)


def classify_failure(message: str) -> str:
    """Best-effort classification, never an error-message sanitization/upload path."""
    text = message[:16384].casefold()
    # Older provider wrappers listed possible missing runtimes and rate limits
    # after an observed empty format list. Those suggestions are not evidence
    # that either condition occurred on the user's machine.
    if any(
        observed in text
        for observed in (
            "no usable video source",
            "no video formats",
            "no usable audio source",
        )
    ):
        return "unsupported_format"
    for reason, markers in (
        (
            "dependency_missing",
            (
                "ffmpeg is required",
                "ffprobe is required",
                "yt-dlp import failed",
                "deno not found",
                "missing runtime",
                "javascript runtime",
                "js runtime",
            ),
        ),
        ("disk_full", ("no space left", "disk full", "not enough space")),
        (
            "permission_denied",
            ("permission denied", "access is denied", "read-only file system"),
        ),
        (
            "resource_exhausted",
            ("out of memory", "cannot allocate memory", "too many open files"),
        ),
        # Status codes only as HTTP errors: a bare "429" can be part of a video ID.
        ("rate_limited", ("http error 429", "too many requests", "rate limit")),
        (
            "source_restricted",
            (
                "not available in your country",
                "geo-restricted",
                "members-only",
                "age-restricted",
            ),
        ),
        (
            "authentication_required",
            ("sign in", "login required", "authentication", "cookies", "private video"),
        ),
        (
            "source_unavailable",
            (
                "video unavailable",
                "video has been removed",
                "video is not available",
                "http error 404",
                "copyright",
            ),
        ),
        (
            "network",
            (
                "timed out",
                "timeout",
                "connection",
                "network",
                "unable to resolve",
                "name resolution",
                "http error 500",
                "http error 502",
                "http error 503",
                "http error 504",
            ),
        ),
        (
            "output_conflict",
            ("already exists", "output conflict", "unsafe output", "symlink"),
        ),
        (
            "filesystem",
            (
                "no such file or directory",
                "input/output error",
                "device not configured",
                "stale file handle",
            ),
        ),
        (
            "unsupported_format",
            (
                "requested format is not available",
                "unsupported codec",
                "unsupported format",
                "no video formats",
                "no usable video source",
                "no usable audio source",
            ),
        ),
        (
            "invalid_input",
            (
                "invalid url",
                "unsupported url",
                "invalid image",
                "invalid audio",
                "invalid input",
            ),
        ),
        (
            "provider_extraction",
            (
                "unable to extract",
                "signature extraction",
                "nsig extraction",
                "javascript challenge",
            ),
        ),
        (
            "validation",
            (
                "validation",
                "ffprobe",
                "invalid output",
                "corrupt",
                "does not match its export plan",
                "output duration",
                "output container",
                "output file is missing or empty",
                "output does not contain",
                "completed without producing the expected",
            ),
        ),
        ("transcoding", ("ffmpeg", "encoder", "transcod", "conversion failed")),
    ):
        if any(marker in text for marker in markers):
            return reason
    return "unknown"
