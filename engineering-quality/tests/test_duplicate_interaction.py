"""Real duplicate ownership must reject foreign and altered outcomes."""

import hashlib
import json
import os
import time
from pathlib import Path

import pytest
from quality_harness.duplicate_interaction import (
    CASES,
    _reuse_sidecar_staging,
    history_path,
)
from quality_harness.interaction_coverage import interaction_coverage
from quality_harness.observation_fixtures import relocate_observation
from quality_harness.pipeline import StagingTraceRecorder, TracingQueue

from yt_downloader import safe_output

FIXTURE = json.loads(Path(__file__).with_name("duplicate_observation.json").read_text())
GLOBAL = [
    "foreign_identity",
    "foreign_contract",
    "missing_rows",
    "reversed_rows",
    "missing_clock",
    "missing_worker",
    "changed_worker_hash",
    "foreign_worker_path",
    "missing_history_transition",
    "merged_variant_history",
    "missing_durable_history",
    "changed_durable_file",
    "missing_sibling_masks",
    "wrong_missing_state",
    "unrefreshed_identity",
]
PER_WORKER = [
    "owner",
    "emergency",
    "observer",
    "staging",
    "history_owner",
    "history_path",
    "media_hash",
    "preexisting_hash",
    "worker_clock",
    "wrong_intent",
]
CONTROLS = GLOBAL + [f"{kind}:{case}" for case in CASES for kind in PER_WORKER]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(p, a):
    p.write_text(json.dumps(a, indent=2) + "\n")
    return {"path": str(p), "sha256": sha(p)}


def mutate(a, name, directory):
    rows = a.get("rows", [])
    if name == "foreign_identity":
        a["scenario_id"] = "other"
    elif name == "foreign_contract":
        a["contract"] = "other"
    elif name == "missing_rows":
        del a["rows"]
    elif name == "reversed_rows":
        rows.reverse()
    elif name == "missing_clock":
        del a["clock_origin_monotonic"]
    elif name in ["missing_worker", "changed_worker_hash", "foreign_worker_path"]:
        row = next(x for x in rows if x["phase"] == "worker_returned")
        if name == "missing_worker":
            row["worker"]["path"] = str(directory / "absent.json")
        elif name == "changed_worker_hash":
            row["worker"]["sha256"] = "0" * 64
        else:
            row["worker"]["path"] = "/foreign/pipeline-result.json"
    elif name == "missing_history_transition":
        rows.remove(next(x for x in rows if x["phase"] == "history_updated"))
    elif name == "merged_variant_history":
        next(x for x in reversed(rows) if x["phase"] == "history_updated")[
            "history"
        ].pop()
    elif name == "missing_durable_history":
        rows.remove(next(x for x in rows if x["phase"] == "history_reloaded"))
    elif name == "changed_durable_file":
        next(x for x in rows if x["phase"] == "history_reloaded")["durable_file"][
            "exists"
        ] = False
    elif name == "missing_sibling_masks":
        next(x for x in rows if x["phase"] == "exact_history_path_missing")[
            "sibling_exists"
        ] = False
    elif name == "wrong_missing_state":
        next(x for x in rows if x["phase"] == "exact_history_path_missing")[
            "exact_state"
        ] = "present"
    elif name == "unrefreshed_identity":
        next(x for x in rows if x["phase"] == "same_history_path_refreshed")["history"][
            0
        ]["title"] = "Primary"
    else:
        kind, case = name.split(":")
        row = next(
            x for x in rows if x["phase"] == "worker_returned" and x["case_id"] == case
        )
        worker = json.loads(Path(row["worker"]["path"]).read_text())
        history = next(
            e["payload"] for e in worker["events"] if e["kind"] == "history_record"
        )
        selected = history_path(history["info"])
        if kind == "owner":
            worker["control_trace"][0]["run_id"] = "other"
        elif kind == "emergency":
            worker["harness_emergency_cleanup_used"] = True
        elif kind == "observer":
            worker["control_observer_stopped"] = False
        elif kind == "staging":
            worker["staging_entries_after"] = ["stage"]
        elif kind == "history_owner":
            history["job"]["run_id"] = "other"
        elif kind == "history_path":
            history["info"]["vodforge_encoding_summary"]["output"][
                "Output file path"
            ] = "/foreign/video.mp4"
        elif kind == "media_hash":
            next(f for f in worker["outputs"] if f["path"] == selected)["sha256"] = (
                "0" * 64
            )
        elif kind == "preexisting_hash":
            next(f for f in row["files"] if f["path"] == selected)["sha256"] = "0" * 64
        elif kind == "worker_clock":
            worker["observation_clock_origin_monotonic"] += 100
        elif kind == "wrong_intent":
            worker["job"]["quality_label"] = "1080p"
        row["worker"] = save(directory / "worker.json", worker)


