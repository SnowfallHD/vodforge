"""Cold HLS reuse is authorized by the run journal, origin and actual saved bytes."""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import Counter
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from yt_dlp import YoutubeDL
from yt_dlp.downloader.dash import DashSegmentsFD
from yt_dlp.downloader.hls import HlsFD
from yt_dlp.utils import DownloadError

from tests.test_recovery_isolation import interrupted
from yt_downloader.download_service import (
    apply_ytdlp_network_retry_policy,
    run_tracked_ytdlp_operation,
)
from yt_downloader.safe_output import (
    cleanup_private_staging_directory,
    create_private_staging_directory,
)
from yt_downloader.transfer_resume import FragmentResume

_PART = "clip.ts.part"
_SEGMENTS = [bytes([n]) * (188 * 4) for n in (3, 7, 11)]


@pytest.fixture
def origin():
    state = {
        "segments": _SEGMENTS.copy(),
        "headers": {},
        "responses": [],
        "ranges": [],
        "requests": [],
        "failures_left": Counter(),
        "range_status": 206,
        "ignore_range": False,
        "denied": False,
        "query": "private-query",
    }
    second_served = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/list.m3u8":
                lines = ["#EXTM3U", "#EXT-X-TARGETDURATION:1"]
                for i in range(len(state["segments"])):
                    lines.extend(["#EXTINF:1,", f"{i}.ts?signature={state['query']}"])
                data = ("\n".join([*lines, "#EXT-X-ENDLIST"]) + "\n").encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(data)
                return
            i = int(self.path[1:].split(".", 1)[0])
            if cancel := state.get("cancel_on_media"):
                cancel.set()
            if i == 0 and state.get("reverse_first_pair"):
                state["overlap"] = second_served.wait(3)
            full = data = state["segments"][i]
            ranged = self.headers.get("Range") == "bytes=0-0"
            state["requests"].append((i, ranged))
            if state["failures_left"][i] > 0:
                state["failures_left"][i] -= 1
                self.send_error(503)
                return
            if ranged:
                state["ranges"].append(i)
            if state["denied"]:
                self.send_error(403)
                return
            if ranged and not state["ignore_range"]:
                if state["range_status"] >= 400:
                    self.send_error(state["range_status"])
                    return
                data = data[:1]
                self.send_response(state["range_status"])
                if "Content-Range" not in state["headers"]:
                    self.send_header("Content-Range", f"bytes 0-0/{len(full)}")
            else:
                self.send_response(200)
            headers = {
                "ETag": f'"{hashlib.sha256(full).hexdigest()}"',
                "Content-Type": "video/mp2t",
                "Content-Length": str(len(data)),
                **state["headers"],
            }
            for k, v in headers.items():
                if v is not None:
                    self.send_header(k, v)
            # The client can start its retry before the socket write returns.
            state["responses"].append((i, len(data)))
            self.end_headers()
            self.wfile.write(data)
            if i == 1:
                second_served.set()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.025}, daemon=True
    )
    t.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/list.m3u8", state
    finally:
        server.shutdown()
        server.server_close()
        t.join()


def transfer(
    stage,
    url,
    resume,
    *,
    pause=False,
    request_headers=None,
    parallel=1,
    protocol="m3u8_native",
    retry_limit=0,
    control_check=None,
):
    class Pause(Exception):
        pass

    p = apply_ytdlp_network_retry_policy(
        {"quiet": True, "noprogress": True, "concurrent_fragment_downloads": parallel},
        source_analysis=False,
    )
    p.update(
        retries=retry_limit, fragment_retries=retry_limit, retry_sleep_functions={}
    )
    info = {
        "id": "clip",
        "url": url,
        "protocol": protocol,
        "ext": "ts",
        "http_headers": request_headers or {},
    }
    downloader = HlsFD
    if protocol == "http_dash_segments":
        downloader = DashSegmentsFD
        info["fragments"] = [
            {"url": f"{url.rsplit('/', 1)[0]}/{i}.ts"} for i in range(len(_SEGMENTS))
        ]
    with YoutubeDL(p) as ydl:
        dl = downloader(ydl, p)

        def observe(progress):
            # The next fragment is being read; two prior fragments are flushed.
            if pause and progress.get("fragment_index") == 3:
                raise Pause

        dl.add_progress_hook(observe)
        step = lambda: dl.real_download(str(stage / "clip.ts"), info)
        if pause:
            with pytest.raises(Pause):
                run_tracked_ytdlp_operation(step, fragment_resume=resume)
        else:
            assert run_tracked_ytdlp_operation(
                step, fragment_resume=resume, control_check=control_check
            )


