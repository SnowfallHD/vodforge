"""Required source defect classes for media browsing and durable scene state.

These classes do not stand in for complete native scene review, actual rendered
video transitions, packaged execution, or external playback-device evidence.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .recovery_contract import recovery_class_contract
from .source_suite_interaction import CURRENT_CATALOG

_SCENE_SPECS = {
    scenario.removeprefix("unit_static.scene_"): spec
    for scenario, spec in CURRENT_CATALOG.items()
    if scenario.startswith("unit_static.scene_")
}
SCENE_CLASSES = {
    name: (spec["minimum"], tuple(spec["selectors"]))
    for name, spec in _SCENE_SPECS.items()
}
SCENE_REQUIRED_TESTS = {
    name: tuple(spec["required_nodeids"]) for name, spec in _SCENE_SPECS.items()
}
REQUIRED_SCENARIOS = frozenset("unit_static.scene_" + name for name in SCENE_CLASSES)


def scene_class_contract(
    repo_root: Path,
    output_dir: Path,
    regression_class: str,
    *,
    source_root: Path | None = None,
):
    return recovery_class_contract(
        repo_root,
        output_dir,
        regression_class,
        source_root=source_root,
        specification=SCENE_CLASSES[regression_class],
        scenario_prefix="unit_static.scene_",
        required_nodes=SCENE_REQUIRED_TESTS.get(regression_class, ()),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--class", dest="classes", choices=SCENE_CLASSES, action="append"
    )
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[2]
    scenarios = [
        scene_class_contract(repo, args.output / name, name, source_root=args.source)[0]
        for name in (args.classes or SCENE_CLASSES)
    ]
    payload = {
        "scope": "Bound source outcomes only; native scenes and packaged/device tiers remain separate",
        "scenarios": scenarios,
        "passed": all(s["status"] == "passed" for s in scenarios),
    }
    (args.output / "scene-contract.json").write_text(
        json.dumps(payload, indent=2) + "\n"
    )
    print(json.dumps({s["id"]: s["status"] for s in scenarios}, indent=2))
    return 0 if payload["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
