"""Exercise actual yt-dlp file and fragment readers against a deterministic origin."""

import io
import threading
from pathlib import Path

import pytest
import yt_dlp
from yt_dlp.networking import Response
from yt_dlp.networking.exceptions import HTTPError

from yt_downloader.download_service import _download_preflight_result_step

_MIB = 1024 * 1024
_DATA = bytes(range(251)) * 17011
_URL = "https://media.googlevideo.com/videoplayback?itag=247"
_MODIFIED_US = 1_700_000_000_123_456


@pytest.mark.parametrize(
    "condition",
    [
        "healthy",
        "future_availability",
        "wrong_length",
        "short_body",
        "changed_etag",
        "signed_date",
        "changed_signed_date",
        "missing_peer_etag",
        "weak_peer_etag",
        "no_validator",
        "weak_validator",
        "whole_on_probe",
        "bad_probe",
        "interrupted_whole",
        "retry_whole",
        "ignored_range",
        "redirected_range",
        "invalid_full",
        "short_full",
        "full_rate_limit",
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
    modified = "Tue, 14 Nov 2023 22:13:20 GMT"
    dated = condition in {"signed_date", "changed_signed_date"}
    date_headers = {"Date": "Wed, 15 Nov 2023 22:13:20 GMT", "Last-Modified": modified}
    if dated:
        url += f"&id=fixture&clen={len(blob)}&lmt={_MODIFIED_US}&sig=fixture&sparams=id,clen,lmt"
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

    if condition == "future_availability":
        import time
        from unittest.mock import Mock

        from yt_dlp.downloader import common

        clock = Mock(wraps=time)
        clock.time.return_value = time.time()

        def advance_clock(seconds):
            clock.time.return_value += seconds

        clock.sleep.side_effect = advance_clock
        available_at = int(clock.time()) + 4
        monkeypatch.setattr(common, "time", clock)

    def serve(_ydl, request):
        nonlocal active, peak
        assert request.url == url
        if condition == "future_availability" and clock.time() < available_at:
            raise HTTPError(Response(io.BytesIO(), request.url, {}, status=403))
        if request.headers.get("If-Range"):
            assert request.headers["If-Range"] == (modified if dated else '"stable"')
            start, end = map(
                int, request.headers["Range"].removeprefix("bytes=").split("-")
            )
            with lock:
                segmented.append((start, end))
                active += 1
                peak = max(peak, active)
                if active >= 2:
                    overlapping.set()
            try:
                if condition == "healthy" and start < 3 * _MIB:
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
                headers = {
                    "Content-Length": str(len(data)),
                    "Content-Range": f"bytes {start}-{end}/{len(blob)}",
                    "ETag": '"stable"',
                }
                if dated:
                    del headers["ETag"]
                    headers.update(date_headers)
                    if condition == "changed_signed_date":
                        headers["Last-Modified"] = "Tue, 14 Nov 2023 22:13:21 GMT"
                        data = bytes(len(data))
                if condition == "missing_peer_etag":
                    del headers["ETag"]
                    data = bytes(len(data))
                if condition == "weak_peer_etag":
                    headers["ETag"] = 'W/"stable"'
                    data = bytes(len(data))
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
                return Response(
                    body,
                    request.url + ("/other" if condition == "redirected_range" else ""),
                    headers,
                    status=200 if condition == "ignored_range" else 206,
                )
            finally:
                with lock:
                    active -= 1
        ordinary.append(request.url)
        if condition in {"denied_both", "full_rate_limit"}:
            raise HTTPError(
                Response(
                    io.BytesIO(),
                    request.url,
                    {},
                    status=403 if condition == "denied_both" else 429,
                )
            )
        header = request.headers.get("Range")
        start, end = 0, len(blob) - 1
        if condition == "unknown_size":
            assert header is None
        if header and condition != "whole_on_probe":
            lo, hi = header.removeprefix("bytes=").split("-")
            start = int(lo)
            end = min(int(hi) if hi else end, end)
        data = blob[start : end + 1]
        headers = {"Content-Length": str(len(data))}
        if condition not in {
            "no_validator",
            "interrupted_whole",
            "retry_whole",
            "short_full",
            "invalid_full",
        }:
            headers["ETag"] = (
                'W/"stable"' if condition == "weak_validator" else '"stable"'
            )
        if dated:
            headers.pop("ETag", None)
            headers.update(date_headers)
        status = 200
        if header and condition != "whole_on_probe":
            status = 206
            headers["Content-Range"] = f"bytes {start}-{end}/{len(blob)}"
        if condition == "bad_probe" and header:
            headers["Content-Range"] = f"bytes 1-{end + 1}/{len(blob)}"
        if condition == "invalid_full" and not header:
            headers["Content-Length"] = str(len(blob) - 1)
        if condition in {"short_full", "interrupted_whole"} and not header:
            data = data[:-1]
        if condition == "retry_whole" and not header and len(ordinary) == 2:
            data = bytes(len(data) // 3)
        return Response(io.BytesIO(data), request.url, headers, status=status)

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
        "retries": 1 if condition in {"retry_whole", "interrupted_whole"} else 0,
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

    if condition == "future_availability":
        info["formats"][0]["available_at"] = available_at

    def transfer():
        return _download_preflight_result_step(
            yt_dlp, options, info, (), control_check=check
        )

    if condition in {
        "cancel",
        "cancel_in_body",
        "denied_both",
        "full_rate_limit",
        "rate_limited",
        "interrupted_whole",
        "invalid_full",
        "short_full",
    }:
        with pytest.raises(
            Cancelled if condition.startswith("cancel") else yt_dlp.utils.DownloadError
        ):
            transfer()
        assert not finished and ordinary == [url] * (
            3
            if condition == "interrupted_whole"
            else 2
            if condition in {"invalid_full", "short_full"}
            else 1
        )
        assert not list(tmp_path.iterdir())
        return
    partial = tmp_path / "output.mp4.part"
    if condition == "existing_part":
        partial.write_bytes(b"previous unrelated bytes")
    transfer()
    assert finished == [blob] and (tmp_path / "output.mp4").read_bytes() == blob
    if partial.exists():
        # The staging owner retires the old partial. Never append its bytes.
        assert partial.read_bytes() == b"previous unrelated bytes"
    assert not any(p.is_dir() for p in tmp_path.iterdir())
    if condition == "healthy":
        assert 1 < peak <= 4 and ordinary == [url]
        assert sorted(segmented) == [
            (n, min(n + _MIB, len(blob)) - 1) for n in range(_MIB, len(blob), _MIB)
        ]
    elif condition in {
        "signed_date",
        "changed_signed_date",
        "wrong_range",
        "wrong_length",
        "short_body",
        "changed_etag",
        "unsupported",
        "missing_peer_etag",
        "weak_peer_etag",
        "ignored_range",
        "redirected_range",
        "existing_part",
        "serial",
        "future_availability",
    }:
        assert segmented and ordinary == [url] * (
            1
            if condition
            in {"signed_date", "existing_part", "serial", "future_availability"}
            else 2
        )
    elif condition == "retry_whole":
        assert not segmented and ordinary == [url] * 3
    else:
        assert ordinary and not segmented


@pytest.mark.parametrize(
    "case",
    [
        "unsigned",
        "missing_signature",
        "duplicate",
        "different_size",
        "recent_date",
        "invalid_date",
        "missing_date",
        "different_revision",
        "weak_etag",
    ],
)
def test_date_only_validates_the_signed_cdn_revision(case):
    from yt_downloader.transfer_parallel import _version_validator

    info = {
        "filesize": 15,
        "url": _URL
        + f"&id=example&clen=15&lmt={_MODIFIED_US}&sig=fixture&sparams=id,clen,lmt",
    }
    headers = {
        "Last-Modified": "Tue, 14 Nov 2023 22:13:20 GMT",
        "Date": "Wed, 15 Nov 2023 22:13:20 GMT",
    }
    assert _version_validator(headers, info) == headers["Last-Modified"]
    if case == "unsigned":
        info["url"] = info["url"].replace("id,clen,lmt", "id,clen")
    elif case == "missing_signature":
        info["url"] = info["url"].replace("sig=fixture", "sig=")
    elif case == "duplicate":
        info["url"] += f"&lmt={_MODIFIED_US}"
    elif case == "different_size":
        info["filesize"] = 16
    elif case == "recent_date":
        headers["Date"] = headers["Last-Modified"]
    elif case == "invalid_date":
        headers["Date"] = "yesterday"
    elif case == "missing_date":
        del headers["Date"]
    elif case == "different_revision":
        headers["Last-Modified"] = "Tue, 14 Nov 2023 22:13:21 GMT"
    else:
        headers["ETag"] = 'W/"example"'
    assert _version_validator(headers, info) is None
