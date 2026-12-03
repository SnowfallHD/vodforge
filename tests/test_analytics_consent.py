import json

import pytest

from yt_downloader import analytics_consent as consent
from yt_downloader.analytics_consent import AnalyticsConsentOwner
from yt_downloader.settings_store import load_settings, save_settings


def save_historical_provider_choice(owner, enabled):
    """Persist the separate provider choice written by earlier desktop releases."""
    import uuid

    from yt_downloader.settings_store import update_analytics_settings

    update_analytics_settings(
        owner.path,
        {
            "posthog_choice": "granted" if enabled else "denied",
            "posthog_epoch": str(uuid.uuid4()),
        },
    )


def test_consent_migrates_into_config_and_survives_ui_saves(tmp_path):
    legacy = tmp_path / "analytics-consent.json"
    legacy.write_text(
        json.dumps({"choice": "denied", "mode": "default-on", "region_checked": True})
    )
    path = tmp_path / "settings.json"
    save_settings(path, {"output_dir": "/Downloads"})
    owner = AnalyticsConsentOwner(tmp_path)
    assert not owner.allowed
    assert owner.saved_region_mode is None  # New policy migration evaluates once.
    save_settings(path, {"output_dir": "/Other"})
    assert not AnalyticsConsentOwner(tmp_path).allowed
    owner.choose(True)
    assert load_settings(path)["output_dir"] == "/Other"
    assert AnalyticsConsentOwner(tmp_path).allowed
    # The old file is a recovery copy, never authority after migration.
    assert json.loads(legacy.read_text())["choice"] == "denied"


def test_new_consent_uses_only_config_json(tmp_path):
    owner = AnalyticsConsentOwner(tmp_path)
    owner.choose(False)
    assert not (tmp_path / "analytics-consent.json").exists()
    assert (
        load_settings(tmp_path / "settings.json")["analytics_consent"]["choice"]
        == "denied"
    )


@pytest.mark.parametrize(
    "mode,allowed", [("default-on", True), ("opt-in", False), ("unknown", False)]
)
def test_policy_defaults_and_durable_opt_out(tmp_path, monkeypatch, mode, allowed):
    monkeypatch.setattr(consent, "telemetry_collection_allowed", lambda: True)
    owner = AnalyticsConsentOwner(tmp_path)
    owner.update(mode=mode)
    assert owner.allowed is allowed
    owner.choose(False)
    owner.update(mode="default-on")
    assert not AnalyticsConsentOwner(tmp_path).allowed
    owner.choose(True)
    assert owner.allowed


def test_region_request_has_no_identity_and_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(consent, "telemetry_collection_allowed", lambda: True)

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            return json.dumps({"mode": "default-on"}).encode()

    def opener(request, timeout):
        assert request.data is None
        assert "?" not in request.full_url
        assert set(request.headers) == {"Accept"}
        assert timeout == 1.5
        return Response()

    owner = AnalyticsConsentOwner(tmp_path)
    assert owner.resolve(opener=opener) == "default-on"
    assert owner.allowed

    def offline(*args, **kwargs):
        raise OSError()

    assert owner.resolve(opener=offline) == "unknown"
    # An outage keeps the saved answer; only a real answer replaces it.
    assert owner.allowed


def test_test_and_source_builds_fail_closed(tmp_path, monkeypatch):
    owner = AnalyticsConsentOwner(tmp_path)
    owner.choose(True)
    monkeypatch.setattr(consent, "telemetry_collection_allowed", lambda: False)
    assert not consent.analytics_allowed(tmp_path)


def test_legacy_opt_out_is_preserved(tmp_path):
    save_settings(tmp_path / "settings.json", {"anonymous_usage_analytics": False})
    assert not AnalyticsConsentOwner(tmp_path).allowed
    assert AnalyticsConsentOwner(tmp_path).snapshot()["choice"] == "denied"


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("choice", [None, "granted", "denied"])
def test_retire_legacy_toggle_once_without_overriding_choice(tmp_path, legacy, choice):
    path = tmp_path / "settings.json"
    prefs = {"anonymous_usage_analytics": legacy, "output_dir": "/Downloads"}
    if choice is not None:
        prefs["analytics_consent"] = {"choice": choice}
    save_settings(path, prefs)
    owner = AnalyticsConsentOwner(tmp_path)
    expected = choice if choice is not None else ("denied" if legacy is False else None)
    assert owner.snapshot().get("choice") == expected
    assert "anonymous_usage_analytics" not in load_settings(path)
    assert load_settings(path)["output_dir"] == "/Downloads"
    owner.choose(True)
    save_settings(path, {"output_dir": "/Other", "anonymous_usage_analytics": False})
    assert "anonymous_usage_analytics" not in load_settings(path)
    assert AnalyticsConsentOwner(tmp_path).allowed


