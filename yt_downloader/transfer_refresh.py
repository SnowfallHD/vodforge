"""Conservative transfer refresh; never change access or selected quality."""

from pathlib import Path
from typing import Any

from .audio_tracks import audio_track_key, has_audio
from .transfer_parallel import youtube_media_revision


class TransferRefreshError(RuntimeError):
    """Fresh metadata could not safely resume the selected transfer."""


def _format(info: dict[str, Any], format_id: str) -> dict[str, Any] | None:
    matches = [
        item
        for item in info.get("formats") or []
        if isinstance(item, dict) and item.get("format_id") == format_id
    ]
    return matches[0] if len(matches) == 1 else None


def _signature(info: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(
        info.get(key)
        for key in (
            "format_id",
            "ext",
            "vcodec",
            "acodec",
            "width",
            "height",
            "fps",
            "vbr",
            "tbr",
            "abr",
            "asr",
            "audio_channels",
            "language",
            "language_preference",
            "has_drm",
        )
    ) + (audio_track_key(info) if has_audio(info) else "",)


class SplitTransferRefresh:
    """One eligible audio403 following a completed, unchanged video stream."""

    def __init__(
        self, info: dict[str, Any], video_id: str, audio_id: str, staging: Path
    ) -> None:
        self.info = dict(info)
        self.video_id = video_id
        self.audio_id = audio_id
        self.staging = staging.resolve()
        video = _format(info, video_id)
        audio = _format(info, audio_id)
        self.video = dict(video) if video is not None else None
        self.audio = dict(audio) if audio is not None else None
        self.completed_video: Path | None = None
        self.completed_stat: tuple[int, int, int] | None = None
        self.audio_finished = False

    def observe(self, progress: dict[str, Any]) -> None:
        if progress.get("status") != "finished":
            return
        info = progress.get("info_dict") or {}
        if info.get("format_id") == self.audio_id:
            self.audio_finished = True
        if info.get("format_id") != self.video_id:
            return
        filename = progress.get("filename")
        if not isinstance(filename, str):
            return
        try:
            path = Path(filename)
            if path.is_symlink() or not path.is_file():
                return
            path = path.resolve()
            if not path.is_relative_to(self.staging):
                return
            stat = path.stat()
        except OSError:
            # Optional recovery observation must not break an ordinary transfer.
            return
        self.completed_video = path
        self.completed_stat = (stat.st_size, stat.st_mtime_ns, stat.st_ino)

    def eligible(self, status: int | None, errors: list[BaseException]) -> bool:
        if (
            status != 403
            or not isinstance(self.info.get("id"), str)
            or not self.info["id"]
            or self.completed_video is None
            or self.audio_finished
            or self.video is None
            or self.audio is None
            or self.info.get("availability") not in (None, "public", "unlisted")
            or self.video.get("has_drm")
            or self.audio.get("has_drm")
            or self.video.get("acodec") != "none"
            or self.audio.get("vcodec") != "none"
        ):
            return False
        audio_url = self.audio.get("url")
        if not isinstance(audio_url, str) or not audio_url:
            return False
        # Match the failed request in memory, never emit its signed URL.
        return any(
            value == audio_url
            for error in errors
            for value in (
                getattr(error, "url", None),
                getattr(getattr(error, "response", None), "url", None),
            )
        )

    def checked_refresh(self, fresh: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(fresh, dict) or fresh.get("id") != self.info.get("id"):
            raise TransferRefreshError(
                "Source identity changed during transfer refresh; no output was committed."
            )
        if fresh.get("availability") not in (None, "public", "unlisted"):
            raise TransferRefreshError(
                "Source access is restricted; transfer refresh stopped without changing access settings."
            )
        if fresh.get("duration") != self.info.get("duration"):
            raise TransferRefreshError(
                "Source duration changed during transfer refresh; retry with a new run."
            )
        for old, format_id in (
            (self.video, self.video_id),
            (self.audio, self.audio_id),
        ):
            new = _format(fresh, format_id)
            if (
                old is None
                or new is None
                or _signature(old) != _signature(new)
                or new.get("has_drm")
            ):
                raise TransferRefreshError(
                    "Selected formats changed or are unavailable; refresh stopped without lowering quality. Choose formats in a new run."
                )
        audio = _format(fresh, self.audio_id)
        if audio is None or self.audio is None:
            raise TransferRefreshError(
                "Selected audio is unavailable; transfer refresh stopped."
            )
        if not audio.get("url") or audio.get("url") == self.audio.get("url"):
            raise TransferRefreshError(
                "The source returned the same rejected audio URL; refresh stopped. Check source access and retry later."
            )
        self.verify_video()
        return fresh

    def can_keep_video(self, fresh: dict[str, Any]) -> bool:
        if self.completed_stat is None or self.video is None:
            return False
        current = _format(fresh, self.video_id)
        old = youtube_media_revision(self.video)
        return bool(
            old
            and current
            and self.completed_stat[0] == old[2]
            and youtube_media_revision(current) == old
        )

    def verify_video(self) -> None:
        path = self.completed_video
        if path is None or path.is_symlink() or not path.is_file():
            raise TransferRefreshError(
                "Completed video is unavailable; transfer refresh stopped."
            )
        stat = path.stat()
        if (stat.st_size, stat.st_mtime_ns, stat.st_ino) != self.completed_stat:
            raise TransferRefreshError(
                "Completed video changed; transfer refresh stopped."
            )


_REJECTED_AGAIN = (
    "YouTube rejected the transfer again after one fresh link; stopped without "
    "changing access settings or lowering quality. Try again in a few minutes."
)


class TransferRestartRefresh:
    """One fresh link for the same selected formats after a rejected transfer.

    YouTube sometimes answers a media request with 403 although the same video
    downloads minutes later. Unlike SplitTransferRefresh this needs no finished
    stream, so it also covers MP3, original audio and a rejected first stream.
    """

    def __init__(self, info: dict[str, Any], selector: str) -> None:
        self.info = dict(info)
        self.selector = selector
        self.format_ids = tuple(part for part in selector.split("+") if part)
        found = [_format(info, format_id) for format_id in self.format_ids]
        self.formats = (
            tuple(dict(item) for item in found if item is not None)
            if found and all(item is not None for item in found)
            else ()
        )

    def _rejected(self, errors: list[BaseException]) -> bool:
        # Match the failed request in memory, never emit its signed URL.
        failed = {
            value
            for error in errors
            for value in (
                getattr(error, "url", None),
                getattr(getattr(error, "response", None), "url", None),
            )
            if isinstance(value, str) and value
        }
        for item in self.formats:
            base = item.get("fragment_base_url")
            for value in failed:
                if value in (item.get("url"), item.get("manifest_url")) or (
                    isinstance(base, str) and base and value.startswith(base)
                ):
                    return True
        return False

    def eligible(self, status: int | None, errors: list[BaseException]) -> bool:
        return bool(
            status == 403
            and isinstance(self.info.get("id"), str)
            and self.info["id"]
            and self.formats
            and self.info.get("availability") in (None, "public", "unlisted")
            and not any(item.get("has_drm") for item in self.formats)
            and self._rejected(errors)
        )

    def checked_refresh(self, fresh: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(fresh, dict) or fresh.get("id") != self.info.get("id"):
            raise TransferRefreshError(
                "Source identity changed during transfer refresh; no output was committed."
            )
        if fresh.get("availability") not in (None, "public", "unlisted"):
            raise TransferRefreshError(
                "Source access is restricted; transfer refresh stopped without changing access settings."
            )
        if fresh.get("duration") != self.info.get("duration"):
            raise TransferRefreshError(
                "Source duration changed during transfer refresh; retry with a new run."
            )
        changed = False
        for old in self.formats:
            new = _format(fresh, old["format_id"])
            if new is None or _signature(old) != _signature(new) or new.get("has_drm"):
                raise TransferRefreshError(
                    "Selected formats changed or are unavailable; refresh stopped without lowering quality. Choose formats in a new run."
                )
            changed = changed or (
                bool(new.get("url") or new.get("manifest_url"))
                and (new.get("url"), new.get("manifest_url"))
                != (old.get("url"), old.get("manifest_url"))
            )
        if not changed:
            raise TransferRefreshError(
                "The source returned the same rejected link; refresh stopped. Check source access and retry later."
            )
        return fresh

    @staticmethod
    def rejected_again() -> TransferRefreshError:
        return TransferRefreshError(_REJECTED_AGAIN)
