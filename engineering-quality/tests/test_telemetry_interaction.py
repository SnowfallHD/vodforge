"""Test local evidence validation with synthetic receiver inputs."""

import hashlib
import json
from pathlib import Path

import pytest
from quality_harness.interaction_coverage import interaction_coverage
from quality_harness.observation_fixtures import relocate_observation

FIXTURES = json.loads(
    Path(__file__).with_name("telemetry_observations.json").read_text()
)
LEGACY_LOCAL = next(
    fixture
    for fixture in FIXTURES
    if fixture["scenario"]["id"] == "unit_static.telemetry_local_contract"
)
COMMON = [
    "foreign_identity",
    "foreign_contract",
    "false_scope",
    "missing_trace",
    "reversed_trace",
    "missing_clock",
    "foreign_raw_hash",
]
BACKEND = [
    "dirty_site",
    "changed_site",
    "wrong_digest",
    "prior_report",
    "bad_return",
    "timeout",
    "unavailable",
    "wrong_command",
    "foreign_report",
    "changed_report",
    "missing_case",
    "duplicate_case",
    "renamed_case",
    "failed_case",
    "pending_case",
    "wrong_total",
    "false_success",
]
LOCAL = [
    "dirty_site",
    "changed_site",
    "wrong_digest",
    "prior_client",
    "foreign_endpoint",
    "prior_events",
    "missing_worker",
    "changed_worker",
    "wrong_worker_code",
    "different_worker_cause",
    "consent_leak",
    "false_denial",
    "duplicate_client",
    "wrong_owner",
    "unchanged_last_seen",
    "changed_first_launch",
    "duplicate_update",
    "missing_payload",
    "duplicate_payload",
    "extra_stored",
    "private_canary",
    "wrong_failure",
    "wrong_timestamp",
    "wrong_install",
    "false_withdrawal",
    "withdrawal_write",
    "missing_ownership",
    "ownership_accepted_foreign",
    "legacy_write",
    "worker_survived",
    "changed_receipt",
] + [
    f"stored_dimensions:{i}"
    for i in range(len(LEGACY_LOCAL["raw"]["trace"][5]["delivered"]))
]
ISOLATION = [
    "guard_missing",
    "enabled_parent",
    "parent_attempt",
    "changed_parent",
    "bad_return",
    "timeout",
    "unavailable",
    "command_changed",
    "missing_call",
    "wrong_host",
    "wrong_interval",
    "missing_exception",
    "wrong_count",
    "safe_refused",
    "changed_control",
]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(p, a):
    p.write_text(json.dumps(a, indent=2) + "\n")
    return {"path": str(p), "sha256": sha(p)}


def controls(s):
    return COMMON + (
        BACKEND if "backend" in s["id"] else LOCAL if "local" in s["id"] else ISOLATION
    )


def test_backend_case_roster_matches_both_migrations_and_enrollment_tests(monkeypatch):
    from quality_harness import telemetry_interaction as checks

    enrollment = {"kind": "file", "sha256": "a" * 64}
    files = {"test/enrolled-telemetry.spec.ts": enrollment}
    site = {"source_manifest": {"files": files}}
    before = checks._roster_digest(files)
    migration = "migrations/next.sql"
    after = checks._roster_digest([*files, migration])
    old, revised, migrated = (1, "old"), (2, "revised"), (3, "migrated")
    monkeypatch.setattr(
        checks,
        "ENROLLMENT_TEST_CASES",
        {
            (before, "a" * 64): {"case_count": 1, "case_names_sha256": "old"},
            (before, "b" * 64): {"case_count": 2, "case_names_sha256": "revised"},
            (after, "c" * 64): {"case_count": 3, "case_names_sha256": "migrated"},
        },
    )

    assert checks._backend_roster(site) == old
    enrollment["sha256"] = "b" * 64
    assert checks._backend_roster(site) == revised
    files[migration] = {"kind": "file", "sha256": "d" * 64}
    assert checks._backend_roster(site) is None
    enrollment["sha256"] = "c" * 64
    assert checks._backend_roster(site) == migrated
    del files[migration]
    assert checks._backend_roster(site) is None


@pytest.fixture
def sample_receiver(monkeypatch):
    """Only the tests trust this fictional receiver and its three sample cases."""
    from quality_harness import telemetry_interaction as checks

    monkeypatch.setattr(
        checks,
        "LEGACY_BACKEND",
        {
            "source_paths_sha256": "05e12bb9667d2e11bb4fe8ff0174d34bdb9044d5769a9b6961bcfa84f3a6e89f",
            "case_count": 3,
            "case_names_sha256": "4fe7309ea6ef63a9ee8ae1e5d9fad02df04f2feee542a3f1fd0ace950846772e",
        },
    )
    monkeypatch.setattr(checks, "SITE_HOST", "getvodforge.com")


