"""Exercise saved media through the actual Qt playback controls and provider."""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QSignalSpy, QTest

from tests.qt_waits import pump, until_settled
from tests.test_qt_scene_port import hover_pointer, qt_app, saved, wait_for_scene_frame
from yt_downloader.qt_quick import main


def until(condition):
    end = time.monotonic() + 7
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        pump(10)
    return False


def test_play_reopens_only_the_failed_saved_export(tmp_path, monkeypatch):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("A playable video fixture requires FFmpeg")
    for key in ("HOME", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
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


def test_volume_slider_mute_and_restore_reach_the_playing_audio_output(
    tmp_path, monkeypatch
):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("The audio and video fixture requires FFmpeg")
    for key in ("HOME", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    qt_app()
    row = saved(tmp_path, "Volume", "MP4")
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=96x64:r=10",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=16000:cl=mono",
            "-t",
            "15",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            row["vodforge_output_path"],
        ],
        check=True,
        timeout=30,
    )
    bridge = main.Bridge(None)
    bridge._engagement.presented_welcome()
    bridge._settings["whats_new_seen"] = main.SHOWCASE_ID
    bridge._runtime.history = [row]
    engine = main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    window.show()

    def point(item, x=0.5):
        return item.mapToScene(QPointF(item.width() * x, item.height() / 2)).toPoint()

    def click(item, x=0.5):
        assert item.isEnabled() and item.isVisible()
        pos = point(item, x)
        hover_pointer(window, pos)
        QTest.mouseClick(window, Qt.LeftButton, pos=pos)

    try:
        bridge.selectHome("Library")
        assert bridge.openLibraryItem(0)
        wait_for_scene_frame(window)
        player = window.property("mediaPlayer")
        assert until(
            lambda: (
                player.playbackState() == QMediaPlayer.PlayingState
                and player.position() > 0
            )
        )
        output = player.audioOutput()
        signals = QSignalSpy(output.volumeChanged)
        start = player.position()
        stage = window.findChild(QObject, "playerMediaStage")
        overlay = window.findChild(QObject, "embeddedPlayerOverlay")
        slider = overlay.findChild(QObject, "playerOverlayVolume")
        mute = overlay.findChild(QObject, "playerOverlayMute")
        hover_pointer(window, point(stage))
        assert until(lambda: slider.isVisible() and slider.width() > 5)
        until_settled(window)  # The slider is visible before its row is laid out.
        initial = output.volume()
        click(slider, 0.31)
        assert until(lambda: 0 < output.volume() < initial - 0.01)
        selected = output.volume()
        click(mute)
        assert until(lambda: output.volume() == 0)
        click(mute)
        assert until(lambda: abs(output.volume() - selected) < 0.001)
        assert signals.count() >= 3 and player.audioOutput() is output
        assert until(lambda: player.position() > start)
        player.pause()
        assert until(lambda: player.playbackState() == QMediaPlayer.PausedState)
        assert abs(output.volume() - selected) < 0.001
        player.play()
        assert until(lambda: player.playbackState() == QMediaPlayer.PlayingState)

        next_row = saved(tmp_path, "Next volume", "MP4")
        shutil.copyfile(row["vodforge_output_path"], next_row["vodforge_output_path"])
        bridge._runtime.history.append(next_row)
        assert bridge.openLibraryItem(1)

        def replacement_playing():
            replacement = window.property("mediaPlayer")
            return (
                replacement is not None
                and Path(replacement.source().toLocalFile())
                == Path(next_row["vodforge_output_path"])
                and replacement.playbackState() == QMediaPlayer.PlayingState
                and replacement.position() > 0
            )

        assert until(replacement_playing)
        assert (
            abs(window.property("mediaPlayer").audioOutput().volume() - selected)
            < 0.001
        )
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()
