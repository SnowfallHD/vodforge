"""Qt preference writes are debounced and observed only after durable success."""

from itertools import product

import pytest
from PIL import Image
from PySide6.QtCore import QUrl
from PySide6.QtTest import QSignalSpy

from tests.test_qt_scene_port import qt_app
from yt_downloader import settings_store
from yt_downloader.qt_quick import main as qt_main


@pytest.mark.parametrize("values", list(product(("MP4", "MP3"), repeat=3)))
@pytest.mark.parametrize("fail_first", [False, True])
def test_latest_intent_survives_debounce_and_failed_commit(
    tmp_path, monkeypatch, values, fail_first
):
    qt_app()
    for name in ("HOME", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    bridge = qt_main.Bridge(None)
    path = bridge._settings_path
    assert path.is_relative_to(tmp_path)
    original = path.read_bytes() if path.exists() else None
    writes = []
    snapshots = []
    real_save = qt_main.save_settings

    def save(target, fields):
        assert target == path
        writes.append(fields["output_type"])
        if fail_first and len(writes) == 1:
            raise settings_store.SettingsError("injected write failure")
        real_save(target, fields)

    monkeypatch.setattr(qt_main, "save_settings", save)
    monkeypatch.setattr(
        bridge,
        "_record_settings_snapshot",
        lambda: snapshots.append(settings_store.load_settings(path)),
    )
    timer = QSignalSpy(bridge._save_timer.timeout)
    try:
        cover = tmp_path / "private-cover.png"
        Image.new("RGB", (16, 16)).save(cover)
        assert bridge.setMp3CoverUrl(QUrl.fromLocalFile(str(cover)))
        for value in values:
            bridge.setOutputFormat(value)
        assert bridge._save_timer.isActive() and writes == []
        assert timer.wait(4000)
        if fail_first:
            assert snapshots == [] and bridge._save_timer.isActive()
            assert (path.read_bytes() if path.exists() else None) == original
            assert timer.wait(4000)
        assert timer.count() == (2 if fail_first else 1)
        assert writes == [values[-1]] * (2 if fail_first else 1)
        assert snapshots == [settings_store.load_settings(path)]
        assert snapshots[0]["output_type"] == values[-1]
        assert snapshots[0]["mp3_cover_art_mode"] == "No Art"
        assert str(cover) not in path.read_text(encoding="utf-8")
        assert not bridge._save_timer.isActive()
    finally:
        bridge.close()
