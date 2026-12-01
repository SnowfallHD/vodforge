from quality_harness.release_gate import (
    DEEP_REQUIRED_SCENARIOS,
    NORMAL_REQUIRED_SCENARIOS,
)
from quality_harness.scene_contract import REQUIRED_SCENARIOS, SCENE_CLASSES


def test_all_scene_defect_classes_are_mandatory_in_normal_and_deep():
    assert set(SCENE_CLASSES) == {
        "file_action_integrity",
        "shared_scroll_ownership",
        "shared_keyboard_ownership",
        "shared_pointer_ownership",
        "readable_descriptions",
        "library_restraint",
        "watch_queue",
        "window_chrome",
        "channel_membership",
        "channel_artwork",
        "artwork_fidelity",
        "artwork_latency",
        "progress_lifetime",
        "volume_truth",
        "bounded_navigation",
        "import_integrity",
        "detail_geometry",
        "annotation_ownership",
        "history_publication",
        "player_related",
        "player_presentation",
    }
    assert REQUIRED_SCENARIOS <= NORMAL_REQUIRED_SCENARIOS
    assert REQUIRED_SCENARIOS <= DEEP_REQUIRED_SCENARIOS
    assert all(
        minimum > 0 and selectors for minimum, selectors in SCENE_CLASSES.values()
    )


def test_semantic_scene_probes_are_enrolled_in_their_required_classes():
    from quality_harness.scene_contract import SCENE_REQUIRED_TESTS
    from quality_harness.source_suite_interaction import current_specification

    for name, (_, selectors) in SCENE_CLASSES.items():
        nodes = SCENE_REQUIRED_TESTS[name]
        reviewed = current_specification(f"unit_static.scene_{name}")
        assert sorted(nodes) == sorted(reviewed["required_nodeids"]), name
        enrolled = {selector.split("::")[0] for selector in selectors}
        assert nodes
        assert {node.split("::")[0] for node in nodes} <= enrolled
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for nodes in SCENE_REQUIRED_TESTS.values():
        for node in nodes:
            filename, function = node.split("::")
            names = {
                getattr(n, "name", None)
                for n in ast.parse((root / filename).read_text(encoding="utf-8")).body
            }
            assert function in names, node
    assert any(
        "restores_back_scroll" in node
        for node in SCENE_REQUIRED_TESTS["bounded_navigation"]
    )
