"""Saved data this version can't read must not hold up the update that can."""

import pytest

from tests.test_qt_scene_port import qt_app
from yt_downloader.qt_quick import main as qt_main
from yt_downloader.qt_quick import runtime as runtime_module


@pytest.mark.parametrize(
    "library_raw,runs_raw",
    [
        # Data from a newer version: the update is what fixes it.
        (b'{"schema_version": 999, "items": []}', None),
        (None, b"{"),
        (b'{"schema_version": 999, "items": []}', b"{"),
        (None, None),
    ],
)
def test_unreadable_saved_data_does_not_hold_up_an_update(
    tmp_path, monkeypatch, library_raw, runs_raw
):
    for name in ("HOME", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    (tmp_path / "Downloads").mkdir()
    path, runs = tmp_path / "history.json", tmp_path / "active.json"
    if library_raw is not None:
        path.write_bytes(library_raw)
    if runs_raw is not None:
        runs.write_bytes(runs_raw)
    monkeypatch.setattr(runtime_module, "history_file_path", lambda: path)
    monkeypatch.setattr(runtime_module, "run_state_file_path", lambda: runs)
    qt_app()
    bridge = qt_main.Bridge(None)
    try:
        unreadable = library_raw is not None or runs_raw is not None
        # New downloads stay refused either way.
        assert bridge._update_work_pending() is unreadable
        assert not bridge._update_install_blocked()
        bridge._download_poll_failed = True
        assert bridge._update_install_blocked()
        bridge._download_poll_failed = False
        if unreadable:
            # Another reason to wait still counts.
            monkeypatch.setattr(
                type(bridge._runtime._history_store), "unreadable", False
            )
            monkeypatch.setattr(type(bridge._runtime.recovery), "unreadable", False)
            assert bridge._update_install_blocked()
    finally:
        bridge.close()