def test_fresh_profile_never_writes_legacy_toggle(tmp_path):
    owner = AnalyticsConsentOwner(tmp_path)
    owner.choose(False)
    assert "anonymous_usage_analytics" not in load_settings(tmp_path / "settings.json")


def test_late_region_response_cannot_enable_analytics(tmp_path, monkeypatch):
    monkeypatch.setattr(consent, "telemetry_collection_allowed", lambda: True)
    now = [0.0]
    monkeypatch.setattr(consent.time, "monotonic", lambda: now[0])

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            now[0] = 4.0
            return b'{"mode":"default-on","resolved":true}'

    def opener(request, timeout):
        assert timeout == 1.0
        return Response()

    owner = AnalyticsConsentOwner(tmp_path)
    assert owner.resolve(opener=opener, deadline=1.0) == "unknown"
    assert not owner.allowed


@pytest.mark.parametrize(
    "provider_mode,resolved,expected",
    [
        ("default-on", True, True),
        ("default-on", False, False),
        ("default-on", None, False),
        ("opt-in", True, False),
        (None, True, False),
        ("unknown", True, False),
    ],
)
def test_only_fresh_explicit_provider_policy_can_default_on(
    tmp_path, monkeypatch, provider_mode, resolved, expected
):
    monkeypatch.setattr(consent, "telemetry_collection_allowed", lambda: True)
    owner = AnalyticsConsentOwner(tmp_path)

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            return json.dumps(
                {
                    "mode": "default-on",
                    "posthog_mode": provider_mode,
                    "resolved": resolved,
                }
            ).encode()

    owner.resolve(opener=lambda *args, **kwargs: Response())
    owner.update(region_checked=True)
    assert owner.posthog_allowed is expected
    assert AnalyticsConsentOwner(tmp_path).posthog_allowed is expected
    if expected:
        import uuid

        assert uuid.UUID(owner.snapshot()["posthog_epoch"]).version == 4
    save_historical_provider_choice(owner, False)
    owner.resolve(opener=lambda *args, **kwargs: Response())
    owner.update(region_checked=True)
    assert not AnalyticsConsentOwner(tmp_path).posthog_allowed
    assert owner.snapshot()["posthog_choice"] == "denied"


def test_old_generic_default_and_explicit_refusals_are_never_upgraded(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(consent, "telemetry_collection_allowed", lambda: True)
    owner = AnalyticsConsentOwner(tmp_path)
    owner.update(mode="default-on", region_checked=True)
    assert owner.allowed and not owner.posthog_allowed
    save_historical_provider_choice(owner, True)
    assert owner.posthog_allowed
    owner.choose(False)
    owner.update(
        mode="default-on",
        posthog_mode="default-on",
        posthog_region_resolved=True,
        region_checked=True,
    )
    assert not owner.posthog_allowed
    assert owner.snapshot()["choice"] == "denied"


@pytest.mark.parametrize("general", [None, "granted", "denied"])
@pytest.mark.parametrize("provider", [None, "granted", "denied"])
def test_unified_choice_migration_preserves_refusals_without_grants(
    tmp_path, general, provider
):
    owner = AnalyticsConsentOwner(tmp_path)
    prior = {
        key: value
        for key, value in (("choice", general), ("posthog_choice", provider))
        if value is not None
    }
    consent.update_analytics_settings(owner.path, prior)
    owner.update(mode="default-on")
    owner.migrate_data_sharing_choice()
    state = owner.snapshot()
    if "denied" in (general, provider):
        assert state["choice"] == state["posthog_choice"] == "denied"
        assert not owner.allowed and not owner.posthog_allowed
    else:
        assert state.get("choice") == general
        assert state.get("posthog_choice") == provider
    before = owner.path.read_bytes()
    owner.migrate_data_sharing_choice()
    assert owner.path.read_bytes() == before
    owner.choose_data_sharing(True)  # A new explicit user action, never migration.
    assert owner.allowed and owner.posthog_allowed
    owner.choose_data_sharing(False)
    assert not owner.allowed and not owner.posthog_allowed
    reopened = AnalyticsConsentOwner(tmp_path)
    assert not reopened.allowed and not reopened.posthog_allowed


def test_unified_preference_write_failure_never_partially_grants(tmp_path, monkeypatch):
    owner = AnalyticsConsentOwner(tmp_path)
    owner.choose_data_sharing(False)
    original = consent.update_analytics_settings

    def fail_choices(path, changes, **kwargs):
        if "posthog_choice" in changes:
            raise OSError("Controlled atomic preference failure")
        return original(path, changes, **kwargs)

    monkeypatch.setattr(consent, "update_analytics_settings", fail_choices)
    with pytest.raises(OSError):
        owner.choose_data_sharing(True)
    assert not owner.allowed and not owner.posthog_allowed
