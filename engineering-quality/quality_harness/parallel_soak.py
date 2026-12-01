"""Exercise the shipped HLS worker and YouTube range reader against a loopback origin."""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time
from contextlib import nullcontext
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from .fault_server import FixtureHTTPServer
from .fixtures import find_ffmpeg
from .parallel_interaction import (
    CHUNK,
    DIRECT_ROUTE,
    SCENARIO,
    evaluate_parallel,
    trial_failures,
)
from .pipeline import HeadlessPipelineRunner, TracingQueue, build_job, make_headless_app
from .util import json_dump, sha256_file

_MEDIA_URL = "https://media.googlevideo.com/videoplayback?itag=247"


class PendingBodies:
    """Measure requests after headers and before any media bytes can reach the client."""

    def __init__(self):
        self.condition = threading.Condition()
        self.begin_trial(1)

    def begin_trial(self, readers):
        with self.condition:
            self.rows = []
            self.pending = 0
            self.wave = readers
            self.released = False

    def observe(self, route, first, last, status, requested, validator):
        if route != DIRECT_ROUTE and not re.fullmatch(
            r"/hls/hls-long/segment-[0-9]+\.ts", route
        ):
            return
        if requested == "bytes=0-0" and route != DIRECT_ROUTE:
            return  # HLS resume capability probe, without a media fragment.
        with self.condition:
            row = {
                "route": route,
                "first": first,
                "last": last,
                "status": status,
                "requested": requested,
                "if_range": validator,
                "start_ns": time.monotonic_ns(),
            }
            self.rows.append(row)
            self.pending += 1
            if self.pending >= self.wave:
                self.released = True
                self.condition.notify_all()
            elif not self.released:
                # The first serial request must be allowed to finish on its own.
                self.condition.wait_for(lambda: self.released, timeout=0.5)
                self.released = True
                self.condition.notify_all()
        time.sleep(0.02)
        with self.condition:
            row["end_ns"] = time.monotonic_ns()
            self.pending -= 1


def _hls(runner, case, server, serial, observation):
    from yt_downloader import download_service

    with (
        patch.object(download_service, "FRAGMENT_WORKERS", 1)
        if serial
        else nullcontext()
    ):
        job = runner.run_job(
            case_id=case,
            url=server.url("/page/long"),
            output_type="MP3",
            write_thumbnail=False,
            write_info_json=False,
            embed_cover_art=False,
            cleanup_global_children=False,
            re_raise=False,
        )
    case_dir = runner.run_root / "cases" / case
    observation["worker_sha256"] = sha256_file(case_dir / "pipeline-result.json")
    if (
        job["error"]
        or job["media_output_count"] != 1
        or job["outcome"].get("success_count") != 1
    ):
        raise ValueError(
            "HLS export failed; see the retained pipeline result and worker log"
        )
    output = Path(job["outputs"][0]["path"])
    decoded = subprocess.check_output(
        [
            find_ffmpeg(),
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(output),
            "-map",
            "0:a:0",
            "-f",
            "hash",
            "-hash",
            "sha256",
            "-",
        ],
        text=True,
        timeout=90,
    ).strip()
    observation["audio_sha256"] = decoded.removeprefix("SHA256=")
    return output


def _direct(port, case_dir, size, serial):
    import yt_dlp
    from yt_dlp.networking import Response

    from yt_downloader import download_service

    class FixtureYoutubeDL(yt_dlp.YoutubeDL):
        def urlopen(self, request):
            if request.url != _MEDIA_URL or request.method != "GET":
                raise ValueError("Unexpected request in the controlled range trial")
            conn = HTTPConnection("127.0.0.1", port, timeout=15)
            try:
                headers = {
                    k: v
                    for k, v in request.headers.items()
                    if k.lower() in ("range", "if-range")
                }
                conn.request("GET", DIRECT_ROUTE, headers=headers)
                body = conn.getresponse()
                return Response(
                    body, _MEDIA_URL, dict(body.headers), status=body.status
                )
            finally:
                conn.close()

    info = {
        "id": "fixture",
        "title": "Range fixture",
        "extractor": "youtube",
        "extractor_key": "Youtube",
        "live_status": "not_live",
        "availability": "public",
        "formats": [
            {
                "format_id": "247",
                "url": _MEDIA_URL,
                "ext": "mp4",
                "protocol": "https",
                "filesize": size,
                "downloader_options": {"http_chunk_size": CHUNK},
            }
        ],
    }
    destination = case_dir / "output"
    destination.mkdir()
    job = build_job(
        url=_MEDIA_URL,
        output_dir=destination,
        output_type="MP4",
        write_thumbnail=False,
        write_info_json=False,
        embed_metadata=False,
    )
    opts = make_headless_app(TracingQueue())._build_ydl_options(job, destination, "247")
    # Compare the source track before conversion or metadata can change its bytes.
    opts.update(
        outtmpl="track.%(ext)s",
        postprocessors=[],
        fixup="never",
        retries=0,
        fragment_retries=0,
    )
    if serial:
        opts["concurrent_fragment_downloads"] = 1
    download_service._download_preflight_result_step(
        SimpleNamespace(YoutubeDL=FixtureYoutubeDL),
        opts,
        info,
        (),
        control_check=lambda: None,
    )
    return destination / "track.mp4"


