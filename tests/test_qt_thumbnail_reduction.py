"""Target-sized image filtering preserves owners and bounds derived memory."""

import hashlib
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QUrl

from yt_downloader.qt_quick.artwork import ThumbnailReductionProvider


@pytest.fixture
def provider():
    owner = QObject()
    yield ThumbnailReductionProvider(owner)


def test_engine_closes_worker_even_when_provider_is_still_referenced():
    from PySide6.QtQml import QQmlEngine

    from tests.test_qt_scene_port import qt_app

    qt_app()
    engine = QQmlEngine()
    provider = ThumbnailReductionProvider(engine)
    engine.addImageProvider("vodforge-thumbnails", provider)
    worker = provider._worker
    assert worker._thread.is_alive()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    worker._thread.join(2)
    assert not worker._thread.is_alive()


def request(provider, path, width, height, cover=False):
    return provider._reduce(QUrl.fromLocalFile(str(path)), width, height, cover, 7.0)


@pytest.mark.parametrize("dpr", [1, 2])
@pytest.mark.parametrize("dimensions", [(152, 86), (61, 48)])
def test_reduction_removes_aliasing_preserves_original(
    tmp_path, dpr, dimensions, provider
):
    source = tmp_path / "original.png"
    image = Image.new("RGB", (1280, 720))
    draw = ImageDraw.Draw(image)
    for x in range(1280):
        draw.line((x, 0, x, 720), fill="white" if x % 4 < 2 else "black")
    image.save(source)
    before = hashlib.sha256(source.read_bytes()).digest()
    w, h = (n * dpr for n in dimensions)
    result = request(provider, source, w, h)
    assert not result.isNull()
    assert result.width() <= w and result.height() <= h
    assert abs(result.width() / result.height() - 1280 / 720) < 0.04
    values = [result.pixelColor(x, 10).red() for x in range(8, result.width() - 8)]
    assert max(values) - min(values) <= 4
    assert hashlib.sha256(source.read_bytes()).digest() == before


def test_cover_geometry_and_source_revision(tmp_path, provider):
    source = tmp_path / "original.png"
    picture = Image.new("RGB", (1280, 720), "red")
    picture.paste("white", (0, 0, 140, 720))
    picture.paste("white", (1140, 0, 1280, 720))
    picture.save(source)
    fit = request(provider, source, 61, 48)
    cover = request(provider, source, 61, 48, True)
    assert (fit.width(), fit.height()) == (61, 34)
    # The centered crop and rounded mask now travel with the pixels.
    assert (cover.width(), cover.height()) == (61, 48)
    assert fit.pixelColor(3, 17).green() == 255
    assert cover.pixelColor(3, 24).green() == 0
    assert cover.pixelColor(57, 24).green() == 0
    assert cover.pixelColor(0, 0).alpha() == 0
    assert cover.pixelColor(30, 24).alpha() == 255
    assert any(
        0 < cover.pixelColor(x, y).alpha() < 255 for x in range(7) for y in range(7)
    )
    Image.new("RGB", (1280, 720), "blue").save(source)
    changed = request(provider, source, 61, 48)
    assert changed.pixelColor(30, 20).blue() == 255
    assert fit.pixelColor(30, 20).red() == 255


def test_cache_is_bounded_and_nonlocal_requests_rejected(tmp_path, provider):
    source = tmp_path / "original.png"
    Image.new("RGB", (1280, 720), "red").save(source)
    for width in range(50, 150):
        request(provider, source, width, 80)
    assert len(provider._reductions) <= 64
    assert provider._reduction_bytes <= 32 * 1024 * 1024
    remote = QUrl("https://example.invalid/image")
    assert provider.request(remote, 40, 40, False, 7.0) == 0
    assert provider._reduce(remote, 40, 40, False, 7.0).isNull()
    assert request(provider, tmp_path / "missing.png", 40, 40).isNull()


@pytest.mark.parametrize("dpr", [1, 2])
def test_qml_uses_physical_size_and_retains_ready_reduction_during_resize(
    tmp_path, dpr
):
    import os
    import subprocess
    import sys

    source = tmp_path / "stripes.png"
    image = Image.new("RGB", (1280, 720))
    draw = ImageDraw.Draw(image)
    for x in range(1280):
        draw.line((x, 0, x, 720), fill="white" if x % 4 < 2 else "black")
    image.save(source)
    script = """
import sys,threading
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from tests.qt_waits import until,until_settled
from yt_downloader.qt_quick.artwork import ThumbnailReductionProvider
app=QGuiApplication([]);view=QQuickView()
class TrackingProvider(ThumbnailReductionProvider):
 def __init__(self):
  super().__init__(view.engine());self.threads=[];self.sizes=[];self.types=[];self.deliveries=[]
 def imageType(self):
  self.types.append(threading.get_ident())
  return super().imageType()
 def requestImage(self,*args):
  self.deliveries.append(threading.get_ident())
  return super().requestImage(*args)
 def _reduce(self,source,w,h,cover,radius):
  self.threads.append(threading.get_ident());self.sizes.append((w,h))
  return super()._reduce(source,w,h,cover,radius)
provider=TrackingProvider()
view.engine().addImageProvider("vodforge-thumbnails",provider)
view.engine().rootContext().setContextProperty('thumbnailReductions',provider)
view.setSource(QUrl.fromLocalFile(str(Path('yt_downloader/qt_quick/ArtworkImage.qml').resolve())))
assert not view.errors()
item=view.rootObject();item.setProperty('inset',0)
item.setWidth(152);item.setHeight(86);view.resize(152,86)
item.setProperty('source',QUrl.fromLocalFile(sys.argv[1]));view.show()
def reduced(size):
 adopted=item.property('adoptedSource')
 return (provider.sizes and provider.sizes[-1]==size
  and adopted.host()=='vodforge-thumbnails'
  and item.property('presentedSource')==adopted)
dpr=int(sys.argv[2])
until(lambda:reduced((152*dpr,86*dpr)),'the first reduced thumbnail to be presented')
until_settled(view)
assert provider.threads and threading.get_ident() not in provider.threads
url=item.property('adoptedSource')
assert url.host()=='vodforge-thumbnails' and item.property('presentedSource')==url
assert provider.sizes[-1]==(152*dpr,86*dpr),provider.sizes
capture=view.grabWindow()
values=[capture.pixelColor(x,10*int(sys.argv[2])).red() for x in range(20,capture.width()-20)]
assert max(values)-min(values)<=4, (min(values),max(values))
item.setWidth(61);item.setHeight(48);view.resize(61,48)
assert item.property('adoptedSource')==url
until(lambda:item.property('adoptedSource')!=url and reduced((61*dpr,48*dpr)),
 'the resized thumbnail to replace the first one')
assert item.property('adoptedSource').host()=='vodforge-thumbnails'
# A callback from Qt's pixmap reader could deadlock a GUI row insertion.
assert provider.types and set(provider.types)=={threading.get_ident()}
assert provider.deliveries==[threading.get_ident()]*2
assert len(set(provider.threads))==1
assert item.property('adoptedSource')!=url
assert provider.sizes[-1]==(61*dpr,48*dpr),provider.sizes
assert item.property('presentedSource')==item.property('adoptedSource')
item.setProperty('circular',True)
assert item.property('presentedSource')==item.property('source')
view.close()
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(source), str(dpr)],
        cwd=Path(__file__).resolve().parents[1],
        env={
            **os.environ,
            "QT_QPA_PLATFORM": "offscreen",
            "QT_QUICK_BACKEND": "software",
            "QT_SCALE_FACTOR": str(dpr),
        },
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