def test_sample_receiver_cannot_supply_release_evidence(tmp_path):
    from quality_harness import telemetry_interaction as checks

    for fixture in FIXTURES:
        site = fixture["raw"]["trace"][0].get("site")
        if site:
            assert checks._backend_roster(site) is None
            scenario, _, _ = materialize(tmp_path / fixture["folder"], fixture)
            assert interaction_coverage(scenario)["status"] != "passed"


def materialize(tmp_path, f):
    tmp_path.mkdir(parents=True, exist_ok=True)
    a = relocate_observation(f["raw"], f["old_root"], tmp_path)
    site = a.get("trace", [{}])[0].get("site", {})
    site_root = site.get("root")
    native_site = Path(site_root).resolve() if site_root else None
    if native_site is not None:
        a = relocate_observation(a, site_root, native_site)
    for rel, text in f["constituents"].items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        value = relocate_observation(json.loads(text), f["old_root"], tmp_path)
        if native_site is not None:
            value = relocate_observation(value, site_root, native_site)
        p.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")

    def rebind(v):
        if isinstance(v, dict):
            if (
                isinstance(v.get("path"), str)
                and isinstance(v.get("sha256"), str)
                and Path(v["path"]).is_file()
            ):
                p = Path(v["path"])
                v.update(sha256=sha(p), size_bytes=p.stat().st_size)
            for x in v.values():
                rebind(x)
        elif isinstance(v, list):
            for x in v:
                rebind(x)

    rebind(a)
    root = tmp_path / f["folder"]
    root.mkdir(parents=True, exist_ok=True)
    ref = save(root / "observation.json", a)
    return (
        dict(f["scenario"], raw_result=ref["path"], raw_result_sha256=ref["sha256"]),
        a,
        root,
    )


def edit_constituent(a, ref, transform):
    p = Path(ref["path"])
    old = dict(ref)
    v = json.loads(p.read_text())
    transform(v)
    save(p, v)
    new = {**ref, "sha256": sha(p), "size_bytes": p.stat().st_size}

    def visit(x):
        if isinstance(x, dict):
            if x == old:
                x.update(new)
            for v in x.values():
                visit(v)
        elif isinstance(x, list):
            for v in x:
                visit(v)

    visit(a)