def materialize(tmp_path):
    root = tmp_path / "cases"
    root.mkdir()
    folder = root / "duplicate-artifact"
    folder.mkdir()
    a = relocate_observation(FIXTURE["raw"], FIXTURE["old_case_root"], root)
    for case, observed in FIXTURE["workers"].items():
        w = relocate_observation(observed, FIXTURE["old_case_root"], root)
        p = root / case
        p.mkdir()
        ref = save(p / "pipeline-result.json", w)
        next(
            x
            for x in a["rows"]
            if x["phase"] == "worker_returned" and x["case_id"] == case
        )["worker"] = ref
    ref = save(folder / "observation.json", a)
    return (
        dict(
            FIXTURE["scenario"], raw_result=ref["path"], raw_result_sha256=ref["sha256"]
        ),
        a,
        folder,
    )


def test_actual_duplicate_shape_qualifies(tmp_path):
    s, _, _ = materialize(tmp_path)
    q = interaction_coverage(s)
    assert q["status"] == "passed", q
    assert q["usability_review"]["status"] == "not_applicable"


@pytest.fixture
def observed_sidecar_cleanup(tmp_path, monkeypatch):
    events = TracingQueue()
    recorder = StagingTraceRecorder(tmp_path, events)
    cleanup_root = safe_output._remove_idle_staging_root

    def observe_then_retire(root):
        assert root.is_dir() and list(root.iterdir()) == []
        recorder._snapshot()
        return cleanup_root(root)

    monkeypatch.setattr(safe_output, "_remove_idle_staging_root", observe_then_retire)
    recorder._snapshot()
    start = time.monotonic() - events.started
    target = tmp_path / "metadata.json"
    safe_output.write_file_beneath(
        tmp_path, target, lambda path: path.write_bytes(b"{}")
    )
    end = time.monotonic() - events.started
    recorder._snapshot(final=True)
    assert target.read_bytes() == b"{}" and not (tmp_path / ".vfstage").exists()
    return {
        "progress_trace": [],
        "control_trace": [
            {"phase": "worker_started", "elapsed_seconds": start},
            {"phase": "worker_finished", "elapsed_seconds": end},
        ],
        "staging_trace": recorder.trace,
    }


def test_reuse_accepts_observed_private_parent_during_real_sidecar_cleanup(
    observed_sidecar_cleanup,
):
    if os.name == "nt":
        observed = next(
            row
            for row in observed_sidecar_cleanup["staging_trace"]
            if row["root_present"]
        )
        assert observed["root_empty_confirmed"]
        # Windows can report synthesized mode bits for an ACL-protected directory.
        assert _reuse_sidecar_staging(observed_sidecar_cleanup) == (
            observed["root_mode"] == 0o700
        )
        return
    assert _reuse_sidecar_staging(observed_sidecar_cleanup)


@pytest.mark.parametrize(
    "change",
    [
        {"root_empty_confirmed": False},
        {"root_mode": 0o755},
        {"entries": [{"path": "foreign.mp4", "kind": "file", "size_bytes": 1}]},
        {"run_directories": ["unknown"]},
        {"final": True},
        {"elapsed_seconds": -1},
    ],
)
def test_reuse_rejects_unverified_or_unowned_empty_parent(
    observed_sidecar_cleanup, change
):
    sample = next(
        row for row in observed_sidecar_cleanup["staging_trace"] if row["root_present"]
    )
    sample.update(change)
    assert not _reuse_sidecar_staging(observed_sidecar_cleanup)


@pytest.mark.parametrize(
    "condition", ["unreadable", "missed_child", "replaced", "retired"]
)
def test_empty_listing_is_bound_to_the_observed_directory(
    tmp_path, monkeypatch, condition
):
    root = tmp_path / ".vfstage"
    root.mkdir(mode=0o700)
    recorder = StagingTraceRecorder(tmp_path, TracingQueue())

    def incomplete_inventory(*_args):
        if condition == "replaced":
            root.rename(tmp_path / "previous")
            root.mkdir(mode=0o700)
        elif condition == "retired":
            root.rmdir()
        return []

    monkeypatch.setattr(Path, "rglob", incomplete_inventory)
    if condition == "unreadable":

        def deny_listing(_path):
            raise PermissionError

        monkeypatch.setattr(os, "scandir", deny_listing)
    elif condition == "missed_child":
        (root / "foreign.mp4").touch()
    recorder._snapshot()
    row = recorder.trace[0]
    assert row["entries"] == [] and not row["root_empty_confirmed"]
    assert row["root_present"] is (condition != "retired")


def test_unreadable_staging_root_is_distinct_from_absence(tmp_path, monkeypatch):
    recorder = StagingTraceRecorder(tmp_path, TracingQueue())

    def deny_stat(_path):
        raise PermissionError

    monkeypatch.setattr(Path, "lstat", deny_stat)
    recorder._snapshot(final=True)
    assert recorder.trace[0]["root_present"] is None


@pytest.mark.parametrize("name", CONTROLS)
def test_altered_duplicate_cannot_qualify(tmp_path, name):
    s, a, folder = materialize(tmp_path)
    directory = folder / name.replace(":", "-")
    directory.mkdir()
    mutate(a, name, directory)
    ref = save(folder / "mutation.json", a)
    s.update(raw_result=ref["path"], raw_result_sha256=ref["sha256"])
    q = interaction_coverage(s)
    assert q["status"] in {"failed", "unproven"}, q
