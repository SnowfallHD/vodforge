# Telemetry readiness and practical limits

## Consent and diagnostic boundaries

Settings has one **Share usage analytics** switch for first-party and PostHog
delivery. An unresolved or opt-in region requires a grant before collection.
Automatic failure reports carry bounded causes and format-selection facts. The
support form offers separate, unchecked choices for diagnostic data and a
source URL. Review shows the user which information will accompany the report.
[Failure and feedback](welcome-feedback-reviews.md) · [Event contract](telemetry-features.md)

| Observation | Interpretation |
| --- | --- |
| Navigation and playback | Repeated core visits, player errors and completed playback have distinct events. Elapsed time, stage and a bounded Qt error category help locate a fault. |
| Failing export | Source classification, candidate counts and enabled options help distinguish an empty format list from a rejected one. A video, path or raw error can only be investigated with information the user chooses to share. |
| Missing observation | Consent refusal, a crash before persistence, an offline device, a full queue or no later launch can leave a gap. Counts describe participating installations and sessions. |
| Queue and replay | The local outbox is bounded to 256 events, 512 KiB and 30 days. Operations retain up to 64 ordered steps. Withdrawal cancels optional delivery. |

## Packaged verification

Drive the signed app into a genuine failure with consent enabled and disabled.
Reconcile the enabled event IDs and bounded fields with the isolated preview
receiver. Check both local storage and the receiver after refusal and withdrawal.
Keep the original evidence for each platform, version and artifact.
[Release verification](../engineering-quality/TELEMETRY_RELEASE_GATE.md) · [Desktop analytics](posthog-desktop-contract.md)

## Update interpretation and startup

The frozen Qt app schedules its first check on the next event-loop turn (zero
intentional delay). Active work no longer postpones this check. A concurrent
updater operation retries after 30 seconds. The actual HTTP result can take time;
zero-delay scheduling does not promise an instantaneous network response.
Installation still waits for active and queued work to finish.

Only an explicit Later records deferral. Closing the popup records dismissal with
unknown intent. Available is provider discovery; shown requires the actual popup.
A helper handoff is not success. Relaunched requires the existing executable-byte
receipt verification, and a Repair failure never records repair completion.
Attempts started without permission, or revoked before settlement, cannot adopt a
later grant. Automatic private sources, raw messages, paths and credentials remain
excluded.

The maintained D1 reports (`docs/telemetry-update-analysis.sql` in the separate
website repository) are exercised against actual producer fixtures and exact stored rows. They
classify missing later observations as unknown. Older releases contribute only the events their version supports.
