import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import release_repository
from yt_downloader import distribution


@pytest.mark.parametrize(
    "origin",
    [
        "https://github.com/example/player.git",
        "git@github.com:example/player.git",
        "ssh://git@github.com/example/player",
    ],
)
def test_fork_release_requires_matching_checkout_and_host(origin):
    assert (
        release_repository.repository_for_origin(
            origin, "example/player", "Example/Player"
        )
        == "example/player"
    )
    with pytest.raises(ValueError):
        release_repository.repository_for_origin(
            origin, "example/player", "SnowfallHD/vodforge"
        )


@pytest.mark.parametrize(
    "origin",
    [
        "https://github.com/other/player",
        "https://other.invalid/example/player",
        "https://github.com/example/player\nhttps://github.com/other/player",
    ],
)
def test_mismatched_or_ambiguous_target_is_refused(origin):
    with pytest.raises(ValueError):
        release_repository.repository_for_origin(origin, "example/player", None)


def test_fork_must_replace_inherited_destinations(monkeypatch, tmp_path):
    monkeypatch.setattr(distribution, "GITHUB_REPOSITORY", "example/player")
    monkeypatch.setattr(distribution, "SITE_HOST", "getvodforge.com")
    with pytest.raises(ValueError, match="upstream"):
        release_repository.validate_distribution()
    monkeypatch.setattr(distribution, "SITE_HOST", "downloads.example")
    monkeypatch.setattr(distribution, "PREVIEW_ORIGIN", "https://preview.example")
    monkeypatch.setattr(distribution, "MACOS_TEAM_ID", "A23456789B")
    monkeypatch.setattr(distribution, "WINDOWS_PUBLISHER", "Example Studio")
    config = tmp_path / "assets/posthog-public-config.json"
    config.parent.mkdir()
    monkeypatch.setattr(
        release_repository, "__file__", str(tmp_path / "scripts/check.py")
    )
    config.write_text(json.dumps({"project_id": 664300, "capture_enabled": True}))
    with pytest.raises(ValueError, match="provider"):
        release_repository.validate_distribution()
    config.write_text(json.dumps({"capture_enabled": False}))
    release_repository.validate_distribution()


def test_mismatched_push_url_refused_before_any_release_operation(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "remote.origin.pushurl")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/example/another.git")
    result = subprocess.run(
        [sys.executable, "-m", "scripts.release_repository"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode and "origin must match" in result.stderr


def test_configured_fork_routes_downloads_repair_and_reports_to_its_own_services():
    # Import consumers after setting the simulated build's constants, as in a fresh app.
    probe = """
from yt_downloader import distribution as d
d.GITHUB_REPOSITORY = 'independent/player'
d.SITE_HOST = 'downloads.example'
d.SITE_ORIGIN = 'https://downloads.example'
d.PREVIEW_ORIGIN = 'https://preview.example'
from yt_downloader import updates, telemetry_credentials, support_transport, app_notices, analytics_consent, product_telemetry
from yt_downloader.platforms.windows.update_recovery import RECOVERY_FUNCTIONS
from runpy import run_path
assert updates.LATEST_RELEASE_API == 'https://api.github.com/repos/independent/player/releases/latest'
assert updates.RELEASES_PAGE == 'https://github.com/independent/player/releases/latest'
assert "$VODForgeRepository = 'independent/player'" in RECOVERY_FUNCTIONS
renderer = run_path('.github/scripts/render_release_notes.py')
assert renderer['asset_url']('1.2.3', 'example.zip') == 'https://github.com/independent/player/releases/download/v1.2.3/example.zip'
for url in (telemetry_credentials.ENDPOINT, support_transport.ENDPOINT, app_notices.NOTICES_URL,
            analytics_consent.POLICY_URL, product_telemetry.PRODUCT_TELEMETRY_ENDPOINT):
    assert url.startswith('https://downloads.example/api/'), url
"""
    subprocess.run(
        [sys.executable, "-c", probe],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
    )
