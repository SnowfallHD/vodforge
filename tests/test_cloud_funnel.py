from __future__ import annotations

import json
from pathlib import Path

import pytest

from yt_downloader.distribution import SITE_HOST

pytestmark = pytest.mark.usefixtures("production_telemetry_contract")


@pytest.fixture(autouse=True)
def permitted_analytics(tmp_path, monkeypatch):
    from yt_downloader import analytics_consent

    analytics_consent.AnalyticsConsentOwner(tmp_path).choose(True)
    monkeypatch.setattr(analytics_consent, "application_data_dir", lambda: tmp_path)


from yt_downloader.cloud_funnel import (
    InstallationIdentityError,
    cloud_page_url,
    installation_platform,
    installation_state_path,
    load_or_create_installation_state,
    mark_cloud_seen_confirmed,
    mark_first_launch_confirmed,
    record_cloud_click,
    record_cloud_seen,
)


def test_installation_state_uses_normal_app_data_and_persists_across_reloads(
    tmp_path: Path,
):
    path = installation_state_path(data_dir=tmp_path / "VODForge")
    first = load_or_create_installation_state(path)
    second = load_or_create_installation_state(path)

    assert path == tmp_path / "VODForge" / "installation.json"
    assert second.install_id == first.install_id
    assert second.first_launch_confirmed is False
    assert second.cloud_seen_confirmed is False
    assert (
        json.loads(path.read_text(encoding="utf-8"))["install_id"] == first.install_id
    )


def test_marking_seen_preserves_install_id_across_restart(tmp_path: Path):
    path = installation_state_path(data_dir=tmp_path)
    original = load_or_create_installation_state(path)
    marked = mark_cloud_seen_confirmed(path, original.install_id)
    restarted = load_or_create_installation_state(path)

    assert marked.install_id == original.install_id
    assert restarted == marked
    assert restarted.cloud_seen_confirmed is True


def test_marking_first_launch_persists_across_restart_and_version_changes(
    tmp_path: Path,
):
    path = installation_state_path(data_dir=tmp_path)
    original = load_or_create_installation_state(path)
    marked = mark_first_launch_confirmed(path, original.install_id)
    restarted = load_or_create_installation_state(path)

    assert marked.install_id == original.install_id
    assert restarted == marked
    assert restarted.first_launch_confirmed is True
    assert restarted.cloud_seen_confirmed is False


def test_existing_installation_state_without_launch_flag_remains_compatible(
    tmp_path: Path,
):
    path = installation_state_path(data_dir=tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "install_id": "f9c775b1-4c5a-47c4-87bb-81fe51881e54",
                "cloud_seen_confirmed": True,
            }
        ),
        encoding="utf-8",
    )

    state = load_or_create_installation_state(path)

    assert state.first_launch_confirmed is False
    assert state.cloud_seen_confirmed is True


def test_existing_confirmed_install_is_not_reclassified_as_a_new_heycatch_launch(
    tmp_path: Path,
):
    path = installation_state_path(data_dir=tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "install_id": "f9c775b1-4c5a-47c4-87bb-81fe51881e54",
                "first_launch_confirmed": True,
                "cloud_seen_confirmed": False,
            }
        ),
        encoding="utf-8",
    )

    state = load_or_create_installation_state(path)

    assert state.heycatch_first_launch_confirmed is True
    assert state.product_telemetry_allowed is False


def test_invalid_state_is_not_silently_replaced(tmp_path: Path):
    path = installation_state_path(data_dir=tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"install_id":"hardware-derived"}', encoding="utf-8")

    with pytest.raises(InstallationIdentityError, match="unsupported schema"):
        load_or_create_installation_state(path)

    assert path.read_text(encoding="utf-8") == '{"install_id":"hardware-derived"}'


def test_platform_mapping_is_narrow_and_non_identifying():
    assert installation_platform("darwin") == "macos"
    assert installation_platform("win32") == "windows"
    assert installation_platform("linux") == "linux"
    assert installation_platform("freebsd") == "unknown"


def test_cloud_actions_use_the_current_credential_and_installation(
    tmp_path, monkeypatch
):
    from yt_downloader import cloud_funnel, telemetry_credentials
    from yt_downloader.version import __version__

    path = tmp_path / "installation.json"
    monkeypatch.setattr(cloud_funnel, "installation_state_path", lambda: path)
    state = load_or_create_installation_state(path)
    requests = []

    def accepted(self, action, install_id, version, platform):
        requests.append((self.path.parent, action, install_id, version, platform))
        return True

    monkeypatch.setattr(
        telemetry_credentials.TelemetryCredentialOwner, "cloud_event", accepted
    )
    for version in ("0.2.9", __version__):
        assert record_cloud_seen(state, app_version=version, platform_name="win32")
    assert record_cloud_click(state)
    assert requests == [
        (tmp_path, "cloud_seen", state.install_id, "0.2.9", "windows"),
        (tmp_path, "cloud_seen", state.install_id, __version__, "windows"),
        (
            tmp_path,
            "cloud_click",
            state.install_id,
            __version__,
            installation_platform(),
        ),
    ]
    assert (
        cloud_page_url(state.install_id)
        == f"https://{SITE_HOST}/pro?iid={state.install_id}"
    )
    assert cloud_page_url(None) == f"https://{SITE_HOST}/pro"
