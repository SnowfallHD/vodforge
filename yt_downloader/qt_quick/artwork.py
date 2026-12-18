"""Async Qt adapter for the existing LibraryArtworkSource owner."""

from __future__ import annotations

import hashlib
import io
import json
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from PIL import Image, ImageDraw, ImageFilter, ImageOps
from PySide6.QtCore import Property, QObject, QSize, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QImage, QPainter, QPainterPath
from PySide6.QtQuick import QQuickImageProvider

from yt_downloader.archive_work import ArchiveWorkOwner
from yt_downloader.download_service import (
    THUMBNAIL_MAX_BYTES,
    best_thumbnail_for_download,
    cached_thumbnail_path,
    existing_cached_thumbnail_path,
    save_cached_thumbnail_bytes,
)
from yt_downloader.history import history_archive_owner, history_output_path
from yt_downloader.library_artwork_source import LibraryArtworkSource
from yt_downloader.private_files import write_private_bytes
from yt_downloader.product_theme import ARTWORK_CHOICES
from yt_downloader.thumbnail_network import download_bounded_url_bytes
from yt_downloader.version import is_local_preview
from yt_downloader.visual_materials import background_copy, has_background_copy


class ArtworkSettings(QObject):
    """One optional private background, separate from downloaded media."""

    changed = Signal()
    committed = Signal()

    def __init__(self, directory: Path, choice: object, *, writable: bool):
        super().__init__()
        self._path = directory / "appearance-background-v1.png"
        self._writable = writable
        self._has_image = has_background_copy(self._path)
        self._revision = 0
        self._choice = str(choice) if str(choice) in ARTWORK_CHOICES else "theme"
        self._error = ""
        if self._choice == "custom" and not self._has_image:
            self._choice = "solid"
            self._error = (
                "The background image is missing. Choose an image to replace it."
            )
        self._worker: ArchiveWorkOwner | None = None

    @Property(str, notify=changed)
    def choice(self) -> str:
        return self._choice

    @Property(str, notify=changed)
    def label(self) -> str:
        return ARTWORK_CHOICES[self._choice]

    @Property(cast(type, "QVariantList"), notify=changed)
    def options(self) -> list[dict[str, str]]:
        return [
            {"key": key, "label": label}
            for key, label in ARTWORK_CHOICES.items()
            if key != "custom" or self._has_image
        ]

    @Property(QUrl, notify=changed)
    def image(self) -> QUrl:
        if not self._has_image:
            return QUrl()
        url = QUrl.fromLocalFile(str(self._path))
        url.setQuery(f"v={self._revision}")
        return url

    @Property(str, notify=changed)
    def error(self) -> str:
        if not self._writable:
            return "Settings are read-only. Check the app data folder."
        return self._error

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._worker is not None and self._worker.busy

    @Slot(str, result=bool)
    def select(self, key: str) -> bool:
        if not self._writable or self.busy or key not in ARTWORK_CHOICES:
            return False
        if key == "custom" and not self._has_image:
            return False
        previous, self._choice = self._choice, key
        self._error = ""
        self.changed.emit()
        if previous != key:
            self.committed.emit()
        return True

    @Slot(QUrl, result=bool)
    def chooseImage(self, url: QUrl) -> bool:
        if not self._writable or self.busy:
            return False
        path = Path(url.toLocalFile())
        if (
            not url.isLocalFile()
            or url.authority()
            or not path.is_absolute()
            or path == self._path
        ):
            self._error = "Choose a JPEG, PNG or WebP image on this device."
            self.changed.emit()
            return False
        if self._worker is None:
            self._worker = ArchiveWorkOwner()
        self._error = ""
        token = self._worker.submit("background", lambda _: background_copy(path))
        self.changed.emit()
        return token is not None

    def poll(self) -> None:
        if self._worker is None:
            return
        result = self._worker.poll()
        if result is None:
            return
        # The worker retains its last input and result until the next job.
        # A one-off import need not keep a photo or a waiting thread alive.
        self.close()
        if result.error or not result.value:
            self._error = (
                "Choose a readable JPEG, PNG or WebP up to 50 MB and 40 megapixels."
            )
        else:
            try:
                write_private_bytes(self._path, result.value)
            except OSError:
                self._error = "Couldn’t save the background. Check the app data folder."
            else:
                self._has_image = True
                self._revision += 1
                self.select("custom")
                return
        self.changed.emit()

    @Slot(result=bool)
    def removeImage(self) -> bool:
        if not self._writable or self.busy or not self._has_image:
            return False
        try:
            if has_background_copy(self._path):
                self._path.unlink()
        except OSError:
            self._error = "Couldn’t remove the background copy. Try again."
            self.changed.emit()
            return False
        self._has_image = False
        return self.select("solid" if self._choice == "custom" else self._choice)

    def close(self) -> None:
        if self._worker is not None:
            self._worker.close()
            self._worker = None