def mutate(s, a, name, root):
    if name == "foreign_identity":
        a["scenario_id"] = "other"
    elif name == "foreign_contract":
        a["contract"] = "other"
    elif name == "false_scope":
        a["scope"] = "production native acceptance"
    elif name == "missing_trace":
        del a["trace"]
    elif name == "reversed_trace":
        a["trace"].reverse()
    elif name == "missing_clock":
        del a["trace"][0]["elapsed_seconds"]
    elif name == "foreign_raw_hash":
        pass
    elif "backend" in s["id"]:
        b, d, e = a["trace"]
        if name == "dirty_site":
            b["site"]["status_porcelain"] = [" M secret"]
        elif name == "changed_site":
            e["site"]["commit"] = "0" * 40
        elif name == "wrong_digest":
            b["site"]["source_manifest_sha256"] = "0" * 64
        elif name == "prior_report":
            b["report"]["exists"] = True
        elif name == "bad_return":
            d["result"]["returncode"] = 1
        elif name == "timeout":
            d["result"]["timed_out"] = True
        elif name == "unavailable":
            d["result"]["unavailable"] = True
        elif name == "wrong_command":
            d["result"]["command"][1] = "build"
        elif name == "foreign_report":
            a["test_report"]["path"] = "/foreign/report.json"
        elif name == "changed_report":
            a["test_report"]["sha256"] = "0" * 64
        else:

            def change(v):
                cases = v["testResults"][0]["assertionResults"]
                if name == "missing_case":
                    cases.pop()
                elif name == "duplicate_case":
                    cases[-1] = cases[0]
                elif name == "renamed_case":
                    cases[0]["fullName"] = "foreign"
                elif name == "failed_case":
                    cases[0]["status"] = "failed"
                elif name == "pending_case":
                    cases[0]["status"] = "pending"
                elif name == "wrong_total":
                    v["numTotalTests"] -= 1
                elif name == "false_success":
                    v["success"] = False

            edit_constituent(a, a["test_report"], change)
    elif "local" in s["id"]:
        b, ready, denied, launch, reopen, d, withdrawn, owned, e = a["trace"]
        if name == "dirty_site":
            b["site"]["status_porcelain"] = [" M secret"]
        elif name == "changed_site":
            e["site"]["commit"] = "0" * 40
        elif name == "wrong_digest":
            b["site"]["source_manifest_sha256"] = "0" * 64
        elif name == "prior_client":
            b["client_exists"] = True
        elif name == "foreign_endpoint":
            ready["endpoint"] = "https://getvodforge.com/"
        elif name == "prior_events":
            ready["snapshot"]["events"] = [{"event_name": "old"}]
        elif name == "missing_worker":
            ready["failure_workers"].pop()
        elif name == "changed_worker":
            ready["failure_workers"][0]["worker"]["sha256"] = "0" * 64
        elif name == "wrong_worker_code":
            ready["failure_workers"][0]["diagnostic"]["http_status"] = 500
        elif name == "different_worker_cause":
            ref = ready["failure_workers"][1]
            ref["diagnostic"]["reason"] = "rate_limited"
            edit_constituent(
                a,
                ref["worker"],
                lambda worker: worker["failure_diagnostic"].update(
                    reason="rate_limited"
                ),
            )
        elif name == "consent_leak":
            denied["snapshot"]["events"] = [{"event_name": "leak"}]
        elif name == "false_denial":
            denied["refused_launch"] = True
        elif name == "duplicate_client":
            launch["snapshot"]["clients"] *= 2
        elif name == "wrong_owner":
            reopen["snapshot"]["clients"][0]["credential_id"] = "other"
        elif name == "unchanged_last_seen":
            reopen["snapshot"]["installations"][0]["last_seen_at"] = launch["snapshot"][
                "installations"
            ][0]["last_seen_at"]
        elif name == "changed_first_launch":
            reopen["snapshot"]["installations"][0]["first_launched_at"] = "other"
        elif name == "duplicate_update":
            reopen["snapshot"]["events"] *= 2
        elif name == "missing_payload":
            d["delivered"].pop()
        elif name == "duplicate_payload":
            d["delivered"][-1] = d["delivered"][0]
        elif name == "extra_stored":
            d["snapshot"]["events"].append(
                dict(d["snapshot"]["events"][0], event_id="other")
            )
        elif name == "private_canary":
            d["delivered"][0]["dimensions"]["note"] = "PRIVATE note"
        elif name == "wrong_failure":
            next(v for v in d["delivered"] if v["event_name"] == "run_failed")[
                "failure_detail"
            ]["http_status"] = 403
        elif name == "wrong_timestamp":
            d["delivered"][0]["occurred_at"] = "2000-01-01T00:00:00+00:00"
        elif name == "wrong_install":
            d["delivered"][0]["install_id"] = "other"
        elif name == "false_withdrawal":
            withdrawn["event"] = True
        elif name == "withdrawal_write":
            withdrawn["snapshot"]["events"].pop()
        elif name == "missing_ownership":
            owned["cases"].pop()
        elif name == "ownership_accepted_foreign":
            owned["cases"][0]["statuses"][2] = 200
        elif name == "legacy_write":
            owned["cases"][0]["legacy"]["accepted"] = 1
        elif name == "worker_survived":
            e["returncode"] = None
        elif name == "changed_receipt":
            edit_constituent(a, a["receipt"], lambda v: v["events"].pop())
        elif name.startswith("stored_dimensions:"):
            i = int(name.split(":")[1])
            payload = d["delivered"][i]
            stored = next(
                v
                for v in d["snapshot"]["events"]
                if v["event_id"] == payload["event_id"]
            )
            stored["dimensions"] = '{"foreign":"yes"}'
    else:
        b, d, e = a["trace"]
        if name == "guard_missing":
            b["guard_installed"] = False
        elif name == "enabled_parent":
            b["disabled"] = "0"
        elif name == "parent_attempt":
            b["parent_attempts"] = ["production_telemetry_attempt"]
        elif name == "changed_parent":
            e["parent_attempts"] = ["production_telemetry_attempt"]
        elif name == "bad_return":
            d["command_result"]["returncode"] = 1
        elif name == "timeout":
            d["command_result"]["timed_out"] = True
        elif name == "unavailable":
            d["command_result"]["unavailable"] = True
        elif name == "command_changed":
            d["command_result"]["command"][1] = "other"
        elif name == "changed_control":
            a["control"]["sha256"] = "0" * 64
        else:

            def change(v):
                x = json.loads(v["stdout"])
                calls = x["rows"]
                if name == "missing_call":
                    calls.pop()
                elif name == "wrong_host":
                    calls[0]["host"] = "example.invalid"
                elif name == "wrong_interval":
                    calls[0]["returned"] = calls[0]["entered"] - 1
                elif name == "missing_exception":
                    calls[0]["exception_type"] = None
                elif name == "wrong_count":
                    calls[0]["after"] = []
                elif name == "safe_refused":
                    calls[4]["exception_type"] = "RuntimeError"
                v["stdout"] = json.dumps(x) + "\n"
                d["command_result"] = v

            edit_constituent(a, a["control"], change)


