"""Qt tests wait for a state, not for time to pass. See ``tests/qt_waits.py``."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMED_WAIT = re.compile(
    r"\bqWait\(|\bqSleep\(|\btime\.sleep\(|\bsleep\(\d|singleShot\([^,]+,\s*\w*loop\w*\.quit"
)


def test_qt_tests_do_not_wait_for_a_fixed_time():
    found = []
    for folder in ("tests", "engineering-quality/tests"):
        for path in sorted((ROOT / folder).glob("test_qt_*.py")):
            if path.name == Path(__file__).name:
                continue
            for number, line in enumerate(path.read_text("utf-8").splitlines(), 1):
                if TIMED_WAIT.search(line.split("#", 1)[0]):
                    found.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
    assert not found, (
        "Use until, until_settled or watch from tests/qt_waits.py:\n" + "\n".join(found)
    )
