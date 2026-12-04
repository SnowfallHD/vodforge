"""Real OS children must settle across repeated work and abandoned-run recovery."""

from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
import time
import weakref
from pathlib import Path
from unittest.mock import patch

import psutil
import pytest

from yt_downloader import download_service as app_module
from yt_downloader.process_lifecycle import process_command
from yt_downloader.run_state import RunRecoveryOwner


def _handles(process: psutil.Process) -> int:
    return process.num_handles() if sys.platform == "win32" else process.num_fds()


def _identity(pid: int) -> tuple[int, float | None]:
    """A child's PID with its start time, read while it can still be read."""
    try:
        return pid, psutil.Process(pid).create_time()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return pid, None


def _still_running(identity: tuple[int, float | None]) -> bool:
    """Whether this exact child, not a later process given its PID, is alive.

    Windows reuses PIDs quickly, so a bare PID check can match an unrelated
    process started after the child was reaped.
    """
    pid, started = identity
    try:
        process = psutil.Process(pid)
        if started is not None and process.create_time() != started:
            return False
        return process.status() != psutil.STATUS_ZOMBIE
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


@pytest.mark.parametrize("outcome", ["complete", "cancel", "timeout"])
def test_repeated_capture_reaps_children_and_releases_resources(
    tmp_path: Path, outcome: str
) -> None:
    # Measure the process that owns these downloads. Other tests can retain Qt
    # resources or fault their pages into the pytest runner during a collection.
    subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.test_process_cleanup_soak",
            outcome,
            str(tmp_path / "process-cleanup.json"),
        ],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        timeout=60,
    )


def _observe_capture_resources(outcome: str, receipt_path: Path) -> None:
    if outcome not in {"complete", "cancel", "timeout"}:
        raise ValueError("Unknown capture outcome")
    original = subprocess.Popen
    children: list[tuple[int, float | None]] = []
    references: list[weakref.ReferenceType] = []

    def observed(*args, **kwargs):
        child = original(*args, **kwargs)
        children.append(_identity(child.pid))
        references.append(weakref.ref(child))
        return child

    parent = psutil.Process()
    gc.collect()
    before_handles = _handles(parent)
    before_rss = parent.memory_info().rss
    samples = []
    with patch.object(app_module.subprocess, "Popen", observed):
        for _cycle in range(12):
            command = [
                sys.executable,
                "-c",
                "print('done')"
                if outcome == "complete"
                else "import time; time.sleep(30)",
            ]

            def cancelled():
                raise RuntimeError("synthetic cancellation")

            if outcome == "complete":
                assert (
                    app_module.run_cancellable_process_capture(
                        command, timeout_seconds=10, check=True
                    ).stdout.strip()
                    == "done"
                )
            else:
                expected = (
                    RuntimeError if outcome == "cancel" else subprocess.TimeoutExpired
                )
                with pytest.raises(expected):
                    app_module.run_cancellable_process_capture(
                        command,
                        timeout_seconds=0.03 if outcome == "timeout" else 10,
                        control_check=cancelled if outcome == "cancel" else None,
                    )
            assert not any(_still_running(child) for child in children)
            # A Windows pipe reader can release its process reference before its
            # two OS thread handles close. Require both to settle within each cycle.
            deadline = time.monotonic() + 2
            while True:
                gc.collect()
                handles = _handles(parent)
                if (
                    all(ref() is None for ref in references)
                    and handles <= before_handles + 4
                ):
                    break
                assert time.monotonic() < deadline, (
                    f"Child resources did not settle: {handles} handles, started with {before_handles}"
                )
                time.sleep(0.01)
            with app_module._ACTIVE_CHILD_PROCESS_LOCK:
                assert not app_module._ACTIVE_CHILD_PROCESSES
            samples.append({"rss": parent.memory_info().rss, "handles": handles})

    receipt = {
        "outcome": outcome,
        "children_reaped": len(children),
        "before_rss": before_rss,
        "before_handles": before_handles,
        "samples": samples,
    }
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    if destination := os.environ.get("VODFORGE_PROCESS_EVIDENCE_DIR"):
        target = Path(destination)
        target.mkdir(parents=True, exist_ok=True)
        (target / f"capture-{outcome}.json").write_text(
            json.dumps(receipt, indent=2), encoding="utf-8"
        )

    assert len(children) == len(samples) == 12
    assert max(sample["handles"] for sample in samples) <= before_handles + 4
    growth = [(sample["rss"] - before_rss) // 1024 for sample in samples]
    assert samples[-1]["rss"] <= before_rss + 32 * 1024 * 1024, (
        f"RSS growth per cycle (KiB): {growth}"
    )


def test_repeated_actual_abandoned_children_are_stopped_before_staging_cleanup(
    tmp_path: Path,
) -> None:
    checkout = Path(__file__).resolve().parents[1]
    pids = []
    for cycle in range(5):
        root = tmp_path / str(cycle)
        root.mkdir()
        code = """
import os, subprocess, sys
import psutil
from pathlib import Path
from tests.test_run_state import _job
from yt_downloader.run_state import ActiveRunStore
root=Path(sys.argv[1])
job=_job(root)
store=ActiveRunStore(root/'active-run.json')
store.begin(job)
stage=root/'.vfstage'/'deadbeef'
stage.mkdir(parents=True)
(stage/'source.mp4').write_bytes(b'partial fixture')
store.add_staging_dir(job.run_id,stage)
# Framework Python rewrites a venv launcher argv after startup on macOS.
# Use the actual native executable so the recorded identity stays stable.
child=subprocess.Popen([psutil.Process().exe(),'-c','import time; time.sleep(30)',str(stage)],
    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
store.child_started(child.pid,child.args,birth_time=psutil.Process(child.pid).create_time())
os._exit(0)
"""
        subprocess.run(
            [sys.executable, "-c", code, str(root)],
            cwd=checkout,
            check=True,
            timeout=20,
        )
        owner = RunRecoveryOwner(root / "active-run.json")
        store = owner.store
        payload = store.load()
        child_pid = payload["children"][0]["pid"]
        pids.append(child_pid)
        assert process_command(child_pid) is not None
        recovered, waiting = owner.prepare_startup()
        assert len(recovered) == 1 and not waiting
        job = recovered[0]
        owner.attempt_resources(job, store.claim_recovery(job.run_id), lambda: False)
        assert store.recovery_records()[0]["recovery_state"] == "ready"
        assert (
            root / ".vfstage" / "deadbeef" / "source.mp4"
        ).read_bytes() == b"partial fixture"
        assert store.clear(job.run_id, terminal_only=True)
        assert recovered[0].terminal_status == "Paused"
        assert not (root / ".vfstage" / "deadbeef").exists()
        assert all(process_command(pid) is None for pid in pids)

    if destination := os.environ.get("VODFORGE_PROCESS_EVIDENCE_DIR"):
        target = Path(destination)
        target.mkdir(parents=True, exist_ok=True)
        (target / "abandoned-children.json").write_text(
            json.dumps({"cycles": len(pids), "live_children_after": 0}, indent=2),
            encoding="utf-8",
        )


if __name__ == "__main__":
    capture_outcome, output_path = sys.argv[1:]
    _observe_capture_resources(capture_outcome, Path(output_path))