@pytest.mark.parametrize("protocol", ["m3u8_native", "http_dash_segments"])
@pytest.mark.parametrize("parallel", [1, 4])
@pytest.mark.parametrize("segment,failures", [(1, 2), (2, 2), (1, 1)])
def test_segment_outage_cannot_publish_incomplete_media(
    tmp_path, origin, protocol, segment, failures, parallel
):
    url, state = origin
    state["failures_left"][segment] = failures
    stage = create_private_staging_directory(tmp_path)
    media = stage / "clip.ts"
    if failures == 1:
        transfer(stage, url, None, protocol=protocol, retry_limit=1, parallel=parallel)
        assert media.read_bytes() == b"".join(_SEGMENTS)
    else:
        with pytest.raises(DownloadError):
            transfer(
                stage, url, None, protocol=protocol, retry_limit=1, parallel=parallel
            )
        assert not media.exists()
    assert state["requests"].count((segment, False)) == 2


@pytest.mark.parametrize(
    "condition",
    [
        "intact",
        "remote_change",
        "local_damage",
        "edited_index_and_media",
        "partial_record",
        "new_query",
        "shared_partial",
        "forged_range",
        "ignored_range",
        "partial_200",
        "short_200",
        "range_unsupported",
        "rate_limited",
        "temporarily_unavailable",
        "revoked",
        "weak_now",
        "signed_in",
    ],
)
def test_fresh_downloader_revalidates_each_saved_fragment(tmp_path, origin, condition):
    url, state = origin
    first = create_private_staging_directory(tmp_path)
    transfer(first, url, FragmentResume(first, "private-first-key", ()), pause=True)
    index = first / ".vf-hls-v1"
    assert (
        b"private-query" not in index.read_bytes()
        and url.encode() not in index.read_bytes()
    )
    assert (first / _PART).read_bytes() == b"".join(_SEGMENTS[:2])
    if condition == "remote_change":
        state["segments"][0] = _SEGMENTS[0][:1] + b"D" * (len(_SEGMENTS[0]) - 1)
    if condition == "new_query":
        state["query"] = "renewed-private-query"
    if condition == "shared_partial":
        os.link(first / _PART, tmp_path / "shared.part")
    if condition == "forged_range":
        state["headers"]["Content-Range"] = "bytes 1-1/752"
    if condition == "local_damage":
        with (first / _PART).open("r+b") as partial:
            partial.write(b"bad")
    if condition == "edited_index_and_media":
        forged = _SEGMENTS[0][:8] + b"X" * (len(_SEGMENTS[0]) - 8)
        with (first / _PART).open("r+b") as partial:
            partial.write(forged)
        index.write_bytes(
            index.read_bytes().replace(
                hashlib.sha256(_SEGMENTS[0]).hexdigest().encode(),
                hashlib.sha256(forged).hexdigest().encode(),
            )
        )
    if condition == "partial_record":
        with index.open("ab") as handle:
            handle.write(b"incomplete")
    if condition == "weak_now":
        state["headers"]["ETag"] = 'W/"old"'
    if condition in {"partial_200", "short_200"}:
        state["range_status"] = 200
        if condition == "short_200":
            state["headers"]["Content-Range"] = None
    if condition == "range_unsupported":
        state["range_status"] = 416
    if condition == "rate_limited":
        state["range_status"] = 429
    if condition == "temporarily_unavailable":
        state["range_status"] = 503
    state["ignore_range"] = condition == "ignored_range"
    state["denied"] = condition == "revoked"
    state["responses"].clear()
    state["requests"].clear()
    second = create_private_staging_directory(tmp_path)
    resume = FragmentResume(second, "private-next-key", ((first, "private-first-key"),))
    if state["denied"] or condition in {"rate_limited", "temporarily_unavailable"}:
        with pytest.raises(DownloadError):
            transfer(second, url, resume)
        assert not (second / "clip.ts").exists() and resume.reused_bytes == 0
        assert state["requests"] == [(0, True)]
        return
    transfer(
        second,
        url,
        resume,
        request_headers={"Authorization": "Bearer private"}
        if condition == "signed_in"
        else {},
    )
    assert (second / "clip.ts").read_bytes() == b"".join(state["segments"])
    assert [size for i, size in state["responses"] if i == 2] == [len(_SEGMENTS[2])]
    expected = {
        "intact": 2,
        "partial_record": 2,
        "remote_change": 1,
        "local_damage": 1,
        "edited_index_and_media": 1,
    }.get(condition, 0)
    assert resume.reused_bytes == expected * (len(_SEGMENTS[0]) - 1)
    if condition == "ignored_range":
        assert state["requests"] == [(0, True), (1, True), (2, False)]
    if expected == 2:
        assert sorted(state["responses"]) == [(0, 1), (1, 1), (2, len(_SEGMENTS[2]))]
    if condition in {"signed_in", "new_query", "shared_partial"}:
        assert not state["ranges"]


