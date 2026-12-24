"""The shipped retry policy survives real connection failures, and gives up in bounded time."""

import io
import threading
from collections import Counter
from types import SimpleNamespace

import pytest
import yt_dlp
from yt_dlp.networking import Response
from yt_dlp.networking.exceptions import HTTPError, TransportError

from yt_downloader import transfer_parallel
from yt_downloader.download_service import (
    DOWNLOAD_HTTP_RETRIES,
    _download_preflight_result_step,
    apply_ytdlp_network_retry_policy,
    transfer_observation,
)
from yt_downloader.failure_diagnostics import capture_failure

_MIB = 1024 * 1024
_BLOB = bytes(range(251)) * 17011
_URL = "https://media.googlevideo.com/videoplayback?itag=251"


class _Clock:
    """Waits advance this clock instead of the test's wall time."""

    def __init__(self):
        self.now = 1000.0
        self.lock = threading.Lock()

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        with self.lock:
            self.now += seconds


class _DroppedBody(io.BytesIO):
    def read(self, amount=-1):
        block = super().read(amount)
        if not block:
            raise TransportError("reset", cause=ConnectionResetError("reset"))
        return block


@pytest.fixture
def clock(monkeypatch):
    value = _Clock()
    monkeypatch.setattr(transfer_parallel, "time", value)
    return value


def _transfer(tmp_path, monkeypatch, serve, *, check=lambda: None, etag=True):
    """Run the ordinary item transfer with the options every download uses."""
    requests = []
    events = []
    lock = threading.Lock()

    def respond(_ydl, request):
        header = request.headers.get("Range")
        start, end = 0, len(_BLOB) - 1
        if header:
            start, end = map(int, header.removeprefix("bytes=").split("-"))
            end = min(end, len(_BLOB) - 1)
        with lock:
            requests.append(start if header else "whole")
            number = len(requests)
        body = serve(number, start if header else "whole", _BLOB[start : end + 1])
        headers = {"Content-Length": str(end - start + 1)}
        if etag:
            headers["ETag"] = '"stable"'
        if header:
            headers["Content-Range"] = f"bytes {start}-{end}/{len(_BLOB)}"
        return Response(body, request.url, headers, status=206 if header else 200)

    monkeypatch.setattr(yt_dlp.YoutubeDL, "urlopen", respond)
    options = apply_ytdlp_network_retry_policy(
        {
            "quiet": True,
            "noprogress": True,
            "format": "251",
            "fixup": "never",
            "paths": {"home": str(tmp_path)},
            "outtmpl": "output.%(ext)s",
            "progress_hooks": [events.append],
            "concurrent_fragment_downloads": 4,
        },
        source_analysis=False,
    )
    info = {
        "id": "test",
        "title": "test",
        "extractor_key": "Youtube",
        "extractor": "youtube",
        "webpage_url": "https://www.youtube.com/watch?v=vftestA0bC1",
        "live_status": "not_live",
        "availability": "public",
        "formats": [
            {
                "format_id": "251",
                "url": _URL,
                "ext": "webm",
                "protocol": "https",
                "vcodec": "none",
                "acodec": "opus",
                "filesize": len(_BLOB),
                "downloader_options": {"http_chunk_size": _MIB},
            }
        ],
    }
    run = SimpleNamespace(requests=requests, events=events, error=None)
    try:
        _download_preflight_result_step(yt_dlp, options, info, (), control_check=check)
    except yt_dlp.utils.DownloadError as exc:
        run.error = exc
        assert not list(tmp_path.iterdir())
    else:
        assert (tmp_path / "output.webm").read_bytes() == _BLOB
    return run


def _timed_out():
    raise TransportError("timed out", cause=TimeoutError("timed out"))


def _refused(status):
    raise HTTPError(Response(io.BytesIO(), _URL, {}, status=status))


