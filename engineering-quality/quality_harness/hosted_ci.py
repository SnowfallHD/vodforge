"""Read the effective push checks for the exact desktop release candidate."""

from __future__ import annotations

import json
import re
import subprocess  # nosec B404
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from yt_downloader.updates import GITHUB_REPOSITORY

WORKFLOW = ".github/workflows/tests.yml"


def required_jobs(workflow: bytes) -> set[str]:
    jobs = yaml.safe_load(workflow)["jobs"]
    if "test" not in jobs:
        return _split_jobs(jobs)
    # Historical candidates used one matrix job per OS and Python version.
    matrix = jobs["test"]["strategy"]["matrix"]
    if set(matrix) != {"os", "python-version"} or "name" in jobs["test"]:
        raise ValueError("The Tests matrix changed. Review its required job names.")
    names = {
        f"test ({system}, {version})"
        for system in matrix["os"]
        for version in matrix["python-version"]
    }
    if not names or "fast-static" not in jobs:
        raise ValueError("The Tests workflow has no complete release matrix.")
    return names | {job.get("name", key) for key, job in jobs.items() if key != "test"}


def _split_jobs(jobs: dict[str, Any]) -> set[str]:
    """Require both the protected summaries and every underlying check."""
    names = {"fast-static"}
    split = ["core-scene-updater", "qt-1", "qt-2", "qt-3", "qt-4"]
    if "fast-static" not in jobs:
        raise ValueError("Missing static checks")
    for system in ("ubuntu", "windows", "macos"):
        for version in ("3.11", "3.13"):
            key = system + version.replace(".", "")
            job = jobs[key]
            gate = jobs[f"check-{key}"]
            label = f"test ({system}-latest, {version})"
            # Earlier releases ran both Python versions on Apple silicon.
            runners = {f"{system}-latest"}
            if key == "macos311":
                runners.add("macos-15-intel")
            # Read the workflow from the candidate. Older Apple silicon runs
            # still require all five distinct job results.
            matrix = job["strategy"]["matrix"]
            groups = split
            if key == "macos313" and matrix == {"group": ["all"]}:
                steps = [
                    step
                    for step in job["steps"]
                    if step.get("run")
                    == "python engineering-quality/runners/ci_tests.py all"
                ]
                if (
                    len(steps) != 1
                    or steps[0].get("if") != "matrix.group == 'all'"
                    or steps[0].get("continue-on-error")
                    or job.get("continue-on-error")
                ):
                    raise ValueError(
                        "The Apple silicon job must require every test group."
                    )
                groups = ["all"]
            if (
                job["runs-on"] not in runners
                or job["env"]["PYTHON_VERSION"] != version
                or matrix != {"group": groups}
                or "name" in job
                or gate["name"] != label
                or gate["needs"] != key
            ):
                raise ValueError("Review the required split test matrix.")
            names.add(label)
            names.update(f"{key} ({group})" for group in groups)
    return names


def _github(path: str) -> dict[str, Any]:
    # The command always reads an API path in the configured repository.
    run = subprocess.run(  # nosec B603 B607
        ["gh", "api", f"repos/{GITHUB_REPOSITORY}/{path}"],
        capture_output=True,
        timeout=45,
        check=True,
    )
    return json.loads(run.stdout)


def push_check(
    commit: str, expected: set[str], fetch: Callable[[str], dict[str, Any]] = _github
) -> dict[str, Any]:
    check: dict[str, Any] = {
        "id": "hosted_ci.desktop_push",
        "label": "Desktop push CI",
        "required": True,
        "status": "unproven",
        "evidence": [],
        "metrics": {"commit": commit, "runs": []},
    }
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or not expected:
        raise ValueError("An exact desktop revision and its test matrix are required.")
    listing = fetch(
        f"actions/workflows/tests.yml/runs?head_sha={commit}&event=push&branch=main&per_page=100"
    )
    runs = listing["workflow_runs"]
    if not runs or len(runs) != listing["total_count"]:
        check["evidence"].append(
            "A complete push-run listing for the candidate is unavailable."
        )
        return check
    for run in runs:
        url = f"https://github.com/{GITHUB_REPOSITORY}/actions/runs/{int(run['id'])}"
        if not (
            run["head_sha"] == commit
            and run["head_branch"] == "main"
            and run["event"] == "push"
            and run["path"] == WORKFLOW
            and run["head_repository"]["full_name"] == GITHUB_REPOSITORY
            and run["html_url"] == url
        ):
            raise ValueError(
                "GitHub returned a different workflow, trigger, repository or revision."
            )
        suite = int(run["check_suite_id"])
        result = fetch(f"check-suites/{suite}/check-runs?filter=latest&per_page=100")
        jobs = result["check_runs"]
        if len(jobs) != result["total_count"] or len({j["name"] for j in jobs}) != len(
            jobs
        ):
            raise ValueError(
                "The push check-suite response is incomplete or ambiguous."
            )
        if any(
            j["head_sha"] != commit
            or j["check_suite"]["id"] != suite
            or j["app"]["slug"] != "github-actions"
            or j["details_url"] != f"{url}/job/{int(j['id'])}"
            for j in jobs
        ):
            raise ValueError("A test job has a different source or workflow owner.")
        states = {
            j["name"]: j["conclusion"] if j["status"] == "completed" else j["status"]
            for j in jobs
        }
        missing = sorted(expected - states.keys())
        unsuccessful = [name for name, state in states.items() if state != "success"]
        check["metrics"]["runs"].append(
            {
                "url": url,
                "attempt": run["run_attempt"],
                "conclusion": run["conclusion"],
                "jobs": states,
                "missing_jobs": missing,
            }
        )
        if (
            run["status"] != "completed"
            or run["conclusion"] != "success"
            or missing
            or unsuccessful
        ):
            check["evidence"].append(
                f"{url} ({run['status']}, {run['conclusion'] or 'pending'}), pending or unsuccessful jobs {sorted(missing + unsuccessful)}"
            )
            if (
                run["status"] == "completed"
                and run["conclusion"] != "success"
                or any(
                    j["status"] == "completed" and j["conclusion"] != "success"
                    for j in jobs
                )
            ):
                check["status"] = "failed"
    if not check["evidence"]:
        check["status"] = "passed"
        check["evidence"] = [r["url"] for r in check["metrics"]["runs"]]
    return check


def observed_push(root: Path, commit: str) -> dict[str, Any]:
    try:
        if not re.fullmatch(r"[a-f0-9]{40}", commit):
            raise ValueError("Invalid desktop commit")
        workflow = subprocess.check_output(  # nosec B603 B607
            ["git", "show", f"{commit}:{WORKFLOW}"],
            cwd=root,
            stderr=subprocess.PIPE,
            timeout=15,
        )
        return push_check(commit, required_jobs(workflow))
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
        yaml.YAMLError,
    ) as error:
        return {
            "id": "hosted_ci.desktop_push",
            "label": "Desktop push CI",
            "required": True,
            "status": "unproven",
            "evidence": [
                f"Could not verify the candidate's push jobs ({type(error).__name__})."
            ],
            "metrics": {"commit": commit},
        }
