"""Local player fallback states and responsive video/side geometry."""

from dataclasses import replace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, Qt
from PySide6.QtQml import QQmlExpression
from PySide6.QtTest import QTest

from tests.qt_waits import until, until_settled
from tests.test_qt_scene_port import qt_app, saved
from yt_downloader.qt_quick import main


@pytest.mark.parametrize(
    "width,height,expected_side",
    [(820, 560, True), (1280, 800, True), (1920, 800, True), (1920, 1080, True)],
)
@pytest.mark.parametrize("others", [0, 1, 3])
def test_player_local_fallback_is_owner_safe_and_balanced(
    tmp_path, monkeypatch, width, height, expected_side, others
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    original_plan = main.player_related_plan

    def fallback_plan(*args):
        plan = original_plan(*args)
        return replace(plan, up_next=(), recent=plan.recent + plan.recent[:1])

    monkeypatch.setattr(main, "player_related_plan", fallback_plan)
    bridge = main.Bridge(None)
    bridge._runtime.history = [
        saved(tmp_path, str(i), "MP4") for i in range(others + 1)
    ]
    for i in range(others + 1):
        (tmp_path / f"{i}.mp4").write_bytes(b"fixture")
    engine = main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        assert bridge.openLibraryItem(0)
        window.resize(width, height)
        for _ in range(5):
            app.processEvents()
        side = window.findChild(QObject, "playerRelatedSide")
        compact = window.findChild(QObject, "playerRelatedCompact")
        scene = side.parentItem().parentItem().parentItem().parentItem()
        # Locate the production scene by its declared relatedCards property.
        while scene is not None and scene.property("relatedCards") is None:
            scene = scene.parentItem()
        cards = scene.property("relatedCards").toVariant()
        assert len(cards) == others
        assert len({row["owner"] for row in cards}) == others
        assert bridge.playerScene["owner"] not in {row["owner"] for row in cards}
        assert side.property("visible") is expected_side
        assert compact is None
        stage = window.findChild(QObject, "playerMediaStage")
        assert stage.width() / stage.height() == pytest.approx(16 / 9)
        assert stage.height() <= scene.height()
        if expected_side:
            assert stage.width() > scene.width() * 0.50
            assert 270 <= side.width() <= 360
        add = window.findChild(
            QObject,
            "playerRelatedAddMedia"
            if expected_side
            else "playerRelatedCompactAddMedia",
        )
        assert add.property("visible") is (others == 0)
        recent = window.findChild(QObject, "playerRecentRail")
        assert recent.property("visible") is (others > 0)
        # Recommendation fallback must not rename or suppress the independent
        # chronological rail. Check rendered text and geometry, including the
        # empty state and each supported window size.
        side_headings = [
            child.property("text")
            for child in side.childItems()
            if child.property("text") is not None
        ]
        recent_headings = [
            child.property("text")
            for child in recent.childItems()
            if child.property("text") is not None
        ]
        assert side_headings == ["MORE TO WATCH"]
        assert recent_headings == ["RECENTLY ADDED"]
        side_origin = side.mapToScene(QPointF(0, 0))
        recent_origin = recent.mapToScene(QPointF(0, 0))
        stage_origin = stage.mapToScene(QPointF(0, 0))
        assert side_origin.x() > stage_origin.x() + stage.width()
        if others:
            assert recent_origin.y() > stage_origin.y() + stage.height()
        else:
            assert not recent.isVisible()
            assert add.mapToScene(QPointF(0, add.height())).y() <= window.height()
        populated = recent.findChild(QObject, "playerRecentRepeater")
        assert populated.property("count") == others
        empty = window.findChild(QObject, "playerRelatedEmptyState")
        assert empty.property("visible") is (others == 0)
        placeholders = window.findChild(QObject, "playerSidePlaceholderRepeater")
        assert placeholders.property("count") == 0
        assert window.findChild(QObject, "playerBottomPlaceholderRepeater") is None
        assert scene.property("relatedLoading") is False
        bridge._playback_record = None
        bridge.playerSceneChanged.emit()
        app.processEvents()
        assert scene.property("relatedLoading") is True
        assert placeholders.property("count") == 2
        assert add.property("visible") is False
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


@pytest.mark.parametrize(
    "size,rotation,expected",
    [
        ((640, 360), 0, 16 / 9),
        ((320, 480), 0, 2 / 3),
        ((640, 360), 90, 9 / 16),
        ((400, 200), 270, 0.5),
    ],
)
def test_embedded_stage_follows_qt_displayed_frame_aspect(
    tmp_path, monkeypatch, size, rotation, expected
):
    from PySide6.QtGui import QImage
    from PySide6.QtMultimedia import QtVideo, QVideoFrame

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = qt_app()
    bridge = main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, "frame", "MP4")]
    (tmp_path / "frame.mp4").write_bytes(b"fixture")
    engine = main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        assert bridge.openLibraryItem(0)
        window.resize(1280, 800)
        window.show()
        assert QTest.qWaitForWindowExposed(window, 3000)
        until_settled(window)
        for _ in range(3):
            app.processEvents()
        output = window.findChild(QObject, "watchVideoSurface")
        frame = QVideoFrame(QImage(*size, QImage.Format_RGB32))
        frame.setRotation(QtVideo.Rotation(rotation))
        output.property("videoSink").setVideoFrame(frame)
        stage = window.findChild(QObject, "playerMediaStage")

        def stage_fits_frame():
            return stage.height() > 0 and stage.width() / stage.height() == (
                pytest.approx(expected)
            )

        until(stage_fits_frame, "the stage to take the frame's shape")
        until_settled(window)
        for _ in range(5):
            app.processEvents()
        assert stage.width() / stage.height() == pytest.approx(expected)
        assert QQmlExpression(
            engine.rootContext(), output, "fillMode === 1"
        ).evaluate()[0]
        rect = output.property("contentRect")
        assert rect.width() <= output.width() + 0.1
        assert rect.height() <= output.height() + 0.1
        overlay = window.findChild(QObject, "embeddedPlayerOverlay")
        left = overlay.findChild(QObject, "playerOverlayLeftActions")
        right = overlay.findChild(QObject, "playerOverlayRightActions")
        for width, height in ((1280, 800), (820, 584)):
            window.resize(width, height)
            until(
                lambda width=width, height=height: (
                    window.width() == width and window.height() == height
                ),
                f"the window to be {width} x {height}",
            )
            until_settled(window)
            until(stage_fits_frame, "the resized stage to keep the frame's shape")
            assert stage.width() / stage.height() == pytest.approx(expected)
            assert left.x() >= 0
            assert left.x() + left.width() + 4 <= right.x()
            assert right.x() + right.width() <= overlay.width()
            assert overlay.mapToScene(QPointF()).x() >= 0
            assert overlay.mapToItem(
                stage, overlay.boundingRect().center()
            ).x() == pytest.approx(stage.width() / 2, abs=1)
        scene = stage.parentItem()
        while scene.property("displayedVideoAspect") is None:
            scene = scene.parentItem()
        scene.setProperty("videoFill", True)
        until_settled(window)
        until(
            lambda: scene.property("videoAspect") == pytest.approx(expected),
            "the filled picture to keep the frame's shape",
        )
        assert stage.width() / stage.height() == pytest.approx(expected)
        assert scene.property("videoAspect") == pytest.approx(expected)
        if expected < 1:
            # Crop must actually reach the outer frame on a portrait video.
            assert output.width() == pytest.approx(overlay.width())
            assert output.property("contentRect").height() > output.height()
            scene.toggleFill()
            until(
                lambda: (
                    output.property("contentRect").width()
                    == pytest.approx(stage.width())
                ),
                "the picture to fit the stage again",
            )
            until_settled(window)
            assert output.property("contentRect").width() == pytest.approx(
                stage.width()
            )
            # This button sits outside the picture but inside the player.
            button = overlay.findChild(QObject, "playerOverlayOptions")
            point = button.mapToScene(button.boundingRect().center())
            assert point.x() > stage.mapToScene(QPointF(stage.width(), 0)).x()
            QTest.mouseMove(window, QPoint(4, 4))
            QTest.mouseMove(window, point.toPoint())
            until(button.isVisible, "the pointer to reveal the options button")
            until_settled(window)
            assert button.isVisible()
            QTest.mouseClick(window, Qt.LeftButton, pos=point.toPoint())
            assert window.findChild(QObject, "playerOptionsMenu").property("visible")
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()


def test_embedded_stage_respects_decoded_sample_aspect_ratio(tmp_path, monkeypatch):
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg required for real SAR fixture")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=320x240:r=2",
            "-vf",
            "setsar=2",
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(tmp_path / "sar.mp4"),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    qt_app()
    bridge = main.Bridge(None)
    bridge._runtime.history = [saved(tmp_path, "sar", "MP4")]
    engine = main.create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        window.resize(1280, 800)
        window.show()
        assert bridge.openLibraryItem(0)
        stage = window.findChild(QObject, "playerMediaStage")
        until(
            lambda: (
                stage.height() > 0
                and abs(stage.width() / stage.height() - 8 / 3) < 0.001
            ),
            "the stage to take the decoded picture's shape",
        )
        assert stage.width() / stage.height() == pytest.approx(8 / 3)
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()
