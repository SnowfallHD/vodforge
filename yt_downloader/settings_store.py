from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .history import application_data_dir
from .private_files import read_text, write_private_bytes

SETTINGS_SCHEMA_VERSION = 1
MAX_SETTINGS_FILE_BYTES = 64 * 1024
_FILE_LOCK = threading.RLock()


class SettingsError(RuntimeError):
    """Raised when persisted preferences cannot be read or written safely."""


def settings_file_path(**kwargs: Any) -> Path:
    return application_data_dir(**kwargs) / "settings.json"


def load_settings(path: Path) -> dict[str, Any]:
    """Load one bounded settings object; malformed files remain untouched."""

    try:
        if not path.exists():
            return {}
        if path.stat().st_size > MAX_SETTINGS_FILE_BYTES:
            raise SettingsError("VODForge settings are unexpectedly large.")
        payload = json.loads(read_text(path))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SettingsError(f"VODForge settings could not be loaded: {exc}") from exc
    if not isinstance(payload, dict):
        raise SettingsError("VODForge settings do not contain an object.")
    if payload.get("schema_version") != SETTINGS_SCHEMA_VERSION:
        raise SettingsError("VODForge settings use an unsupported schema version.")
    values = payload.get("values")
    if not isinstance(values, dict):
        raise SettingsError("VODForge settings do not contain preference values.")
    return dict(values)


def save_settings(path: Path, values: Mapping[str, Any]) -> None:
    """Atomically persist non-secret preferences with private permissions."""
    with _FILE_LOCK:
        merged = dict(values)
        existing = load_settings(path)
        if "analytics_consent" in existing:
            merged["analytics_consent"] = existing["analytics_consent"]
            merged.pop("anonymous_usage_analytics", None)
        if "automatic_updates" in existing:
            merged["automatic_updates"] = existing["automatic_updates"]
        _write_settings(path, merged)


def update_automatic_updates_setting(path: Path, enabled: bool) -> dict[str, Any]:
    """Commit an explicit update choice without racing ordinary preference saves."""
    with _FILE_LOCK:
        values = load_settings(path)
        values["automatic_updates"] = bool(enabled)
        _write_settings(path, values)
        return values


def update_analytics_settings(
    path: Path,
    changes: Mapping[str, Any],
    *,
    remove: tuple[str, ...] = (),
    migrate_legacy: bool = False,
) -> None:
    """Patch consent without racing or replacing ordinary UI preferences."""
    with _FILE_LOCK:
        values = load_settings(path)
        current = values.get("analytics_consent", {})
        state = dict(current) if isinstance(current, dict) else {}
        if migrate_legacy:
            if (
                state.get("choice") not in {"granted", "denied"}
                and values.get("anonymous_usage_analytics") is False
            ):
                state["choice"] = "denied"
            values.pop("anonymous_usage_analytics", None)
        state.update(changes)
        for key in remove:
            state.pop(key, None)
        values["analytics_consent"] = state
        _write_settings(path, values)


def _write_settings(path: Path, values: Mapping[str, Any]) -> None:

    payload = {
        "schema_version": SETTINGS_SCHEMA_VERSION,
        "values": dict(values),
    }
    try:
        encoded = json.dumps(
            payload, ensure_ascii=False, indent=2, sort_keys=True
        ).encode("utf-8")
        if len(encoded) > MAX_SETTINGS_FILE_BYTES:
            raise SettingsError("VODForge settings exceed the safe size limit.")
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_private_bytes(path, encoded)
    except (OSError, TypeError, ValueError) as exc:
        if isinstance(exc, SettingsError):
            raise
        raise SettingsError(f"VODForge settings could not be saved: {exc}") from exc