@pytest.mark.parametrize(
    "headers",
    [
        {"ETag": None},
        {"ETag": 'W/"weak"'},
        {"Cache-Control": "private"},
        {"Cache-Control": "no-store"},
        {"Set-Cookie": "session=private"},
    ],
)
@pytest.mark.parametrize("parallel", [1, 4])
def test_unqualified_responses_create_no_resume_record(
    tmp_path, origin, headers, parallel
):
    url, state = origin
    state["headers"] = headers
    stage = create_private_staging_directory(tmp_path)
    resume = FragmentResume(stage, "private-key", ())
    transfer(stage, url, resume, parallel=parallel)
    assert not resume.recorded and not (stage / ".vf-hls-v1").exists()
    assert (stage / "clip.ts").read_bytes() == b"".join(_SEGMENTS)


def test_only_current_successor_can_read_a_settled_paused_stage(tmp_path):
    store, job, stage = interrupted(tmp_path)
    first_token = store.load()["execution_token"]
    store.mark_terminal("Paused", "closed", paused_stage=stage)
    successor = replace(job, run_id="successor", retry_of_run_id=job.run_id)
    store.begin(successor, superseded_run_id=job.run_id)
    new = create_private_staging_directory(job.output_dir)
    store.add_staging_dir(successor.run_id, new)
    assert store.fragment_resume_ownership(successor, new) == (
        store.load()["execution_token"],
        ((stage, first_token),),
    )
    assert store.fragment_resume_ownership(job, new) is None
    assert store.fragment_resume_ownership(successor, stage) is None
    assert (
        store.fragment_resume_ownership(
            replace(successor, output_dir=tmp_path / "other"), new
        )
        is None
    )
    cleanup_private_staging_directory(new)
    assert store.clear(successor.run_id)
    assert store.release_superseded() and not stage.exists()


def test_live_child_preserves_protected_state_even_after_close(tmp_path):
    store, job, stage = interrupted(tmp_path)
    store.child_started(98765, ["ffmpeg"], birth_time=12)
    store.mark_terminal("Paused", "closed", paused_stage=stage)
    assert store.recovery_records()[0]["recovery_state"] == "failed"
    successor = replace(job, run_id="successor", retry_of_run_id=job.run_id)
    store.begin(successor, superseded_run_id=job.run_id)
    new = create_private_staging_directory(job.output_dir)
    store.add_staging_dir(successor.run_id, new)
    assert store.fragment_resume_ownership(successor, new)[1] == () and stage.exists()


