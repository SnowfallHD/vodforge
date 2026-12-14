"""Local demo decoding and lifecycle; fixture footage is not a UI recording."""

import shutil
import subprocess
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QTimer, QUrl
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtQml import QQmlComponent, QQmlContext, QQmlEngine
from PySide6.QtTest import QSignalSpy

from tests.test_qt_scene_port import qt_app
from yt_downloader.qt_quick import main
from yt_downloader.whats_new import HIGHLIGHTS


def wait_until(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        loop = QEventLoop()
        QTimer.singleShot(20, loop.quit)
        loop.exec()
    assert predicate()


@pytest.mark.parametrize(
    "asset",
    [None, *(Path(slide.recording).stem for slide in HIGHLIGHTS if slide.recording)],
)
def test_recorded_preview_decodes_silently_and_releases_hidden_media(
    tmp_path, monkeypatch, asset
):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("Existing FFmpeg required to make local decoder fixture")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    movie = tmp_path / "decoder-fixture.mp4"
    if asset:
        movie = Path(__file__).parents[1] / "assets/whats-new" / f"{asset}.mp4"
    else:
        subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=red:s=320x180:r=20",
                "-t",
                "1",
                "-an",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(movie),
            ],
            check=True,
            timeout=15,
        )
    qt_app()
    bridge = main.Bridge(None)
    engine = main.create_engine(bridge)
    window = engine.rootObjects()[0]
    context = QQmlContext(QQmlEngine.contextForObject(window))
    component = QQmlComponent(
        engine,
        QUrl.fromLocalFile(
            str(
                Path(__file__).parents[1]
                / "yt_downloader/qt_quick/RecordedFeaturePreview.qml"
            )
        ),
    )
    preview = component.create(context)
    assert preview is not None, component.errors()
    preview.setParentItem(window.contentItem())
    assert preview.findChild(QObject, "recordedPreviewPause") is None
    preview.setWidth(430)
    preview.setHeight(242)
    preview.setProperty("recordingSource", QUrl.fromLocalFile(str(movie)))
    preview.setProperty("foreground", True)

    def current_player():
        return preview.property("mediaPlayer")

    try:
        assert not preview.property("loadRecording")
        preview.setProperty("active", True)
        wait_until(lambda: current_player() is not None)
        player = current_player()
        wait_until(
            lambda: (
                player.playbackState() == QMediaPlayer.PlayingState
                and preview.property("frameReady")
            )
        )
        # Paging must retire the old decoder/output owner, including rapid reversals.
        for key in (
            "appearance",
            "playlist-review",
            "collections",
            "caption-search",
            "appearance",
        ):
            old_player = player
            target = Path(__file__).parents[1] / "assets/whats-new" / f"{key}.mp4"
            if player.source() == QUrl.fromLocalFile(str(target)):
                continue
            preview.setProperty("recordingSource", QUrl.fromLocalFile(str(target)))
            player = current_player()
            assert player is not old_player
            wait_until(
                lambda player=player, target=target: (
                    player.source() == QUrl.fromLocalFile(str(target))
                )
            )
        wait_until(
            lambda: (
                preview.property("frameReady")
                and player.playbackState() == QMediaPlayer.PlayingState
            )
        )
        assert player.audioOutput().isMuted()
        assert player.audioOutput().volume() == 0
        wait_until(lambda: player.duration() > 0)
        preview.setProperty("foreground", False)
        wait_until(lambda: player.playbackState() == QMediaPlayer.PausedState)
        assert preview.property("frameReady")
        assert not preview.property("playRecording")
        finished = QSignalSpy(preview.finished)
        preview.setProperty("foreground", True)
        player.setPosition(player.duration() - 100)
        wait_until(lambda: finished.count() == 1)
        assert player.playbackState() == QMediaPlayer.StoppedState
        preview.setProperty("reducedMotion", True)
        wait_until(lambda: current_player() is None)
        assert not preview.property("loadRecording")
        preview.setProperty("reducedMotion", False)
        preview.setProperty("foreground", True)
        wait_until(lambda: current_player() is not None)
        preview.setProperty("active", False)
        wait_until(lambda: current_player() is None)
        preview.setProperty("active", True)
        wait_until(lambda: current_player() is not None)
        preview.setVisible(False)
        wait_until(lambda: current_player() is None)
        preview.setVisible(True)
        wait_until(lambda: current_player() is not None)
        window.hide()
        wait_until(lambda: current_player() is None)
        assert bridge._playback_binding is None
    finally:
        preview.deleteLater()
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()