def parallel_soak(run_root, fixtures, jobs, report_dir):
    started = time.monotonic()
    root = run_root / "cases" / "parallel-transfers"
    root.mkdir(parents=True)
    runner = HeadlessPipelineRunner(root)
    source = fixtures / "long-av.mp4"
    playlist = fixtures / "hls-long/media.m3u8"
    segments = {}
    for name in playlist.read_text().splitlines():
        if name and not name.startswith("#"):
            if not re.fullmatch(r"segment-[0-9]+\.ts", name) or name in segments:
                raise ValueError("Unexpected segment in generated fixture")
            segments[name] = (playlist.parent / name).stat().st_size
    raw = {
        "scenario": SCENARIO,
        "jobs": jobs,
        "segments": segments,
        "source_bytes": source.stat().st_size,
        "source_sha256": sha256_file(source),
        "trials": {},
    }
    evidence = report_dir / "parallel-transfers"
    evidence.mkdir(parents=True)
    path = evidence / "transfer-observations.json"
    meter = PendingBodies()
    with FixtureHTTPServer(
        fixtures,
        direct_media_etag='"' + raw["source_sha256"] + '"',
        before_media_body=meter.observe,
    ) as origin:
        for kind in ("hls", "direct"):
            reference = {}
            for index in range(jobs + 1):
                case = f"{kind}-{index:03}"
                folder = root / "cases" / case
                folder.mkdir(parents=True)
                retained = evidence / "cases" / case
                retained.mkdir(parents=True)
                row = {"case": case}
                output = None
                meter.begin_trial(min(4, len(segments)) if kind == "hls" else 4)
                try:
                    output = (
                        _hls(runner, case, origin, index == 0, row)
                        if kind == "hls"
                        else _direct(
                            urlsplit(origin.base_url).port,
                            folder,
                            raw["source_bytes"],
                            index == 0,
                        )
                    )
                    row["output_sha256"] = sha256_file(output)
                    row["output_bytes"] = output.stat().st_size
                    row["other_files"] = sorted(
                        p.relative_to(output.parent).as_posix()
                        for p in output.parent.rglob("*")
                        if p.is_file() and p != output
                    )
                except Exception as exc:  # noqa: BLE001 - retain the original failing transfer
                    row["error"] = f"{type(exc).__name__}: {exc}"
                finally:
                    row["requests"] = meter.rows
                    worker_result = folder / "pipeline-result.json"
                    if worker_result.is_file():
                        shutil.copyfile(worker_result, retained / worker_result.name)
                    receipt = retained / "transfer.json"
                    json_dump(receipt, row)
                    raw["trials"][case] = sha256_file(receipt)
                    json_dump(path, raw)
                if index == 0:
                    reference = row
                if trial_failures(
                    kind, raw, evidence / "cases", case, row, reference, index == 0
                ):
                    if (folder / "output").is_dir():
                        shutil.copytree(folder / "output", retained / "failed-output")
                    break
                if index and output:
                    output.unlink()
    json_dump(path, raw)
    scenario = {
        "id": SCENARIO,
        "title": "Parallel HLS exports and direct range transfers",
        "category": "concurrency",
        "evidence_tier": "headless_production_pipeline",
        "duration_seconds": round(time.monotonic() - started, 3),
        "raw_result": str(path),
        "raw_result_sha256": sha256_file(path),
        "artifacts": [str(path)],
        "metrics": {"jobs_per_transport": jobs, "trials_recorded": len(raw["trials"])},
    }
    coverage = evaluate_parallel(scenario)
    scenario["metrics"]["observed_peaks"] = coverage["observed_peaks"]
    scenario["evidence"] = [a["evidence"] for a in coverage["assertion_mapping"]]
    scenario["status"] = "passed" if coverage["status"] == "passed" else "failed"
    return scenario, []
