from __future__ import annotations

import json
import os
import shutil
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from .security import _bind_component
from .transaction_observation import file_observation
from .util import run_command, sha256_file

MUTATION_CONTRACT = "bounded-private-source-mutants-v2"
MUTATION_CATALOG = json.loads(
    Path(__file__).with_name("mutation_catalog.json").read_text(encoding="utf-8")
)


def mutation_target(source: str, target: dict) -> tuple[int, str, str]:
    """Count literal matches across line endings and preserve the matched spelling."""
    old, new = target["old"], target["new"]
    count = source.count(old)
    if "\n" in old:
        windows_old = old.replace("\n", "\r\n")
        windows_count = source.count(windows_old)
        if windows_count:
            return count + windows_count, windows_old, new.replace("\n", "\r\n")
    return count, old, new


def _workspace(repo_root: Path, destination: Path) -> Path:
    # Copy bytes and permissions without aging new evidence to the source
    # checkout's timestamps. Temporary-file cleanup can otherwise remove it.
    shutil.copytree(
        repo_root / "yt_downloader",
        destination / "yt_downloader",
        copy_function=shutil.copy,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    tests = destination / "tests"
    tests.mkdir(parents=True)
    for name in (
        "__init__.py",
        "history_fixtures.py",
        "test_history.py",
        "test_history_pending.py",
        "test_archive_relink.py",
    ):
        shutil.copy(repo_root / "tests" / name, tests / name)
    return destination


def mutation_detected(result: Any, report: Path) -> bool:
    """A collection/import error, timeout or unavailable runner is not a kill."""
    if result.returncode != 1 or result.timed_out or result.unavailable:
        return False
    try:
        cases = ET.parse(report).getroot().findall(".//testcase")
    except (OSError, ET.ParseError):
        return False
    return (
        bool(cases)
        and any(case.find("failure") is not None for case in cases)
        and not any(
            case.find("error") is not None or case.find("skipped") is not None
            for case in cases
        )
    )


def run_bounded_mutation_campaign(
    repo_root: Path, case_dir: Path
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run explicit, reviewable mutants in disposable copies of real production code."""
    case_dir.mkdir(parents=True, exist_ok=True)
    python = sys.executable
    environment = os.environ.copy()
    try:
        original_environment = json.loads(
            environment.get("VODFORGE_QUALITY_ORIGINAL_ENV", "{}")
        )
    except json.JSONDecodeError:
        original_environment = {}
    for key in ("HOME", "XDG_DATA_HOME", "LOCALAPPDATA", "TMPDIR", "TMP", "TEMP"):
        original_value = original_environment.get(key)
        if original_value is None:
            environment.pop(key, None)
        else:
            environment[key] = str(original_value)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [
        python,
        "-m",
        "pytest",
        "-q",
        "tests/test_history.py",
        "tests/test_history_pending.py",
        "--junitxml=mutation.xml",
    ]
    started = time.monotonic()

    def source_inventory(path):
        return {
            p.relative_to(path).as_posix(): sha256_file(p)
            for p in sorted((path / "yt_downloader").rglob("*.py"))
        }

    production_before = source_inventory(repo_root)
    baseline_root = _workspace(repo_root, case_dir / "baseline")
    trace = [
        {
            "phase": "before_baseline",
            "elapsed_seconds": time.monotonic() - started,
            "source": production_before,
            "copied_source": source_inventory(baseline_root),
            "report": file_observation(baseline_root / "mutation.xml"),
        }
    ]
    observations = []
    baseline = run_command(command, cwd=baseline_root, timeout=180, env=environment)
    (case_dir / "baseline.stdout.txt").write_text(baseline.stdout, encoding="utf-8")
    (case_dir / "baseline.stderr.txt").write_text(baseline.stderr, encoding="utf-8")

    trace.append(
        {
            "phase": "baseline_returned",
            "elapsed_seconds": time.monotonic() - started,
            "result": baseline.as_dict(),
            "report": file_observation(baseline_root / "mutation.xml"),
            "copied_source": source_inventory(baseline_root),
        }
    )
    mutant_results: list[dict[str, Any]] = []
    for target in MUTATION_CATALOG["mutants"]:
        mutant_id, source_file = target["id"], target["file"]
        mutant_root = _workspace(repo_root, case_dir / mutant_id)
        source_path = mutant_root / "yt_downloader" / source_file
        source = source_path.read_bytes().decode("utf-8")
        replacement_count, original, replacement = mutation_target(source, target)
        entered = time.monotonic() - started
        source_before = source_inventory(mutant_root)
        if replacement_count == 1:
            source_path.write_bytes(
                source.replace(original, replacement, 1).encode("utf-8")
            )
            command_result = run_command(
                command, cwd=mutant_root, timeout=180, env=environment
            )
        else:
            command_result = None
        stdout = command_result.stdout if command_result else ""
        stderr = (
            command_result.stderr
            if command_result
            else f"expected mutation target count 1, observed {replacement_count}"
        )
        (case_dir / f"{mutant_id}.stdout.txt").write_text(stdout, encoding="utf-8")
        (case_dir / f"{mutant_id}.stderr.txt").write_text(stderr, encoding="utf-8")
        observations.append(
            {
                "id": mutant_id,
                "file": source_file,
                "old": original,
                "new": replacement,
                "entered_seconds": entered,
                "returned_seconds": time.monotonic() - started,
                "replacement_count": replacement_count,
                "source_before": source_before,
                "source_after": source_inventory(mutant_root),
                "source_file": file_observation(source_path),
                "report": file_observation(mutant_root / "mutation.xml"),
                "result": command_result.as_dict() if command_result else None,
            }
        )
        killed = bool(
            command_result
            and mutation_detected(command_result, mutant_root / "mutation.xml")
        )
        mutant_results.append(
            {
                "id": mutant_id,
                "target_replacement_count": replacement_count,
                "killed": killed,
                "returncode": command_result.returncode if command_result else None,
                "timed_out": command_result.timed_out if command_result else False,
                "duration_seconds": command_result.duration_seconds
                if command_result
                else 0.0,
                "output_excerpt": (stdout or stderr)[-800:],
            }
        )

    baseline_passed = baseline.returncode == 0
    killed_count = sum(1 for item in mutant_results if item["killed"])
    total = len(mutant_results)
    passed = baseline_passed and killed_count == total
    scenario = {
        "id": "unit_static.bounded_mutation_history",
        "evidence_tier": "unit_static",
        "category": "test quality",
        "status": "passed" if passed else "failed",
        "duration_seconds": round(time.monotonic() - started, 4),
        "metrics": {
            "baseline_returncode": baseline.returncode,
            "mutants_total": total,
            "mutants_killed": killed_count,
            "mutation_score_percent": round(killed_count / total * 100, 2)
            if total
            else None,
            "mutants": mutant_results,
        },
        "evidence": [
            f"Unmodified copied history tests return code: {baseline.returncode}",
            f"Bounded explicit mutants killed: {killed_count}/{total}",
            *[
                f"{item['id']}: {'killed' if item['killed'] else 'survived/invalid'} (rc={item['returncode']})"
                for item in mutant_results
            ],
            "This score covers bounded history/privacy/restart-recovery/diagnostic regressions and is not a repository-wide mutation score.",
        ],
        "artifacts": [str(case_dir)],
        "error": None,
    }
    findings = []
    if not passed:
        findings.append(
            {
                "id": "TEST-MUTATION-HISTORY-001",
                "title": "Existing history tests did not kill every bounded high-value mutant",
                "classification": "maintainability risk",
                "severity": "medium",
                "area": "History production owner and regression tests",
                "reproduction": [
                    "Run ./engineering-quality/run normal --scenario unit_static.bounded_mutation_history.",
                    "Inspect each disposable mutant result under the scenario artifact directory.",
                ],
                "evidence": scenario["evidence"],
                "suggested_fix": "Add a focused assertion for each surviving behavior, then rerun the same bounded mutant set before widening the campaign.",
                "scenario_id": scenario["id"],
            }
        )
    trace.append(
        {
            "phase": "campaign_reobserved",
            "elapsed_seconds": time.monotonic() - started,
            "production_source": source_inventory(repo_root),
            "baseline_source": source_inventory(baseline_root),
        }
    )
    _bind_component(
        scenario,
        case_dir,
        {
            "scenario_id": scenario["id"],
            "contract": MUTATION_CONTRACT,
            "scope": "seven explicit private-copy history mutations; not repository-wide quality",
            "trace": trace,
            "mutants": observations,
            "baseline_sources": {
                name: file_observation(baseline_root / "yt_downloader" / name)
                for name in ("history.py",)
            },
        },
    )
    return scenario, findings
