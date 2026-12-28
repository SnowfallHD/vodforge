from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
import yaml
from quality_harness.hosted_ci import (
    GITHUB_REPOSITORY,
    WORKFLOW,
    push_check,
    required_jobs,
)
from quality_harness.release_preflight import print_preflight, source_review

SHA = "1" * 40
URL = f"https://github.com/{GITHUB_REPOSITORY}/actions/runs/8"


def github_states():
    run = {
        "id": 8,
        "head_sha": SHA,
        "head_branch": "main",
        "event": "push",
        "path": WORKFLOW,
        "head_repository": {"full_name": GITHUB_REPOSITORY},
        "html_url": URL,
        "check_suite_id": 13,
        "run_attempt": 2,
        "status": "completed",
        "conclusion": "success",
    }
    jobs = [
        {
            "name": n,
            "id": i,
            "head_sha": SHA,
            "check_suite": {"id": 13},
            "app": {"slug": "github-actions"},
            "details_url": f"{URL}/job/{i}",
            "status": "completed",
            "conclusion": "success",
        }
        for i, n in enumerate(("fast-static", "Windows"), 20)
    ]
    return run, jobs


def check(run, jobs):
    def get(path):
        if path.startswith("actions/workflows/"):
            assert "event=push&branch=main" in path and f"head_sha={SHA}" in path
            return {"total_count": 1, "workflow_runs": [run]}
        assert "check-suites/13/check-runs?filter=latest" in path
        return {"total_count": len(jobs), "check_runs": jobs}

    return push_check(SHA, {"fast-static", "Windows"}, get)


def test_push_requires_each_matrix_leg_and_uses_current_attempt():
    run, jobs = github_states()
    assert check(run, jobs)["status"] == "passed"
    assert check(run, jobs)["metrics"]["runs"][0]["attempt"] == 2
    bad = deepcopy(jobs)
    bad[1]["conclusion"] = "failure"
    assert check(run, bad)["status"] == "failed"
    assert check(run, jobs[:-1])["status"] == "unproven"
    run["status"] = "in_progress"
    run["conclusion"] = None
    assert check(run, jobs)["status"] == "unproven"
    assert (
        push_check(SHA, {"Windows"}, lambda _: {"total_count": 0, "workflow_runs": []})[
            "status"
        ]
        == "unproven"
    )


@pytest.mark.parametrize(
    ("key", "other"),
    [("event", "workflow_dispatch"), ("head_sha", "2" * 40), ("head_branch", "other")],
)
def test_other_green_runs_cannot_qualify_a_desktop_push(key, other):
    run, jobs = github_states()
    run[key] = other
    with pytest.raises(ValueError, match="different workflow"):
        check(run, jobs)


def test_job_must_belong_to_the_exact_push_and_all_results_are_visible():
    run, jobs = github_states()
    jobs[1]["details_url"] = "https://example.test/jobs/21"
    with pytest.raises(ValueError, match="different source"):
        check(run, jobs)
    jobs[1]["details_url"] = f"{URL}/job/21"
    with pytest.raises(ValueError, match="ambiguous"):
        check(run, [*jobs, jobs[0]])


def test_current_and_historical_pushes_require_their_full_mac_job_sets():
    workflow = (Path(__file__).resolve().parents[2] / WORKFLOW).read_bytes()
    names = required_jobs(workflow)
    split = {
        f"{system}{version} ({group})"
        for system in ("macos", "windows", "ubuntu")
        for version in ("311", "313")
        for group in ("core-scene-updater", "qt-1", "qt-2", "qt-3", "qt-4")
    }
    protected = {"fast-static"} | {
        f"test ({system}-latest, {version})"
        for system in ("macos", "windows", "ubuntu")
        for version in ("3.11", "3.13")
    }
    other = {name for name in split if not name.startswith("macos313 ")}
    assert names == protected | other | {"macos313 (all)"}
    assert len(names) == 33
    earlier = yaml.safe_load(workflow)
    jobs = earlier["jobs"]
    jobs["macos313"]["strategy"] = jobs["macos311"]["strategy"]
    assert required_jobs(yaml.safe_dump(earlier).encode()) == protected | split


