# Desktop analytics contract, schema 2

With usage analytics enabled, VODForge can send events to its own service
and a limited set of event properties to PostHog's US ingestion endpoint.
The [privacy notice](https://getvodforge.com/privacy/) describes the official
distribution. For a fork, review [service configuration](forking.md#give-your-build-its-own-identity)
before distributing a build.

## Consent and build policy

**Share usage analytics** controls both destinations. An explicit choice
updates both preferences together. If either preference in an older profile
records a refusal, migration preserves the refusal for both. A failed save
disables collection for the session and shows a warning.

- Turning the switch off, declining the consent question or quitting while
  the question is open stops analytics, including launch policy requests
  and legacy counts. A later regional default cannot override a refusal.
- Without an explicit choice, provider reporting requires a resolved, current
  regional policy with both `mode=default-on` and `posthog_mode=default-on`.
  Unknown or missing provider policy requires opt-in. Refreshing a policy
  preserves explicit choices.
- A privacy request started from Help can fetch the policy once. It cannot
  grant permission. Updates, announcements and explicit support submissions
  have separate purposes. See [privacy and usage analytics](../README.md#privacy-and-usage-analytics).
- Production collection requires a build with the production policy. The
  provider must also match the packaged public key, project and allowed host.
  Source runs and marked test sessions cannot enable production delivery.
  Isolated preview reporting requires a packaged build, separate profile and
  explicit authorization. The preview does not mirror events to PostHog.

See [consent](../yt_downloader/analytics_consent.py), [build policy](../yt_downloader/telemetry_policy.py)
and [provider configuration and payloads](../yt_downloader/posthog_analytics.py).

## Identity and traffic classification

The provider receives an event projection. The app excludes media identifiers,
URLs, titles, filenames, searches, notes, credentials and free-form errors.
Desktop analytics do not include recordings, screenshots, audio, video or
accessibility trees.

| Field | Interpretation |
| --- | --- |
| `distinct_id` | `vf_install_` followed by the SHA-256 of `vodforge:posthog:installation:` and the installation UUID. The raw installation ID stays out of provider events. This is a pseudonymous installation, independent of website analytics. |
| `surface`, `schema_version`, `environment` | `desktop`, `2`, `production`. The environment describes the ingestion destination. |
| `app_version`, `os`, `architecture`, `release_channel` | Build context. Channels are `production`, `development` and `test`. A supplied build revision must be a 40-character hexadecimal commit ID. |
| `$session_id`, `event_sequence`, `session_elapsed_ms` | Provider-only UUIDv7, bounded sequence and elapsed time in 100 ms steps capped at 24 hours. A new process or provider consent period starts a new session. Queued events retain their original context. |
| `attempt_id`, `retry_of`, `operation_id`, `operation_step` | Opaque attempt and retry links plus ordered operation steps where available. See [event fields](telemetry-features.md#schema-v2). |
| `is_test`, `measurement_scope` | Exclude test channels, `is_test=true` and `measurement_scope=qa` from adoption estimates. Older QA traffic may lack those labels. Check first-party test exclusions independently. |

The client requests no person profiles or GeoIP processing and sets the IP
property to `0.0.0.0`. Network requests still reveal connection metadata to the
service. There is no alias to a browser, referral or user account.

A labeled test payload can carry a UUID4 in `qa_run_id` and `validation_id`,
the original channel in `build_release_channel` and `release_channel=test`.
These fields identify fixtures and historical traffic. A QA label never
authorizes production traffic.

## Events and measurement

Provider event names use the `vf_app_` prefix. The [event client](../yt_downloader/product_telemetry.py)
defines the full list. The [feature contract](telemetry-features.md) specifies
the allowed actions, dimensions and diagnostic categories.

| Observation | What can be inferred |
| --- | --- |
| `vf_app_first_run_confirmed` | A new first-launch acknowledgment succeeded while provider permission was still valid. Older launches are never backfilled. |
| `vf_app_app_opened` | An observed launch with permission. Later launches or exports after 1, 7 or 30 days can describe retention for that installation. Identity resets break continuity. |
| Run and local conversion events | Separate queued, started, stopped, failed and completed work. Check the outcome for partial results. A run can produce multiple exports. |
| `vf_app_media_exported`, `vf_app_playback_started` | An export or playback start. The first observed export can measure activation among participating installations. Neither event counts installations or unique people. |
| `vf_app_feature_used` | An allowed feature action, including navigation, recovery, processing and update stages. Missing dimensions remain unknown. |

[Application lifecycle](../yt_downloader/application_lifecycle.py) records
session start, readiness, foreground and background transitions, screen views,
heartbeats and best-effort session end. Readiness includes initialization and
policy wait. It cannot measure the first painted frame. Heartbeats begin after
five minutes, then occur at most once per half hour. A pending marker for a
confirmed dead process can indicate an unclean exit. It cannot distinguish a
crash from a forced quit, operating system shutdown or power loss.

Two provider events describe alternate views of the same observation.
Count each underlying action once.

- A `screen_viewed` event has a `$screen` companion for the initial view or a
  transition between Forge, Library, Watch and Activity.
- An `unhandled_exception` event can have a `$exception` companion. Report at
  most one event per exception category and origin per process. Only fixed
  type, origin and fingerprint information is used. Stack frames are empty.
  Exception messages, tracebacks and local variables stay private. The hooks
  exclude normal process exits and keyboard interrupts. Native crashes are
  outside this mechanism.

The companions use deterministic UUID5 identifiers derived from the original
event ID, so retries reuse their identities. See the provider's
[session format](https://posthog.com/docs/data/sessions) and
[manual exception format](https://posthog.com/docs/error-tracking/installation/manual).

## Delivery and limits

Both destinations use the same durable outbox. The client tracks their
acknowledgments independently. A provider failure cannot repeat an acknowledged
first-party launch or block a later first-party event. Provider retries reuse
event IDs and back off from 30 seconds to one hour. Withdrawal discards pending
provider work from the previous consent period.

The queue holds at most 256 events, 512 KiB and 30 days of pending data.
Routine events can fill 240 slots, starts can use 248 and terminal outcomes
can use all 256. The same proportions apply to bytes. Only one pending
first-party heartbeat is needed for the same installation, version, channel
and permission period. When space runs out, the client can retire an old
provider retry already acknowledged by the first-party service.

Outages and permission changes can leave gaps. Verify stored outcomes
independently for each service. For local regression cases see the
[provider tests](../tests/test_posthog_analytics.py) and
[lifecycle tests](../tests/test_application_lifecycle.py).

## Compatibility with older installations

Schema 2 first shipped in 0.2.6. Keep [compatibility with older clients](telemetry-features.md#compatibility-and-release-order)
when changing the receiver.

**First launch.** The desktop app no longer opens a browser to associate a
launch with a site referral. The website retired that path on November 24,
2026. Installation state retains completed legacy markers and a null token
so clients through 0.2.9 sharing the same profile do not restart the old flow.

**Legacy counts.** Versions 0.2.6–0.2.9 could report coarse app starts, run
completions or failures and local conversion completions or failures in
the US, Switzerland and Australia. The official service disabled this path
for all versions on November 24, 2026. The policy returns
`native_baseline_mode=disabled`. The endpoint rejects requests without storing
the counts. The client compatibility path requires analytics permission and
a fresh positive policy response.

Historical requests used a schema version, platform, app version, metric and
count from 1 to 100. They carried no installation ID. The client kept them in
memory without durable retries. The original service retained daily aggregates
for 30 UTC days and could send closed-day totals to PostHog as
`vf_baseline_daily`. Sum the count field. The aggregate identity represents a
dataset. These totals cannot establish unique people, installations or complete
runs. The first-party retention period does not establish provider retention.
Server request totals are separate from desktop counts.
