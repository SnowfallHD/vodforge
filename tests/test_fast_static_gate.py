"""FAST's blocking static checks run on every push and before every release build.

The 0.3.0 release candidate passed every test but failed FAST on formatting and
a scanner warning, because FAST was first run after the draft was signed.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _script():
    spec = importlib.util.spec_from_file_location(
        "fast_static_checks", ROOT / "scripts/fast_static_checks.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_script_runs_every_fast_blocking_command_except_ci_pytest_groups():
    sys.path.insert(0, str(ROOT / "engineering-quality"))
    from quality_harness.release_gate import FAST_REQUIRED_COMMANDS
    from quality_harness.static_analysis import tool_commands

    script = _script()
    names = [name for name, _ in script.selected_commands("python")]
    assert set(names) == set(FAST_REQUIRED_COMMANDS) - set(script.PYTEST_GROUPS)
    # Exactly FAST's own invocations, not a separately maintained copy.
    fast = {name: cmd for name, cmd, _ in tool_commands("python")}
    assert fast["public_content"] == [
        "python",
        "scripts/check_public_content.py",
        "--commit",
        "HEAD",
    ]
    for name, command in script.selected_commands("python"):
        assert command == fast[name]


def _workflow(name):
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text())


def _runs_script(job):
    return any(
        "scripts/fast_static_checks.py" in str(step.get("run", ""))
        for step in job["steps"]
    )


def test_tests_workflow_runs_fast_static_checks_on_every_push():
    jobs = _workflow("tests.yml")["jobs"]
    assert _runs_script(jobs["fast-static"])
    commands = [step.get("run") for step in jobs["fast-static"]["steps"]]
    assert "./engineering-quality/run release-preflight --source-only" in commands
    steps = jobs["fast-static"]["steps"]
    assert steps[0]["with"]["fetch-depth"] == 0
    step = steps[
        commands.index("./engineering-quality/run release-preflight --source-only")
    ]
    assert step["env"]["VODFORGE_PUBLIC_BASE"] == (
        "${{ github.event.pull_request.base.sha || github.event.before }}"
    )
    assert "if" not in jobs["fast-static"]


def test_release_builds_wait_for_fast_static_checks():
    jobs = _workflow("release.yml")["jobs"]
    assert _runs_script(jobs["fast-static"])
    assert any(
        step.get("run") == "python -m pytest -q engineering-quality/tests"
        for step in jobs["fast-static"]["steps"]
    )
    assert jobs["macos-universal"]["needs"] == "fast-static"
    assert set(jobs["windows"]["needs"]) == {"fast-static", "macos-universal"}
    for name in ("windows", "macos-universal"):
        guard = jobs[name]["if"]
        assert "!cancelled()" in guard
        assert (
            "!inputs.artifacts_only && needs.fast-static.result == 'success'" in guard
        )
    assert (
        jobs["macos"]["if"] == "${{ inputs.artifacts_only && !inputs.qa_windows_only }}"
    )
    assert jobs["fast-static"]["if"] == "${{ !inputs.artifacts_only }}"
    steps = jobs["fast-static"]["steps"]
    index = next(
        i
        for i, step in enumerate(steps)
        if step.get("run") == "./engineering-quality/run release-preflight"
    )
    assert steps[index]["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert index < next(
        i for i, step in enumerate(steps) if "pytest" in step.get("run", "")
    )
    assert jobs["fast-static"]["permissions"] == {
        "actions": "read",
        "checks": "read",
        "contents": "read",
    }


def test_ci_static_checks_match_the_signing_mac():
    # FAST runs on the signing Mac. On Linux, mypy reads platform branches
    # differently, and a newer ruff adds rules: either made CI disagree with FAST.
    for name in ("tests.yml", "release.yml"):
        assert _workflow(name)["jobs"]["fast-static"]["runs-on"] == "macos-latest"
    pins = {}
    for line in (
        (ROOT / "engineering-quality/requirements.txt").read_text().splitlines()
    ):
        requirement = line.split(";")[0].split("#")[0]
        if "==" in requirement:
            name, version = requirement.split("==")
            pins[name.strip().lower()] = version.strip()
    for tool in ("ruff", "mypy", "bandit", "vulture", "pip-audit"):
        assert tool in pins, f"{tool} must be pinned to an exact version"


def test_mac_ci_uses_both_native_architectures_and_verifies_intel_archive():
    jobs = _workflow("tests.yml")["jobs"]
    assert jobs["macos311"]["runs-on"] == "macos-15-intel"
    assert jobs["macos313"]["runs-on"] == "macos-latest"
    for key in ("macos311", "macos313"):
        steps = jobs[key]["steps"]
        apple, cache, intel = [s for s in steps if "runner.arch" in s.get("if", "")]
        assert apple["if"] == "runner.os == 'macOS' && runner.arch == 'ARM64'"
        assert (
            cache["if"] == intel["if"] == "runner.os == 'macOS' && runner.arch == 'X64'"
        )
        assert "extract_intel_helpers.py" in cache["with"]["key"]
        assert intel["run"] == "bash engineering-quality/runners/intel_test_tools.sh"
    qa = _workflow("release.yml")["jobs"]["macos"]["steps"]
    assert any(s.get("run") == intel["run"] + " --with-deno" for s in qa)
    assert all(
        s.get("if") == "runner.arch == 'ARM64'"
        for s in qa
        if "brew install" in s.get("run", "")
    )


def test_intel_media_cache_is_verified_before_use(tmp_path):
    import os
    import subprocess

    if sys.platform == "win32":
        import pytest

        pytest.skip("macOS CI helper requires Bash")
    export = tmp_path / "exported-path"
    (tmp_path / "ffmpeg-source.zip").write_bytes(b"corrupt cached input")
    proc = subprocess.run(
        ["bash", "engineering-quality/runners/intel_test_tools.sh"],
        check=False,
        env={**os.environ, "RUNNER_TEMP": str(tmp_path), "GITHUB_PATH": str(export)},
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "not the pinned archive" in proc.stderr
    assert not export.exists()


def test_packaging_runs_all_selections_even_after_failure(monkeypatch, capsys):
    path = ROOT / "engineering-quality/runners/ci_tests.py"
    spec = importlib.util.spec_from_file_location("ci_tests", path)
    assert spec and spec.loader
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    seen = []

    def execute(command, *, env, stdout, **kwargs):
        assert command[:2] == [sys.executable, str(path)]
        assert kwargs["cwd"] == ROOT
        assert Path(env["TMPDIR"]).is_dir()
        seen.append((tuple(command[2:]), env["TMPDIR"]))
        stdout.write(b"selection ran\n")
        return runner.subprocess.CompletedProcess(command, int(command[-1] == "qt-2"))

    monkeypatch.setattr(runner.subprocess, "run", execute)
    assert runner.run_all() == 1
    assert sorted(args for args, _ in seen) == sorted(
        [
            ("core",),
            ("scene",),
            ("updater",),
            *(("qt", "--shard", group) for group in runner.QT_SHARDS),
        ]
    )
    assert len({tmp for _, tmp in seen}) == len(seen)
    captured = capsys.readouterr()
    assert captured.out.count("selection ran") == len(seen)
    assert "Failed groups qt-2" in captured.err


def test_ci_groups_collect_each_test_module_once():
    from collections import Counter

    path = ROOT / "engineering-quality/runners/ci_tests.py"
    spec = importlib.util.spec_from_file_location("ci_tests", path)
    assert spec and spec.loader
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    jobs = _workflow("tests.yml")["jobs"]
    for system in ("ubuntu", "windows", "macos"):
        for version in ("311", "313"):
            key = system + version
            job = jobs[key]
            groups = (
                ["all"]
                if key == "macos313"
                else ["core-scene-updater", *runner.QT_SHARDS]
            )
            assert job["strategy"] == {
                "fail-fast": False,
                "matrix": {"group": groups},
            }
            gate = jobs["check-" + key]
            assert gate["needs"] == key and gate["if"] == "always()"
            assert (
                gate["steps"][0]["run"]
                == """test "${{ join(needs.*.result, ',') }}" = success"""
            )
            steps = [
                (step["if"], step["run"].split("ci_tests.py ")[1])
                for step in job["steps"]
                if "engineering-quality/runners/ci_tests.py" in step.get("run", "")
            ]
            assert steps == [
                ("matrix.group == 'all'", "all"),
                ("matrix.group == 'core-scene-updater'", "core"),
                (
                    "startsWith(matrix.group, 'qt-')",
                    "qt --shard ${{ matrix.group }}",
                ),
                ("matrix.group == 'core-scene-updater'", "scene"),
                ("matrix.group == 'core-scene-updater'", "updater"),
            ]
    commands = ["core", "qt", "scene", "updater"]
    all_modules = {
        module.relative_to(ROOT).as_posix()
        for suite in runner.SUITES
        for pattern in ("test_*.py", "*_test.py")
        for module in (ROOT / suite).rglob(pattern)
    }
    core = runner.selectors("core")
    assert [item for item in core if not item.startswith("--")] == list(runner.SUITES)
    excluded = {
        item.removeprefix("--ignore=") for item in core if item.startswith("--ignore=")
    }
    groups = [runner.selectors(name) for name in commands if name != "core"]
    selected = Counter(item for group in groups for item in group)
    assert set(selected) == excluded <= all_modules
    assert all(count == 1 for count in selected.values())
    assert set(runner.selectors("scene")) == {"tests/test_qt_scene_port.py"}
    timings = json.loads(path.with_name("qt_module_seconds.json").read_text())
    qt = runner.selectors("qt")
    for weights in (timings, {}):
        shards = runner.qt_shards(qt, weights)
        assert set(shards) == set(runner.QT_SHARDS)
        assert all(shards.values())
        assert Counter(item for shard in shards.values() for item in shard) == Counter(
            qt
        )
        assert all(shard == sorted(shard) for shard in shards.values())
    # Stale timings cannot add removed modules or omit new ones.
    sample = runner.qt_shards(["a", "b", "c", "d", "e"], {"a": 100, "gone": 900})
    assert sample["qt-1"] == ["a"]
    assert sorted(item for shard in sample.values() for item in shard) == list("abcde")
