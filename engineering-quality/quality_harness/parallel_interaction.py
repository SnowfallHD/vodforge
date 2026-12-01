"""Replay original per-transfer wire intervals, range boundaries and media hashes."""

from __future__ import annotations

import re
from pathlib import Path

from .pipeline_interaction import load_observation

SCENARIO = "concurrency.parallel_media_transfers"
DIRECT_ROUTE = "/media/long-av.mp4"
CHUNK = 1024 * 1024


def request_peak(requests):
    events = []
    for row in requests:
        start, end = row["start_ns"], row["end_ns"]
        if type(start) is not int or type(end) is not int or not 0 < start < end:
            raise ValueError("Invalid request interval")
        events.extend(((start, 1), (end, -1)))
    peak = active = 0
    for _, change in sorted(events):
        active += change
        peak = max(active, peak)
    return peak


def _hash(value):
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{64}", value))


def _bound(path, digest):
    raw, reason = load_observation(
        {"raw_result": str(path), "raw_result_sha256": digest}
    )
    if raw is None:
        raise ValueError(f"{path.name}: {reason}")
    return raw


def _requests_match(kind, raw, requests, serial):
    if kind == "hls":
        return sorted(
            (r["route"], r["first"], r["last"], r["status"]) for r in requests
        ) == sorted(
            ("/hls/hls-long/" + name, 0, size - 1, 200)
            for name, size in raw["segments"].items()
        )
    size = raw["source_bytes"]
    cursor = 0
    for r in sorted(requests, key=lambda r: r["first"]):
        first, last = r["first"], r["last"]
        if r["route"] != DIRECT_ROUTE or first != cursor or not first <= last < size:
            return False
        if not serial:
            if (
                last != min(first + CHUNK, size) - 1
                or r["requested"] != f"bytes={first}-{last}"
                or r["status"] != 206
                or r["if_range"] != ('"' + raw["source_sha256"] + '"' if first else "")
            ):
                return False
        elif r["status"] not in (200, 206):
            return False
        cursor = last + 1
    return cursor == size


def _worker_matches(folder, case, row):
    worker = _bound(folder / "pipeline-result.json", row["worker_sha256"])
    return (
        worker["case_id"] == case
        and worker["pipeline_entrypoint"]
        == "yt_downloader.download_service.DownloadWorkerCore._download_worker_single"
        and worker["job"]["output_type"] == "MP3"
        and worker["error"] is None
        and worker["outcome"]["success_count"] == worker["media_output_count"] == 1
        and worker["staging_entries_after"] == []
        and worker["harness_emergency_cleanup_used"] is False
        and all(
            p["alive"] is False
            for p in worker["active_children_before_harness_cleanup"]
        )
        and len(worker["outputs"]) == 1
        and worker["outputs"][0]["sha256"] == row["output_sha256"]
        and _hash(row["audio_sha256"])
    )


def trial_failures(kind, raw, folder, case, row, reference, serial):
    if row["case"] != case or row.get("error"):
        return {"after": f"{case}: " + str(row.get("error", "wrong trial identity"))}
    peak = request_peak(row["requests"])
    failures = {}
    if (peak != 1 if serial else not 2 <= peak <= 4) or not _requests_match(
        kind, raw, row["requests"], serial
    ):
        failures["during"] = (
            f"{case}: peak {peak}, {len(row['requests'])} media requests; check intervals and extents"
        )
    intact = (
        row["other_files"] == []
        and row["output_bytes"] > 0
        and _hash(row["output_sha256"])
        and row["output_sha256"] == reference["output_sha256"]
    )
    if kind == "direct":
        intact = (
            intact
            and row["output_sha256"] == raw["source_sha256"]
            and row["output_bytes"] == raw["source_bytes"]
        )
    else:
        intact = (
            intact
            and _worker_matches(folder / case, case, row)
            and row["audio_sha256"] == reference["audio_sha256"]
        )
    if not intact:
        failures["after"] = (
            f"{case}: worker, media identity or cleanup differs from its control"
        )
    return failures


