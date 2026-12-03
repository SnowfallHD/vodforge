from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from yt_downloader.settings_store import (
    SETTINGS_SCHEMA_VERSION,
    SettingsError,
    load_settings,
    save_settings,
    settings_file_path,
)


def test_settings_round_trip_is_private_and_atomic(tmp_path: Path) -> None:
    path = tmp_path / "state" / "settings.json"
    values = {
        "output_dir": str(tmp_path / "Desktop"),
        "quality": "720p HD",
        "write_thumbnail": False,
    }

    save_settings(path, values)

    assert load_settings(path) == values
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert list(path.parent.glob("*.tmp")) == []


def test_settings_path_uses_private_application_data_location(tmp_path: Path) -> None:
    assert settings_file_path(platform_name="darwin", home=tmp_path) == (
        tmp_path / "Library" / "Application Support" / "VODForge" / "settings.json"
    )


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"schema_version": 999, "values": {}},
        {"schema_version": SETTINGS_SCHEMA_VERSION, "values": []},
    ],
)
def test_malformed_settings_fail_closed_without_rewriting(
    tmp_path: Path, payload: object
) -> None:
    path = tmp_path / "settings.json"
    original = json.dumps(payload).encode()
    path.write_bytes(original)

    with pytest.raises(SettingsError):
        load_settings(path)

    assert path.read_bytes() == original


def test_settings_do_not_receive_url_cookie_or_tag_fields(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    values = {"output_dir": str(tmp_path), "output_type": "MP4"}
    save_settings(path, values)

    text = path.read_text(encoding="utf-8")
    assert "url" not in text.casefold()
    assert "cookie" not in text.casefold()
    assert "tags" not in text.casefold()
