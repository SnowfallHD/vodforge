"""Compare desktop vocabularies with an explicitly selected receiver.

An unknown action or field can cause permanent rejection of the entire event.
"""

from __future__ import annotations

import json
import os
import re

import pytest
from quality_harness.telemetry_target import receiver_checkout

from yt_downloader import failure_diagnostics as fd
from yt_downloader import telemetry_features

pytestmark = pytest.mark.skipif(
    "VODFORGE_SITE_REPO" not in os.environ, reason="No receiver checkout selected"
)


def validator_source() -> str:
    return (receiver_checkout() / "src/lib/product-telemetry.ts").read_text(
        encoding="utf-8"
    )


def server_table(name: str) -> dict[str, list[str]]:
    source = validator_source()
    match = re.search(
        r"export const " + name + r"[^=]*=\s*(\{.*?\});\n", source, re.DOTALL
    )
    assert match, f"{name} missing from receiver"
    return json.loads(match.group(1))


def test_server_accepts_every_action_the_app_can_send():
    server = server_table("FEATURE_ACTIONS")
    missing = {
        feature: sorted(set(actions) - set(server.get(feature, [])))
        for feature, actions in telemetry_features.FEATURE_ACTIONS.items()
        if set(actions) - set(server.get(feature, []))
    }
    assert not missing, missing


def test_server_accepts_every_dimension_value_the_app_can_send():
    server = server_table("DIMENSION_CHOICES")
    missing = {
        name: sorted(set(values) - set(server.get(name, [])))
        for name, values in telemetry_features.DIMENSION_CHOICES.items()
        if set(values) - set(server.get(name, []))
    }
    assert not missing, missing


def _server_vocabulary():
    text = validator_source()
    body = text[
        text.index("function failureDetail") : text.index("function optionalChoice")
    ]
    choices = {
        name: set(re.findall(r"[\"']([^\"']+)[\"']", values))
        for name, values in re.findall(r"(\w+): new Set\(\[(.*?)\]\)", body)
    }
    reasons = re.search(r"const FAILURE_REASONS = new Set\(\[(.*?)\]\)", text).group(1)
    choices["reason"] = set(re.findall(r"\"([a-z_]+)\"", reasons))
    ranges = set(
        re.findall(
            r"(\w+):\[", re.search(r"const ranges[^=]*=\s*\{(.*?)\};", body).group(1)
        )
    )
    return choices, set(choices) | ranges | {"error_chain", "source_trace"}


def test_every_value_the_app_can_send_is_accepted_by_the_website():
    choices, keys = _server_vocabulary()
    fields = set(fd.FailureDiagnostic.__dataclass_fields__)
    assert fields - keys == set()
    for name, values in {
        "failure_code": fd.FAILURE_CODES,
        "error_type": fd.ERROR_TYPES,
        "source_module": fd.FIRST_PARTY_MODULES,
        "stage": fd.FAILURE_STAGES,
        "reason": fd.FAILURE_REASONS,
        "cookie_failure": fd.COOKIE_FAILURES,
        "extractor_warning": fd.EXTRACTOR_WARNING_CODES,
        "format_list_state": fd.FORMAT_LIST_STATES,
        "live_status": fd.LIVE_STATUSES,
        "availability": fd.AVAILABILITIES,
    }.items():
        assert set(values) - choices.get(name, set()) == set(), name
    json.dumps(sorted(keys))
