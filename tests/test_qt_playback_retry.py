"""A restored export must play in the same window after a provider error."""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest

from tests.test_qt_scene_port import qt_app, saved
from yt_downloader.qt_quick import main


def test_play_reopens_only_the_failed_saved_export(tmp_path, monkeypatch):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("A playable video fixture requires FFmpeg")
    for key in ("HOME", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    row = saved(tmp_path, "Restored", "MP4")
    media = tmp_path / "Restored.mp4"
    healthy = tmp_path / "healthy.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=128x72:r=18",
            "-t",
            "4",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(healthy),
        ],
        check=True,
        timeout=30,
    )
    media.write_bytes(b"Unavailable during synchronization")
    bridge = main.Bridge(None)
    bridge._runtime.history = [row]
    engine = main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    window.show()

    def until(condition):
        end = time.monotonic() + 7
        while time.monotonic() < end:
            app.processEvents()
            if condition():
                return True
            QTest.qWait(10)
        return False

    def player():
        return window.property("mediaPlayer")

    try:
        bridge.selectHome("Library")
        assert bridge.openLibraryItem(0)
        assert until(lambda: player().error() != QMediaPlayer.NoError)
        failed = bridge._playback_generation
        other = saved(tmp_path, "Other", "MP4")
        bridge._runtime.history = [other]
        assert not bridge.retryPlayback(failed)
        bridge._runtime.history.append(row)
        assert not bridge.retryPlayback(failed - 1)
        assert bridge._playback_generation == failed
        shutil.copyfile(healthy, media)
        stage = window.findChild(QObject, "playerMediaStage")
        assert until(
            lambda: (
                window.isExposed()
                and stage.isVisible()
                and stage.width() > 1
                and stage.height() > 1
            )
        )
        point = stage.mapToItem(
            window.contentItem(), QPointF(stage.width() / 2, stage.height() / 3)
        )
        QTest.mouseClick(window, Qt.LeftButton, pos=point.toPoint())
        assert until(
            lambda: (
                player().playbackState() == QMediaPlayer.PlayingState
                and player().position() >= 150
            )
        )
        assert bridge._playback_generation == failed + 1
        assert Path(bridge.playbackUrl.toLocalFile()) == media
        assert not bridge.retryPlayback(failed)
        assert not bridge.retryPlayback(bridge._playback_generation)
        bridge.returnToPlaybackOrigin()
        assert bridge.selection == "Library"
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()