@pytest.mark.parametrize("change", ["partial", "ignored", "skipped", "other_platform"])
def test_single_mac_runner_cannot_exclude_tests_or_replace_other_platforms(change):
    workflow = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / WORKFLOW).read_bytes()
    )
    jobs = workflow["jobs"]
    job = jobs["macos313"]
    step = next(s for s in job["steps"] if s.get("run", "").endswith("ci_tests.py all"))
    if change == "partial":
        step["run"] = "python engineering-quality/runners/ci_tests.py core"
    elif change == "ignored":
        step["continue-on-error"] = True
    elif change == "skipped":
        step["if"] = "false"
    else:
        jobs["windows313"]["strategy"] = job["strategy"]
    with pytest.raises(ValueError):
        required_jobs(yaml.safe_dump(workflow).encode())


def test_source_review_distinguishes_receiver_vocabulary_from_the_shipped_controls(
    tmp_path,
):
    pkg = tmp_path / "yt_downloader"
    pkg.mkdir()
    (pkg / "telemetry_features.py").write_text(
        "actions = {'widget': {'removed_button'}}\n"
    )
    (pkg / "controls.qml").write_text(
        'Item { onPressed: controller.record("watch", "opened") }'
    )
    (pkg / "player.py").write_text('def emit():\n    return "playback_operation"\n')
    (pkg / "unrelated.py").write_text('dialog_label = "other"\n')
    candidates = {
        "watch": {"opened", "other"},
        "widget": {"removed_button"},
        "playback_operation": {"volume_applied"},
    }
    report = source_review(tmp_path, candidates)
    assert report["reviewed_qt_rules"] == {"playback_operation": ["volume_applied"]}
    assert report["needs_producer_trace"] == {
        "watch": ["other"],
        "widget": ["removed_button"],
    }
    assert candidates["widget"] == {"removed_button"}
    (pkg / "theme.py").write_text('pair = ("appearance", "transition_shown")\n')
    report = source_review(
        tmp_path, {"appearance": {"transition_shown"}}, manifest={"files": {}}
    )
    assert report["runtime_matches_reviewed_qt_rules"] is False
    assert report["needs_producer_trace"] == {"appearance": ["transition_shown"]}


def test_source_review_reports_only_matching_native_rules_as_reviewed(
    tmp_path, monkeypatch
):
    from quality_harness import release_preflight

    pkg = tmp_path / "yt_downloader"
    pkg.mkdir()
    (pkg / "labels.py").write_text(
        'labels = ("archive", "volume_selected", "activity", "folder_opened")'
    )
    actions = {
        "archive": {"volume_selected", "activity", "folder_opened"},
        "player": {"controls_hidden", "heatmap", "preview"},
    }
    monkeypatch.setattr(release_preflight, "reviewed_qt_runtime", lambda _: True)
    monkeypatch.setattr(
        release_preflight, "reviewed_folder_source", lambda *_, **__: True
    )
    monkeypatch.setattr(
        release_preflight, "reviewed_storage_source", lambda *_, **__: True
    )
    monkeypatch.setattr(
        release_preflight, "reviewed_visual_source", lambda *_, **__: False
    )
    monkeypatch.setattr(
        release_preflight, "reviewed_timeline_source", lambda *_, **__: True
    )
    report = source_review(tmp_path, actions, manifest={"files": {}})
    assert report["reviewed_qt_rules"] == {
        "archive": ["volume_selected"],
        "player": ["heatmap", "preview"],
    }
    assert report["needs_producer_trace"] == {
        "archive": ["activity"],
        "player": ["controls_hidden"],
    }
    monkeypatch.setattr(
        release_preflight, "reviewed_storage_source", lambda *_, **__: False
    )
    report = source_review(tmp_path, actions, manifest={"files": {}})
    assert report["reviewed_qt_rules"] == {"player": ["heatmap", "preview"]}
    assert report["needs_producer_trace"]["archive"] == ["activity", "volume_selected"]


