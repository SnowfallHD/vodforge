from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Protocol, cast, get_args

from .analytics_consent import AnalyticsConsentOwner, analytics_allowed
from .cloud_funnel import (
    InstallationIdentityError,
    installation_platform,
    load_or_create_installation_state,
)
from .distribution import SITE_ORIGIN
from .failure_diagnostics import (
    FAILURE_REASONS,
    FailureDiagnostic,
    validate_failure_detail,
)
from .private_files import write_private_bytes
from .telemetry_credentials import RejectedTelemetryEvent, TelemetryCredentialOwner
from .telemetry_features import (
    FEATURE_ACTIONS,
    OPERATION_FEATURES,
    attempt_identifier,
    resource_dimensions,
    system_dimensions,
    time_bucket,
    validate_dimensions,
    validate_operation_fields,
)
from .telemetry_policy import telemetry_collection_allowed
from .telemetry_transport import telemetry_urlopen

PRODUCT_TELEMETRY_ENDPOINT = SITE_ORIGIN + "/api/telemetry/events"
PRODUCT_TELEMETRY_SCHEMA_VERSION = 2
PRODUCT_TELEMETRY_STATE_VERSION = 1
PRODUCT_TELEMETRY_STATE_FILENAME = "product-telemetry.json"
# Outbox saves during delivery happen every this many events (see _flush_pass).
OUTBOX_SAVE_BATCH = 16
MAX_OUTBOX_EVENTS = 256
MAX_STATE_BYTES = 512 * 1024
# Offline a large batch can generate hundreds of observations before its result.
# Reserve 1/16 for starts and outcomes, half of that for outcomes alone.
_OUTCOMES = {
    "run_completed",
    "run_failed",
    "run_stopped",
    "local_conversion_completed",
    "local_conversion_failed",
    "local_conversion_stopped",
}
_STARTS = {"run_started", "local_conversion_started"}
NETWORK_TIMEOUT_SECONDS = 4.0

ProductEventName = Literal[
    "app_opened",
    "run_started",
    "run_completed",
    "run_failed",
    "run_stopped",
    "playback_started",
    "local_conversion_completed",
    "media_exported",
    "run_queued",
    "run_dequeued",
    "run_skipped",
    "local_conversion_started",
    "local_conversion_failed",
    "local_conversion_stopped",
    "feature_used",
]
RunKind = Literal["youtube", "local_audio_video"]
OutputKind = Literal["mp4", "mp3", "original"]
ReleaseChannel = Literal["production", "development", "test"]

PRODUCT_EVENT_NAMES = frozenset(get_args(ProductEventName))
_EVENT_NAMES = PRODUCT_EVENT_NAMES
_RUN_KINDS = {"youtube", "local_audio_video"}
_OUTPUT_KINDS = {"mp4", "mp3", "original"}
_RELEASE_CHANNELS = {"production", "development", "test"}
_PLATFORMS = {"macos", "windows", "linux", "unknown"}


def product_output_kind(value: str) -> OutputKind | None:
    """Normalize only known product output labels; never send arbitrary text."""
    normalized = "original" if value.lower() == "original audio" else value.lower()
    return cast(OutputKind, normalized) if normalized in _OUTPUT_KINDS else None


def _supports_failure(
    event_name: str, action: str | None = None, feature: str | None = None
) -> bool:
    return event_name in {"run_failed", "local_conversion_failed"} or (
        event_name == "feature_used"
        and (
            action
            in {"failed", "candidate_rejected", "volume_failed", "volume_unresolved"}
            or (feature == "playback_operation" and action == "control_failed")
            or (
                feature == "library_action_operation"
                and action in {"rejected", "annotation_retained"}
            )
        )
    )


@dataclass(frozen=True, slots=True)
class ProductTelemetryEvent:
    event_id: str
    install_id: str
    event_name: ProductEventName
    occurred_at: str
    app_version: str
    platform: str
    release_channel: ReleaseChannel
    schema_version: int = PRODUCT_TELEMETRY_SCHEMA_VERSION
    run_kind: RunKind | None = None
    output_type: OutputKind | None = None
    failure_reason: str | None = None
    failure_detail: FailureDiagnostic | None = None
    attempt_id: str | None = None
    retry_of: str | None = None
    feature: str | None = None
    action: str | None = None
    dimensions: dict[str, str] = field(default_factory=dict)
    d1_delivered: bool = False
    consent_epoch: str | None = None
    posthog_epoch: str | None = None
    posthog_attempted: bool = False
    posthog_session_id: str | None = None
    posthog_sequence: int | None = None
    posthog_elapsed_ms: int | None = None
    posthog_qa_run_id: str | None = None
    posthog_retry_at: float = 0.0
    posthog_failures: int = 0
    posthog_first_run: bool = False

    def public_payload(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "install_id": self.install_id,
            "event_name": self.event_name,
            "occurred_at": self.occurred_at,
            "app_version": self.app_version,
            "platform": self.platform,
            "release_channel": self.release_channel,
            "schema_version": self.schema_version,
            **(
                {
                    "attempt_id": self.attempt_id,
                    "retry_of": self.retry_of,
                    "feature": self.feature,
                    "action": self.action,
                    "dimensions": dict(self.dimensions),
                }
                if self.schema_version == 2
                else {}
            ),
            "run_kind": self.run_kind,
            "output_type": self.output_type,
            **(
                {"failure_reason": self.failure_reason or "unknown"}
                if self.event_name == "run_failed"
                or (
                    _supports_failure(self.event_name, self.action, self.feature)
                    and self.failure_reason is not None
                )
                else {}
            ),
            **(
                {"failure_detail": self.failure_detail.payload()}
                if _supports_failure(self.event_name, self.action, self.feature)
                and self.failure_detail
                else {}
            ),
        }


