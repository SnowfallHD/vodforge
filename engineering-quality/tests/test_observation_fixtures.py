import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest
from quality_harness.observation_fixtures import relocate_observation


@pytest.mark.parametrize(
    "destination",
    [
        PurePosixPath('/tmp/QA "quoted" 日本語'),
        PureWindowsPath('C:/Users/QA "quoted" 日本語'),
    ],
)
def test_relocation_serializes_paths_without_corrupting_bound_fixture_values(
    destination,
):
    original = {
        "path": "/recorded/root/child/cases.json",
        "command": ["--junitxml=/recorded/root/cases.xml"],
        "files": {"tests/test_case.py": "unchanged digest"},
        "provider": "https://example.test/video",
        "status": None,
        "message": "Destination: /recorded/root\nDone",
    }
    moved = relocate_observation(original, "/recorded/root", destination)
    decoded = json.loads(json.dumps(moved))
    assert decoded["path"] == str(destination / "child" / "cases.json")
    assert decoded["command"] == ["--junitxml=" + str(destination / "cases.xml")]
    assert decoded["files"] == original["files"]
    assert decoded["provider"] == original["provider"]
    assert decoded["status"] is None
    assert decoded["message"] == f"Destination: {destination}\nDone"
    assert original["path"] == "/recorded/root/child/cases.json"
    assert moved is not original and moved["command"] is not original["command"]


def test_observation_fixtures_use_portable_paths():
    # Scan serialized text too. Nested JSON, tracebacks and XML can retain paths.
    local_path = re.compile(
        r"/(?:users|home)/(?!(?:private|example)(?:/|$))[^/\s]+"
        r"|/var/folders/|pytest-of-",
        re.IGNORECASE,
    )
    fixtures = sorted(Path(__file__).parent.glob("*observation*.json"))
    assert fixtures
    for fixture in fixtures:
        text = fixture.read_text(encoding="utf-8")
        normalized = re.sub(r"\\+", "/", text)
        if local_path.search(normalized):
            pytest.fail(f"Replace machine-specific paths in {fixture.name}")
