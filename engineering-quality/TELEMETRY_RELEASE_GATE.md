# Telemetry release gate

For a release, exercise the final signed applications on **macOS and Windows**
against an **isolated preview receiver**. Compare the actions taken in the
interface with the records stored for the test installation. Hold publication
if either platform's evidence is absent, skipped, failed, stale or from a
rebuilt artifact. Test with analytics on, refused and disabled.

See [receiver setup](README.md#receiver-integration-tests) for the source
checks. The preview commands also need authorized read access to the isolated
test service. If you use another backend, review the
[adapter and isolation checks](../docs/forking.md#using-a-different-backend).

## Isolation and final artifacts

Use the normal final production-policy artifact. Do not modify its policy marker,
re-sign it, or substitute a preview rebuild after testing. The explicit combination
`VODFORGE_QUALITY_E2E=1`, `VODFORGE_QA_PREVIEW_TELEMETRY=1`, a valid private
`VODFORGE_QA_ACCESS_KEY`, and an absolute isolated `VODFORGE_QA_PROFILE` routes
telemetry exclusively to the fixed preview host. Production telemetry remains
forbidden. Disabled artifacts cannot be enabled by these flags. The unconditional
`VODFORGE_DISABLE_TELEMETRY=1` switch is retained for the negative journey.

The maintained macOS and Windows launcher supports `packaged-e2e --profile telemetry --telemetry preview`; it sets
an isolated profile and removes the off switch only from its own child environment.
Supply the QA key privately in the parent environment, never in receipts, commands,
source, or the artifact. Windows journeys must use the same explicit environment
and isolated state, retaining native PID/executable/signature and archive receipts.
Do not use a user's normal profile. The existing Windows consent-only driver is
not an all-event release journey and cannot substitute for this gate.

Check that the receiver hostname and database match the isolated test deployment you control. Verify that it has no production routes and has the schema required by the candidate. The shipped harness pins the official preview. In a fork, replace the pinned identities in the client, harness and receiver together, and verify that a production or mismatched target is rejected. Record the receiver revision with the report. Use synthetic test data.

For a Qt candidate, run `fast --with-normal` or `normal --ui qt` so the presentation contract observes
QML image status and the Qt native surface suite. The five Qt presentation
producer cases send bounded roles and counts through the existing telemetry
client to a **local** receiver with the test schema. They exercise shared controls, Library
artwork, the full-cover surface, and resize, including fault recovery with one
operation identity. This source-tier gate does not replace the signed macOS and
signed Windows preview journey below. Image status cannot explain arbitrary
pixel defects; retain screenshot and native visual acceptance for those.

## Required observed journey

### Execution discipline

For macOS, use the maintained native input driver below instead of ad-hoc scripts
under `build/`. It resolves only the attested session PID, checks the exact focused
window, clears inherited shortcut modifiers, and can wait up to five seconds for
an expected dialog transition. Do not resolve `VODForge` by application name:
multiple old QA bundles can share that name and launch the wrong app.

```sh
PYTHONPATH=engineering-quality .venv/bin/python -m quality_harness.native_input \
  --session <journey>/session.json --window-title '<exact current title>' \
  --output <journey>/input-001.json observe
```

Use a fresh output filename for each command. `click` requires `--x`, `--y`,
`--image-width` and `--image-height` in the same displayed image coordinate space;
the driver converts those pixels to desktop points once. Never mix resized image
coordinates with Retina pixel dimensions or a different window's bounds. `key`
accepts `--code <macOS virtual key>` and optional `--command` and `--shift`. For opening Settings,
add `--expect-window 'VODForge Settings'` before `click`; when closing it, target
Settings and add `--expect-closed --expect-window '<main title>'` before `key`.
Use `text --value '<fixture text>'` for native Unicode typing without replacing
the user's clipboard. Text is not copied into the input receipt.
Native file pickers can expose an AXSheet instead of AXFocusedWindow. The driver
accepts only one sheet with an exact same-PID native rectangle match. Discover the
actual picker title, then use Command-Shift-G (`key --code 5 --command --shift`),
native text entry, Return to select the path, and Return to open the selected file.
Observe the sheet transition before proceeding; do not assume a dispatched key worked.
The expected transition must be observed before the next input. If focus differs,
inspect the named window rather than sending keys to any window with the same PID.

The authorized native runner also supports `hover`, `drag`, and `scroll` with explicitly sized image coordinates. Each bounded sequence checks the focused attested window at every sample, saves fresh in-flight frames and geometry, and releases a held button on failure. Drag endpoints must come from the current observed image; scroll uses a bounded pixel delta. These synthetic native traces are separate from physical-device acceptance.

The input receipt reports dispatch, not feature success. Inspect its screenshot,
then use the existing `record-e2e-event` to record a passing observation. A timeout
must retain the failed receipt and must not automatically resend a click or submit
a run again. Native input diagnosis may use an isolated source probe; it never
substitutes for final signed-artifact evidence. Validate a driver correction with
a short repeated dialog/entry cycle before spending another full telemetry journey.

Window identity alone does not prove that a click can reach it. The driver uses
desktop accessibility hit-testing to refuse points covered by another application,
including notifications. Move the isolated QA window clear using native window
controls; do not change the user's notification preferences. Native NSAlert windows
use layer 8, so include those in the input inventory and target their exact title
before returning to the main window. Main-window provenance remains layer 0.
Capture only the selected window. On Windows, check its handle, owning process,
title and dimensions before and after capture. On macOS, pass the verified window
ID to `screencapture -o -l` and check the resulting dimensions. If the click
is blocked or the window changes during capture, retain the failure receipt and
inspect the target window before retrying.

Run producer/lifecycle regressions and targeted native reproductions before building
the next signed candidate. After a runtime fix, first repeat its failing case on
the new artifact; do not spend another full journey before checking that fix.
Preserve rejected artifacts and evidence, but never reuse their receipts as proof
for a replacement artifact.

Use the session's dedicated `slow_input_url` only for cancellation and
`queued_input_url` only for queue advancement. They are deliberately distinct from
the earlier export/preset source, so an existing valid output cannot turn the
first cancellation test into an immediate cache hit. The packaged fixture uses
250 ms per 16 KiB slow-media chunk; ordinary repository scenarios retain their
fast default. Do not wait until completion to capture an active state. Capture
immediately after submission, inspect the image, and require both a real active
run and a queued card before testing cancellation. If a dedicated case was already
completed, preserve its output and use a fresh isolated destination for that case;
do not repeatedly submit a cached source and call it a transfer test.
The recorder checks the existing run journal for active work owned by the current
PID, and for a pending job at the queued checkpoint. This is additional evidence;
it never replaces the required native screenshot or proves visible progress alone.

Select the canonical description-stress export before any other Library item.
The packaged app writes its immutable geometry receipt for the first selected
item in each launch. Record `library_description_observed` immediately: the
recorder validates the receipt's item, description, launch and geometry at that
point, rather than discovering a mismatch after the rest of the journey. Preserve
a rejected receipt; never overwrite it or treat a later screenshot as its repair.
For Qt, use Library → Folders, select the export in Folder Inspector, then open
its Description tab. All Media details can visibly show the description but do
not write the Folder Inspector geometry receipt. On launch 2, revisit that same
Folder Inspector Description view before recording `restart_observed`; the
restart gate requires a separate receipt owned by launch 2.
Pass the exact visible fixture description with `--observed-text` when recording
`restart_observed`; the recorder checks the launch-2 receipt before accepting
that event, while the app is still open.

Before each native dialog action, discover the current window owned by the
attested PID and use its exact title and current bounds. Opening a dialog and
acting inside it are separate steps: verify it is visible first. After one failed
targeting attempt, inspect fresh native state and correct the target instead of
repeating the same coordinates. Bound a window-readiness wait to five seconds;
retain a timeout as an automation failure, not an application failure or passing
observation. Never relaunch the whole candidate solely to recover window focus.

Keep a per-platform action ledger as actions occur, including extra attempts,
cache reuse, retries, and failures. Check the preview records after each feature group
so a missing producer is discovered before the remainder of the journey. Stop
repeating a failed step after two attempts and diagnose the fixture, recorder,
or product owner with retained evidence. Continue independent required checks.
Report a delay or blocker promptly rather than allowing hours of silent retries.
These limits bound wasted retries; they do not waive any release prerequisite.

When reviewing a new receiver, compare its file inventory, enrollment and
product tests, full test names and local event signatures against the
[reviewed catalog](quality_harness/telemetry_catalog.json). Preserve duplicate
counts. Review additions and removals before recording a new set. A successful
test process alone cannot prove the expected cases ran.

For the YouTube access offer, use an isolated profile and an unavailable
source. Verify both `guidance/access_offered` and `guidance/access_opened`
when opening the settings. Keep the test free of account data. In a separate
partial list, verify that changing access before Retry applies the new choice
and preserves the first saved file. Compare hashes, timestamps and export
counts. A reuse must have no new export. Confirm that unrelated sources
receive no YouTube credentials.

Use the recorder's `telemetry` profile, which requires native screenshots for all
producer actions and refusal/disabled observations. Follow its ordered event list:
complete the media actions during the first session, reopen, then capture the
same-version and completed-event readbacks before the negative checks. The
checkpoints below describe the assertions, not an alternate recorder order.

The trace binds the main feature journey to launch 1, same-version reopening to
launch 2, saved-consent refusal after reopening to launch 3, and explicit
telemetry-disabled operation to launch 4. The last launch must attest both preview
and production telemetry disabled. Retain the first pre-restart media/history
snapshot through all three reopenings. Negative checks should use existing media
and controls without changing the Library or exporting additional files.

The telemetry profile validates MP4, MP3 and Original audio together, including
both supported Original audio extensions (`.opus` and `.m4a`). Every retained
output must have matching history, type, extension and an unchanged media hash;
only the designated long-description fixture must retain the sentinel description.
The ordinary smoke/deep profiles retain their strict MP4 and description contract.

Retain the UI action ledger, screenshots, exact candidate archive/executable hashes,
process launch identities, source commit, platform, and scoped receiver checkpoints.
A helper directly posting events is a transport test, not packaged journey proof.

1. Fresh isolated profile: decline or leave permission unknown; verify no
   telemetry rows of any kind, counts included, and capture `unknown.json`.
   Grant permission through the UI. Observe one installation and
   credential, first launch and app-open event. Capture `first_launch.json`.
   Leave the app idle until this delivery completes: a later feature action must
   not be needed to wake the app-open queue. Require exactly one app-open event at
   this checkpoint, and exactly two at `same_version_reopen.json`. Startup retries
   must drain an existing immutable event after a transient delivery failure;
   recording while an empty delivery worker exits must not strand the new event.
2. Quit normally. Reopen the **same version and same profile** after the timestamp
   second changes. Verify last seen advances; first launch, creation date, identity
   and current version stay fixed; no update event appears. Capture
   `same_version_reopen.json`. Repeated UI callbacks within one session must not
   create extra app-open events or conflicting retransmissions after the first
   app-open event has already been delivered and removed from the outbox. Check
   the app diagnostics as well as the stored counts. A server-rejected duplicate is not
   correct client-side session deduplication.
3. Through actual UI actions, complete MP4, MP3 and Original-audio runs; play each;
   stop an active run; cause a controlled failure and retry it; complete local
   audio + image → MP4. Open Settings and use Cloud interest. Record exact expected
   counts from these actions, including starts and terminal outcomes for each
   attempt. Capture `events_complete.json`. Keep bounded failure facts and exact
   event IDs. Validate the media output independently as part of ordinary E2E.
4. Turn analytics off through Settings, quit/reopen, and exercise actions again.
   Capture `denied.json`; installation observations, event rows and the count
   tables (`baseline_daily`, `baseline_hourly`) must not change. A refusal also
   skips the launch request to `/api/analytics/policy`.
5. With the same isolated profile, run the explicit telemetry-disabled negative
   journey, including app open and media use. Capture `disabled.json`. The
   receiver must show no changes. Also retain transport suppression tests for unknown consent.
6. In a separate isolated upgrade profile, capture `update_before.json` on the
   previous version and `update_after.json` after the real upgrade to the candidate.
   Require the same installation, exactly one correct client_update transition,
   current version advancement, and no duplicate transition after another launch.
7. Repeat on Windows. Cover accepted/refused/unknown regional permission,
   offline retry, exact retry deduplication,
   rate limiting, credential conflict and revocation in the required backend/local
   contracts. Successor app telemetry uses only first-party delivery. Legacy
   frozen-package provider receipts remain historical; removal does not relabel
   their delivery evidence or modify stored service data.

## Renderer applicability

Verified Qt launches on macOS and Windows exclude five actions from the retired
widget interface. They cover synchronous Help popup return, focusing an existing
player, expanding and collapsing its description, and the dedicated single-episode
Watch view. The verifier also accounts for the embedded Mac controls fallback.
Library details still offers Copy source tags and Copy thumbnail URL when source
metadata is available. Both actions require signed observations on each platform.
Unknown, unverified or mixed renderers retain the legacy requirements. Windows
always excludes the embedded Mac fallback, including with an unknown renderer.

During signed Qt playback, read the volume slider, change it to another positive
level, press Mute, then press Unmute. Record the four readings and the advancing
playback position from the same window. Pass them to `record-e2e-event` at
`player_features_observed` using `--volume-levels INITIAL SELECTED MUTED RESTORED`
and `--volume-playback-ms BEFORE AFTER`. These measurements stay in local QA
evidence. The fresh installation must produce zero volume analytics events.
The receiver continues to accept the four playback volume actions from older
widget clients and their queued events.

For the reviewed Qt desktop, test theme changes and local conversion in the
fresh, consenting installation. Change the theme in Settings. Create an MP4
from audio and a still image, trigger a conversion failure and stop a separate
conversion. Each observation must come from the signed window and match a
preview event between the captures for that action. Require the theme value
and three distinct conversion attempts, each with its start and terminal event.

The verifier uses those observations for two historical theme-transition
actions and five local-conversion operation actions. It checks the candidate's
source manifest against the reviewed desktop and packaging inputs. Changes to
those inputs require another producer review before applying the replacement.
Older clients can still deliver their queued events under the original names.

For Library and Watch artwork, verify that the signed app displayed its images
during the recorded Library and player interactions. Each surface must report a
visible, current scene and a settled operation with all expected artwork
painted. A decoded image awaiting paint or an empty scene cannot satisfy the
older loaded-artwork check. For missing artwork, capture the same two-color
thumbnail in each signed surface before damage, after damage, after repair
and after a second failure. Check the original pixels and match the preview
events to two distinct operations. One must recover and settle with all
expected artwork painted. The other must retire with the artwork unavailable.

In the signed player, move the pointer into the video, outside it and back.
Verify visibility of both the play button and seek slider and capture each
state. Enable an original caption while the frame is cropped, try cropping
again, then disable the caption. Verify distinct on and off captures and
match the three framing events in order. Supply the native records and launch
attestations through `--visual-evidence`. Each result qualifies only its
matching historical action on that tested platform.

A later checkout can evaluate an earlier signed package. Each producer file must
match its SHA-256 in the verified source manifest. If the local file has
changed, the checker reads the regular file at the candidate's full Git commit
and verifies the same digest. Missing, substituted or unbound source fails
qualification.

The local receiver suite exercises Qt playback failures, ordered
two-item playback, disappearance of its next file and refusal to relink an incompatible file. It checks the
operation ID, ordered steps, failure details and recovery on the current
producer. Its readback qualifies source behavior. Signed platform observations
are recorded separately.

The 0.3.1 feedback request-ID failure has one reviewed way to qualify across
the source and the signed app. At the exact release source, fail only the
feedback form's request-ID generator and then restore it. With analytics
enabled, verify one redacted dispatch failure, its closure, and a successful
second attempt. With analytics disabled, verify the same recovery and an
empty outbox. On each signed platform, open the feedback form and cancel it.
Match its request, dispatch, display and closure to one operation in the
isolated preview, inside the native observation interval.

Pass that platform's reviewed record to `telemetry-verify` with
`--feedback-request-id-evidence`. The verifier checks its digest, source,
package, executable, installation and four original preview events. The
release receipt identifies this combination of evidence separately from a
failure delivered by a signed app. The ordinary signed observation remains a
valid qualification. Other Help actions retain their own requirements.

On the reviewed Qt desktop, Show in Folder opens Finder or File Explorer
directly. To qualify the replacement for the former folder operation, open a
saved video's folder from the signed Library. Verify the file manager opened
that video's parent. With the parent missing, verify that the detail view
offers Relink and disables Show in Folder. Pass the two native observations,
their launch records, the recovery screenshot, the upgrade record and the
platform's candidate receipt through `--folder-handoff-evidence`. The checker
matches them to the tested executable, the saved file and the same
installation's preview events.

During the same signed visit, open the Library's drive-capacity tile. Verify
that it opens My Files, that All media contains the saved video, and that the
user can return through Issues & Recovery to the Library. Record each visible
transition and match the three navigation events to its time interval. This
qualifies the current behavior for the former drive-selection event.

For the Qt timeline, hover over a paused video and capture the visible seek
preview. Click that point on the slider and read back the new playback time.
Change the open file's modification time while preserving its bytes, then
confirm that the next hover displays “Preview unavailable.” Match the two
frames and the seek to their events from the same signed process. This verifies
the current controls for releases that replaced the clickable heatmap and
preview thumbnails.

Use the same signed player session to open a related video's details, return
to playback, and view the current video's Library details. Check both titles
and the return to the player in the window captures. Match the first visit to
the related-item and Watch detail events. The app records each feature once
per session.

Exercise both Library scrolling behaviors. Scroll the media catalog until a
different row is visible. Then scroll All media in My Files past its first page.
Match the painted titles and the paging event to those visits. For download
recovery, submit an already active download while its first request is held.
Verify that the user sees the refusal, the queue stays empty and the original
attempt completes once. In a separate missing-file recovery, keep the saved
notes file read-only and reopen the original note on the newly exported item.
Keep file names, note text and screen captures in local QA evidence.

In My Files, select a local file and verify that its inspector shows the
correct file and byte count. Open Issues & Recovery with only completed
entries, then find those entries in the Forge Run Deck. Check the four
window captures and match the inspector and recovery visits to their preview
events.

Verify relinking with two independent edits after the preview. Change the
saved Library in one attempt and the proposed media file in another. Each
attempt must show the refusal, preserve the external edit and record a
separate failed commit. Restore the test inputs and confirm that a fresh
selection updates the saved location.

The former player reported two events from the same control-error callback.
To qualify the current player, request Fill with captions on, confirm the
captions remain on, and seek to a chapter. On the same signed installation,
try resuming an unreadable file. Verify the playback error message and the
failed resume belong to that attempt. Restore the playable file and verify
that a separate attempt resumes at the saved position and continues playing.

The release receipt groups pending actions across platforms and shows which
platforms still need each observation. The JSON field
`metrics.missing_feature_actions` groups them by feature for each platform.
An absent field means the verifier could not evaluate coverage. An empty
object means it evaluated coverage and found every required action. The event
vocabulary also supports older installations and queued reports. Trace the
producer in the release candidate and check its current user-visible behavior
before replacing a historical requirement.

An upgrade profile can supply feature observations from the candidate on the
tested platform. The previous version also supplies the updater actions it
performs between the baseline readback and the recorded version transition.
A delayed event from an earlier session cannot qualify the upgrade.

Repair runs on its own QA installation. To reuse a completed Repair test,
pass its original native result, `handoff-<token>.json` helper receipt and
installation-scoped preview snapshot to `telemetry-verify --repair-completion`.
The helper must identify the same executable used in the signed platform
journey. The checker derives the two expected event IDs from the installation
and handoff token and requires one `updater.relaunched` and one
`updater.repair_completed` for the candidate. Consent counts and the original
public upgrade retain their own installation and checkpoints.

To check a restart during an active export, select **Install now** on a verified
update while a media request is still open. Record the signed window before
and after the click. On macOS, native accessibility can identify the buttons
and their owning process when screen capture is unavailable. Verify that the
same export finishes, its saved bytes match its Library record, and the updater
then starts the signed replacement. Pass the original observations and the
two installation-scoped preview reads using `--active-work-update`. The
blocked event must belong to that click and the helper's update attempt.

When a Windows QA desktop has a working browser, a disposable Windows desktop
can cover the refusal case with the same signed package. Check that Windows
can open a link, temporarily refuses it on the test account, and opens it again
after restoration. Press **Download page** and **Close** in the signed app with
sharing on and again after withdrawing consent. Pass the two signed window
records and their installation-scoped preview reads using `--browser-refusal`.
The opted-in click must match one original failure event. The second click must
leave the optional queue empty and add no optional preview event.

Use synthetic files, tags, notes and URLs for clipboard checks. Start with an
empty QA clipboard or get permission to replace its contents. Check the copied
values locally, clear the test content, and pass their expected hashes and
the signed observations using `--clipboard-evidence`. The verifier matches
each reported action to its preview event and checks that its dimensions are
empty. A queued event can be verified when it reaches the receiver.

The current Qt desktop saves Library edits synchronously. Older clients could
stage writes and leave a pending Library operation for the next launch. For a
verified candidate with the synchronous writer, the preview must show two
startup outcomes from the signed desktop before its four historical usage
names and the deferred-write operation qualify through their replacements.
The source check follows the result of the synchronous save into the visible
Library. A separate local variable may hold that result. A skipped write,
deferred work, or publishing stale rows keeps the original requirements in force.

- Stage a compatible, nonempty pending journal in the isolated QA profile before reopening.
  Verify the saved Library and media hashes. Preview must show one operation progressing
  through `started`, `recovered` with a positive item count, and `completed`.
- In the isolated, opted-in upgrade profile, verify the real update and saved files first.
  Exercise a damaged QA-only pending journal on the updated app. Verify that the
  app preserves the journal and reports a correlated `started` and `failed` with
  the history document, phase and bounded diagnostic. Remove only this known fixture
  after the app closes. Reopen and verify the original Library and media again.

The verifier checks the source manifest, app version, platform, build revision and
operation steps in the scoped preview readbacks. A change to the history write path
keeps the historical requirements until its behavior is qualified.

Shared download output reuse remains required. For signed 0.4.0 (`9be0cc0`)
and signed 0.4.2 (`c23bde9`), the reviewed
`--feedback-request-id-evidence` records extend
the request-ID check to Help dispatch and retired run controls. A modal
feedback form prevents a second selection. Closing a retired run menu clears
its action before a late press can dispatch it.

* Run the feedback fault, Help lifecycle and run ownership cases against the
  exact source. Preserve the 22 results, including forced busy, replacement,
  failed request-ID creation and stale dispatch, plus the test file hashes.
* On each signed platform, cancel the optional feedback form with both sharing
  choices off. In a separate session, invoke the prior review control while
  feedback is open. Confirm feedback stays open until cancelled. Cancel an
  active run, then finish another with its menu open. Invoke its retired
  Cancel control and verify the saved run remains intact without another request.
* Bind those observations to the signed package and original preview rows
  from the same installation. Both feedback operations must reach closure
  and the active cancellation must be admitted. Preserve the additional
  Windows menu events. Review and pin each complete record independently.

The receipt reports source and signed control evidence separately. These
checks do not claim that the signed apps emitted blocked, replaced, rejected
or fault-injected events. Other sources still require their own observations.

Applicability does not waive ordered native launches, consent/privacy controls,
operation correlation, exact candidate binding, or preview readbacks. An absent
producer alone never makes an action inapplicable.

## Verify stored events

While each packaged session runs, capture its scoped rows (SELECT only):

```sh
./engineering-quality/run telemetry-snapshot \
  --site "$VODFORGE_SITE_REPO" \
  --session engineering-quality/reports/<journey>/session.json \
  --output engineering-quality/reports/<journey>/snapshots/first_launch.json
```

Repeat for each checkpoint. The session must identify the actual isolated profile
and immutable candidate binding. The command rejects a different database or
production route and exports no credentials or contact data.
Use the corresponding baseline session for `update_before.json`.

`expected-counts.json` is the explicit event-name/count mapping from the UI ledger;
all current product events must be present with positive counts. Derive counts from the recorded
actions before querying the receiver. Schema v2 labels Original audio
`original`. Test compatibility with schema v1 separately.

```sh
./engineering-quality/run telemetry-verify \
  --candidate engineering-quality/candidates/<id>/candidate-artifact.json \
  --e2e-result engineering-quality/reports/<journey>/e2e-result.json \
  --snapshots engineering-quality/reports/<journey>/snapshots \
  --expected-counts engineering-quality/reports/<journey>/expected-counts.json \
  --platform macos \
  --output engineering-quality/reports/<journey>/telemetry-result.json
```

Pass both platform results as repeated `--telemetry-result` arguments to
`release-receipt`. It recomputes the metric checks from the readbacks; a supplied
`status: passed` cannot bypass missing checkpoints, wrong source/artifact, stale
last seen, missing or duplicate events, missing update evidence, or privacy writes.
Final publication still requires the ordinary signature, updater, media, UI and
artifact-integrity checks. A review-only draft upload is not publication.

## Schema v2 feature coverage

The canonical desktop vocabulary is `yt_downloader/telemetry_features.py`, with
product event names owned by `product_telemetry.py`. Backend normalization must
match that vocabulary; widening an enum requires a contract test, a migration if
needed, a real producer test, and an updated native preview journey. Never add
arbitrary property bags, search text, URLs, media titles, notes, category names,
paths, raw accent colors, or hardware identifiers.

For current candidates, require schema v2 and explicit `original` format. The
older schema-v1 contract stays accepted for released clients and pending outboxes;
its unlabeled formats must not be backfilled by guessing.

The release verifier now requires every feature/action pair, all six MP4 presets,
CPU exports and Windows NVIDIA exports, and the added queue, skip, local-conversion
and per-media export events. Native screenshots must cover the corresponding
`*_observed` actions in the telemetry recorder. Exercise actual failed and cancelled
local conversions, partial playlists, queue removal, a skipped item, retries,
Library search/filter/selection/removal, notes/tags/categories, playback completion
and failure, seeking, chapters, timeline previews, missing-file recovery, What’s New
Try it when enabled for the candidate, Technical view, appearance changes, and update/Repair outcomes. UI action
and expected counts must be recorded before querying the receiver.

For fragmented downloads, verify Cancel and Skip while a fragment is in flight,
then verify queued work advances and the isolated output has no `.vfstage`
residue after clean exit. The provider operation must close its fragment
destination before staging cleanup; garbage collection or deleting leftovers
from the test driver is not proof. Preserve any failed receipt and its files.

After Custom, close and reopen Settings at its normal dialog size, then switch
back to Everyday using the preset menu. Verify the complete control is visible
and the selection commits on both platforms. Merely selecting Custom last in a
preset loop does not cover the expanded layout or the return path. The native
`test_task_presets_use_real_dropdown_and_custom_quality_controls` regression
exercises that reopened state as part of the existing repository gate.

For organization, independently edit and save a note, tags, and a category, then
verify all three saved values locally and the three stored action names. Keep
private sentinel values out of the telemetry rows. A dialog screenshot or a direct
`record_feature` test alone cannot prove that its actual save callback emits each
action. The repository gate includes all field create/clear/unchanged/failed-save
cases in `tests/test_telemetry_features.py`.

For playback failure, back up a media file inside the isolated QA profile and
deny read access using the platform's file permissions. Start playback through
the real player and require `player/failed`, with no completion attributed to
that failed attempt. Restore the original bytes and permissions, then verify
successful playback in the same player window: capture `Playing` with advancing
position before eventual completion. Also replay after a normal ending and
require advancing playback again. Retain the original error, the restored file's
hash and the advancing playback position. The Qt regression in
`tests/test_qt_playback_retry.py` also exercises the saved item's recovery and
reads the real audio output after moving the slider, muting and restoring it.

Compare `attempt_id` across start/outcome and `retry_of` to the previous attempt.
They are installation-scoped opaque UUIDs, independent of content and local paths.
One attempt may produce multiple `media_exported` events in a playlist. Each must
represent validated, committed media. Check actual encoder/rate-control and
bucketed resolution, duration, processing time, queue wait and size; configuration
intent cannot substitute for output facts. Timing unavailable after a restart is
omitted rather than fabricated. Original audio reports stream copy.

Engagement feature/actions are recorded once per consent-enabled process session,
not per keystroke or poll. Update actions are individual observations. Relaunch
confirmation requires the helper receipt and the currently executing file's hash;
a download or handoff is not update completion. Keep detached-helper repair/failure
and ordinary app-start cases in both platform updater regressions.

All new events and properties must also pass unknown/denied/off suppression,
allow-list rejection, outbox restart, exact delivery retry/conflict and credential
isolation checks. A direct serializer test against preview establishes transport and
storage only; it does not replace native source callbacks or final signed-artifact
UI evidence. Preview excludes the external provider; provider serialization and
consent regressions remain separate.

For both platform handoffs, assert the current telemetry permission is passed to
the detached helper for normal updates and Repair. Cover consent allowed, denied,
and an absent telemetry owner in the real UI handoff callback regression. In the
native preview journey, retain the original helper receipt and require
`telemetry_permitted: true` for an opted-in update before accepting its relaunch
event. A successful installation alone cannot satisfy this telemetry gate.

For a release whose canonical SHOWCASE_MODE is none, verify both announcement
surfaces remain absent on fresh and returning profiles. The verifier excludes
their unreachable actions and rejects any announcement event instead. Keep
evergreen owner/native regressions for future enabled showcases. The combined
announcement/guidance/appearance screenshot checkpoint must show the silent
release state plus the enabled guidance and appearance interactions.


## Isolated updater feed before publication

The public updater still uses only the official stable GitHub feed. For the
pre-publication journey, set `VERSION` to the candidate version without the leading `v` and `ARTIFACT_DIR`
to the folder containing the signed packages. Serve the matching file on the
same QA machine.

```sh
PYTHONPATH=engineering-quality .venv/bin/python -m quality_harness.update_fixture \
  --version "$VERSION" \
  --asset "$ARTIFACT_DIR/VODForge-macOS-universal2-v${VERSION}.zip" \
  --output build/qa-update-feed
```

Use the matching Windows installer on Windows. Set `VODFORGE_QA_UPDATE_FEED` to
the URL in `feed.json` **before launching** the isolated packaged app. The feed
requires packaged preview mode, the private preview key, isolated HOME/TMP/profile,
and an executable inside the isolation root. Other hosts, redirects, proxies,
external asset URLs and ordinary installed profiles are rejected. Normal launches
without this variable retain the official feed. Never modify the signed artifact.
The detached Windows Repair helper receives only the already validated feed;
it retains size/hash, timestamped publisher, exact target and relaunch verification.

For the first release introducing preview routing, build a separately identified,
signed QA baseline from the same source at the preceding registered version. This
is a QA baseline, not the historical public binary. Retain its hash/version and
preview snapshot, then click the normal update UI to install the exact candidate.
Keep the separate actual-public-baseline installer/legacy-helper checks too; the
QA baseline does not replace that compatibility evidence.

To test a release-feed outage, create `unavailable` in the feed output directory
and choose **Check for updates**. Verify the feed returns HTTP 503 and the app
offers **Check again**. Remove the marker, retry and verify the release details load.

To test **Repair VODForge**, use the updater journey's `assets-unavailable`
marker. The release details and checksums remain readable while the installer
request returns HTTP 503. Verify the failed download offers Repair. Remove the
marker, choose Repair and verify the installer signature, installed version and
relaunch. Match the preview events to that installation and its original helper
receipt. Keep the feed and request logs and the signed app's screenshots. If a
fixture asset changes, the server returns HTTP 409. Preserve its original
checksum and receipt when investigating the change.

The feed is a local test provider, not GitHub availability evidence. Regression
coverage executes both Python and PowerShell transports against real loopback
responses, including escaped URLs, redirects, checksum failure and normal-context
refusal. No test bypasses installer publisher verification.

### Diagnostic richness and certificate regression

Before publishing a client using the expanded diagnostic vocabulary, deploy the
backward-compatible server validator first. Keep existing consent/outbox/attempt
owners; no migration or raw-log ingestion is needed. Run
`pytest -q tests/test_diagnostic_richness.py` in the normal repository gate. Its
settings inventory test requires an explicit privacy decision for every durable
preference. Settings snapshots occur after successful debounced saves and on app
open; unchanged snapshots are suppressed, A→B→A transitions remain visible.
Attempt events carry cookie access, encoder preference, provider category and
architecture. Never interpret a setting change followed by success as proof of
causation or assume separate attempts concern the same source.

Run the existing `quality_harness.telemetry_feature_probe` against the preview receiver.
It verifies missing-video counts, exact failure detail persistence,
settings/cookie change, linked retry outcome, and denial/replay invariants. This
is targeted source/transport proof, not a replacement for final signed-package
release prerequisites. No full packaged journey is required just to develop this
additive change. Before actual publication, the existing packaged runtime smoke
must report `update-tls=verified-roots`; a missing certifi bundle fails the smoke.
Run the focused update check with SSL_CERT_FILE and SSL_CERT_DIR pointing to
nonexistent QA paths, so a developer machine's Homebrew roots cannot conceal the
packaging dependency. Never disable TLS verification or replace existing signed
release assets silently.

### Learning from defects

Follow the mandatory bug-to-invariant workflow in [README.md](README.md#when-and-how-to-strengthen-the-harness) whenever a defect is found. Add the specific regression and assess generalized cross-owner coverage; telemetry serializer tests alone cannot establish lifecycle, durable-effect or native-provider correctness. Use the narrowest relevant gate during development and preserve the final publication evidence requirements.


### Qt update and completeness controls

The Qt renderer gate runs the current diagnostic scenarios, including repeated core
navigation, update offer/explicit Later, typed asynchronous check failure and
current-generation native playback enum. `telemetry_feature_probe --qt` exercises
the seven Qt coverage cases through the fixed authenticated preview service and
scoped readback. It labels source fixtures and controlled providers,
never packaged/native proof. The private key stays in the process environment.

Final enabled-package proof must additionally observe actual popup shown vs Later
vs dismissal, automatic/manual checks, verification failure, blocked admission,
detached helper and verified relaunch/Repair. Preserve helper attempt UUID
correlation; permission at check origin and handoff must both allow collection.
Zero-delay launch scheduling is distinct from HTTP completion latency. Existing
signed artifact and native outcome gates remain unchanged.

### Candidate-bound announcement actions

Announcement vocabulary is not a claim that every editorial configuration exposes
every action. Require `shown` for a verified enabled showcase. Require `try_it`
for Did You Know or a single `output-settings` slide, the configurations in which
both maintained owners expose that distinct action. An ordinary multi-slide
What's New ends with Done; Done must never be relabeled or emitted as Try it.
A slide may be written in the catalog or named by a single assignment in the same
module, as with slides shared by the welcome tour. Other references are refused.
The verifier reads mode and slide keys from source matched to the frozen candidate
manifest, including the relevant producer/UI files, with a verified known renderer.
Missing, changed, unknown or unverified source/producer evidence grants no exclusion.
Unexpected actions in the bound configuration fail; silent mode still rejects all
announcement events. All other feature, count, privacy, identity and native gates
remain required. Source fixtures for future modes do not qualify the current package.
