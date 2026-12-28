# Desktop analytics contract, schema 2

This is the desktop analytics contract. Shipped in 0.2.6; 0.2.5 and earlier send the older events described in [telemetry features](telemetry-features.md).

## Identity and traffic classification

The US ingestion endpoint receives `surface=desktop`, `schema_version='2'`, `environment=production` (ingestion environment), `app_version`, `os`, `architecture`, existing `release_channel=production|development|test`. Preserve this existing channel taxonomy rather than renaming production to stable. Default `measurement_scope=production`; `is_test` is true for nonproduction channels. An explicitly supplied valid UUID4 `VODFORGE_POSTHOG_QA_RUN` makes provider traffic `release_channel=test`, `measurement_scope=qa`, `is_test=true`, with `qa_run_id` and `validation_id` equal to that controlled label. The original channel becomes `build_release_channel`. Invalid nonempty QA labels disable the configured provider. This label never grants consent or enables telemetry.

Dashboard exclusion: `is_test=true OR measurement_scope=qa OR release_channel=test`, also excluding historical test events without new fields. Controlled QA is technical verification, never adoption. Installation distinct ID is `vf_install_` + SHA256(`vodforge:posthog:installation:` + installation UUID); raw installation IDs never enter PostHog. Website identity remains separate. No alias or guessed browser-to-install/person/cross-device join. Person profiles off, IP override0.0.0.0/GeoIP off. Transport still necessarily reaches the configured provider.

First-party event storage and provider analytics identify QA traffic independently. Exclude verified QA event IDs from first-party adoption counts when the receiver does not carry a QA marker.

$screen and $exception companions have distinct deterministic UUID5s derived from the custom event UUID; retries reuse those IDs.

Provider-only context: `$session_id` UUIDv7, `event_sequence` bounded integer, `session_elapsed_ms` in100ms steps capped24h. Session identity starts per process/provider-consent epoch and changes on revocation/reenrollment; old queued events retain their admitted context. These local outbox fields never enter the first-party event envelope. Existing hashed UUID5 `attempt_id`/`retry_of` and approved operation UUID/step link process events. All closed dimension enums are projected; raw/arbitrary dimensions are discarded. Build revision is only a40hex build-time SHA.

## Events and measurement

Existing names retained: `vf_app_app_opened`, `vf_app_run_started/completed/failed/stopped/queued/dequeued/skipped`, `vf_app_local_conversion_started/completed/failed/stopped`, `vf_app_playback_started`, `vf_app_media_exported`, `vf_app_feature_used`. Meaningful feature actions use the existing closed vocabulary, including navigation, download processing, playback, file operations, retry, recovery and update stages. Processing/wait/media-size/duration are existing coarse bins; unknowns remain absent. Failures expose approved reason/stage/code only.

`vf_app_first_run_confirmed` is emitted only after a newly successful canonical first-launch acknowledgement with retained provider permission. No historical backfill. `app_opened` is per app launch with permission. Activation can be analyzed as first successful `media_exported` per consenting installation, or first-run→completed core operation→export funnel; this is an operational definition, not a completed download or OS-install claim. Same-install D1/D7/D30 retention uses later app_opened/export events. User preference/identity resets leave continuity unknown.

Additive `vf_app_feature_used`, `feature=application_lifecycle`: `session_started`, `session_ended`, `startup_ready`, `unclean_previous_exit`, `unhandled_exception`, `heartbeat` (after five minutes, then at most once per half hour while running), `foreground`, `background`, `screen_viewed`. The view is exactly forge/library/watch/activity, and each real view transition plus the initial current view emits a canonical event and a standard `$screen` companion with `$screen_name`. Both are the same observation; do not sum them. Duration uses `under_10s|under_1m|under_5m|under_30m|under_2h|2h_plus`. Startup_ready is initialization/event-loop readiness with policy wait, NOT first-painted-frame latency. Session end is best effort during normal closure. An owned marker from a confirmed dead process indicates unclean exit; it cannot distinguish crash, force quit, OS termination or power loss. Live/unreadable owners and changed consent epochs are never labeled crashes. Markers contain local PID/create time/consent epochs only, bounded32; no file/media identifiers.

