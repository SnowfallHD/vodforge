"""Exercise actual yt-dlp file and fragment readers against a deterministic origin."""

import io
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yt_dlp
from yt_dlp.networking import Response
from yt_dlp.networking.exceptions import HTTPError

from yt_downloader.download_service import _download_preflight_result_step

_MIB = 1024 * 1024
_DATA = bytes(range(251)) * 17011
_URL = "https://media.googlevideo.com/videoplayback?itag=247"


@pytest.mark.parametrize(
    "condition",
    [
        "healthy",
        "wrong_length",
        "short_body",
        "changed_etag",
        "wrong_range",
        "unsupported",
        "rate_limited",
        "denied_both",
        "cancel",
        "cancel_in_body",
        "existing_part",
        "live",
        "restricted",
        "unqualified_host",
        "small",
        "unknown_size",
        "serial",
    ],
)
def test_selected_track_bytes_and_fallback(tmp_path, monkeypatch, condition):
    blob = _DATA[:500] if condition == "small" else _DATA
    url = (
        _URL.replace("media.googlevideo.com", "example.org")
        if condition == "unqualified_host"
        else _URL
    )
    ordinary = []
    segmented = []
    finished = []
    overlapping = threading.Event()
    stop = threading.Event()
    lock = threading.Lock()
    active = peak = 0

    class Cancelled(Exception):
        pass

    class InterruptingBody(io.BytesIO):
        def read(self, amount=-1):
            stop.set()
            return super().read(amount)

    def check():
        if stop.is_set():
            raise Cancelled

    def serve(_ydl, request):
        nonlocal active, peak
        requested = parse_qs(urlsplit(request.url).query).get("range")
        if requested:
            start, end = map(int, requested[0].split("-"))
            with lock:
                segmented.append((start, end))
                active += 1
                peak = max(peak, active)
                if active >= 2:
                    overlapping.set()
            try:
                if condition == "healthy" and start == 0:
                    assert overlapping.wait(3)
                if condition == "cancel":
                    stop.set()
                    check()
                rejection = {
                    "unsupported": 416,
                    "rate_limited": 429,
                    "denied_both": 403,
                }
                if condition in rejection:
                    raise HTTPError(
                        Response(
                            io.BytesIO(), request.url, {}, status=rejection[condition]
                        )
                    )
                data = blob[start : end + 1]
                headers = {"Content-Length": str(len(data))}
                if condition == "short_body":
                    data = data[:-1]
                if condition == "changed_etag":
                    headers["ETag"] = '"first"' if start == 0 else '"second"'
                if condition == "wrong_range":
                    headers["Content-Range"] = f"bytes 0-0/{len(blob)}"
                if condition == "wrong_length":
                    data = blob
                    headers["Content-Length"] = str(len(data))
                body = (
                    InterruptingBody(data)
                    if condition == "cancel_in_body"
                    else io.BytesIO(data)
                )
                return Response(body, request.url, headers)
            finally:
                with lock:
                    active -= 1
        ordinary.append(request.url)
        if condition == "denied_both":
            raise HTTPError(Response(io.BytesIO(), request.url, {}, status=403))
        header = request.headers.get("Range")
        if header:
            lo, hi = header.removeprefix("bytes=").split("-")
            start = int(lo)
            end = min(int(hi) if hi else len(blob) - 1, len(blob) - 1)
            data = blob[start : end + 1]
            return Response(
                io.BytesIO(data),
                request.url,
                {
                    "Content-Length": str(len(data)),
                    "Content-Range": f"bytes {start}-{end}/{len(blob)}",
                },
                status=206,
            )
        return Response(
            io.BytesIO(blob), request.url, {"Content-Length": str(len(blob))}
        )

    def progress(event):
        if event["status"] == "finished":
            finished.append(Path(event["filename"]).read_bytes())

    monkeypatch.setattr(yt_dlp.YoutubeDL, "urlopen", serve)
    options = {
        "quiet": True,
        "noprogress": True,
        "format": "247",
        "fixup": "never",
        "paths": {"home": str(tmp_path)},
        "outtmpl": "output.%(ext)s",
        "progress_hooks": [progress],
        "retries": 0,
        "fragment_retries": 0,
        "skip_unavailable_fragments": False,
        "concurrent_fragment_downloads": 1 if condition == "serial" else 4,
    }
    info = {
        "id": "test",
        "title": "test",
        "extractor_key": "Youtube",
        "extractor": "youtube",
        "webpage_url": "https://www.youtube.com/watch?v=vftestA0bC1",
        "live_status": "is_live" if condition == "live" else "not_live",
        "availability": "private" if condition == "restricted" else "public",
        "formats": [
            {
                "format_id": "247",
                "url": url,
                "ext": "mp4",
                "protocol": "https",
                "filesize": None if condition == "unknown_size" else len(blob),
                "downloader_options": {"http_chunk_size": _MIB},
            }
        ],
    }

    def transfer():
        return _download_preflight_result_step(
            yt_dlp, options, info, (), control_check=check
        )

    if condition in {"rate_limited", "cancel", "cancel_in_body", "denied_both"}:
        with pytest.raises(
            Cancelled if condition.startswith("cancel") else yt_dlp.utils.DownloadError
        ):
            transfer()
        assert 1 <= len(segmented) <= 4 and not finished
        assert ordinary == ([url] if condition == "denied_both" else [])
        assert not list(tmp_path.iterdir())
        return
    if condition == "existing_part":
        (tmp_path / "output.mp4.part").write_bytes(blob[:100])
    transfer()
    assert finished == [blob] and (tmp_path / "output.mp4").read_bytes() == blob
    assert list(tmp_path.iterdir()) == [tmp_path / "output.mp4"]
    if condition == "healthy":
        assert 1 < peak <= 4 and not ordinary
        assert sorted(segmented) == [
            (n, min(n + _MIB, len(blob)) - 1) for n in range(0, len(blob), _MIB)
        ]
    elif condition in {
        "wrong_range",
        "wrong_length",
        "short_body",
        "changed_etag",
        "unsupported",
    }:
        assert segmented and ordinary
    else:
        assert ordinary and not segmented