def test_preflight_shows_worktree_review_and_push_outcome_separately(
    tmp_path, monkeypatch, capsys
):
    from quality_harness import release_preflight as module

    summary = tmp_path / "summary.md"
    monkeypatch.setattr(module, "public_content_passed", lambda *_: True)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(
        module.subprocess,
        "check_output",
        lambda cmd, **_: SHA if "rev-parse" in cmd else b" M yt_downloader/controls.py",
    )
    monkeypatch.setattr(module, "source_manifest", lambda _: {"files": {}})
    monkeypatch.setattr(
        module, "source_suite_review", lambda _: {"domains": 1, "differences": {}}
    )
    mutations = {"targets": 1, "differences": {}}
    monkeypatch.setattr(module, "source_mutation_review", lambda _: mutations)
    review = {
        "needs_producer_trace": {"watch": ["opened"]},
        "native_source_rules": {"Library folder handoff": True},
    }
    monkeypatch.setattr(
        module,
        "source_review",
        lambda _, **kwargs: review,
    )
    monkeypatch.setattr(module, "observed_push", lambda *_: {"status": "failed"})
    assert print_preflight(tmp_path, source_only=True) == 0
    assert "hosted_ci" not in json.loads(capsys.readouterr().out)
    assert print_preflight(tmp_path, source_only=False) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["source_commit"] == SHA and report["desktop_source_has_local_edits"]
    summary_text = summary.read_text(encoding="utf-8")
    assert "Push CI **failed**" in summary_text
    assert "`watch` — opened" in summary_text
    mutations["differences"]["identity"] = {"file": "history.py", "matches": 0}
    assert print_preflight(tmp_path, source_only=True) == 1
    assert "matched 0 locations" in summary.read_text(encoding="utf-8")
    mutations["differences"].clear()
    review["native_source_rules"]["Library folder handoff"] = False
    assert print_preflight(tmp_path, source_only=True) == 1
    assert (
        "Review the source used by the signed Library folder handoff check"
        in summary.read_text(encoding="utf-8")
    )
    review["native_source_rules"]["Library folder handoff"] = True
    monkeypatch.setattr(
        module,
        "source_suite_review",
        lambda _: {
            "domains": 1,
            "differences": {"history": {"missing": ["case"], "unexpected": []}},
        },
    )
    assert print_preflight(tmp_path, source_only=True) == 1


def test_preflight_counts_missing_and_ambiguous_mutation_targets(tmp_path, monkeypatch):
    from quality_harness import release_preflight as module

    pkg = tmp_path / "yt_downloader"
    pkg.mkdir()
    source = pkg / "history.py"
    target = {"id": "identity", "file": source.name, "old": "a\nb", "new": "a\nc"}
    monkeypatch.setattr(module, "MUTATION_CATALOG", {"mutants": [target]})
    for content, matches in (
        (None, 0),
        (b"other", 0),
        (b"a\r\nb", 1),
        (b"a\nb\na\r\nb", 2),
    ):
        if content is not None:
            source.write_bytes(content)
        differences = (
            {}
            if matches == 1
            else {"identity": {"file": source.name, "matches": matches}}
        )
        assert module.source_mutation_review(tmp_path) == {
            "targets": 1,
            "differences": differences,
        }


def test_preflight_reports_the_domain_and_changed_cases_in_a_real_collection(
    tmp_path, monkeypatch
):
    from quality_harness import release_preflight as module

    tests = tmp_path / "tests"
    tests.mkdir()
    path = "tests/test_history.py"
    (tmp_path / path).write_text(
        "import pytest\n@pytest.mark.parametrize('allowed',[True,False])\n"
        "def test_save(allowed): pass\ndef test_added(): pass\n"
        "class TestHistory:\n    def test_open(self): pass\n"
    )
    saved = [f"{path}::test_save[True]", f"{path}::test_save[False]"]
    opened = f"{path}::TestHistory::test_open"
    monkeypatch.setattr(
        module,
        "CURRENT_CATALOG",
        {
            "all_history": {
                "selectors": [path],
                "executed_nodeids": [*saved, opened, f"{path}::test_retired"],
            },
            "consent_only": {
                "selectors": [f"{path}::test_save"],
                "executed_nodeids": saved,
            },
            "history_class": {
                "selectors": [f"{path}::TestHistory"],
                "executed_nodeids": [opened],
            },
        },
    )
    assert module.source_suite_review(tmp_path) == {
        "domains": 3,
        "differences": {
            "all_history": {
                "missing": [f"{path}::test_retired"],
                "unexpected": [f"{path}::test_added"],
            }
        },
    }


@pytest.mark.parametrize("source_only", [True, False])
def test_public_content_failure_blocks_preflight_before_network_or_reports(
    tmp_path, monkeypatch, capsys, source_only
):
    from quality_harness import release_preflight as module

    monkeypatch.setenv("VODFORGE_PUBLIC_BASE", "2" * 40)
    monkeypatch.setattr(module.subprocess, "check_output", lambda *a, **kw: SHA)
    calls = []

    def deny(command, **kwargs):
        calls.append(command)
        assert kwargs["cwd"] == tmp_path
        return module.subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(module.subprocess, "run", deny)
    assert print_preflight(tmp_path, source_only=source_only) == 1
    assert calls == [
        [
            module.sys.executable,
            "scripts/check_public_content.py",
            "--commit",
            SHA,
            "--since",
            "2" * 40,
        ]
    ]
    captured = capsys.readouterr()
    assert "Public content check failed" in captured.err
    assert captured.out == ""
