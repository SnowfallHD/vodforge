"""Run one CI test group in its own process from the repository root."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QT_SHARDS = ("qt-1", "qt-2", "qt-3", "qt-4")
SUITES = ("tests", "engineering-quality/tests", "fine-tuning/tests")
SCENE = "tests/test_qt_scene_port.py"
# These modules also create Qt objects and share the renderer's process.
RENDERER_TESTS = (
    "tests/test_automatic_updates.py",
    "tests/test_library_shutdown_pending.py",
    "tests/test_resource_recovery_issues.py",
    "tests/test_run_completion_sidecar_identity.py",
    "tests/test_run_deck_terminal_order.py",
    "tests/test_workflow_coverage.py",
)
UPDATER_TESTS = (
    "engineering-quality/tests/test_update_handoff_runtime.py",
    "engineering-quality/tests/test_windows_update_visibility.py",
    "engineering-quality/tests/test_windows_update_diagnostics.py",
)


def selectors(group: str) -> list[str]:
    qt = sorted(
        {
            path.relative_to(ROOT).as_posix()
            for suite in SUITES
            for path in (ROOT / suite).glob("test_qt_*.py")
        }
        | set(RENDERER_TESTS)
    )
    if group == "qt":
        return [path for path in qt if path != SCENE]
    if group == "scene":
        return [SCENE]
    if group == "updater":
        return list(UPDATER_TESTS)
    if group == "core":
        return [*SUITES, *(f"--ignore={path}" for path in (*qt, *UPDATER_TESTS))]
    raise ValueError(f"Unknown CI test group {group!r}")


def qt_shards(modules: list[str], seconds: dict[str, int]) -> dict[str, list[str]]:
    """Balance whole modules by elapsed time, retaining collection order per job."""
    loads = dict.fromkeys(QT_SHARDS, 0)
    owners = {}
    # Timings affect placement only. New modules participate immediately.
    for path in sorted(modules, key=lambda name: (-seconds.get(name, 10), name)):
        shard = min(loads, key=loads.__getitem__)
        owners[path] = shard
        loads[shard] += seconds.get(path, 10)
    return {key: [path for path in modules if owners[path] == key] for key in loads}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=("core", "qt", "scene", "updater"))
    parser.add_argument("--collect-only", action="store_true")
    parser.add_argument("--shard", choices=QT_SHARDS)
    args = parser.parse_args()
    import pytest

    os.chdir(ROOT)
    options = [
        "-v" if args.group == "qt" and not args.collect_only else "-q",
        "--tb=short",
    ]
    if args.collect_only:
        options.append("--collect-only")
    selected = selectors(args.group)
    if args.shard:
        if args.group != "qt":
            parser.error("--shard applies only to qt")
        timings = Path(__file__).with_name("qt_module_seconds.json")
        selected = qt_shards(selected, json.loads(timings.read_text()))[args.shard]
        if not selected:
            parser.error("Empty Qt shard")
    sys.exit(pytest.main([*options, *selected]))