Unhandled exceptions require `exception_kind=type_error|value_error|os_error|runtime_error|memory_error|other` and `exception_origin=main_thread|worker_thread|qt_callback`. Other lifecycle actions forbid these fields. Hook capture chains existing Python/thread hooks and restores only its own hooks; SystemExit/KeyboardInterrupt excluded. One report per kind/origin per process. `$exception` is a companion issue view of the SAME lifecycle exception, not a second failure: static type/value/fingerprint, empty stack frames, no message, traceback, locals, filename, command, source URL, credentials or media. OS/native crashes are not automatically captured; next-launch unclean markers are a limited alternative.

## Native replay and delivery limitations

A disconnected client keeps one pending first-party heartbeat for the same installation, build version, release channel and permission epochs. Routine observations can use 240 of the 256 local event slots. Starts can use 248 and terminal results can use all 256. The same proportions apply to the 512 KiB admission limit. Reconnection attempts continue even when an event cannot be retained. This reduces loss during long runs. An extended outage can still leave gaps. A completion event can describe a partial result. Use its outcome label and count each start separately from file exports.

The desktop app uses Qt Quick. Its analytics describe events within a session.
It does not send recordings, screenshots, audio, video or accessibility trees.
For the event format see [sessions](https://posthog.com/docs/data/sessions) and
[manual exception capture](https://posthog.com/docs/error-tracking/installation/manual).

The existing durable first-party queue remains authoritative. Independent provider delivery reuses that outbox with stable top-level UUIDs and persisted exponential retry (30seconds up to1hour), capped by the existing30-day event lifetime and256-event capacity. Custom acknowledgements are retained and never resent merely because the provider failed; provider backlog does not block later custom delivery. Capacity may retire the oldest already-custom-acknowledged provider item with an explicit local diagnostic so a provider outage cannot prevent custom admission. Newly acknowledged first launches also retain a provider-only durable mirror; they never repost the canonical first-launch acknowledgement. Withdrawal/changed provider epochs discard pending old-provider events. Older already-settled mirrors are not backfilled. Canonical acknowledgement does not mean provider ingestion; actual labeled packaged-app readback is required. Network/blocked-policy/withdrawal/offline sessions can be absent. No full raw logging or replay SDK is enabled. Survey/feature-flag/experiment rollouts require a concrete product purpose and do not justify arbitrary remote settings.

Deploy the first-party validator before enabling new lifecycle actions. A regional
provider default requires a resolved policy with both `mode=default-on` and
`posthog_mode=default-on`. Version 2 refreshes older policy caches while preserving
explicit choices. Missing or unknown provider policy requires opt-in.

## Test traffic

Some historical tests sent events to production. Provider labels alone do not
exclude test traffic from first-party measurements. Verify exclusions separately.
The desktop recognizes the quality, preview, QA profile and provider test markers
even in packaged builds. These disable production delivery. First-party previews
require the corresponding preview key, profile and mode. Missing prerequisites
disable transport. Local status remains available without starting a new identity
or contacting a service.

## Unified app control — 2026-10-15

The current app UI uses one **Share usage analytics** On/Off control for
first-party and provider analytics. There is no separate provider switch or
installation-association status/control in Settings or onboarding. The privacy
policy continues to disclose the processor; internal identifiers are unchanged.
A new explicit On/Off atomically saves both preferences. At Qt startup, any
historical explicit refusal conservatively migrates both preferences to denied;
migration never grants consent. Missing choices continue through the existing
regional-default checks, with no expansion of default-on coverage. Provider/build
availability remains an internal capability restriction. Failed preference saves
disable the session's collection and report Off, with the existing save warning.

## No first-launch browser page or installation link — 2026-11-24

- The app opens no web page on first launch and has no code that links an
  installation to a browser or a referral. `install_attribution.py` is replaced
  by `first_launch.py`, which only reports the first launch and each later
  session to VODForge while analytics are on.
- `AnalyticsConsentOwner` no longer has an attribution permission and ignores
  `attribution_mode` in the policy answer. `settings.json` no longer gains
  `attribution_permission_version` or `usage_scope_version`.
- `installation.json` always records the old link as finished
  (`attribution_claim_opened/confirmed: true`, token `null`), because 0.2.9 and
  earlier read the same file and would otherwise start their own link when run
  on the profile. New profiles carry no `browser_eligible` marker.
- The website removed `/api/attribution/claim/*` and the `/claim` page the same
  day, so released versions that still ask get no answer and open nothing.

## A refusal sends nothing — 2026-11-24

One analytics switch (`AnalyticsConsentOwner.allowed`) governs the launch policy
check and all analytics, including the legacy count path.

- Off in Settings, "No thanks" at the consent question, or quitting while the
  question is open is a refusal (`AnalyticsConsentOwner.declined`).
- After a refusal the app sends no counts, no events, no installation or link
  request, and does not fetch `/api/analytics/policy` at launch. A later
  region default cannot turn analytics on.
- The counts are sent only while analytics are on, and still need their own
  fresh policy answer. The `usage_scope_version` marker no longer permits them.
- A privacy request started from Help fetches the policy once, because the user
  asked; the answer cannot enable anything.
- Region defaults for users who have not refused are unchanged.
- Since 2026-11-24 the server also has the counts switched off for every
  version and region: `/api/analytics/policy` answers
  `native_baseline_mode=disabled` and `POST /api/telemetry/baseline` returns
  403 without storing anything. The app-side path remains and stays unused
  unless the server setting `NATIVE_BASELINE_ENABLED` is turned on again.
  The server's own request totals and their PostHog export continue.

## Historical coarse counts in versions 0.2.6 through 0.2.9

The following describes the October 2026 protocol. The refusal rules above
superseded it on November 24, 2026. The server disabled this endpoint for all versions.

The product telemetry worker admitted five coarse first-party
count metrics: app_started, run_completed, run_failed,
local_conversion_completed, local_conversion_failed. This path was independent
of optional detailed sharing, but required a fresh positive feature-specific
policy response (native_baseline_mode=enabled, native_baseline_version=1,
resolved=true), the existing build/QA transport boundary, and no historical
broad refusal lacking the current usage_scope_version. New explicit On/Off
saves that scope marker; migration never manufactures it. Identical regional
eligibility gives default-Off and new manual-Off the same coarse fields. A
historical broad denial remains the explicitly stricter compatibility case.

Only US, Swiss and Australian policies allowed these counts.
UK, EEA, other and unknown regions disabled them. The server independently enforces its region,
signals, feature flag and registered-version checks. Existing rich default
coverage remains unchanged; cached rich consent policy still works on outage,
while no cached/default mode substitutes for fresh baseline eligibility.

POST /api/telemetry/baseline contains exactly schema_version, platform,
app_version, metric, count(1..100). No credentials, installation/browser/session
IDs, individual event timestamp, source, media data, failure content, operation
ID or extra dimensions. Individual client reports are not mirrored to PostHog.
The server runs scheduled closed UTC-day aggregate exports to PostHog: vf_baseline_daily, fixed distinct_id vf_baseline_aggregate
(a dataset label, never a user), UUIDv5 per day/dimension cell, count for SUM,
and closed surface/metric/route/platform/app_version/status_class/duration_bucket.
No country, source, individual IDs/IP/client timing/raw rows; profiles/GeoIP off,
no aliases/replay. Preview never exports. This describes the October 2026 exporter. Client transport for these reports was first-party only. D1 keeps30UTCdays;
actual provider event retention is unverified, not a30day deletion guarantee. Counts are bounded in
memory, sent once, never persisted or automatically retried after an ambiguous
result; loss/repeated process launches/producer callbacks prevent unique-user,
unique-install, complete-run or exactly-once claims. app_started means a process
observation, not activation. Positive policy expires after24hours in memory;
new processes resolve again. No extra fresh UUID is generated for counts.

Matching server contract aggregates by UTCday/platform/version/metric with
30UTCday retention; separate security processing can use IP and daily keyed
rate-limit hashes. Request headers/network metadata still reach the service;
no assertion of anonymous transport, no processing of arbitrary bodies for
measurement. Existing local UUID, installation facts and optional outbox remain
owned by their existing functionality. Optional Off still revokes/blocks rich
first-party/provider events and queues; desktop replay is absent in every mode.
Backend deployment and exact packaged/native verification are separate gates;
source/intercepted tests do not certify activation or production delivery.
