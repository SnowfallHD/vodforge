"""Keep a requested language and provider track role stable across format changes."""

from __future__ import annotations

import re
from typing import Any

from .export_planning import source_format_rows
from .failure_diagnostics import SourceSelectionError

_LANGUAGE = r"[a-z]{2,3}(?:-[a-z0-9]{2,8}){0,3}"
_ROLES = {
    "original": "Marked original",
    "dubbed": "Dubbed",
    "descriptive": "Audio description",
    "unknown": "Role unknown",
}


def validate_audio_track(value: Any) -> str:
    """Only a language and track role can become durable user intent."""
    if value == "":
        return ""
    if isinstance(value, str):
        language, _, role = value.partition(":")
        if (
            re.fullmatch(_LANGUAGE, language)
            and language not in {"und", "zxx"}
            and role in _ROLES
        ):
            return value
    raise ValueError("Choose an available audio track in Preview.")


def _track_role(fmt: dict[str, Any]) -> str:
    note = str(fmt.get("format_note") or "")[:256].lower()
    rank = fmt.get("language_preference")
    if (
        str(fmt.get("language") or "").lower().endswith("-desc")
        or re.search(r"\b(?:descriptive|audio description)\b", note)
        or rank == -10
    ):
        return "descriptive"
    if re.search(r"\b(?:dubbed|dub)\b", note):
        return "dubbed"
    # The YouTube extractor marks original streams 10 and the default 5.
    # A default by itself gives no evidence of the spoken language's origin.
    if rank == 10 or re.search(r"\boriginal\b", note):
        return "original"
    return "unknown"


def audio_track_key(fmt: dict[str, Any]) -> str:
    code = str(fmt.get("language") or "").casefold().removesuffix("-desc")
    if code in {"und", "zxx"} or not re.fullmatch(_LANGUAGE, code):
        return ""
    return f"{code}:{_track_role(fmt)}"


def audio_facts(fmt: dict[str, Any]) -> dict[str, str]:
    key = audio_track_key(fmt)
    return {
        "Audio language": key.partition(":")[0] or "Unknown",
        "Audio track": _ROLES[_track_role(fmt)],
    }


def track_role_label(key: str) -> str:
    return (
        _ROLES[validate_audio_track(key).partition(":")[2]] if key else "Role unknown"
    )


def track_label(key: str) -> str:
    if not key:
        return "Automatic"
    return f"{key.partition(':')[0].upper()} · {track_role_label(key)}"


def has_audio(fmt: dict[str, Any]) -> bool:
    return str(fmt.get("acodec") or "").casefold() not in {"", "none"}


def track_formats(info: dict[str, Any], choice: str) -> dict[str, Any]:
    """Only keep eligible audio streams, including audio in progressive formats."""
    if not validate_audio_track(choice):
        return info
    rows = source_format_rows(info)
    available = [
        fmt
        for fmt in rows
        if not fmt.get("has_drm")
        and has_audio(fmt)
        and audio_track_key(fmt) == choice
        and fmt.get("format_id")
    ]
    if not available:
        raise SourceSelectionError(
            "The selected audio track is no longer available. Preview the link again to choose a track.",
            rows,
        )
    ids = {str(fmt["format_id"]) for fmt in available}
    if sum(str(fmt.get("format_id")) in ids for fmt in rows) != len(ids):
        raise SourceSelectionError(
            "The source returned ambiguous audio tracks. Preview the link again.", rows
        )
    return {
        **info,
        "formats": [
            fmt
            for fmt in rows
            if not has_audio(fmt) or str(fmt.get("format_id")) in ids
        ],
    }
