"""Controlled playlist exercise. VODFORGE_COLLECTION_SCALE=100 runs the full set.

Only the provider's listing and format lookup are fixtures. Each real AAC file
has a distinct tone so decoding the resulting MP3 proves which recording won.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from array import array
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path
from threading import Event, Thread

import pytest

from yt_downloader import download_service as service
from yt_downloader.history import (
    history_archive_owner,
    history_output_path,
    load_history,
)
from yt_downloader.library_verification import verify_files
from yt_downloader.playlist_review import paused_playlist_progress, review_playlist_rows
from yt_downloader.playlist_selection import PlaylistSelection, YouTubeLink
from yt_downloader.qt_quick.relink import QtRelinkSession
from yt_downloader.qt_quick.runtime import DownloadRuntime

LIST_ID = "PLroundtrip"
SOURCE = YouTubeLink(playlist=LIST_ID).public_url()


def item_id(index):
    return f"rec{index:08d}"


def tone(index):
    return 300 + 9 * index


def generate(ffmpeg, path, index):
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={tone(index)}:duration=1.5",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
        timeout=20,
    )


def verify_tone(ffmpeg, path, index):
    pcm = subprocess.check_output(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-ar",
            "8000",
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ],
        timeout=10,
    )
    samples = array("h", pcm)[2000:10000]
    assert len(samples) == 8000
    measured = sum(a <= 0 < b for a, b in pairwise(samples))
    assert abs(measured - tone(index)) <= 2, (index, measured)


def selection(positions):
    return PlaylistSelection(
        LIST_ID, "Field recordings", tuple((i, item_id(i)) for i in positions)
    )


def original_listing(count):
    return [
        {
            "position": i,
            "id": item_id(i) if i <= count else "",
            "title": f"Recording {i}" if i <= count else "Unavailable",
        }
        for i in range(1, count + 5)
    ]


def finished(runtime, wait_for=None):
    deadline = time.monotonic() + 240
    errors, details = [], []

    def collect():
        for kind, payload in runtime.poll():
            if kind in {"error", "partial"}:
                errors.append(payload)
            elif kind in {"log", "run_technical"}:
                details.append(str(payload))

    while runtime.worker.is_alive():
        assert time.monotonic() < deadline
        if wait_for is not None and wait_for.is_set():
            runtime.poll()
            return
        runtime.worker.join(0.03)
        collect()
    collect()
    if errors:
        # The friendly message names no cause, so show what the app recorded.
        pytest.fail("\n".join([*map(str, errors), *details[-25:]]), pytrace=False)
    assert not runtime.active_job
    assert wait_for is None


def fingerprints(history):
    return {
        row["id"]: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
        for row in history
        if (p := history_output_path(row)) is not None
    }


def recover_moved_collection(output, history_path, count):
    def checked(rows):
        return verify_files(rows, lambda: None, lambda *_: None)

    def wait(session, phase):
        end = time.monotonic() + 30
        while not session.poll() and time.monotonic() < end:
            time.sleep(0.01)
        assert session.phase == phase, session.status

    rows = load_history(history_path)
    assert len(rows) == count
    first = history_output_path(rows[0])
    assert first.is_relative_to(output)
    moved = output.with_name("New drive")
    output.rename(moved)
    changed = moved / first.relative_to(output)
    # Keep a copy of one recording with its original bytes and a new name.
    original = changed.with_name("Original recording.mp3")
    changed.rename(original)
    edit = b"x" * original.stat().st_size
    changed.write_bytes(edit)
    report = checked(rows)
    assert len(report.to_locate) == count
    assert report.previous_folder and report.previous_folder.is_relative_to(output)
    target = moved / report.previous_folder.relative_to(output)
    session = QtRelinkSession(history_path)
    before = history_path.read_bytes()
    try:
        assert session.begin_folder(report, target, rows)
        wait(session, "preview")
        assert set(session.ready_indices) == set(range(1, count))
        assert history_path.read_bytes() == before
        assert session.accept(rows)
        wait(session, "done")
        rows = load_history(history_path)
        remaining = checked(rows)
        assert len(remaining.to_locate) == 1
        assert remaining.to_locate[0].path == first
        assert sum(f.state == "verified" for f in remaining.files) == count - 1
        owner = history_archive_owner(
            next(row for row in rows if history_output_path(row) == first)
        )
        assert session.begin(owner, original, rows)
        wait(session, "preview")
        assert session.accept(rows)
        wait(session, "done")
        restored = sorted(
            load_history(history_path), key=lambda row: row["playlist_index"]
        )
        assert len(restored) == count
        assert all(f.state == "verified" for f in checked(restored).files)
        assert [row["id"] for row in restored] == [
            item_id(i) for i in range(1, count + 1)
        ]
        assert changed.read_bytes() == edit and not output.exists()
        print(
            f"After move, {count - 1} matched in one folder. Linked the remaining original separately. All {count} verified. Edit preserved.",
            flush=True,
        )
    finally:
        session.close()


def test_transfer_interruption_frozen_restart_and_new_listing(tmp_path, monkeypatch):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("Install ffmpeg and ffprobe for the loopback test.")
    full = os.environ.get("VODFORGE_COLLECTION_SCALE") == "100"
    seed, count = (12, 96) if full else (2, 6)
    for key in ("HOME", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    monkeypatch.setattr(service, "write_diagnostic", lambda *_args: None)
    output = tmp_path / "exports"
    output.mkdir()
    samples = tmp_path / "samples"
    samples.mkdir()
    expected = [item_id(i) for i in range(1, count + 1)]
    for i, identity in enumerate(expected, 1):
        generate(ffmpeg, samples / f"{identity}.m4a", i)
    print(f"Prepared {len(expected)} distinct tones", flush=True)
    requests = []
    analyzed = []
    blocked, release = Event(), Event()
    blocked_again, release_again = Event(), Event()
    started = time.monotonic()

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            requests.append(Path(self.path).stem)
            super().do_GET()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(Handler, directory=str(samples))
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def analyze(_ydl, _opts, _cookies, source, _label, **_kw):
        identity = service.youtube_url_video_id(source)
        assert identity in expected
        if identity == expected[-2] and not blocked.is_set():
            blocked.set()
            assert release.wait(30)
            raise service._DownloadControlRequestError(
                service._DownloadControlKind.CANCEL_RUN
            )
        if identity == expected[-1] and not blocked_again.is_set():
            blocked_again.set()
            assert release_again.wait(30)
            raise service._DownloadControlRequestError(
                service._DownloadControlKind.CANCEL_RUN
            )
        analyzed.append(identity)
        if release.is_set() and identity not in expected[-2:]:
            raise RuntimeError("This previously saved source is offline.")
        return {
            "id": identity,
            "title": identity,
            "extractor": "youtube",
            "extractor_key": "Youtube",
            "webpage_url": source,
            "duration": 1.5,
            "playlist_id": "unrelated",
            "playlist_index": 123,
            "playlist_title": "New order",
            "formats": [
                {
                    "format_id": "140",
                    "language": "es",
                    "language_preference": 10,
                    "acodec": "mp4a.40.2",
                    "vcodec": "none",
                    "ext": "m4a",
                    "abr": 128,
                    "url": f"http://127.0.0.1:{server.server_port}/{identity}.m4a",
                }
            ],
        }, ()

    monkeypatch.setattr(service, "_analyze_source_formats_step", analyze)
    runtime = DownloadRuntime()
    try:

        def review():
            job = runtime.prepare_job(
                SOURCE, output, "MP3", "Everyday", for_playlist_review=True
            )
            return review_playlist_rows(
                original_listing(count), LIST_ID, runtime.history, job
            )

        runtime.start(
            SOURCE,
            output,
            "MP3",
            "Everyday",
            playlist_selection=selection(range(1, seed + 1)),
        )
        finished(runtime)
        assert (
            runtime.activity[0]["selectionResult"]
            == f"{seed} of {seed} selected items ready  ·  {seed} new"
        )
        reviewed, summary, snapshot = review()
        print("Before selection", summary, flush=True)
        assert summary["verified"] == seed and summary["unavailable"] == 4
        assert sum(file.playable for file in snapshot.files) == seed
        initial = fingerprints(runtime.history)
        chosen = selection([row["position"] for row in reviewed if row["suggested"]])
        assert len(chosen.items) == count - seed
        runtime.start(SOURCE, output, "MP3", "Everyday", playlist_selection=chosen)
        finished(runtime, blocked)
        assert runtime.active_progress == pytest.approx(
            100 * (count - seed - 2) / (count - seed)
        )
        runtime.begin_shutdown()
        release.set()
        runtime.worker.join(30)
        assert not runtime.worker.is_alive()
        runtime.close()

        # Discard every in-memory run. The next worker must recover from disk.
        runtime = DownloadRuntime()
        suspended = next(row for row in runtime.recovered if row.playlist_selection)
        assert (
            suspended.terminal_status == "Paused"
            and suspended.playlist_selection == chosen
        )
        reviewed, summary, snapshot = review()
        assert summary["verified"] == count - 2 and summary["unavailable"] == 4
        assert sum(file.playable for file in snapshot.files) == count - 2
        assert [row["position"] for row in reviewed if row["suggested"]] == [
            count - 1,
            count,
        ]
        before = fingerprints(runtime.history)
        print("After interruption", summary, "requests", len(requests), flush=True)
        assert requests == expected[:-2] and len(before) == count - 2
        assert initial.items() <= before.items()
        assert paused_playlist_progress([suspended], runtime.history)[suspended.run_id][
            "progress"
        ] == 100 * (count - seed - 2) / (count - seed)
        # See a newer listing before resume. It must not edit the original selection.
        changed = original_listing(count)
        changed[0]["id"], changed[1]["id"] = changed[1]["id"], changed[0]["id"]
        changed[2]["id"] = item_id(count + 1)
        changed[-1]["id"] = item_id(1)
        pending = runtime.prepare_job(
            SOURCE, output, "MP3", "Everyday", for_playlist_review=True
        )
        _, changes, _ = review_playlist_rows(changed, LIST_ID, runtime.history, pending)
        assert changes["reordered"] == 2 and changes["notListed"] == 1
        assert suspended.playlist_selection == chosen
        runtime.retry_terminal(suspended.run_id)
        finished(runtime, blocked_again)
        runtime.begin_shutdown()
        release_again.set()
        runtime.worker.join(30)
        assert not runtime.worker.is_alive()
        runtime.close()
        runtime = DownloadRuntime()
        interrupted = next(row for row in runtime.recovered if row.playlist_selection)
        assert (
            interrupted.playlist_selection == chosen
            and interrupted.terminal_status == "Paused"
        )
        summary = paused_playlist_progress([interrupted], runtime.history)[
            interrupted.run_id
        ]
        print("Second interruption", summary["detail"], flush=True)
        assert summary["progress"] == 100 * (count - seed - 1) / (count - seed)
        assert requests == expected[:-1]
        runtime.retry_terminal(interrupted.run_id)
        assert "selectionResult" not in runtime.activity[0]
        finished(runtime)
        ready = count - seed
        print("Selection result", runtime.activity[0]["selectionResult"], flush=True)
        assert runtime.activity[0]["selectionResult"] == (
            f"{ready} of {ready} selected items ready  ·  1 new  ·  {ready - 1} reused"
        )
        runtime.close()
        runtime = DownloadRuntime()
        reviewed, summary, snapshot = review()
        assert summary["verified"] == count and summary["unavailable"] == 4
        assert not any(row["suggested"] for row in reviewed)
        assert requests == expected == analyzed
        assert before.items() <= fingerprints(runtime.history).items()
        print(
            "After resume",
            summary,
            "additional requests",
            len(requests) - len(before),
            "elapsed",
            round(time.monotonic() - started, 2),
            flush=True,
        )
        history = sorted(runtime.history, key=lambda row: row["playlist_index"])
        assert len(history) == count
        report = verify_files(history, lambda: None, lambda *_a: None)
        assert all(file.state == "verified" for file in report.files)
        report.save(output / "List.m3u8", "m3u8", lambda: None)
        report.save(output / "Report.json", "json", lambda: None)
        manifest = json.loads((output / "Report.json").read_text(encoding="utf-8"))[
            "files"
        ]
        linked = (output / "List.m3u8").read_text(encoding="utf-8").splitlines()[1:]
        assert len(linked) == len(manifest) == count
        for i, (row, entry, detail) in enumerate(
            zip(history, linked, manifest, strict=True), 1
        ):
            assert row["id"] == item_id(i) and row["playlist_index"] == i
            assert row["playlist_title"] == "Field recordings"
            assert detail["position"] == i and detail["audioLanguage"] == "es"
            path = output / entry
            assert path == history_output_path(row)
            assert detail["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
            verify_tone(ffmpeg, path, i)

        snapshot.save(output / "All positions.json", "json", lambda: None)
        all_entries = json.loads(
            (output / "All positions.json").read_text(encoding="utf-8")
        )
        assert all_entries["schema"] == "vodforge.playlist-check.v1"
        assert len(all_entries["files"]) == count + 4
        assert all_entries["files"][:count] == manifest
        assert [f["status"] for f in all_entries["files"][count:]] == [
            "unavailable"
        ] * 4
        assert snapshot.playlist(output, lambda: None) == (
            output / "List.m3u8"
        ).read_text(encoding="utf-8")
        # The newer listing is still a proposal after both interruptions.
        job = runtime.prepare_job(
            SOURCE, output, "MP3", "Everyday", for_playlist_review=True
        )
        rows, counts, newer = review_playlist_rows(changed, LIST_ID, history, job)
        assert counts["notListed"] == 1 and counts["reordered"] == 2
        assert [r["position"] for r in rows if r["suggested"]] == [3]
        assert rows[-1]["repeated"]
        revised = json.loads(newer.manifest())
        assert revised["notListed"] == 1
        assert revised["files"][0]["previousPosition"] == 2
        assert revised["files"][-1]["repeatedFrom"] == 2
        revised_order = newer.playlist(output, lambda: None).splitlines()[1:]
        assert revised_order == [linked[1], linked[0], *linked[3:], linked[0]]
        assert all_entries["files"][0]["position"] == 1
        assert history[2]["id"] == item_id(3) and requests == expected
        print("Decoded every tone in order. New listing", counts, flush=True)
        runtime.close()
        recover_moved_collection(output, runtime.history_path, count)
        assert requests == expected
    finally:
        release.set()
        release_again.set()
        runtime.close()
        server.shutdown()
        server.server_close()
        thread.join(2)