def evaluate_parallel(scenario):
    raw, reason = load_observation(scenario)
    phases = dict.fromkeys(("before", "during", "after"), "unproven")
    errors = {}
    peaks = {kind: {"serial": None, "parallel": {}} for kind in ("hls", "direct")}
    if raw is not None:
        try:
            jobs = raw["jobs"]
            if (
                raw["scenario"] != SCENARIO
                or type(jobs) is not int
                or jobs not in (1, 50, 100)
                or not _hash(raw["source_sha256"])
                or raw["source_bytes"] < CHUNK * 4
                or len(raw["segments"]) < 2
                or not all(
                    re.fullmatch(r"segment-[0-9]+\.ts", name)
                    and type(size) is int
                    and size > 1
                    for name, size in raw["segments"].items()
                )
            ):
                raise ValueError(
                    "Trial plan or source fixture does not meet the requested profile"
                )
            cases = {
                f"{kind}-{index:03}"
                for kind in ("hls", "direct")
                for index in range(jobs + 1)
            }
            if set(raw["trials"]) != cases:
                errors["before"] = (
                    f"Expected {len(cases)} trial observations, found {len(raw['trials'])}"
                )
            phases["before"] = "failed" if errors else "passed"
            folder = Path(scenario["raw_result"]).parent / "cases"
            phases["during"] = phases["after"] = "passed"
            for kind in ("hls", "direct"):
                for index in range(jobs + 1):
                    case = f"{kind}-{index:03}"
                    if case not in raw["trials"]:
                        continue
                    row = _bound(folder / case / "transfer.json", raw["trials"][case])
                    if index == 0:
                        reference = row
                    elif f"{kind}-000" not in raw["trials"]:
                        raise ValueError(f"{kind}: missing serial reference")
                    peak = request_peak(row["requests"])
                    if index == 0:
                        peaks[kind]["serial"] = peak
                    else:
                        distribution = peaks[kind]["parallel"]
                        distribution[str(peak)] = distribution.get(str(peak), 0) + 1
                    for phase, message in trial_failures(
                        kind, raw, folder, case, row, reference, index == 0
                    ).items():
                        errors.setdefault(phase, message)
                available = min(4, len(raw["segments"])) if kind == "hls" else 4
                if str(available) not in peaks[kind]["parallel"]:
                    errors.setdefault(
                        "during",
                        f"{kind}: no transfer reached {available} simultaneous requests",
                    )
        except (
            AttributeError,
            OSError,
            KeyError,
            TypeError,
            ValueError,
            IndexError,
        ) as exc:
            # Preserve other independently observed failures as well as the first incomplete trial.
            errors.setdefault(
                "after" if phases["before"] != "unproven" else "before", str(exc)
            )
        for phase in errors:
            phases[phase] = "failed"
    details = {
        "before": "Both transfers have a one-reader control and the enrolled number of distinct trials.",
        "during": "Requests overlap within the four-reader limit and cover all fixture segments or version-matched byte ranges.",
        "after": "Every HLS worker and decoded MP3 matches its control; every direct file matches the original bytes, with clean output.",
    }
    status = (
        "failed"
        if errors
        else "unproven"
        if "unproven" in phases.values()
        else "passed"
    )
    return {
        "status": status,
        "scenario_id": SCENARIO,
        "domain_contract": "parallel-media-transfers-v1",
        "reason": next(iter(errors.values()), reason),
        "required_phases": list(phases),
        "phase_review": phases,
        "observed_peaks": peaks,
        "jobs_per_transport": raw.get("jobs") if raw else None,
        "assertion_mapping": [
            {
                "phase": p,
                "assertion": p + "_parallel_transfers",
                "status": s,
                "evidence": errors.get(p, details[p] if raw else reason),
            }
            for p, s in phases.items()
        ],
    }