def release_channel(
    app_version: str, *, environment: Mapping[str, str] = os.environ
) -> ReleaseChannel:
    explicit = str(environment.get("VODFORGE_TELEMETRY_CHANNEL") or "").strip().lower()
    if explicit in _RELEASE_CHANNELS:
        return explicit  # type: ignore[return-value]
    version = str(app_version).strip().lower()
    return (
        "production"
        if version and all(part.isdigit() for part in version.split("."))
        else "development"
    )


def _valid_uuid(value: Any, *, version: int | None = None) -> str:
    parsed = uuid.UUID(str(value).strip())
    if version is not None and parsed.version != version:
        raise ValueError("unexpected UUID version")
    return str(parsed)


def _parse_event(value: Any) -> ProductTelemetryEvent:
    if not isinstance(value, dict):
        raise TypeError("telemetry event is not an object")
    event_name = str(value.get("event_name") or "")
    run_kind = value.get("run_kind")
    output_type = value.get("output_type")
    failure_reason = value.get("failure_reason")
    detail = value.get("failure_detail")
    if detail is not None and (
        not isinstance(detail, dict)
        or not _supports_failure(event_name, value.get("action"), value.get("feature"))
    ):
        raise ValueError("invalid failure detail")
    if failure_reason is not None and (
        failure_reason not in FAILURE_REASONS
        or not _supports_failure(event_name, value.get("action"), value.get("feature"))
    ):
        raise ValueError("invalid failure reason")
    if detail is not None:
        clean_detail = validate_failure_detail(detail)
        if clean_detail.reason != (failure_reason or "unknown"):
            raise ValueError("conflicting failure reason")
    feature, action = value.get("feature"), value.get("action")
    validate_operation_fields(
        feature, validate_dimensions(value.get("dimensions")), action
    )
    if event_name == "feature_used":
        if feature not in FEATURE_ACTIONS or action not in FEATURE_ACTIONS[feature]:
            raise ValueError("invalid feature action")
    elif feature is not None or action is not None:
        raise ValueError("unexpected feature action")
    if value.get("retry_of") and (
        not value.get("attempt_id") or value["retry_of"] == value["attempt_id"]
    ):
        raise ValueError("invalid retry relationship")
    channel = str(value.get("release_channel") or "")
    if event_name not in _EVENT_NAMES:
        raise ValueError("telemetry event name is invalid")
    if run_kind is not None and run_kind not in _RUN_KINDS:
        raise ValueError("telemetry run kind is invalid")
    if output_type is not None and output_type not in _OUTPUT_KINDS:
        raise ValueError("telemetry output type is invalid")
    if channel not in _RELEASE_CHANNELS:
        raise ValueError("telemetry release channel is invalid")
    app_version = str(value.get("app_version") or "").strip()
    platform = str(value.get("platform") or "").strip()
    if not app_version or len(app_version) > 64:
        raise ValueError("telemetry app version is invalid")
    if platform not in _PLATFORMS:
        raise ValueError("telemetry platform is invalid")
    if value.get("schema_version") not in (1, 2):
        raise ValueError("telemetry schema version is invalid")
    occurred_at = str(value.get("occurred_at") or "")
    datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
    return ProductTelemetryEvent(
        event_id=_valid_uuid(value.get("event_id")),
        consent_epoch=_valid_uuid(value["consent_epoch"], version=4)
        if value.get("consent_epoch") is not None
        else None,
        install_id=_valid_uuid(value.get("install_id"), version=4),
        event_name=cast(ProductEventName, event_name),
        occurred_at=occurred_at,
        app_version=app_version,
        platform=platform,
        release_channel=cast(ReleaseChannel, channel),
        schema_version=value["schema_version"],
        attempt_id=_valid_uuid(value["attempt_id"])
        if value.get("attempt_id")
        else None,
        retry_of=_valid_uuid(value["retry_of"]) if value.get("retry_of") else None,
        feature=value.get("feature"),
        action=value.get("action"),
        dimensions=validate_dimensions(value.get("dimensions")),
        run_kind=cast(RunKind | None, run_kind),
        output_type=cast(OutputKind | None, output_type),
        failure_reason=failure_reason,
        failure_detail=validate_failure_detail(detail) if detail is not None else None,
        d1_delivered=value.get("d1_delivered") is True,
        posthog_epoch=_optional_posthog_epoch(value.get("posthog_epoch")),
        posthog_attempted=value.get("posthog_attempted") is True,
        posthog_session_id=value.get("posthog_session_id"),
        posthog_sequence=value.get("posthog_sequence"),
        posthog_elapsed_ms=value.get("posthog_elapsed_ms"),
        posthog_qa_run_id=value.get("posthog_qa_run_id"),
        posthog_retry_at=(
            float(value["posthog_retry_at"])
            if type(value.get("posthog_retry_at")) in {int, float}
            and 0 <= value["posthog_retry_at"] <= 4102444800
            else 0.0
        ),
        posthog_failures=(
            value["posthog_failures"]
            if type(value.get("posthog_failures")) is int
            and 0 <= value["posthog_failures"] <= 30
            else 0
        ),
        posthog_first_run=value.get("posthog_first_run") is True,
    )


def _optional_posthog_epoch(value: Any) -> str | None:
    try:
        return _valid_uuid(value, version=4) if value is not None else None
    except (ValueError, TypeError, AttributeError):
        # Corrupt optional mirror state cannot disable the primary telemetry.
        return None


