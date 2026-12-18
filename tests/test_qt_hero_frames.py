"""Visual continuity of the two large pictures, using the real thumbnail cache."""

from pathlib import Path

from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtTest import QTest

from tests.test_qt_click_reliability import center
from tests.test_qt_interaction_invariants import _close, _launch
from tests.test_qt_run_artwork import image_bytes
from tests.test_qt_scene_port import saved, visual_item
from tests.test_qt_transcript import until
from yt_downloader.download_service import save_cached_thumbnail_bytes
from yt_downloader.history import application_data_dir


def test_watch_shading_stays_opaque_and_forge_uses_one_crop(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    records = []
    for name in ("red", "blue"):
        record = saved(tmp_path, name, "MP4")
        Path(record["vodforge_output_path"]).touch()
        assert save_cached_thumbnail_bytes(
            record, image_bytes(name), data_dir=application_data_dir()
        )
        records.append(record)
    _app, bridge, engine, window = _launch(tmp_path, monkeypatch, records)
    try:
        window.resize(1210, 750)
        picture = window.findChild(QObject, "forgeHeroMediaImage")
        QTest.qWait(240)
        for index in (1, 0):
            target = visual_item(window.contentItem(), f"runDeckArtwork_{index}")
            QTest.mouseClick(window, Qt.LeftButton, pos=center(target))
            until(lambda: picture.property("source").isLocalFile())
            assert (
                picture.property("source").toString()
                == bridge.forgeSelection["artwork"]
            )
            assert picture.property("asynchronous") and picture.property("mipmap")
            assert not picture.findChildren(QObject, "preparedArtwork")
            until(lambda: picture.property("progress") == 1)
            sample = window.grabWindow()
            coordinate = center(picture) * sample.devicePixelRatio()
            pixel = sample.pixelColor(coordinate)
            assert pixel.blue() > 200 if index else pixel.red() > 200
            QTest.qWait(200)
            assert window.grabWindow().pixelColor(coordinate) == pixel

        bridge.select("Watch")
        workspace = window.findChild(QObject, "workspace")
        banner = window.findChild(QObject, "watchHeroArtwork")
        until(lambda: banner.isVisible() and banner.property("progress") == 1)
        QTest.qWait(240)
        settled = window.grabWindow()
        point = (
            banner.mapToScene(QPointF(24, 20)).toPoint() * settled.devicePixelRatio()
        )
        workspace.setProperty("pageReveal", 0.72)
        QTest.qWait(20)
        assert workspace.property("pageReveal") == 0.72
        assert workspace.opacity() == 1
        assert window.grabWindow().pixelColor(point) == settled.pixelColor(point)
    finally:
        _close(bridge, engine, window)
