"""Surface historical telemetry expectations while the desktop is still a source checkout."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess  # nosec B404
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

from yt_downloader.telemetry_features import FEATURE_ACTIONS

from .hosted_ci import observed_push
from .mutation import MUTATION_CATALOG, mutation_target
from .source_identity import source_manifest
from .source_suite_interaction import CURRENT_CATALOG
from .telemetry_folder import (
    FORMER_DRIVE_SELECTION,
    FORMER_FOLDER_OPERATIONS,
    reviewed_folder_source,
    reviewed_storage_source,
)
from .telemetry_library_routes import LIBRARY_ROUTES
from .telemetry_release import (
    QT_CONVERSION_OPERATIONS,
    QT_LEGACY_ACTIONS,
    QT_LOADED_ARTWORK,
    QT_THEME_TRANSITIONS,
    WIDGET_VOLUME_ACTIONS,
    retired_social_actions,
    reviewed_qt_runtime,
)
from .telemetry_visual import (
    ARTWORK_ACTIONS,
    FORMER_CONTROL_FAILURES,
    FORMER_TIMELINE_ACTIONS,
    PLAYER_ACTIONS,
    reviewed_playback_failures,
    reviewed_timeline_source,
    reviewed_visual_source,
)


def source_mutation_review(root: Path) -> dict:
    """Each deliberate test fault must still identify exactly one source location."""
    targets = MUTATION_CATALOG["mutants"]
    sources = {}
    for name in {target["file"] for target in targets}:
        try:
            sources[name] = (root / "yt_downloader" / name).read_bytes().decode("utf-8")
        except FileNotFoundError:
            sources[name] = ""
    differences = {}
    for target in targets:
        name = target["file"]
        matches, _, _ = mutation_target(sources[name], target)
        if matches != 1:
            differences[target["id"]] = {"file": name, "matches": matches}
    return {"targets": len(targets), "differences": differences}


def source_suite_review(root: Path) -> dict:
    """Compare the release checker with pytest's actual collection before signing."""
    files = sorted(
        {
            s.split("::")[0]
            for suite in CURRENT_CATALOG.values()
            for s in suite["selectors"]
        }
    )
    result = subprocess.run(  # nosec B603
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "--color=no", *files],
        cwd=root,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode:
        raise RuntimeError(
            f"Could not collect release tests:\n{result.stdout[-2000:]}\n{result.stderr[-2000:]}"
        )
    selected = set(files)
    nodes = [
        line
        for line in result.stdout.splitlines()
        if line.partition("::")[0] in selected and "::" in line
    ]
    differences = {}
    for name, suite in CURRENT_CATALOG.items():
        selectors = set(suite["selectors"])
        prefixes = tuple(prefix for s in selectors for prefix in (s + "::", s + "["))
        actual = Counter(
            node for node in nodes if node in selectors or node.startswith(prefixes)
        )
        expected = Counter(suite["executed_nodeids"])
        if actual != expected:
            differences[name] = {
                "missing": sorted((expected - actual).elements()),
                "unexpected": sorted((actual - expected).elements()),
            }
    return {"domains": len(CURRENT_CATALOG), "differences": differences}


