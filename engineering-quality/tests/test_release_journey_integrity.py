from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runners"))
import release_journey as journey


@pytest.mark.parametrize(
    ("outage", "statuses"),
    [(None, [200, 200]), ("once", [503, 200]), ("permanent", [503, 503])],
)
def test_only_middle_segment_gets_experience_the_outage(tmp_path, outage, statuses):
    directory = tmp_path / "hls-long"
    directory.mkdir()
    for name in ("segment-000.ts", "segment-001.ts"):
        (directory / name).write_bytes(b"fixture segment")
    with journey.FixtureHTTPServer(tmp_path, segment_outage=outage) as server:
        url = server.url(journey.MIDDLE_SEGMENT_ROUTE)
        with urlopen(Request(url, method="HEAD"), timeout=3) as head:
            assert head.status == 200
        with urlopen(server.url("/hls/hls-long/segment-000.ts"), timeout=3) as neighbor:
            assert neighbor.read() == b"fixture segment"
        for expected in statuses:
            if expected == 503:
                with pytest.raises(HTTPError) as error:
                    urlopen(url, timeout=3)
                assert error.value.code == expected
                error.value.close()
            else:
                with urlopen(url, timeout=3) as segment:
                    assert segment.read() == b"fixture segment"
        assert server.state.snapshot()["segment_fetches"] == 2


@pytest.mark.parametrize("expect_link", [True, False])
def test_signed_feedback_check_rejects_unexpected_attachment_defaults(
    tmp_path, expect_link
):
    clicked = []
    # An unchecked optional link should still fail the local-source check if it appears.
    driver = SimpleNamespace(
        find=lambda role, names: "link",
        checked=lambda item: item == "link" and expect_link,
        press=clicked.append,
    )
    run = object.__new__(journey.Journey)
    run.home = tmp_path
    run.driver = driver
    run.control = lambda role, names, timeout, description: names[0]
    with pytest.raises(journey.JourneyError, match="attachment defaults"):
        run.failure_report(expect_video_link=expect_link)
    assert clicked == ["Report…"]


def test_dismissing_native_feedback_never_enters_the_form(tmp_path):
    clicked = []
    run = object.__new__(journey.Journey)
    run.home = tmp_path
    run.driver = SimpleNamespace(find=lambda role, names: None, press=clicked.append)
    run.control = lambda role, names, timeout, description: names[0]
    assert run.failure_report(dismiss=True)["submitted"] is False
    assert clicked == ["Dismiss"]