@pytest.mark.parametrize("i", range(len(FIXTURES)))
def test_telemetry_shapes_qualify_with_the_sample_receiver(
    tmp_path, i, sample_receiver
):
    s, _, _ = materialize(tmp_path, FIXTURES[i])
    q = interaction_coverage(s)
    assert q["status"] == "passed", q
    assert q["usability_review"]["status"] == "not_applicable"


def test_current_probe_matches_reviewed_signatures():
    """Catch a new action in source CI, before qualifying signed packages."""
    from quality_harness import telemetry_interaction as contract

    from yt_downloader.telemetry_features import FEATURE_ACTIONS

    # The loopback client sends the reviewed lifecycle probes, every declared
    # action once, then the copy and archive producer exercises.
    rows = [
        row
        for row in contract.CATALOG["event_signatures"]
        if json.loads(row)[0] != "feature_used"
    ]
    actions = [
        (feature, action)
        for feature, names in FEATURE_ACTIONS.items()
        for action in names
    ]
    actions.extend(
        ("library", name + "_copied")
        for name in (
            "personal_note",
            "personal_tags",
            "source_description",
            "source_tags",
            "thumbnail_url",
            "youtube_url",
        )
    )
    actions.extend(
        ("archive_history_operation", action)
        for action in (
            "started",
            "failed",
            "started",
            "failed",
            "started",
            "completed",
            "recovered",
        )
    )
    rows.extend(json.dumps(["feature_used", None, None, *pair]) for pair in actions)
    reviewed = contract.CATALOG["enrollment_test_rosters"][-1]["qt_local_events"]
    assert len(rows) == reviewed["count"]
    assert contract._roster_digest(rows) == reviewed["signatures_sha256"]


def test_product_suite_binds_both_access_actions_to_the_reviewed_site(monkeypatch):
    from quality_harness import telemetry_interaction as contract

    row = contract.CATALOG["enrollment_test_rosters"][-1]
    files = {
        "test/enrolled-telemetry.spec.ts": {"sha256": row["test_sha256"]},
        "test/product-telemetry.spec.ts": {"sha256": row["product_test_sha256"]},
    }
    site = {"source_manifest": {"files": files}}
    key = (contract._roster_digest(files), row["test_sha256"])
    monkeypatch.setitem(contract.ENROLLMENT_TEST_CASES, key, row)
    assert contract._backend_roster(site) == (
        row["case_count"],
        row["case_names_sha256"],
    )
    current = contract.TELEMETRY_CONTRACTS[contract.LOCAL_SCENARIO]
    count, digest, cause = contract._local_expectations(current, site)
    assert (count, digest) == (
        row["qt_local_events"]["count"],
        row["qt_local_events"]["signatures_sha256"],
    )
    assert cause == "network"
    with pytest.raises(ValueError):
        contract._local_expectations(contract.LEGACY_LOCAL_CONTRACT, site)
    files["test/product-telemetry.spec.ts"]["sha256"] = "0" * 64
    assert contract._backend_roster(site) is None


def test_current_local_contract_rejects_relabelled_historical_evidence(
    tmp_path, sample_receiver
):
    scenario, raw, root = materialize(tmp_path, LEGACY_LOCAL)
    raw["contract"] = "loopback-worker-d1-lifetime-v2"
    ref = save(root / "observation.json", raw)
    scenario.update(raw_result=ref["path"], raw_result_sha256=ref["sha256"])
    coverage = interaction_coverage(scenario)
    statuses = {v["assertion"]: v["status"] for v in coverage["assertion_mapping"]}
    assert statuses["explicit_local_identity"] == "passed"
    assert statuses["complete_event_roster"] == "failed"
    assert statuses["both_bounded_failure_causes"] == "failed"


@pytest.mark.parametrize(
    "i,name", [(i, n) for i, f in enumerate(FIXTURES) for n in controls(f["scenario"])]
)
def test_altered_telemetry_cannot_qualify(tmp_path, i, name, sample_receiver):
    s, a, root = materialize(tmp_path, FIXTURES[i])
    mutate(s, a, name, root)
    ref = save(root / "mutation.json", a)
    s.update(
        raw_result=ref["path"],
        raw_result_sha256="0" * 64 if name == "foreign_raw_hash" else ref["sha256"],
    )
    q = interaction_coverage(s)
    assert q["status"] in {"failed", "unproven"}, q
