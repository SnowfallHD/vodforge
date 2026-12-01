from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest
from quality_harness.fault_server import FixtureHTTPServer
from quality_harness.parallel_interaction import (
    CHUNK,
    SCENARIO,
    evaluate_parallel,
    request_peak,
    trial_failures,
)
from quality_harness.parallel_soak import PendingBodies, _direct
from quality_harness.release_gate import evaluate_engineering_result
from quality_harness.util import sha256_file


@pytest.fixture
def transfer(tmp_path, monkeypatch):
    from yt_downloader import download_service

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(home))
    monkeypatch.setattr(download_service, "DIAGNOSTICS_LOG_PATH", home / "test.log")
    fixture = tmp_path / "long-av.mp4"
    fixture.write_bytes(bytes(range(251)) * (CHUNK * 4 // 251 + 1))
    raw = {
        "source_bytes": fixture.stat().st_size,
        "source_sha256": sha256_file(fixture),
    }

    def run(serial):
        meter = PendingBodies()
        meter.begin_trial(4)
        with FixtureHTTPServer(
            tmp_path,
            direct_media_etag='"' + raw["source_sha256"] + '"',
            before_media_body=meter.observe,
        ) as origin:
            output = _direct(
                urlsplit(origin.base_url).port, tmp_path, raw["source_bytes"], serial
            )
        return {
            "case": "direct-001",
            "requests": meter.rows,
            "other_files": [],
            "output_sha256": sha256_file(output),
            "output_bytes": output.stat().st_size,
        }

    return raw, run


def test_direct_uses_the_production_reader_setting(transfer, monkeypatch):
    from yt_downloader import download_service

    raw, run = transfer
    monkeypatch.setattr(download_service, "FRAGMENT_WORKERS", 1)
    observed = run(False)
    assert observed["output_sha256"] == raw["source_sha256"]
    assert request_peak(observed["requests"]) == 1
    assert set(
        trial_failures("direct", raw, None, "direct-001", observed, observed, False)
    ) == {"during"}


def test_real_range_transfer_and_replayed_negative_controls(transfer):
    raw, run = transfer
    observed = run(False)
    assert request_peak(observed["requests"]) == 4
    reference = dict(observed)

    def failures():
        return trial_failures(
            "direct", raw, None, "direct-001", observed, reference, False
        )

    assert not failures()
    conditional = next(row for row in observed["requests"] if row["first"] > 0)
    conditional["if_range"] = '"changed"'
    assert set(failures()) == {"during"}
    conditional["if_range"] = '"' + raw["source_sha256"] + '"'
    observed["output_sha256"] = "0" * 64
    assert set(failures()) == {"after"}
    observed["output_sha256"] = raw["source_sha256"]
    for row in observed["requests"]:
        row.update(start_ns=1, end_ns=2)
    assert set(failures()) == {"during"}
    observed["requests"].pop()
    assert set(failures()) == {"during"}


def test_only_bound_complete_observations_qualify(tmp_path):
    fake = {
        "id": SCENARIO,
        "evidence_tier": "headless_production_pipeline",
        "status": "passed",
    }
    assert evaluate_parallel(fake)["status"] == "unproven"
    path = tmp_path / "transfer-observations.json"
    raw = {
        "scenario": SCENARIO,
        "jobs": 1,
        "segments": {"segment-000.ts": 100, "segment-001.ts": 200},
        "source_bytes": CHUNK * 4,
        "source_sha256": "1" * 64,
        "trials": {},
    }
    path.write_text(json.dumps(raw))
    fake.update(raw_result=str(path), raw_result_sha256=sha256_file(path))
    assert evaluate_parallel(fake)["status"] == "failed"
    path.write_text("{}")
    assert evaluate_parallel(fake)["status"] == "unproven"
    for profile in ("normal", "deep"):
        gate = evaluate_engineering_result(
            {"profile": profile, "scenarios": [fake]}, profile=profile
        )
        actual = next(
            row for row in gate if row["id"] == f"{profile}.interaction.{SCENARIO}"
        )
        assert actual["required"] and actual["status"] == "unproven"


def test_hls_replay_checks_segments_decoded_audio_and_original_worker(tmp_path):
    case = "hls-001"
    first = "/hls/hls-long/segment-000.ts"
    second = "/hls/hls-long/segment-001.ts"
    segments = {"segment-000.ts": 8, "segment-001.ts": 8}
    row = {
        "case": case,
        "output_sha256": "3" * 64,
        "audio_sha256": "a" * 64,
        "output_bytes": 16384,
        "other_files": [],
        "requests": [
            {
                "route": route,
                "first": 0,
                "last": 7,
                "status": 200,
                "start_ns": i,
                "end_ns": 5,
            }
            for i, route in enumerate((first, second), 1)
        ],
    }
    ref = dict(row)
    worker = {
        "case_id": case,
        "pipeline_entrypoint": "yt_downloader.download_service.DownloadWorkerCore._download_worker_single",
        "job": {"output_type": "MP3"},
        "error": None,
        "outcome": {"success_count": 1},
        "media_output_count": 1,
        "staging_entries_after": [],
        "harness_emergency_cleanup_used": False,
        "active_children_before_harness_cleanup": [],
        "outputs": [{"sha256": row["output_sha256"]}],
    }
    receipt = tmp_path / case / "pipeline-result.json"
    receipt.parent.mkdir()
    receipt.write_text(json.dumps(worker))
    row["worker_sha256"] = sha256_file(receipt)

    def failures():
        return trial_failures(
            "hls", {"segments": segments}, tmp_path, case, row, ref, False
        )

    assert not failures()
    row["audio_sha256"] = "b" * 64
    assert set(failures()) == {"after"}
    row["audio_sha256"] = ref["audio_sha256"]
    row["requests"][1]["route"] = first
    assert set(failures()) == {"during"}
    receipt.write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        failures()
