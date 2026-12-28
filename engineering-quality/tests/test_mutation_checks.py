from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from quality_harness.mutation import mutation_detected


@pytest.mark.parametrize(
    ("returncode", "timed_out", "unavailable", "body", "expected"),
    [
        (1, False, False, "<testcase><failure>assert False</failure></testcase>", True),
        (2, False, False, "<testcase><error>ImportError</error></testcase>", False),
        (1, False, False, "<testcase><error>Setup failed</error></testcase>", False),
        (
            1,
            False,
            False,
            "<testcase><failure/></testcase><testcase><error/></testcase>",
            False,
        ),
        (
            1,
            False,
            False,
            "<testcase><failure/></testcase><testcase><skipped/></testcase>",
            False,
        ),
        (1, True, False, "<testcase><failure/></testcase>", False),
        (1, False, True, "<testcase><failure/></testcase>", False),
        (0, False, False, "<testcase/>", False),
        (1, False, False, "", False),
    ],
)
def test_only_executed_assertion_failures_kill_mutations(
    tmp_path, returncode, timed_out, unavailable, body, expected
):
    report = tmp_path / "report.xml"
    report.write_text("<testsuite>" + body + "</testsuite>")
    result = SimpleNamespace(
        returncode=returncode, timed_out=timed_out, unavailable=unavailable
    )
    assert mutation_detected(result, report) is expected


def test_missing_or_invalid_mutation_report_cannot_pass(tmp_path):
    result = SimpleNamespace(returncode=1, timed_out=False, unavailable=False)
    report = tmp_path / "report.xml"
    assert not mutation_detected(result, report)
    report.write_text("<malformed")
    assert not mutation_detected(result, report)


def test_bounded_history_mutants_reach_current_production_source():
    from quality_harness.mutation import MUTATION_CATALOG
    from quality_harness.release_preflight import source_mutation_review

    assert (
        source_mutation_review(Path(__file__).resolve().parents[2])["differences"] == {}
    )
    for mutant in MUTATION_CATALOG["mutants"]:
        assert mutant["old"] != mutant["new"], mutant["id"]


@pytest.mark.parametrize("ending", [b"\n", b"\r\n"], ids=["lf", "crlf"])
def test_private_mutation_preserves_every_byte_outside_the_target(
    tmp_path, monkeypatch, ending
):
    from quality_harness import mutation

    repo = tmp_path / "source"
    package = repo / "yt_downloader"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    old = "def saved():\n    return True"
    new = "def saved():\n    return False"
    original = ("# Library control\n" + old + "\n").encode().replace(b"\n", ending)
    source = package / "history.py"
    source.write_bytes(original)
    tests = repo / "tests"
    tests.mkdir()
    for name in (
        "__init__.py",
        "history_fixtures.py",
        "test_history_pending.py",
        "test_archive_relink.py",
    ):
        (tests / name).touch()
    (tests / "test_history.py").write_text(
        "from yt_downloader.history import saved\n\ndef test_saved():\n    assert saved()\n",
        encoding="utf-8",
    )
    inputs = (source, tests / "test_history.py")
    old_time = 1_000_000_000
    for item in inputs:
        os.utime(item, (old_time, old_time))
    target = {
        "id": "saved_result_reversed",
        "file": "history.py",
        "old": old,
        "new": new,
    }
    monkeypatch.setattr(mutation, "MUTATION_CATALOG", {"mutants": [target]})
    result, findings = mutation.run_bounded_mutation_campaign(
        repo, tmp_path / "campaign"
    )
    assert result["status"] == "passed" and not findings
    (observed,) = json.loads(Path(result["raw_result"]).read_bytes())["mutants"]
    assert observed["replacement_count"] == 1
    assert Path(observed["source_file"]["path"]).read_bytes() == original.replace(
        b"True", b"False"
    )
    assert source.read_bytes() == original
    for item in inputs:
        copy = tmp_path / "campaign" / "baseline" / item.relative_to(repo)
        assert copy.read_bytes() == item.read_bytes()
        assert copy.stat().st_mtime > item.stat().st_mtime == old_time
