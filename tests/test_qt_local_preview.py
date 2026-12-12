"""Local preview builds are useful offline without changing release preferences."""

from __future__ import annotations

from threading import Event

import pytest
from PySide6.QtCore import QObject

from tests.test_channel_artwork import ROW, profile
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_run_artwork import metadata
from tests.test_qt_scene_port import qt_app
from yt_downloader import version
from yt_downloader.channel_artwork import ChannelArtworkOwner
from yt_downloader.qt_quick import artwork, update_session
from yt_downloader.qt_quick import main as qt_main

LOCAL = "0.4.0-local.1"


def test_local_channel_is_explicit():
    assert version.is_local_preview("0.4.0-local")
    assert version.is_local_preview(LOCAL)
    for release in [
        "0.4.0",
        "0.4.0-rc.1",
        "0.4.0-dev",
        "0.4.0-localized",
        "0.4.0-preview",
    ]:
        assert not version.is_local_preview(release)
        assert not update_session.QtUpdateSession(release).local_preview


@pytest.mark.parametrize("enabled", [True, False])
def test_preview_preserves_user_preferences_and_skips_background_services(
    tmp_path, monkeypatch, enabled
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "app"))
    monkeypatch.setattr(qt_main, "__version__", LOCAL)
    monkeypatch.setattr(version, "__version__", LOCAL)
    path = qt_main.settings_file_path()
    qt_main.save_settings(path, {"automatic_updates": enabled})
    requests = []
    monkeypatch.setattr(
        update_session.QtUpdateSession,
        "_start",
        lambda *a, **k: requests.append("updater"),
    )
    monkeypatch.setattr(qt_main, "fetch_notices", lambda: requests.append("notices"))
    app, bridge, engine, window = _launch(tmp_path, monkeypatch, [])
    try:
        bridge._auto_check_updates()
        bridge._refresh_notices()
        bridge.checkForUpdates()
        bridge.repairUpdate()
        bridge.setAutomaticUpdates(not enabled)
        app.processEvents()
        assert requests == []
        assert bridge.localPreviewVersion == LOCAL
        assert not bridge._notice_fetching and not bridge._launch_check_done
        assert not bridge.automaticUpdates and not bridge.automaticUpdatesSupported
        assert not bridge.updateBusy and "local preview" in bridge.updateStatus
        assert not bridge.analyticsAvailable
        assert not window.findChild(
            QObject, "settingsCheckForUpdatesButton"
        ).isVisible()
    finally:
        _close(bridge, engine, window)
    assert qt_main.load_settings(path)["automatic_updates"] is enabled


def test_preview_can_read_expired_channel_cache_but_never_fetches(
    tmp_path, monkeypatch
):
    qt_app()
    folder = tmp_path / "artwork"
    channel = ChannelArtworkOwner(
        folder / "channels", loader=lambda *_: profile(), clock=lambda: 1.0
    )
    avatar = channel.resolve(ROW, "avatar", Event())
    assert avatar and avatar.is_file()
    channel.close()
    monkeypatch.setattr(version, "__version__", LOCAL)
    requests = []
    monkeypatch.setattr(
        artwork,
        "download_bounded_url_bytes",
        lambda *a, **k: requests.append("thumbnail"),
    )
    monkeypatch.setattr(
        ChannelArtworkOwner, "_load_worker", lambda *a, **k: requests.append("channel")
    )
    owner = artwork.QtArtwork(folder)
    try:
        assert owner._source.channels.resolve(ROW, "avatar", Event()) == avatar
        assert owner.channel_profile(ROW)["name"] == "Creator"
        for role in ("run", "hero"):
            assert not owner._resolve(metadata(), (240, 135), role, Event())
        assert requests == []
    finally:
        owner.close()


def test_normal_exit_releases_the_scene_while_its_context_is_alive(tmp_path):
    """A new process owns the actual Qt event loop and the retained bridge."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    env = dict(
        os.environ,
        HOME=str(tmp_path),
        USERPROFILE=str(tmp_path),
        LOCALAPPDATA=str(tmp_path),
        XDG_DATA_HOME=str(tmp_path),
        QT_QPA_PLATFORM="offscreen",
        QT_QUICK_BACKEND="software",
        VODFORGE_DISABLE_TELEMETRY="1",
    )
    script = """
from PySide6.QtCore import QTimer, QCoreApplication
from shiboken6 import isValid
from yt_downloader.qt_quick import main as qt

live = []
create = qt.create_engine
def capture(bridge, **kwargs):
    engine = create(bridge, **kwargs)
    live.append((engine, bridge))
    QTimer.singleShot(100, QCoreApplication.quit)
    return engine
qt.create_engine = capture
assert qt.main() == 0
engine, bridge = live[0]
assert bridge._closed
assert not isValid(engine), 'The QML scene outlived its event loop'
"""
    process = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=40,
        check=False,
    )
    assert process.returncode == 0, process.stderr[:1000]
    assert "TypeError:" not in process.stderr, process.stderr[:1000]