# Three failures is where the previous fixed limit gave up. A test that sets
# the retry count to one cannot tell that limit from the configured policy.
@pytest.mark.parametrize("failures", [1, 3, 6, DOWNLOAD_HTTP_RETRIES])
@pytest.mark.parametrize("fault", ["timeout", "server_error"])
def test_transfer_recovers_within_the_configured_retries(
    tmp_path, monkeypatch, clock, failures, fault
):
    monkeypatch.setattr(transfer_parallel, "TRANSFER_STALL_SECONDS", 3600)

    def serve(number, _start, data):
        if number <= failures:
            _timed_out() if fault == "timeout" else _refused(503)
        return io.BytesIO(data)

    run = _transfer(tmp_path, monkeypatch, serve)
    assert run.error is None
    parts = -(-len(_BLOB) // _MIB)
    assert len(run.requests) == failures + parts
    assert transfer_observation({"": run.events[-1]["vodforge_transfer"]}) == {
        "transfer_method": "ranges",
        "transfer_retry_count": str(failures),
    }


def test_dead_connection_gives_up_in_bounded_time(tmp_path, monkeypatch, clock):
    started = clock.now

    def serve(*_args):
        clock.sleep(20)  # yt-dlp's default network timeout
        _timed_out()

    run = _transfer(tmp_path, monkeypatch, serve)
    # Far more than the previous three requests, far less than all fifteen
    # retries with their waits (over eight minutes for one video).
    assert 5 <= len(run.requests) < DOWNLOAD_HTTP_RETRIES
    assert 180 <= clock.now - started <= 240
    diagnostic = capture_failure(run.error, stage="download")
    assert (diagnostic.reason, diagnostic.failure_code) == ("network", "timeout")
    assert run.events[-1]["vodforge_transfer"]["retries"] == len(run.requests) - 2


@pytest.mark.parametrize("dropped", [0, 2 * _MIB])
def test_dropped_part_is_fetched_again_without_repeating_the_others(
    tmp_path, monkeypatch, clock, dropped
):
    drops = Counter()
    lock = threading.Lock()

    def serve(_number, start, data):
        with lock:
            if start == dropped and drops[start] < 4:
                drops[start] += 1
                return _DroppedBody(data[: len(data) // 2])
        return io.BytesIO(data)

    run = _transfer(tmp_path, monkeypatch, serve)
    assert run.error is None
    counted = Counter(run.requests)
    assert counted.pop(dropped) == 5
    assert set(counted.values()) == {1} and "whole" not in counted
    assert run.events[-1]["downloaded_bytes"] == len(_BLOB)


def test_cut_full_responses_do_not_download_the_track_endlessly(
    tmp_path, monkeypatch, clock
):
    def serve(_number, start, data):
        return (
            _DroppedBody(data[: len(data) // 2])
            if start == "whole"
            else io.BytesIO(data)
        )

    # Without a version to compare, separate parts cannot be joined safely.
    run = _transfer(tmp_path, monkeypatch, serve, etag=False)
    assert run.error is not None
    assert run.requests == [0] + ["whole"] * (
        transfer_parallel.WHOLE_TRACK_RESTARTS + 1
    )


@pytest.mark.parametrize("status", [403, 429])
def test_refusals_are_never_repeated(tmp_path, monkeypatch, clock, status):
    run = _transfer(tmp_path, monkeypatch, lambda *_args: _refused(status))
    assert run.error is not None and run.requests == [0]


def test_cancel_interrupts_the_wait_between_retries(tmp_path, monkeypatch, clock):
    class Cancelled(Exception):
        pass

    started = clock.now

    def check():
        if clock.now - started > 3:
            raise Cancelled

    with pytest.raises(Cancelled):
        _transfer(tmp_path, monkeypatch, lambda *_args: _timed_out(), check=check)
    # The third retry waits four seconds; cancelling does not sit it out.
    assert clock.now - started < 3.5
    assert not list(tmp_path.iterdir())
