"""Delayed provider responses cannot clear a surviving owner's painted face."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image


@pytest.mark.parametrize("change_owner", [False, True])
@pytest.mark.parametrize("resize", [False, True])
def test_pending_artwork_retains_only_the_same_owner(tmp_path, change_owner, resize):
    Image.new("RGB", (320, 180), (200, 50, 50)).save(tmp_path / "red.png")
    Image.new("RGB", (320, 180), (50, 50, 200)).save(tmp_path / "blue.png")
    log_path = tmp_path / "probe.log"
    try:
        with log_path.open("w", encoding="utf-8") as log:
            result = subprocess.run(
                [
                    sys.executable,
                    __file__,
                    "--probe",
                    str(tmp_path),
                    str(int(change_owner)),
                    str(int(resize)),
                ],
                env={
                    **os.environ,
                    "HOME": str(tmp_path),
                    "LOCALAPPDATA": str(tmp_path),
                    "QT_QPA_PLATFORM": "offscreen",
                    "QT_QUICK_BACKEND": "software",
                    "QT_QUICK_CONTROLS_STYLE": "Basic",
                    "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                },
                stdout=log,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
                timeout=12,
            )
    except subprocess.TimeoutExpired:
        pytest.fail(
            "Artwork probe exceeded the unchanged 12s deadline.\n"
            + log_path.read_text(encoding="utf-8", errors="replace")
        )
    assert result.returncode == 0, log_path.read_text(
        encoding="utf-8", errors="replace"
    )


def probe(root: Path, change_owner: bool, resize: bool):
    import threading
    import time

    started = time.monotonic()

    def checkpoint(stage):
        print(f"{time.monotonic() - started:.3f}s: {stage}", flush=True)

    checkpoint("before Qt imports")

    from PySide6.QtCore import QMetaObject, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickView

    from tests.qt_waits import until, watch
    from yt_downloader.qt_quick.artwork import ThumbnailReductionProvider

    checkpoint("imports complete")

    entered = threading.Event()
    release = threading.Event()

    class DelayedProvider(ThumbnailReductionProvider):
        delay = False

        def _reduce(self, *args):
            if self.delay:
                entered.set()
                assert release.wait(5)
            return super()._reduce(*args)

    checkpoint("before application creation")
    app = QGuiApplication([])
    view = QQuickView()
    provider = DelayedProvider(view.engine())
    view.engine().addImageProvider("vodforge-thumbnails", provider)
    view.engine().rootContext().setContextProperty("thumbnailReductions", provider)

    def center_pixel():
        image = view.grabWindow()
        return image.pixelColor(image.width() // 2, image.height() // 2)

    red = QUrl.fromLocalFile(str(root / "red.png")).toString()
    blue = QUrl.fromLocalFile(str(root / "blue.png")).toString()
    change = f'art.source="{blue}"' if change_owner else "art.artworkDpr=2"
    component = Path(__file__).resolve().parents[1] / "yt_downloader/qt_quick"
    if os.environ.get("VODFORGE_TEST_CLEAR_PENDING") == "1":
        # Negative control edits only a disposable component, restoring the
        # clear-before-ready fault while retaining all provider/owner behavior.
        copied = root / "fault-component"
        copied.mkdir()
        code = (component / "ArtworkImage.qml").read_text()
        marker = "visible: artwork.preparedReady"
        assert marker in code
        (copied / "ArtworkImage.qml").write_text(
            code.replace(
                marker,
                marker + " && !reductionDebounce.running && !artwork.reductionRequest",
            )
        )
        component = copied

    qml = root / "probe.qml"
    qml.write_text(f'''import QtQuick
import "{component.as_uri()}"
Rectangle {{ id:frame; width:120;height:72;color:"#202020"
 readonly property url current: art.adoptedSource
 readonly property bool prepared: art.preparedReady
 readonly property int request: art.reductionRequest
 function startOldRequest() {{ art.artworkDpr=1.5 }}
 ArtworkImage {{ id:art; artworkDpr:1; anchors.fill:parent; inset:0; source:"{red}" }}
 Timer {{ id:trigger; interval:0; onTriggered: {{ {"frame.width=140; frame.height=84;" if resize else ""} {change} }} }}
 function startPending() {{ trigger.start() }}
}}''')
    checkpoint("before QML load")
    view.setSource(QUrl.fromLocalFile(str(qml)))
    assert not view.errors()
    view.show()
    frame = view.rootObject()
    until(lambda: frame.property("prepared"), "the first artwork to be prepared", 4)
    until(lambda: center_pixel().red() == 200, "the first artwork to be drawn", 4)
    before = view.grabWindow()
    checkpoint("initial frame captured")
    assert before.pixelColor(60, 36).red() == 200
    assert frame.property("prepared")
    previous = frame.property("current")
    provider.delay = True
    deliveries = []
    provider.ready.connect(lambda token, _url: deliveries.append(token))
    retired = 0
    if change_owner:
        QMetaObject.invokeMethod(frame, "startOldRequest")
        until(entered.is_set, "the old request to reach the worker", 2)
        retired = frame.property("request")
        assert retired
    QMetaObject.invokeMethod(frame, "startPending")
    if change_owner:
        until(
            lambda: center_pixel().red() != 200,
            "the old owner's artwork to leave the frame",
            2,
        )
    else:
        watch(50, "the same owner's artwork stays while its derivative is pending")
    pending = view.grabWindow()
    pending.save(str(root / "pending.png"))
    checkpoint("pending frame captured")
    pixel = pending.pixelColor(pending.width() // 2, pending.height() // 2)
    if change_owner:
        assert pixel.red() != 200, "old owner remains visible during replacement load"
    else:
        assert pixel.red() == 200 and pixel.blue() == 50, (
            "same-owner artwork cleared while derivative pending"
        )
    # Check again after debounce, during the worker's actual decode.
    until(
        lambda: entered.is_set() and frame.property("request") > retired,
        "the new request to reach the worker",
        2,
    )
    current = frame.property("request")
    assert provider._worker.busy
    mid = view.grabWindow()
    assert (mid.pixelColor(60, 36).red() == 200) != change_owner
    if not change_owner:
        assert frame.property("prepared") and frame.property("current") == previous
    release.set()
    # Wait for new pixels, not just a still-red retained image.
    expected_blue = 200 if change_owner else 50
    frames = []

    def new_pixels():
        frames[:] = [view.grabWindow()]
        return (
            frame.property("prepared")
            and frame.property("current") != previous
            and frames[-1]
            .pixelColor(frames[-1].width() // 2, frames[-1].height() // 2)
            .blue()
            == expected_blue
        )

    until(new_pixels, "the new artwork to be drawn", 4)
    final = frames[-1]
    assert frame.property("prepared") and frame.property("current") != previous
    assert deliveries == [current], deliveries
    checkpoint("final frame captured")
    final.save(str(root / "final.png"))
    assert (
        final.pixelColor(final.width() // 2, final.height() // 2).blue()
        == expected_blue
    )
    checkpoint("before view close")
    view.close()
    app.quit()
    checkpoint("probe finished")


if __name__ == "__main__":
    import faulthandler

    faulthandler.enable()
    faulthandler.dump_traceback_later(8, repeat=False)
    try:
        probe(Path(sys.argv[2]), bool(int(sys.argv[3])), bool(int(sys.argv[4])))
    finally:
        faulthandler.cancel_dump_traceback_later()