def source_review(
    root: Path,
    actions: Mapping[str, AbstractSet[str]] = FEATURE_ACTIONS,
    *,
    manifest: dict | None = None,
) -> dict:
    """A missing literal is a review lead. Only the signed gate can qualify a replacement."""
    sites: dict[str, set[Path]] = defaultdict(set)
    package = root / "yt_downloader"
    for path in sorted(package.rglob("*")):
        if path == package / "telemetry_features.py" or path.is_symlink():
            continue
        if path.suffix == ".py":
            tree = ast.parse(path.read_bytes(), filename=str(path))
            strings = {
                node.value
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)
            }
        elif path.suffix == ".qml":
            strings = set(
                re.findall(
                    r"""["']([a-z][a-z0-9_]*)["']""", path.read_text(encoding="utf-8")
                )
            )
        else:
            continue
        for token in strings:
            sites[token].add(path)
    if not sites:
        raise ValueError("No desktop producer source found")
    tied_to_runtime = (
        QT_LOADED_ARTWORK | QT_THEME_TRANSITIONS | QT_CONVERSION_OPERATIONS
    )
    known = set(QT_LEGACY_ACTIONS | WIDGET_VOLUME_ACTIONS)
    runtime_reviewed = reviewed_qt_runtime(manifest) if manifest is not None else None
    native_rules = {}
    if runtime_reviewed:
        known.update(tied_to_runtime)
        known.update(retired_social_actions(manifest))
    # These are the same source and action groups used by the signed checker.
    # Distinguish a reviewed replacement from a name still needing investigation.
    for label, actions_for_rule, source_check in (
        ("Library folder handoff", FORMER_FOLDER_OPERATIONS, reviewed_folder_source),
        (
            "Library storage navigation",
            {FORMER_DRIVE_SELECTION},
            reviewed_storage_source,
        ),
        (
            "Player controls and artwork",
            ARTWORK_ACTIONS | PLAYER_ACTIONS | {("resize_operation", "settled")},
            reviewed_visual_source,
        ),
        ("Player timeline", FORMER_TIMELINE_ACTIONS, reviewed_timeline_source),
        (
            "Player control refusal and recovery",
            FORMER_CONTROL_FAILURES,
            reviewed_playback_failures,
        ),
        *((title, actions, review) for _, title, actions, review, _ in LIBRARY_ROUTES),
    ):
        tied_to_runtime.update(actions_for_rule)
        if runtime_reviewed:
            native_rules[label] = source_check({"manifest": manifest}, root=root)
            if native_rules[label]:
                known.update(actions_for_rule)
    review: dict[str, list[str]] = {}
    reviewed: dict[str, list[str]] = {}
    for feature, names in sorted(actions.items()):
        for name in sorted(names):
            if (feature, name) in known:
                reviewed.setdefault(feature, []).append(name)
            elif (feature, name) in tied_to_runtime or not sites[feature].intersection(
                sites[name]
            ):
                review.setdefault(feature, []).append(name)
    return {
        "reviewed_qt_rules": reviewed,
        "runtime_matches_reviewed_qt_rules": runtime_reviewed,
        "native_source_rules": native_rules,
        "needs_producer_trace": review,
        "interpretation": "Trace listed names to an enabled control, a computed event or an older client. The signed feature and consent requirements still apply.",
    }


def public_content_passed(root: Path, commit: str) -> bool:
    command = [sys.executable, "scripts/check_public_content.py", "--commit", commit]
    base = os.environ.get("VODFORGE_PUBLIC_BASE")
    if base and base.strip("0"):
        command.extend(("--since", base))
    try:
        return (
            subprocess.run(  # nosec B603
                command, cwd=root, stdout=subprocess.DEVNULL, timeout=120, check=False
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


def print_preflight(root: Path, *, source_only: bool) -> int:
    commit = subprocess.check_output(  # nosec B603 B607
        ["git", "rev-parse", "HEAD"], cwd=root, text=True, timeout=10
    ).strip()
    if not public_content_passed(root, commit):
        print(
            "Public content check failed. Review the commit locally.", file=sys.stderr
        )
        return 1
    changed = subprocess.check_output(  # nosec B603 B607
        ["git", "status", "--porcelain", "--", "yt_downloader"],
        cwd=root,
        timeout=15,
    )
    review = source_review(root, manifest=source_manifest(root))
    unavailable = [
        name
        for name, present in review.get("native_source_rules", {}).items()
        if not present
    ]
    report: dict[str, Any] = {
        "source_commit": commit,
        "public_content": "passed",
        "desktop_source_has_local_edits": bool(changed.strip()),
        "source_review": review,
        "source_suites": source_suite_review(root),
        "source_mutations": source_mutation_review(root),
    }
    if not source_only:
        report["hosted_ci"] = observed_push(root, commit)
    print(json.dumps(report, indent=2))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as stream:
            print(f"### Desktop release preflight for `{commit[:12]}`\n", file=stream)
            if "hosted_ci" in report:
                print(f"Push CI **{report['hosted_ci']['status']}**\n", file=stream)
            for domain, difference in report["source_suites"]["differences"].items():
                print(
                    f"- `{domain}` has a test collection mismatch: `{difference}`",
                    file=stream,
                )
            for name, item in report["source_mutations"]["differences"].items():
                print(
                    f"- Test mutation `{name}` matched {item['matches']} locations in "
                    f"`{item['file']}` (expected one).",
                    file=stream,
                )
            for name in unavailable:
                print(
                    f"- Review the source used by the signed {name} check.", file=stream
                )
            if review["needs_producer_trace"]:
                print(
                    "Trace these release expectations to a current desktop control or a computed event.\n",
                    file=stream,
                )
                for feature, names in review["needs_producer_trace"].items():
                    print(f"- `{feature}` — {', '.join(names)}", file=stream)
            else:
                print(
                    "No missing event names found in the desktop source.", file=stream
                )
            print("\nSigned interaction and consent checks still apply.", file=stream)
    return int(
        bool(report["source_suites"]["differences"])
        or bool(report["source_mutations"]["differences"])
        or bool(unavailable)
        or (not source_only and report["hosted_ci"]["status"] != "passed")
    )