def thumbnail_path(
    record: dict[str, Any], *, data_dir: Path | None = None
) -> Path | None:
    preview = str(record.get("preview_thumbnail_path") or "").strip()
    if preview:
        path = Path(preview)
        if path.is_file():
            return path
    return existing_cached_thumbnail_path(record, data_dir=data_dir)


def _avatar_cache_target(
    source: Path, cache_dir: Path, size: tuple[int, int]
) -> tuple[Path, int] | None:
    try:
        stat = source.stat()
        if not source.is_file() or not 0 < stat.st_size <= 10 * 1024 * 1024:
            return None
        diameter = max(32, min(512, size[0], size[1]))
        identity = (
            "diffuse",
            str(source.resolve()),
            stat.st_size,
            stat.st_mtime_ns,
            diameter,
        )
        digest = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        target = cache_dir / f"avatar-{digest}.png"
        return target, diameter
    except (OSError, ValueError, OverflowError):
        return None


def circular_avatar_asset(
    source: Path, cache_dir: Path, size: tuple[int, int]
) -> Path | None:
    """Cache an uncropped channel image inside a transparent circular avatar."""
    try:
        cached = _avatar_cache_target(source, cache_dir, size)
        if cached is None:
            return None
        target, diameter = cached
        if target.is_file() and target.stat().st_size > 0:
            return target
        with Image.open(source) as opened:
            if opened.width * opened.height > 40_000_000:
                return None
            image = opened.convert("RGBA")
        radius = diameter / 2 - 4
        scale = 2 * radius / math.hypot(image.width, image.height)
        image = image.resize(
            (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
            Image.Resampling.LANCZOS,
        )
        # Diffuse the local colors behind the complete picture. Work on the
        # bounded thumbnail so a large original never needs a second full decode.
        tones = image.resize((20, 20), Image.Resampling.BOX)
        canvas = tones.filter(ImageFilter.GaussianBlur(1.5)).resize(
            (diameter, diameter), Image.Resampling.BILINEAR
        )
        mask = Image.new("L", (diameter * 3, diameter * 3))
        ImageDraw.Draw(mask).ellipse((0, 0, mask.width - 1, mask.height - 1), fill=220)
        canvas.putalpha(mask.resize(canvas.size, Image.Resampling.LANCZOS))
        canvas.alpha_composite(
            image,
            ((diameter - image.width) // 2, (diameter - image.height) // 2),
        )
        output = io.BytesIO()
        canvas.save(output, format="PNG")
        write_private_bytes(target, output.getvalue())
        return target
    except (OSError, ValueError, OverflowError):
        return None


def existing_circular_avatar_asset(
    source: Path, cache_dir: Path, size: tuple[int, int]
) -> Path | None:
    """Find a prepared avatar without decoding or resizing on the UI thread."""
    try:
        cached = _avatar_cache_target(source, cache_dir, size)
        if cached is None:
            return None
        target, _diameter = cached
        return target if target.is_file() and target.stat().st_size > 0 else None
    except (OSError, ValueError, OverflowError):
        return None


class QtArtwork:
    """Bounded background acquisition; QML only sees completed local URLs."""

    def __init__(self, cache_dir: Path) -> None:
        self._source = LibraryArtworkSource(
            cache_dir,
            thumbnail_path=lambda record: thumbnail_path(
                record, data_dir=cache_dir.parent
            ),
            media_path=history_output_path,
        )
        # A blocked filesystem read must allow the window to close.
        self._owner = ArchiveWorkOwner()
        self._cancelled = threading.Event()
        self._pending: dict[str, tuple[dict[str, Any], tuple[int, int], str]] = {}
        self._active_key: str | None = None
        self._active_source: tuple[str, ...] | None = None
        self._request_sources: dict[str, tuple[str, ...]] = {}
        self._ready: dict[str, str] = {}
        self._cached_fallback: dict[str, str] = {}
        # What the request presented when it was queued. A later read can find
        # the worker's freshly saved file as a fallback, but the views that
        # rendered the queued value still need the completion repaint.
        self._queued_fallback: dict[str, str] = {}
        self._unavailable: dict[str, float] = {}

    def _private_cached_fallback(self, record: dict[str, Any], key: str) -> str:
        if key in self._cached_fallback:
            return self._cached_fallback[key]
        path = cached_thumbnail_path(record, data_dir=self._source.cache_dir.parent)
        url = ""
        if path is not None:
            try:
                if path.is_file() and 0 < path.stat().st_size <= THUMBNAIL_MAX_BYTES:
                    url = QUrl.fromLocalFile(str(path)).toString()
            except OSError:
                pass
        if url:
            self._cached_fallback[key] = url
        return url

    def _private_cached_avatar_fallback(
        self, record: dict[str, Any], key: str, size: tuple[int, int]
    ) -> str:
        if key in self._cached_fallback:
            return self._cached_fallback[key]
        path = cached_thumbnail_path(record, data_dir=self._source.cache_dir.parent)
        if path is None:
            return ""
        avatar = existing_circular_avatar_asset(
            path, self._source.cache_dir / "avatars", size
        )
        if avatar is None:
            return ""
        url = QUrl.fromLocalFile(str(avatar)).toString()
        self._cached_fallback[key] = url
        return url

    @staticmethod
    def _key(owner: str, size: tuple[int, int], role: str) -> str:
        return f"{owner}\0{role}\0{size[0]}x{size[1]}"

    def state(self, owner: str, size: tuple[int, int], role: str) -> str:
        key = self._key(owner, size, role)
        if key in self._ready or key in self._cached_fallback:
            return "ready"
        if key in self._pending:
            return "pending"
        if self._unavailable.get(key, 0) > time.monotonic():
            return "unavailable"
        return "idle"

    @staticmethod
    def _request_source(record: dict[str, Any]) -> tuple[str, ...]:
        thumbnail = best_thumbnail_for_download(record) or {}
        return tuple(
            str(value or "")
            for value in (
                thumbnail.get("url"),
                record.get("webpage_url"),
                record.get("preview_thumbnail_path"),
                record.get("vodforge_output_path"),
                record.get("vodforge_output_dir"),
            )
        )

    def request(
        self,
        record: dict[str, Any],
        size: tuple[int, int] = (320, 180),
        role: str = "media",
    ) -> str:
        if self._cancelled.is_set():
            return ""
        owner = history_archive_owner(record)
        if not owner:
            return ""
        key = self._key(owner, size, role)
        source = self._request_source(record)
        if self._request_sources.get(key, source) != source:
            # Early metadata can precede thumbnail discovery. A new source must
            # not inherit a prior negative lookup or publish an in-flight old one.
            self._unavailable.pop(key, None)
            self._ready.pop(key, None)
            self._cached_fallback.pop(key, None)
            if key in self._pending:
                self._pending[key] = (dict(record), size, role)
        self._request_sources[key] = source
        if key in self._ready:
            return self._ready[key]
        fallback = (
            self._private_cached_avatar_fallback(record, key, size)
            if role == "avatar"
            else self._private_cached_fallback(record, key)
        )
        if (
            self._unavailable.get(key, 0) > time.monotonic()
            or key in self._pending
            or len(self._pending) >= (16 if role in {"media", "run"} else 12)
        ):
            return fallback
        self._unavailable.pop(key, None)
        self._pending[key] = (dict(record), size, role)
        self._queued_fallback[key] = fallback
        self._start_next()
        return fallback

    def _start_next(self) -> None:
        if (
            self._active_key is not None
            or not self._pending
            or self._cancelled.is_set()
        ):
            return
        # Visible media cards take precedence over decorative group artwork.
        # Keep a few queue slots for cards when a page has many channel avatars.
        key, (record, size, role) = next(
            (
                (key, task)
                for key, task in self._pending.items()
                if task[2] in {"media", "run"}
            ),
            next(iter(self._pending.items())),
        )
        if (
            self._owner.submit(
                "qt_artwork",
                lambda cancelled: self._resolve(
                    record,
                    size,
                    role,
                    cancelled,
                    current=lambda: (
                        self._request_source(record) == self._request_sources.get(key)
                    ),
                ),
            )
            is not None
        ):
            self._active_key = key
            self._active_source = self._request_source(record)

    def channel_profile(self, record: dict[str, Any]) -> dict[str, str]:
        return self._source.channels.snapshot(record)

    def _resolve(
        self,
        record: dict[str, Any],
        size: tuple[int, int],
        role: str,
        cancelled: threading.Event,
        *,
        current: Callable[[], bool] = lambda: True,
    ) -> str:
        asset = self._source.resolve_asset(record, size, role, cancelled)
        if asset is not None and role == "avatar" and not cancelled.is_set():
            avatar = circular_avatar_asset(
                asset.path, self._source.cache_dir / "avatars", size
            )
            return QUrl.fromLocalFile(str(avatar)).toString() if avatar else ""
        if (
            asset is None
            and role in {"hero", "run"}
            and not cancelled.is_set()
            and not is_local_preview()
        ):
            thumbnail = best_thumbnail_for_download(record)
            url = str((thumbnail or {}).get("url") or "").strip()
            if url:
                try:
                    data = download_bounded_url_bytes(
                        url,
                        source_url=str(record.get("webpage_url") or "") or None,
                        timeout_seconds=15,
                    )
                    if not cancelled.is_set() and current():
                        path = save_cached_thumbnail_bytes(
                            record, data, data_dir=self._source.cache_dir.parent
                        )
                        if path is not None:
                            return QUrl.fromLocalFile(str(path)).toString()
                except (OSError, RuntimeError, ValueError):
                    pass
        return (
            QUrl.fromLocalFile(str(asset.path)).toString() if asset is not None else ""
        )

    def poll(self) -> bool:
        if self._cancelled.is_set():
            return False
        result = self._owner.poll()
        if result is None or self._active_key is None:
            return False
        key = self._active_key
        self._active_key = None
        active_source = self._active_source
        self._active_source = None
        if active_source != self._request_sources.get(key):
            # Keep the newer queued snapshot; old completion cannot retire it.
            self._start_next()
            return False
        self._pending.pop(key, None)
        fallback = self._queued_fallback.pop(key, "")
        if result.value and not result.error:
            self._ready[key] = result.value
        else:
            self._unavailable[key] = time.monotonic() + 60
        self._start_next()
        # Repaint only when the presented URL changes. A failed acquisition
        # without fallback must still retire its loading indicator.
        return bool(result.value != fallback or not fallback)

    def close(self) -> None:
        self._cancelled.set()
        self._source.close()
        self._owner.close()
        self._pending.clear()
        self._request_sources.clear()
        self._cached_fallback.clear()
        self._queued_fallback.clear()


class ThumbnailReductionProvider(QQuickImageProvider):
    """Reduce on one worker, then hand finished pixels to a synchronous Image.

    Qt's pixmap reader can call imageType() with its queue locked. Entering
    Python there deadlocks if a model update holds the GIL and requests
    another image. Only native file URLs go to that reader. The GUI thread
    takes an implicitly shared QImage during ready, without any I/O.
    """

    ready = Signal(int, QUrl)
    _MAX_BYTES = 32 * 1024 * 1024

    def __init__(self, engine: QObject) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._worker = ArchiveWorkOwner()
        # The engine releases its image providers during native teardown.
        # A Python destroyed handler on the provider itself can corrupt
        # PySide's slot registry at that point. Close the plain worker from
        # the engine's own lifetime signal without touching the provider.
        engine.destroyed.connect(self._worker.close)
        self._pending: dict[int, tuple[QUrl, int, int, bool, float]] = {}
        self._serial = 0
        self._active = 0
        self._delivery: tuple[str, QImage] | None = None
        self._poll = QTimer(self)
        self._poll.setInterval(5)
        self._poll.timeout.connect(self._deliver)
        # Only the worker touches this cache.
        self._reductions: OrderedDict[
            tuple[str, int, int, int, int, bool, float], QImage
        ] = OrderedDict()
        self._reduction_bytes = 0

    @Slot(QUrl, int, int, bool, float, result=int)
    def request(
        self, source: QUrl, width: int, height: int, cover: bool, radius: float
    ) -> int:
        if not source.isLocalFile() or width < 1 or height < 1:
            return 0
        self._serial += 1
        self._pending[self._serial] = (source, width, height, cover, radius)
        self._start_next()
        return self._serial

    @Slot(int)
    def cancel(self, token: int) -> None:
        self._pending.pop(token, None)
        # An in-flight decode may warm the cache but must never repaint a
        # different owner or replace a newer request for the same owner.
        if self._active == token:
            self._active = 0

    def _start_next(self) -> None:
        if not self._pending or self._worker.busy:
            return
        self._active = next(iter(self._pending))
        args = self._pending.pop(self._active)
        self._worker.submit("thumbnail", lambda _: self._reduce(*args))
        self._poll.start()

    def _deliver(self) -> None:
        result = self._worker.poll()
        if result is None:
            return
        self._poll.stop()
        token, self._active = self._active, 0
        self._start_next()
        if not token:
            return
        if result.error or result.value.isNull():
            self.ready.emit(token, QUrl())
            return
        self._delivery = str(token), result.value
        try:
            self.ready.emit(token, QUrl(f"image://vodforge-thumbnails/{token}"))
        finally:
            self._delivery = None

    def requestImage(
        self, identifier: str, size: QSize, requested_size: QSize
    ) -> QImage:
        if self._delivery is None or identifier != self._delivery[0]:
            return QImage()
        image = self._delivery[1]
        size.setWidth(image.width())
        size.setHeight(image.height())
        return image

    def _reduce(
        self, source_url: QUrl, width: int, height: int, cover: bool, radius: float
    ) -> QImage:
        try:
            if not source_url.isLocalFile():
                return QImage()
            source = Path(source_url.toLocalFile())
            width = max(1, min(4096, width))
            height = max(1, min(4096, height))
            stat = source.stat()
            if not 0 < stat.st_size <= THUMBNAIL_MAX_BYTES:
                return QImage()
            key = (
                str(source.resolve()),
                stat.st_mtime_ns,
                stat.st_size,
                width,
                height,
                cover,
                radius,
            )
            cached = self._reductions.get(key)
            if cached is not None:
                self._reductions.move_to_end(key)
                return cached
            with Image.open(source) as opened:
                if opened.width * opened.height > 40_000_000:
                    return QImage()
                scale = (max if cover else min)(
                    width / opened.width, height / opened.height
                )
                # Preserve the original pixels for a small source. Qt enlarges
                # the result for presentation, including the corner radius.
                factor = min(1.0, 1 / scale)
                if cover:
                    target = (
                        max(1, round(width * factor)),
                        max(1, round(height * factor)),
                    )
                else:
                    target = (
                        max(1, round(opened.width * min(1.0, scale))),
                        max(1, round(opened.height * min(1.0, scale))),
                    )
                if target[0] * target[1] * 4 > self._MAX_BYTES:
                    return QImage()
                rgba = opened.convert("RGBA")
                image = (
                    ImageOps.fit(rgba, target, method=Image.Resampling.LANCZOS)
                    if cover
                    else rgba.resize(target, Image.Resampling.LANCZOS)
                )
            output = QImage(
                image.tobytes(),
                image.width,
                image.height,
                image.width * 4,
                QImage.Format.Format_RGBA8888,
            ).copy()
            # Canvas.loadImage is always asynchronous, even for a synchronous
            # provider. Clip here so the reduced image never visits Canvas.
            curve = min(radius * factor, image.width / 2, image.height / 2)
            corners = QPainterPath()
            corners.addRect(0, 0, image.width, image.height)
            corners.addRoundedRect(0, 0, image.width, image.height, curve, curve)
            with QPainter(output) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_DestinationOut
                )
                painter.fillPath(corners, Qt.GlobalColor.black)
            self._reductions[key] = output
            self._reduction_bytes += output.sizeInBytes()
            while len(self._reductions) > 64 or self._reduction_bytes > self._MAX_BYTES:
                _, expired = self._reductions.popitem(last=False)
                self._reduction_bytes -= expired.sizeInBytes()
            return output
        except (OSError, ValueError, OverflowError, Image.DecompressionBombError):
            return QImage()