def _load_outbox(path: Path) -> list[ProductTelemetryEvent]:
    if not path.exists():
        return []
    if path.stat().st_size > MAX_STATE_BYTES:
        raise ValueError("product telemetry outbox is unexpectedly large")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != PRODUCT_TELEMETRY_STATE_VERSION
    ):
        raise ValueError("product telemetry outbox schema is invalid")
    raw_events = payload.get("events")
    if not isinstance(raw_events, list) or len(raw_events) > MAX_OUTBOX_EVENTS:
        raise ValueError("product telemetry outbox events are invalid")
    return [_parse_event(item) for item in raw_events]


def _admission_limit(maximum: int, event_name: ProductEventName) -> int:
    if event_name in _OUTCOMES:
        return maximum
    return maximum - maximum // (32 if event_name in _STARTS else 16)


def _save_outbox(
    path: Path,
    events: list[ProductTelemetryEvent],
    *,
    admitting: ProductEventName | None = None,
) -> None:
    encoded = json.dumps(
        {
            "schema_version": PRODUCT_TELEMETRY_STATE_VERSION,
            "events": [asdict(event) for event in events],
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    limit = (
        MAX_STATE_BYTES
        if admitting is None
        else _admission_limit(MAX_STATE_BYTES, admitting)
    )
    if len(encoded) > limit:
        raise ValueError("product telemetry outbox exceeds its safe size")
    if not events:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_private_bytes(path, encoded)


def _post_d1_event(
    event: ProductTelemetryEvent,
    *,
    opener: Callable[..., Any] = telemetry_urlopen,
) -> bool:
    if not telemetry_collection_allowed():
        return False
    request = urllib.request.Request(
        PRODUCT_TELEMETRY_ENDPOINT,
        data=json.dumps(
            {"events": [event.public_payload()]}, separators=(",", ":")
        ).encode("utf-8"),
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "VODForge-Product-Telemetry/1",
        },
        method="POST",
    )
    try:
        with opener(request, timeout=NETWORK_TIMEOUT_SECONDS) as response:
            status = int(getattr(response, "status", 200))
            body = response.read(4097)
        if not 200 <= status < 300 or len(body) > 4096:
            return False
        result = json.loads(body.decode("utf-8"))
        return (
            isinstance(result, dict)
            and result.get("ok") is True
            and int(result.get("accepted") or 0) >= 1
        )
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
        return False


class OperationRecorder(Protocol):
    def __call__(
        self,
        action: str,
        dimensions: Mapping[str, str],
        *,
        failure_detail: FailureDiagnostic | None = None,
    ) -> bool: ...


@dataclass(frozen=True, slots=True)
class BoundProductOperation:
    """A delayed producer remains owned by its original consent/session."""

    permitted: Callable[[], bool]
    record: OperationRecorder


class ProductTelemetryOwner:
    """Own privacy gating, immutable events, delivery, and the bounded retry outbox."""

    def __init__(
        self,
        *,
        state_path: Path,
        installation_state_path: Path,
        app_version: str,
        platform_name: str | None = None,
        enabled: bool = True,
        d1_recorder: Callable[[ProductTelemetryEvent], bool] = _post_d1_event,
        diagnostic: Callable[[str], None] | None = None,
        session_id: str | None = None,
        posthog_recorder: Callable[[ProductTelemetryEvent], bool] | None = None,
        baseline_permitted: Callable[[], bool] = lambda: False,
        baseline_recorder: Callable[[dict[str, Any]], bool] | None = None,
        policy_pending: Callable[[], bool] = lambda: False,
    ) -> None:
        from .posthog_analytics import PosthogEventSink

        self._posthog_recorder = posthog_recorder or PosthogEventSink()
        self._state_path = state_path
        self._installation_state_path = installation_state_path
        self._app_version = str(app_version)
        self._platform = installation_platform(platform_name)
        self._release_channel = release_channel(app_version)
        self._baseline_permitted = baseline_permitted
        # True while this launch's analytics policy refresh is still running:
        # record as usual, but send nothing until the answer is known. If it
        # turns analytics off, set_enabled(False) clears what was held.
        self._policy_pending = policy_pending
        self._baseline_recorder = baseline_recorder or self._send_baseline
        self._baseline_pending: dict[str, int] = {}
        self._enabled = bool(enabled)
        self._consent_generation = 0
        credential_owner = TelemetryCredentialOwner(installation_state_path.parent)
        self._d1_recorder = (
            (lambda event: credential_owner.event(event.public_payload()))
            if d1_recorder is _post_d1_event
            else d1_recorder
        )
        self._diagnostic = diagnostic or (lambda _message: None)
        self._session_id = _valid_uuid(session_id or uuid.uuid4())
        self._provider_session_epoch: str | None = None
        self._provider_session_id: str | None = None
        self._provider_sequence = 0
        self._provider_started = time.monotonic()
        self._recorded_dedupe_ids: set[str] = set()
        self._attempt_started: dict[str, float] = {}
        self._attempt_queued: dict[str, float] = {}
        self._last_settings_snapshot: dict[str, str] | None = None
        self._hardware_dimensions: dict[str, str] = {}
        self._feature_observed: set[tuple[str, str]] = set()
        self._operation_steps: dict[tuple[str, str], tuple[str, int]] = {}
        self._observation_drops = 0
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._flush_requested = False
        self._consent_cache: dict[str, tuple[Any, Any]] = {}
        self._consent_cache_thread: int | None = None

    def _send_baseline(self, payload: dict[str, Any]) -> bool:
        if not telemetry_collection_allowed() or not self._baseline_permitted():
            return False
        request = urllib.request.Request(
            SITE_ORIGIN + "/api/telemetry/baseline",
            data=json.dumps(payload, separators=(",", ":")).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with telemetry_urlopen(request, timeout=4.0) as response:
                return response.status == 200
        except (OSError, ValueError):
            return False  # Ambiguous outcomes are never retried or persisted.

    def record_baseline(self, metric: str) -> bool:
        if (
            self._platform not in {"macos", "windows", "linux"}
            or re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", self._app_version) is None
        ):
            return False
        if metric not in {
            "app_started",
            "run_completed",
            "run_failed",
            "local_conversion_completed",
            "local_conversion_failed",
        }:
            return False
        if not telemetry_collection_allowed() or not (
            self._baseline_permitted() or self._policy_pending()
        ):
            return False
        with self._lock:
            self._baseline_pending[metric] = min(
                100, self._baseline_pending.get(metric, 0) + 1
            )
        self.flush_async()
        return True

    def flush_counts(self, timeout_seconds: float = 1.0) -> bool:
        """Send pending anonymous counts now, waiting at most the timeout.

        A send already running may hold counts it took from the queue, so wait
        for it too; it starts no new retries of saved events.
        """
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        running = self._worker
        if running is not None and running.is_alive():
            running.join(timeout=max(0.0, deadline - time.monotonic()))
        if not self._baseline_pending:
            return running is None or not running.is_alive()
        worker = threading.Thread(
            target=self._flush_baseline, name="vodforge-counts", daemon=True
        )
        worker.start()
        worker.join(timeout=max(0.0, deadline - time.monotonic()))
        return not worker.is_alive()

    def _flush_baseline(self) -> None:
        if self._policy_pending():
            return  # Held until the policy answer decides.
        with self._lock:
            pending, self._baseline_pending = self._baseline_pending, {}
        for metric, count in pending.items():
            if not telemetry_collection_allowed() or not self._baseline_permitted():
                return
            try:
                self._baseline_recorder(
                    {
                        "schema_version": 1,
                        "platform": self._platform,
                        "app_version": self._app_version,
                        "metric": metric,
                        "count": count,
                    }
                )
            except Exception:  # noqa: BLE001 - counter failure cannot block optional delivery
                self._diagnostic(
                    "Basic app count not confirmed; discarded without retry"
                )

    def _consent_files_signature(self) -> tuple[Any, ...] | None:
        """Identity, size and time of the files the analytics choice is read from.

        Every save replaces a file (a new identity), so any change to the choice
        changes this signature.
        """
        directory = self._installation_state_path.parent
        signature: list[Any] = []
        for name in ("settings.json", "installation.json", "analytics-consent.json"):
            try:
                status = (directory / name).stat()
            except FileNotFoundError:
                signature.append(None)
            except OSError:
                return None
            else:
                signature.append((status.st_ino, status.st_size, status.st_mtime_ns))
        return tuple(signature)

    def _consent_cached(self, name: str, compute: Callable[[], Any]) -> Any:
        """Within one delivery pass, re-read the choice only when its files change.

        A pass checks the choice several times per event, and each check read
        three files; replaying a full outbox took about 15 s on Windows.
        """
        cache = (
            self._consent_cache
            if self._consent_cache_thread == threading.get_ident()
            else None
        )
        if cache is None:
            return compute()
        signature = self._consent_files_signature()
        if signature is not None:
            hit = cache.get(name)
            if hit is not None and hit[0] == signature:
                return hit[1]
        value = compute()
        if signature is not None:
            cache[name] = (signature, value)
        return value

    def _permitted(self) -> tuple[bool, str | None]:
        if not telemetry_collection_allowed() or not self._enabled:
            return False, None
        return self._consent_cached("permitted", self._read_permitted)

    def _read_permitted(self) -> tuple[bool, str | None]:
        try:
            state = load_or_create_installation_state(self._installation_state_path)
        except (InstallationIdentityError, OSError):
            return False, None
        return analytics_allowed(self._installation_state_path.parent), state.install_id

    def _consent_epoch(self) -> str | None:
        return self._consent_cached("epoch", self._read_consent_epoch)

    def _read_consent_epoch(self) -> str | None:
        value = (
            AnalyticsConsentOwner(self._installation_state_path.parent)
            .snapshot()
            .get("collection_epoch")
        )
        return _valid_uuid(value, version=4) if value is not None else None

    def _posthog_epoch(self) -> str | None:
        if not getattr(self._posthog_recorder, "enabled", False):
            return None
        return self._consent_cached("posthog_epoch", self._read_posthog_epoch)

    def _read_posthog_epoch(self) -> str | None:
        try:
            owner = AnalyticsConsentOwner(self._installation_state_path.parent)
            value = owner.snapshot().get("posthog_epoch")
            return (
                _valid_uuid(value, version=4)
                if owner.posthog_allowed and value
                else None
            )
        except (OSError, ValueError, RuntimeError):
            return None

    def _mirror_posthog(self, event: ProductTelemetryEvent, generation: int) -> bool:
        if event.posthog_attempted or event.posthog_epoch is None:
            return True
        if (
            not self._delivery_permitted(event, generation)
            or event.posthog_epoch != self._posthog_epoch()
        ):
            return True  # Provider revocation/reenrollment cannot replay old events.
        if event.posthog_retry_at > time.time():
            return False
        try:
            recorder = (
                getattr(self._posthog_recorder, "first_run_confirmed", None)
                if event.posthog_first_run
                else self._posthog_recorder
            )
            if callable(recorder) and recorder(event):
                return True
            self._diagnostic(
                "Additional analytics delivery not confirmed; bounded retry retained"
            )
        except Exception:  # noqa: BLE001 - optional sink must never stop custom delivery
            self._diagnostic(
                "Additional analytics delivery failed; bounded retry retained"
            )
        return False

    def _provider_context(self) -> dict[str, Any]:
        """Immutable local outbox context; never added to the first-party envelope."""
        from .posthog_analytics import new_session_id, valid_qa_run_id

        epoch = self._posthog_epoch()
        if epoch is None:
            return {}
        with self._lock:
            if epoch != self._provider_session_epoch:
                self._provider_session_epoch = epoch
                self._provider_session_id = new_session_id()
                self._provider_sequence = 0
                self._provider_started = time.monotonic()
            self._provider_sequence += 1
            return {
                "posthog_session_id": self._provider_session_id,
                "posthog_sequence": self._provider_sequence,
                "posthog_elapsed_ms": min(
                    86400000,
                    max(0, int((time.monotonic() - self._provider_started) * 10) * 100),
                ),
                "posthog_qa_run_id": valid_qa_run_id(
                    os.environ.get("VODFORGE_POSTHOG_QA_RUN", "")
                ),
            }

    def posthog_admission_epoch(self) -> tuple[str, str | None] | None:
        try:
            provider = self._posthog_epoch() if self.permitted() else None
            return (provider, self._consent_epoch()) if provider is not None else None
        except (OSError, ValueError, RuntimeError):
            return None  # Optional mirror admission cannot block first-party startup.

    def mirror_first_run_confirmed(
        self, install_id: str, epoch: tuple[str, str | None] | None
    ) -> bool:
        """Only called after a new first-party first-run acknowledgement."""
        permitted, current_install_id = self._permitted()
        if not permitted or current_install_id != install_id:
            return False
        callback = getattr(self._posthog_recorder, "first_run_confirmed", None)
        if (
            not callable(callback)
            or epoch is None
            or epoch != self.posthog_admission_epoch()
        ):
            return False
        event = ProductTelemetryEvent(
            event_id=str(
                uuid.uuid5(uuid.NAMESPACE_URL, "vodforge:first-run:" + install_id)
            ),
            install_id=install_id,
            event_name="app_opened",
            occurred_at=datetime.now(timezone.utc).isoformat(),
            app_version=self._app_version,
            platform=self._platform,
            release_channel=self._release_channel,
            **self._provider_context(),
            consent_epoch=self._consent_epoch(),
            posthog_epoch=epoch[0],
            posthog_first_run=True,
            d1_delivered=True,  # Canonical first-launch endpoint already acknowledged.
        )
        try:
            with self._lock:
                if epoch != self.posthog_admission_epoch():
                    return False
                events = _load_outbox(self._state_path)
                if any(item.event_id == event.event_id for item in events):
                    return True
                if len(events) >= _admission_limit(MAX_OUTBOX_EVENTS, event.event_name):
                    self._diagnostic(
                        "first-run provider mirror not admitted: outbox full"
                    )
                    return False
                _save_outbox(
                    self._state_path, [*events, event], admitting=event.event_name
                )
            self.flush_async()
            return True
        except (OSError, ValueError, RuntimeError):
            self._diagnostic(
                "Additional analytics first-run admission failed; "
                "usage acknowledgement retained"
            )
            return False

    def permitted(self) -> bool:
        """Expose the current privacy decision for detached operation handoffs."""
        return self._permitted()[0]

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            if self._enabled != bool(enabled):
                self._consent_generation += 1
            self._enabled = bool(enabled)
            if not self._enabled:
                self._provider_session_epoch = None
                self._feature_observed.clear()
                self._operation_steps.clear()
                self._observation_drops = 0
                self._last_settings_snapshot = None
                self._attempt_started.clear()
                self._attempt_queued.clear()
                try:
                    _save_outbox(self._state_path, [])
                except OSError as exc:
                    self._diagnostic(
                        f"product telemetry outbox could not be cleared: {type(exc).__name__}"
                    )
                return
        self.flush_async()

    def record(
        self,
        event_name: ProductEventName,
        *,
        dedupe_key: str | None = None,
        run_kind: RunKind | None = None,
        output_type: OutputKind | None = None,
        failure_reason: str | None = None,
        failure_detail: dict[str, Any] | None = None,
        attempt_key: str | None = None,
        retry_key: str | None = None,
        feature: str | None = None,
        action: str | None = None,
        dimensions: Mapping[str, str] | None = None,
    ) -> bool:
        clean_dimensions = validate_dimensions(dimensions)
        validate_operation_fields(feature, clean_dimensions, action)
        if event_name == "feature_used":
            if feature not in FEATURE_ACTIONS or action not in FEATURE_ACTIONS[feature]:
                raise ValueError("unsupported telemetry feature action")
        elif feature is not None or action is not None:
            raise ValueError("unexpected telemetry feature action")
        if retry_key is not None and (attempt_key is None or retry_key == attempt_key):
            raise ValueError("invalid telemetry retry relationship")
        if event_name not in _EVENT_NAMES:
            raise ValueError("unsupported product telemetry event")
        if failure_detail is not None and not _supports_failure(
            event_name, action, feature
        ):
            raise ValueError("unexpected failure detail")
        detail = (
            validate_failure_detail(failure_detail)
            if failure_detail is not None
            else None
        )
        if detail is not None:
            if failure_reason is not None and failure_reason != detail.reason:
                raise ValueError("conflicting failure reason")
            failure_reason = detail.reason
        if failure_reason is not None and (
            failure_reason not in FAILURE_REASONS
            or not _supports_failure(event_name, action, feature)
        ):
            raise ValueError("unsupported failure reason")
        if run_kind is not None and run_kind not in _RUN_KINDS:
            raise ValueError("unsupported product telemetry run kind")
        if output_type is not None and output_type not in _OUTPUT_KINDS:
            raise ValueError("unsupported product telemetry output type")
        if event_name in {
            "run_completed",
            "run_failed",
            "local_conversion_completed",
            "local_conversion_failed",
        }:
            self.record_baseline(event_name)
        with self._lock:
            permitted, install_id = self._permitted()
            generation = self._consent_generation
            try:
                consent_epoch = self._consent_epoch()
            except (ValueError, OSError):
                return False
        if not permitted or install_id is None:
            return False
        if event_name == "app_opened" or _supports_failure(event_name, action, feature):
            from .version import read_build_revision

            with self._lock:
                hardware = dict(self._hardware_dimensions)
            clean_dimensions = validate_dimensions(
                {
                    **clean_dimensions,
                    **system_dimensions(),
                    **resource_dimensions(),
                    **hardware,
                    "build_revision": read_build_revision(),
                }
            )
        now = time.monotonic()
        with self._lock:
            if attempt_key:
                if (
                    event_name == "run_queued"
                    and len(self._attempt_queued) < MAX_OUTBOX_EVENTS
                ):
                    self._attempt_queued.setdefault(attempt_key, now)
                if event_name in _STARTS:
                    if len(self._attempt_started) < MAX_OUTBOX_EVENTS:
                        self._attempt_started.setdefault(attempt_key, now)
                    queued = self._attempt_queued.pop(attempt_key, None)
                    if queued is not None:
                        clean_dimensions["wait_bucket"] = time_bucket(now - queued)
                elif event_name in _OUTCOMES:
                    started = self._attempt_started.pop(attempt_key, None)
                    if started is not None:
                        clean_dimensions["processing_bucket"] = time_bucket(
                            now - started
                        )
                elif event_name == "run_dequeued":
                    self._attempt_queued.pop(attempt_key, None)
        identity = dedupe_key or str(uuid.uuid4())
        event_id = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"vodforge:product:{install_id}:{event_name}:{identity}",
            )
        )
        event = ProductTelemetryEvent(
            event_id=event_id,
            consent_epoch=consent_epoch,
            posthog_epoch=self._posthog_epoch(),
            install_id=install_id,
            event_name=event_name,
            occurred_at=datetime.now(timezone.utc).isoformat(),
            app_version=self._app_version,
            platform=self._platform,
            release_channel=self._release_channel,
            run_kind=run_kind,
            output_type=output_type,
            failure_reason=(failure_reason or "unknown")
            if _supports_failure(event_name, action, feature)
            else None,
            failure_detail=detail,
            attempt_id=attempt_identifier(install_id, attempt_key)
            if attempt_key
            else None,
            retry_of=attempt_identifier(install_id, retry_key) if retry_key else None,
            feature=feature,
            action=action,
            dimensions=clean_dimensions,
            **self._provider_context(),
        )
        with self._lock:
            if generation != self._consent_generation or not self._permitted()[0]:
                return False
            if dedupe_key is not None and event_id in self._recorded_dedupe_ids:
                self.flush_async()
                return True
            try:
                events = _load_outbox(self._state_path)
            except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
                self._diagnostic(
                    f"product telemetry outbox could not be loaded: {type(exc).__name__}"
                )
                return False
            if generation != self._consent_generation or not self._permitted()[0]:
                return False
            try:
                if consent_epoch != self._consent_epoch():
                    return False
            except (ValueError, OSError):
                return False
            if any(candidate.event_id == event.event_id for candidate in events):
                if dedupe_key is not None:
                    self._recorded_dedupe_ids.add(event_id)
                self.flush_async()
                return True
            # Keep a single unacknowledged heartbeat per installation and
            # permission epoch. Leave its timestamp and ID alone, even if a send
            # is in flight. A resumed connection should still drain the queue.
            if (
                feature == "application_lifecycle"
                and action == "heartbeat"
                and any(
                    item.feature == feature
                    and item.action == action
                    and not item.d1_delivered
                    and item.install_id == event.install_id
                    and item.consent_epoch == event.consent_epoch
                    and item.posthog_epoch == event.posthog_epoch
                    and item.release_channel == event.release_channel
                    and item.app_version == event.app_version
                    for item in events
                )
            ):
                self.flush_async()
                return False
            limit = _admission_limit(MAX_OUTBOX_EVENTS, event_name)
            retired = None
            if len(events) == limit:
                # A provider outage cannot consume all custom admission slots.
                # Retire only an already custom-acknowledged provider backlog
                # item, with an explicit diagnostic rather than a false ack.
                retired = next((item for item in events if item.d1_delivered), None)
                if retired is not None:
                    events = [
                        item for item in events if item.event_id != retired.event_id
                    ]
            if len(events) >= limit:
                self._diagnostic(
                    "product telemetry outbox is full; event was not retained"
                )
                # A recovered connection must be able to drain the retained
                # events even though this new event cannot be admitted.
                self.flush_async()
                return False
            try:
                _save_outbox(self._state_path, [*events, event], admitting=event_name)
            except (OSError, ValueError) as exc:
                self.flush_async()
                self._diagnostic(
                    f"product telemetry event could not be retained: {type(exc).__name__}"
                )
                return False
            if retired is not None:
                self._diagnostic(
                    "provider retry backlog at capacity; oldest custom-acknowledged item discarded"
                )
            if dedupe_key is not None:
                # Delivery removes the outbox row, but repeated callbacks must
                # not recreate the same ID with a different timestamp.
                self._recorded_dedupe_ids.add(event_id)
        self.flush_async()
        return True

    def _bound_consent(self) -> Callable[[], bool] | None:
        with self._lock:
            if not self._permitted()[0]:
                return None
            generation, session = self._consent_generation, self._session_id
            try:
                epoch = self._consent_epoch()
            except (OSError, ValueError):
                return None
            # The initial granted epoch is legitimately None. Revocation
            # persists a new UUID, so None is still an original-context token.

        def current() -> bool:
            with self._lock:
                try:
                    return (
                        generation == self._consent_generation
                        and session == self._session_id
                        and self._permitted()[0]
                        and epoch == self._consent_epoch()
                    )
                except (OSError, ValueError):
                    return False

        return current

    def bind_feature(self, feature: str) -> Callable[..., bool] | None:
        """Bind actual asynchronous presentation to its original consent context."""
        if feature not in FEATURE_ACTIONS or feature in OPERATION_FEATURES:
            raise ValueError("unsupported feature observation")
        current = self._bound_consent()
        if current is None:
            return None

        def record(action: str, *, dimensions: Mapping[str, str] | None = None) -> bool:
            with self._lock:
                return bool(
                    current()
                    and self.record_feature(feature, action, dimensions=dimensions)
                )

        return record

    def bind_operation(
        self, feature: str, *, operation_key: str
    ) -> BoundProductOperation | None:
        """Bind before asynchronous work; re-grant never adopts prior work."""
        if feature not in OPERATION_FEATURES:
            raise ValueError("unsupported operation observation")
        _valid_uuid(operation_key, version=4)
        current = self._bound_consent()
        if current is None:
            return None

        def record(
            action: str,
            dimensions: Mapping[str, str],
            *,
            failure_detail: FailureDiagnostic | None = None,
        ) -> bool:
            with self._lock:
                if not current():
                    return False
                return self.record_operation(
                    feature,
                    action,
                    operation_key=operation_key,
                    dimensions=dimensions,
                    failure_detail=failure_detail,
                )

        return BoundProductOperation(current, record)

    def record_operation(
        self,
        feature: str,
        action: str,
        *,
        operation_key: str,
        attempt_key: str | None = None,
        retry_key: str | None = None,
        dimensions: Mapping[str, str] | None = None,
        failure_detail: FailureDiagnostic | None = None,
    ) -> bool:
        """Bounded observations, ordered within one consent/session operation.

        The caller supplies a random UUID from the actual operation owner, never
        a source URL, media identifier or a content-derived hash. Delivery order
        is not execution order; missing ordinals remain missing evidence.
        """
        from .version import read_build_revision

        if (
            feature not in OPERATION_FEATURES
            or action not in OPERATION_FEATURES[feature]
        ):
            raise ValueError("unsupported operation observation")
        random_key = _valid_uuid(operation_key, version=4)
        with self._lock:
            permitted, install_id = self._permitted()
            if not permitted or install_id is None:
                return False
            key = (feature, random_key)
            operation_id, previous_step = self._operation_steps.get(
                key, (str(uuid.uuid4()), 0)
            )
            step = previous_step + 1
            if step > 64:
                self._observation_drops = min(10000, self._observation_drops + 1)
                return False
            if (
                key not in self._operation_steps
                and len(self._operation_steps) >= MAX_OUTBOX_EVENTS
            ):
                self._operation_steps.pop(next(iter(self._operation_steps)))
            self._operation_steps[key] = (operation_id, step)
            try:
                accepted = self.record(
                    "feature_used",
                    feature=feature,
                    action=action,
                    attempt_key=attempt_key,
                    retry_key=retry_key,
                    dimensions={
                        **dict(dimensions or {}),
                        "instrumentation": "diagnostics_v1",
                        "build_revision": read_build_revision(),
                        "operation_id": operation_id,
                        "operation_step": str(step),
                        "observation_drop_count": str(self._observation_drops),
                    },
                    failure_detail=failure_detail.payload() if failure_detail else None,
                )
            except Exception:
                self._observation_drops = min(10000, self._observation_drops + 1)
                raise
            if accepted:
                self._observation_drops = 0
            else:
                self._observation_drops = min(10000, self._observation_drops + 1)
            return accepted

    def record_feature(
        self, feature: str, action: str, *, dimensions: Mapping[str, str] | None = None
    ) -> bool:
        """Record engagement once per session/action; avoid text-entry event floods."""
        if not self._permitted()[0]:
            return False
        key = (feature, action)
        with self._lock:
            if (
                feature == "settings"
                and dict(dimensions or {}) == self._last_settings_snapshot
            ):
                self.flush_async()
                return True
            if feature not in {"updater", "settings"} and key in self._feature_observed:
                self.flush_async()
                return True
            accepted = self.record(
                "feature_used", feature=feature, action=action, dimensions=dimensions
            )
            if accepted:
                self._feature_observed.add(key)
                if feature == "settings":
                    self._last_settings_snapshot = dict(dimensions or {})
            return accepted

    def record_app_opened(self) -> bool:
        return self.record("app_opened", dedupe_key=self._session_id)

    def observe_nvidia_driver(self, value: str) -> None:
        """Reuse the app's capability probe; no extra process or telemetry event."""
        bounded = validate_dimensions({"nvidia_driver": value, "gpu_vendor": "nvidia"})
        with self._lock:
            self._hardware_dimensions = bounded

    def flush_async(self) -> None:
        with self._lock:
            if not self._enabled and not self._baseline_pending:
                return
            if self._worker is not None and self._worker.is_alive():
                self._flush_requested = True
                return
            self._flush_requested = False
            self._worker = threading.Thread(
                target=self._flush_worker,
                name="vodforge-product-telemetry",
                daemon=True,
            )
            self._worker.start()

    def _flush_worker(self) -> None:
        try:
            while True:
                self._flush_baseline()
                self._flush()
                with self._lock:
                    if not self._flush_requested:
                        # Retire under the same lock used by producers: a new
                        # request must either wake this worker or start another.
                        self._worker = None
                        return
                    self._flush_requested = False
        except Exception as exc:  # noqa: BLE001 - optional sink must not escape the worker
            self._diagnostic(f"product telemetry delivery paused: {type(exc).__name__}")
        finally:
            with self._lock:
                if self._worker is threading.current_thread():
                    self._worker = None

    def _delivery_permitted(
        self, event: ProductTelemetryEvent, generation: int
    ) -> bool:
        # Check again between sinks; an already in-flight request cannot be unsent.
        with self._lock:
            if generation != self._consent_generation or not self._permitted()[0]:
                return False
            try:
                return event.consent_epoch == self._consent_epoch()
            except (ValueError, OSError):
                return False

    def _flush(self) -> None:
        if self._policy_pending():
            return  # Durable events wait in the outbox for the policy answer.
        self._consent_cache = {}
        self._consent_cache_thread = threading.get_ident()
        try:
            self._flush_pass()
        finally:
            self._consent_cache_thread = None
            self._consent_cache = {}

    def _flush_pass(self) -> None:
        """Deliver queued events, saving the outbox every few events.

        Saving after each one rewrote the whole outbox per event. A crash between
        saves resends at most a batch, and the server ignores repeated event IDs.
        """
        visited: set[str] = set()
        # event_id -> updated event, or None once it is to be removed.
        pending: dict[str, ProductTelemetryEvent | None] = {}
        events: list[ProductTelemetryEvent] | None = None

        def commit() -> None:
            if not pending:
                return
            with self._lock:
                latest = _load_outbox(self._state_path)
                _save_outbox(
                    self._state_path,
                    [
                        pending[item.event_id] or item
                        if item.event_id in pending
                        else item
                        for item in latest
                        if not (
                            item.event_id in pending and pending[item.event_id] is None
                        )
                    ],
                )
            pending.clear()

        try:
            while True:
                if len(pending) >= OUTBOX_SAVE_BATCH:
                    commit()
                    events = None
                permitted, _install_id = self._permitted()
                if not permitted:
                    return
                with self._lock:
                    if events is None:
                        try:
                            events = _load_outbox(self._state_path)
                        except (
                            OSError,
                            UnicodeError,
                            ValueError,
                            json.JSONDecodeError,
                        ) as exc:
                            self._diagnostic(
                                "product telemetry outbox could not be loaded: "
                                f"{type(exc).__name__}"
                            )
                            return
                    current = [
                        pending.get(item.event_id) or item
                        for item in events
                        if not (
                            item.event_id in pending and pending[item.event_id] is None
                        )
                    ]
                    if not current:
                        return
                    provider_epoch = self._posthog_epoch()
                    event = next(
                        (
                            item
                            for item in current
                            if item.event_id not in visited
                            and (
                                not item.d1_delivered
                                or item.posthog_attempted
                                or item.posthog_epoch != provider_epoch
                                or item.posthog_retry_at <= time.time()
                            )
                        ),
                        None,
                    )
                    if event is None:
                        return
                    visited.add(event.event_id)
                    generation = self._consent_generation
                    try:
                        epoch = self._consent_epoch()
                        if event.consent_epoch != epoch:
                            pending[event.event_id] = None
                            self._diagnostic(
                                "pre-revocation telemetry discarded; not delivered"
                            )
                            continue
                    except (ValueError, OSError):
                        self._diagnostic(
                            "telemetry consent epoch unavailable; delivery paused"
                        )
                        return
                    # Privacy retention matches server acceptance. Expiration is a
                    # local discard, never a fabricated delivery acknowledgement.
                    if (
                        datetime.now(timezone.utc)
                        - datetime.fromisoformat(
                            event.occurred_at.replace("Z", "+00:00")
                        )
                    ).total_seconds() > 30 * 86400:
                        pending[event.event_id] = None
                        self._diagnostic(
                            "expired telemetry event discarded after 30 days"
                        )
                        continue
                if not self._delivery_permitted(event, generation):
                    return
                try:
                    d1_delivered = event.d1_delivered or self._d1_recorder(event)
                except RejectedTelemetryEvent:
                    pending[event.event_id] = None
                    self._diagnostic(
                        "permanently rejected telemetry event discarded; not delivered"
                    )
                    continue
                if not self._delivery_permitted(event, generation):
                    return
                posthog_attempted = self._mirror_posthog(event, generation)
                if not self._delivery_permitted(event, generation):
                    return
                failures = event.posthog_failures
                retry_at = event.posthog_retry_at
                if not posthog_attempted and retry_at <= time.time():
                    failures = min(30, failures + 1)
                    retry_at = time.time() + min(3600, 30 * (2 ** min(7, failures - 1)))
                delivery_complete = d1_delivered and posthog_attempted
                pending[event.event_id] = (
                    None
                    if delivery_complete
                    else replace(
                        event,
                        d1_delivered=d1_delivered,
                        posthog_attempted=posthog_attempted,
                        posthog_failures=failures,
                        posthog_retry_at=retry_at,
                    )
                )
                if not d1_delivered:
                    return
        finally:
            # A revocation that cleared the outbox (set_enabled(False)) cannot
            # be undone here: commit only touches events still present.
            commit()

    def shutdown(self, timeout_seconds: float = 1.0) -> bool:
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=max(0.0, timeout_seconds))
        return worker is None or not worker.is_alive()
