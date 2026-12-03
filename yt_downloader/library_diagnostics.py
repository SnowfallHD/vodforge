"""Record metadata preview admissions and outcomes under their original consent."""

from __future__ import annotations

import uuid
from typing import Any

from .failure_diagnostics import FailureDiagnostic
from .product_telemetry import BoundProductOperation


class MetadataPreviewObservation:
    def __init__(self, bound: BoundProductOperation | None):
        self.bound = bound
        self.closed = False
        self.attempts = 0

    def emit(
        self,
        action: str,
        boundary: str,
        *,
        failure_detail: FailureDiagnostic | None = None,
    ) -> bool:
        if self.closed:
            return False
        if action in {"completed", "rejected", "cancelled"}:
            self.closed = True
        self.attempts += 1
        if self.attempts > 4 or self.bound is None:
            return False
        try:
            return self.bound.record(
                action,
                {
                    "library_intent": "preview_start",
                    "library_subject": "preview",
                    "library_boundary": boundary,
                },
                failure_detail=failure_detail,
            )
        except Exception:  # noqa: BLE001 - optional evidence cannot change admission
            return False


def begin_metadata_preview(telemetry: Any) -> MetadataPreviewObservation:
    bound = None
    try:
        bound = telemetry.bind_operation(
            "library_action_operation", operation_key=str(uuid.uuid4())
        )
    except Exception:  # noqa: BLE001 - unavailable consent/transport fails closed
        bound = None
    # Even a denied operation keeps its original no-consent context. A later
    # queue/launch boundary cannot silently rebind it after consent is granted.
    observation = MetadataPreviewObservation(bound)
    observation.emit("requested", "validation")
    return observation
