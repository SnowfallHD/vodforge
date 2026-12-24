"""Privacy-safe observations for archive feature owners.

Uses the existing product telemetry owner for consent, correlation and transport.
Observation failures must never change a user's media/history operation.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from .failure_diagnostics import FailureDiagnostic, capture_failure
from .history import HistoryError
from .product_telemetry import BoundProductOperation
from .telemetry_features import time_bucket


def bind_operation(
    telemetry: Any, feature: str, *, operation_key: str | None = None
) -> BoundProductOperation | None:
    """Capture consent before async work without making telemetry own that work."""
    try:
        return (
            telemetry.bind_operation(
                feature,
                operation_key=str(uuid.uuid4())
                if operation_key is None
                else operation_key,
            )
            if telemetry
            else None
        )
    except Exception:  # noqa: BLE001 - unavailable observation must fail closed
        return None


def operation(
    telemetry: Any,
    feature: str,
    action: str,
    key: str | BoundProductOperation | None,
    dimensions: Mapping[str, str] | None = None,
    *,
    failure_detail: FailureDiagnostic | None = None,
) -> bool:
    if telemetry is None or key is None:
        return False
    try:
        if isinstance(key, BoundProductOperation):
            return key.record(
                action, dict(dimensions or {}), failure_detail=failure_detail
            )
        return bool(
            telemetry.record_operation(
                feature,
                action,
                operation_key=key,
                dimensions=dimensions,
                failure_detail=failure_detail,
            )
        )
    except Exception:  # noqa: BLE001 - optional observations cannot own user effects
        return False


def bind_usage(telemetry: Any, feature: str) -> Any:
    """An optional feature callback retains the original async consent context."""
    try:
        return telemetry.bind_feature(feature) if telemetry else None
    except Exception:  # noqa: BLE001 - unavailable observation must fail closed
        return None


def usage(
    telemetry: Any,
    feature: str,
    action: str,
    dimensions: Mapping[str, str] | None = None,
) -> bool:
    if telemetry is None:
        return False
    try:
        return bool(telemetry.record_feature(feature, action, dimensions=dimensions))
    except Exception:  # noqa: BLE001 - optional observations cannot own user effects
        return False


def relink_dimensions(preview: Any) -> dict[str, str]:
    counts = preview.counts
    ready = counts.get("ready", 0)
    return {
        "item_count": str(min(5000, len(preview.entries))),
        "verified_count": str(min(5000, ready)),
        "unresolved_count": str(min(5000, len(preview.entries) - ready)),
        "collision_count": str(min(5000, counts.get("collision", 0))),
        "identity_mismatch_count": str(min(5000, counts.get("identity_mismatch", 0))),
        "missing_count": str(min(5000, counts.get("missing", 0))),
        "unavailable_count": str(
            min(5000, counts.get("unavailable", 0) + counts.get("foreign_platform", 0))
        ),
        "processing_bucket": time_bucket(preview.elapsed_ms / 1000),
    }


def history_operation(
    telemetry: Any,
    action: str,
    key: str,
    boundary: str,
    *,
    error: HistoryError | None = None,
    item_count: int | None = None,
) -> bool:
    """Observe a single boundary invocation; never infer cross-process identity."""
    try:
        dimensions = {"history_boundary": boundary}
        detail = None
        if error is not None:
            dimensions.update(
                history_document=error.document, history_phase=error.phase
            )
            # A repaired Library reports what was wrong, but it is not a failure.
            if action == "failed":
                detail = history_failure(error)
        if item_count is not None:
            dimensions["item_count"] = str(min(5000, max(0, item_count)))
        return operation(
            telemetry,
            "archive_history_operation",
            action,
            key,
            dimensions,
            failure_detail=detail,
        )
    except Exception:  # noqa: BLE001 - optional diagnostics cannot own history
        return False


def history_failure(error: HistoryError) -> FailureDiagnostic:
    """Use explicit ledger validation and typed OS facts, never local text."""
    detail = capture_failure(error, stage="history", inspect_text=False)
    if error.cause != "unknown":
        detail = replace(
            detail, failure_code="history_" + error.cause, reason="validation"
        )
    return detail