def test_out_of_order_fetches_resume_only_the_committed_prefix(
    tmp_path, origin, monkeypatch
):
    url, state = origin
    state["reverse_first_pair"] = True
    stage = create_private_staging_directory(tmp_path)
    resume = FragmentResume(stage, "private-key", ())
    append = HlsFD._append_fragment

    class Interrupted(Exception):
        pass

    def stop_after_two(reader, ctx, content):
        append(reader, ctx, content)
        if ctx["dest_stream"].tell() == sum(map(len, _SEGMENTS[:2])):
            raise Interrupted

    with monkeypatch.context() as patch:
        patch.setattr(HlsFD, "_append_fragment", stop_after_two)
        with pytest.raises(Interrupted):
            transfer(stage, url, resume, parallel=4)
    assert state["overlap"] and (stage / _PART).read_bytes() == b"".join(_SEGMENTS[:2])
    assert resume.has_partial()
    state["responses"].clear()
    successor = create_private_staging_directory(tmp_path)
    fresh = FragmentResume(successor, "next-key", ((stage, "private-key"),))
    transfer(successor, url, fresh, parallel=4)
    assert (successor / "clip.ts").read_bytes() == b"".join(_SEGMENTS)
    assert sorted(state["responses"]) == [(0, 1), (1, 1), (2, len(_SEGMENTS[2]))]
    assert fresh.reused_bytes == sum(map(len, _SEGMENTS[:2])) - 2


def test_cancel_stops_queued_hls_requests_before_they_reach_the_origin(
    tmp_path, origin
):
    url, state = origin
    cancelled = state["cancel_on_media"] = threading.Event()
    state["segments"] *= 8

    class Cancelled(Exception):
        pass

    def check():
        if cancelled.is_set():
            raise Cancelled

    stage = create_private_staging_directory(tmp_path)
    with pytest.raises(Cancelled):
        transfer(stage, url, None, parallel=4, control_check=check)
    assert 1 <= len(state["requests"]) <= 4
    assert not (stage / "clip.ts").exists()


def test_rate_limit_serializes_subsequent_fragment_fetches():
    from concurrent.futures import ThreadPoolExecutor
    from io import BytesIO
    from types import SimpleNamespace

    from yt_dlp.networking import Response
    from yt_dlp.networking.exceptions import HTTPError

    from yt_downloader.transfer_parallel import bind_fragment_control

    lock = threading.Lock()
    active = peak = 0

    def fetch(index):
        nonlocal active, peak
        if index == 0:
            raise HTTPError(
                Response(BytesIO(), "https://example.org/0", {}, status=429)
            )
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.015)
        with lock:
            active -= 1
        return index

    dl = SimpleNamespace(_download_fragment=fetch)
    bind_fragment_control(dl, lambda: None)
    with pytest.raises(HTTPError) as limited:
        dl._download_fragment(0)
    limited.value.close()
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(dl._download_fragment, range(1, 9))) == list(range(1, 9))
    assert peak == 1


def test_replaced_staging_directory_cannot_supply_or_receive_receipts(tmp_path):
    from yt_downloader.safe_output import UnsafeOutputPathError, open_staging_file

    source = create_private_staging_directory(tmp_path)
    moved = tmp_path / "external"
    source.rename(moved)
    try:
        source.symlink_to(moved, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlink creation unavailable")
    for append in (False, True):
        with (
            pytest.raises((OSError, UnsafeOutputPathError)),
            open_staging_file(source, "outside", append=append),
        ):
            pytest.fail("A redirected staging directory was opened")
    assert not (moved / "outside").exists()
