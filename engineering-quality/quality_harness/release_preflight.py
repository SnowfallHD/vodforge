"""Surface historical telemetry expectations while the desktop is still a source checkout."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess  # nosec B404
from collections import defaultdict
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

from yt_downloader.telemetry_features import FEATURE_ACTIONS

from .hosted_ci import observed_push
from .source_identity import source_manifest
from .telemetry_release import (
    QT_CONVERSION_OPERATIONS,
    QT_LEGACY_ACTIONS,
    QT_LOADED_ARTWORK,
    QT_THEME_TRANSITIONS,
    WIDGET_VOLUME_ACTIONS,
    reviewed_qt_runtime,
)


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
    known = QT_LEGACY_ACTIONS | WIDGET_VOLUME_ACTIONS | tied_to_runtime
    runtime_reviewed = reviewed_qt_runtime(manifest) if manifest is not None else None
    review: dict[str, list[str]] = {}
    reviewed: dict[str, list[str]] = {}
    for feature, names in sorted(actions.items()):
        for name in sorted(names):
            if (feature, name) in tied_to_runtime and runtime_reviewed is not True:
                review.setdefault(feature, []).append(name)
            elif (feature, name) in known:
                reviewed.setdefault(feature, []).append(name)
            elif not sites[feature].intersection(sites[name]):
                review.setdefault(feature, []).append(name)
    return {
        "reviewed_qt_rules": reviewed,
        "runtime_matches_reviewed_qt_rules": runtime_reviewed,
        "needs_producer_trace": review,
        "interpretation": "Trace listed names to an enabled control, a computed event or an older client. The signed feature and consent requirements still apply.",
    }


def print_preflight(root: Path, *, source_only: bool) -> int:
    commit = subprocess.check_output(  # nosec B603 B607
        ["git", "rev-parse", "HEAD"], cwd=root, text=True, timeout=10
    ).strip()
    changed = subprocess.check_output(  # nosec B603 B607
        ["git", "status", "--porcelain", "--", "yt_downloader"],
        cwd=root,
        timeout=15,
    )
    review = source_review(root, manifest=source_manifest(root))
    report: dict[str, Any] = {
        "source_commit": commit,
        "desktop_source_has_local_edits": bool(changed.strip()),
        "source_review": review,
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
    return 0 if source_only or report["hosted_ci"]["status"] == "passed" else 1
