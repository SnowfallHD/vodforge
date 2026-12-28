"""Exercise the release suite's progress and absolute time limits without waiting on a real hang."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from quality_harness import static_analysis as static


@pytest.mark.parametrize(
    ("progress", "finish", "expected", "stop"),
    [
        (False, None, "no progress", 30),
        (True, None, "group limit", 67),
        (True, 48, "", 60),
    ],
)
def test_group_limits(tmp_path, monkeypatch, progress, finish, expected, stop):
    out = tmp_path / "group.stdout.txt"
    out.touch()
    elapsed = 0

    class Command:
        killed = False

        def poll(self):
            return 0 if finish is not None and elapsed >= finish else None

        def kill(self):
            self.killed = True

        def wait(self, timeout=None):
            nonlocal elapsed
            if self.killed:
                return -1
            elapsed += timeout
            if self.poll() == 0:
                return 0
            if progress:
                with out.open("ab") as log:
                    log.write(b".")
            raise subprocess.TimeoutExpired("pytest", timeout)

    process = Command()
    monkeypatch.setattr(static, "time", SimpleNamespace(monotonic=lambda: elapsed))
    reason = static._wait_for_pytest(process, out, 67, idle=30)
    assert expected in reason if expected else reason == ""
    assert process.killed == bool(expected)
    assert elapsed == stop


@pytest.mark.parametrize("code", [0, 1])
def test_suite_logs_match_the_child_output(tmp_path: Path, code: int):
    out, err = tmp_path / "out.txt", tmp_path / "error.txt"
    command = [
        sys.executable,
        "-c",
        f"import sys; print('case output'); print('details',file=sys.stderr); sys.exit({code})",
    ]
    result = static._run_pytest(command, tmp_path, os.environ.copy(), 30, out, err)
    assert result.returncode == code and not result.timed_out
    assert result.stdout.strip() == "case output"
    assert result.stderr.strip() == "details"
    assert out.read_bytes() == result.stdout.encode()
    assert err.read_bytes() == result.stderr.encode()
