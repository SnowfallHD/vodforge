# VODForge engineering-quality harness

The quality harness checks VODForge beyond its unit tests: the real download
pipeline under faults, security and lifecycle behavior, packaged-app journeys,
telemetry, and the evidence a release needs. It lives outside the app code and
never changes production behavior.

## Start here

| Need | Go to |
| --- | --- |
| Set up and run checks | [Setup](#setup) and [Commands](#commands) below |
| How the harness works and how to extend it | [HARNESS_GUIDE.md](HARNESS_GUIDE.md) |
| What a release must prove | [RELEASE_GATE.md](RELEASE_GATE.md), [TELEMETRY_RELEASE_GATE.md](TELEMETRY_RELEASE_GATE.md) |
| How to perform a release | [Releasing VODForge](../docs/release.md) |
| Universal Mac app and DMG | [UNIVERSAL_MACOS.md](UNIVERSAL_MACOS.md) |
| Mandatory regression classes | [RECOVERY_REGRESSION_CLASSES.md](RECOVERY_REGRESSION_CLASSES.md), [SCENE_REGRESSION_CLASSES.md](SCENE_REGRESSION_CLASSES.md) |
| Open user-reported defects | [acceptance/user-reported-defects.json](acceptance/user-reported-defects.json) |
| Windows QA on the Windows PC | [runners/README.md](runners/README.md) (`E:\VODForgeQA`) |
| Past investigations and checkpoints | [history/](history/) and the app's [docs/history/](../docs/history/) |

The three profiles: `./engineering-quality/run fast` before committing,
`./engineering-quality/run normal` before merging, and `./engineering-quality/run deep`
before a release.

Folders: `quality_harness/` (the harness), `tests/` (its self-tests), `runners/`
(platform QA scripts), `acceptance/` (defect ledger and required inventories),
`schemas/`, `fixtures/`, `corpus/` and `faults/` (test inputs). Generated report
folders (`reports/<id>/`), `.runs/` and frozen `candidates/` are ignored by Git.

Consult the change and test log before assigning or repeating qualification
work. Keep valid earlier passes, and record a concrete affected change or evidence
defect before repeating a check.

Other notes kept here describe current behavior: [OUTPUT_PICKER_RELIABILITY.md](OUTPUT_PICKER_RELIABILITY.md),
[POINTER_OWNED_VERTICAL_SCROLL.md](POINTER_OWNED_VERTICAL_SCROLL.md),
[ONBOARDING_SOCIAL_INVITATION.md](ONBOARDING_SOCIAL_INVITATION.md),
[QT_RECOVERY_DRAFT_RETIREMENT.md](QT_RECOVERY_DRAFT_RETIREMENT.md),
[TRANSFER_REFRESH.md](TRANSFER_REFRESH.md), [COMPLETED_MEDIA_LOCKS.md](COMPLETED_MEDIA_LOCKS.md)
and [workflow-coverage.md](workflow-coverage.md).

## Learning log

Each entry below records a defect class that was found, why the existing checks
missed it, and what now covers it, newest first. Entries describe the code at
their date; some name modules that have since been removed.

## Resumed transfers and removing queued retries — 2026-11-29

A missing segment could produce a successful MP4 or MP3 export. The MP4
retained the advertised duration even when decoded audio and video were
missing. The HLS test fixture had required complete downloads independently
of the application's settings. It now uses the production transfer policy.
HLS and DASH regressions cover a missing middle or final segment and compare
the recovered bytes when a temporary outage clears.

A one-byte range probe can return HTTP 200 with only one byte of a segment.
The native HLS reader accepted those bytes as the whole segment. It also sent
an immediate full request after an access refusal, rate limit or service error.
The transfer tests previously counted delivered bytes on successful requests.
They now compare the complete media and count every request, including refusals.
They cover a server that ignores ranges and sends the full representation, a
server that rejects ranges, and a partial reply with or without Content-Range.

Removing a queued retry used to delete the partial files from its previous
attempt. If the retry failed during preparation, the removal dialog described
it as an empty record. The queue tests had checked cleanup on removal and the
dialog tests had checked files held directly by the selected attempt. The
regressions now exercise both commands through the Qt bridge, reopen the
journal, check that the next resume can read its predecessor, and verify what
actually happens to the files on cancellation, confirmation and cleanup failure.

## FAST runs before a release is built — 2026-11-25

- Found: the signed 0.3.0 candidate passed CI, every update test and every
  release journey, then failed FAST on line wrapping in four files (one shipped)
  and a Bandit B105 false alarm on `"attribution_claim_token": None`. Both came in
  after 0.2.9 and FAST had not been run since, so nothing reported them until the
  files were already signed. 0.3.0 was published from the tested commit and the
  two issues were fixed on main afterwards.
- Why it was missed: the Tests workflow runs the pytest groups but not FAST's
  formatting, lint, type, security or dependency commands, and the release guide
  listed FAST without saying it must run before the draft.
- Now: `scripts/fast_static_checks.py` runs FAST's own blocking commands
  (`static_analysis.tool_commands`, filtered by `release_gate.FAST_REQUIRED_COMMANDS`
  minus the pytest groups CI already runs). The Tests workflow's `fast-static` job
  runs it on every push, and the release workflow's `windows` and `macos` builds
  need it to pass. `tests/test_fast_static_gate.py` fails if the script drifts
  from FAST's commands or either workflow stops running it. Restoring the two
  0.3.0 files makes the script fail ruff_format and bandit.
- The first CI run of that job disagreed with FAST: it ran on Linux, where mypy
  reads platform branches differently, and pip installed ruff 0.17.6, whose new
  rules the signing Mac's 0.16.5 doesn't have. The job now runs on macOS and the
  static tools are pinned to exact versions in `requirements.txt` here; upgrade
  them deliberately, fixing what the new version reports in the same change.

## An update swap briefly leaves no app — 2026-11-25

- Found: the Intel install-on-quit update journey for 0.3.0 failed with
  `FileNotFoundError` on the app's `Info.plist`. The Mac ended on 0.3.0, Developer
  ID signed. The journey polls the installed version every second, and on the
  slower Intel Mac it read the bundle in the moment the installer had moved the
  old app aside and not yet moved the new one in.
- Fix: `update_journey.py` treats a missing or half-written `Info.plist` as not
  yet installed. The app's swap was correct; this was the harness. The Intel rerun
  passed. Any poll of an app that an installer replaces must tolerate its brief
  absence.

## Locked files, slow catch-up and the remaining unknowns — 2026-11-11

Defects left open by the earlier passes:

- **Antivirus held files past the retry.** Windows CI reported 120 to 180
  busy-file retries per run, with the longest at about 1 s, the whole retry
  budget. A save from any thread gave up after 1 s. A settings save that failed
  even once turned automatic updates off for the session.
- **Catch-up was slow.** Replaying a full outbox took about 15 s on a fast
  Windows PC. Each event triggered about four consent checks, each reading
  three files, plus a rewrite of the whole outbox. It exceeded 30 s once on CI.
- **Causes were missing.** Watch queue, Library import, relink and
  startup-history failures sent no cause, and an import with a failed file
  sent no detail.
- **Outcome lost.** A download still running after the 10 s wait at quit never
  recorded its outcome.

Why they were missed: retry tests used short locks on one thread. Catch-up was
tested for correctness, not cost. Failure-event tests checked that the event
exists, not its reason. Quit tests used workers that stop promptly.

What covers it now:

- Background threads retry a locked file for up to 5 s; the UI thread keeps
  1 s. The test report names retried files and any that were still locked. A
  failed settings save is retried four times before automatic updates are
  turned off. `tests/test_busy_file_retry.py` and
  `tests/test_automatic_updates.py`.
- Within one delivery pass the consent choice is re-read only when its files'
  identity, size or time changes, so a revocation is still seen before the next
  send. The outbox is saved every 16 events; a crash resends at most a batch,
  which the server ignores by event ID. A full catch-up checks consent under 40
  times (was 1,025) and takes under 2 s on the Windows PC.
  `tests/test_product_telemetry.py` also revokes mid-catch-up and checks
  delivery stops at once.
- Queue failures map their cause to a closed reason, and the queue passes the
  player's own cause. Import failures keep their closed facts. Relink records a
  closed cause at each failure point. Startup history keeps the OS error as
  the cause.
- A download still running at quit records `run_stopped`, as a normal quit
  does. `tests/test_runtime_slow_quit.py`.

Limits: a file locked for more than 5 s still fails its save, as before. A UI
thread save waits at most 1 s. Settings retries happen only while the app is
open.

## Quit-time results and failure labels — 2026-11-10

Further defects from the same review:

- **Lost at quit.**
  - Anonymous counts lived only in memory and were dropped once the analytics
    session closed.
  - A local conversion that finished just before quit had saved its video but
    never reached the Library.
- **Wrong or unknown labels.**
  - A batch where every item failed reported its summary error (reason unknown,
    stage batch) instead of the items' cause.
  - Local conversions always said stage "processing", and a refused input file
    said "unknown".
  - Nearly every update failure was "unknown", because update errors are
    captured without their text.
  - Re-download mismatches were "unknown", and an empty preview result was
    "unknown".
  - The playback "requested" step carried the previous video's origin.

Why they were missed: quit tests checked that work stops, not that finished
results are kept. Telemetry tests checked that a failure event exists, not that
its reason and stage match what happened.

What covers it now:

- The session sends pending counts before closing. Quit handles a finished
  conversion (`tests/test_qt_local_conversion_quit.py`).
- A batch keeps the first failed item's own diagnostic.
- Local conversions report the owner's stage, and its `LocalAudioVideoError`
  can carry a reason (missing runtime, output conflict). A refused input file
  while preparing is `invalid_input`.
- First-party errors can carry `failure_reason`, which `capture_failure` reads
  without the message. `UpdateError` uses it for verification, missing-release
  and permission failures. Wrapped connection errors still classify from their
  cause, so an unrecognized one stays unknown.
- Reuse mismatches are `validation`, and an empty preview is
  `source_unavailable`.
- `tests/test_failure_reason_codes.py` covers each label. The playback origin
  test is in `tests/test_qt_telemetry_coverage.py`.

Not yet covered: Watch queue, Library import, relink and startup-history
failures still send no detail, and a download worker that takes over 10 s to
stop at quit still loses its run_stopped event.

## Policy refresh, update window, failure reasons, Windows lock — 2026-11-10

Defects found in a whole-app review after the 0.2.6 release:

- **Policy refresh raced a timer.** At every launch the app erased the saved
  analytics region answer, then waited up to 2.5 s for a new one. Events from
  users who never chose explicitly were dropped meanwhile. If the network was
  slow, the app wiped unsent events, asked a default-on user for consent, and
  recorded nothing for the rest of the session.
- **No update window.** The "Update available" entry was lost in the Oct 18
  header rebuild, and a test was then changed to require it stays hidden. An
  update showed only via Settings → Check for updates.
- **Failure reasons contradicted their codes.** Age-restricted videos were
  reported as authentication_required; members-only and geo-blocked videos as
  provider_extraction. Any "429" or "404" in a message, including inside a
  video ID, counted as rate limiting or not found.
- **Second window refused on Windows.** `msvcrt.locking` has no shared mode, so
  with VODForge open, launching it again failed with an error printed to a
  console the app doesn't have.

Why they were missed: consent tests set the region and then recorded, never
while a refresh was running. The update window's removal was enforced by a
test. Failure tests checked codes and reasons separately. The lock test skips
Windows, where the semantics differ.

What covers it now:

- The saved answer stays in effect until the server gives a new one (a stricter
  late answer still applies). Events are recorded as usual, but nothing is sent
  until the refresh finishes. If the answer turns analytics off, what was held
  is deleted before it leaves the computer. Anonymous counts are held the same
  way. A late timer uses the saved answer, so no consent question appears for
  a default-on user. `tests/test_qt_policy_refresh.py` holds the server's answer
  and checks each case; the old code fails three of four.
- A newly found release opens the update window once per version, after the
  analytics choice settles and once any open dialog closes. Automatic updates
  still install on quit; the window says so and offers Install now.
  `tests/test_qt_update_offer.py`.
- A specific failure code now sets the reason, unless a more specific
  OS/HTTP/typed reason already did, and status codes count only as "HTTP Error
  NNN". `tests/test_failure_reason_codes.py`.
- Windows uses a shared `LockFileEx` lock. On the Windows PC two app windows now
  run, the installer can't install while one is open, and a launch during an
  install is refused. The Windows-only lease test fails on the old lock.

Limits: the update window doesn't open while a modal dialog is open, and shows
after it closes. A late opt-in answer applies to sending, but events already
recorded in that session are cleared only at the next launch.

## Update telemetry reaches the server, from launch to install — 2026-11-10

Defects, all in 0.2.6:

- **Launch check unrecorded.** 0.2.6 recorded no automatic update check (5
  launches; 0.2.5 recorded 69 from 56). The check ran. At every launch the
  analytics region is re-checked, and while that request is out a user who never
  chose explicitly (default-on regions) counts as not sharing. The launch check
  starts then and bound its whole run to that state.
- **Download discarded by any later check.** `QtUpdateSession.check()` cleared
  the verified download, so after a manual check or the 6-hour repeat, quitting
  installed nothing until it downloaded again.
- **Install on quit unreported.** The quit path told the installer helper
  telemetry was off, and the next launch only reported helper results
  "relaunched" and "failed", not "installed".
- **Recovery events rejected.** The run-state schema became 2, but the server
  accepted `recovery_schema` "1" only, so the app discarded every recovery event
  as permanently rejected.

Why they were missed: update telemetry tests attached a recorder with consent
already granted and called the check directly, never in the packaged launch
order. Tests asserted the old clear-on-check behavior, and that the quit path
sends `telemetry_permitted=False`. Nothing compared the app's vocabulary with
the server's.

What covers it now:

- The launch check still starts at once (an available update must show
  immediately). Its telemetry is held until the analytics choice settles, then
  recorded or dropped (`QtUpdateSession.release_held_observations`, at most 10
  seconds). `tests/test_qt_startup_update_check.py` starts the real session for a
  default-on second launch (instant and slow region answer), requires the check
  within 0.3 s and its events recorded; it also covers the hold directly. Both
  0.2.6 and a version that delayed the check fail it.
- A check keeps a verified download unless it finds a newer (or withdrawn)
  release; a failed check keeps it. Covered in
  `engineering-quality/tests/test_qt_update_session.py`.
- The quit path passes the real analytics choice; the new version reports
  `updater`/`installed` when it next opens, after checking the choice again.
- `engineering-quality/tests/test_vocabulary_parity.py` fails if the app can
  send an action or value the server doesn't accept (runs where the website
  repository is checked out next to this one). The server now accepts
  `installed` and `recovery_schema` "2"; deploy it before the app release.

Limits: a fresh install's first launch has no choice yet, so its first check
isn't recorded, as intended. Events from 0.2.6 that were already discarded can't
be recovered.

## A refusal is shown where the user is looking — 2026-11-10

Defect: on 0.2.6 Windows, "Preview metadata" in Settings was pressed with an
empty link box. The app refused correctly, but its message goes to the notice
under the link box, and the open Settings window covers that spot, so the
button seemed to do nothing. Telemetry recorded the refusal as an unknown
failure because input checks sent no reason. The first-run analytics pop-up had
the same flaw: if its choice couldn't be saved, the message went behind it and
the pop-up stayed open.

Why it was missed: the notice was tested from the main screen and the preview
from its bridge call, never from the Settings button. Nothing checked that a
refusal's message is visible from the pop-up that triggered it, or that an
input refusal carries a reason.

What covers it now:

- Settings closes when "Preview metadata" is refused and focuses the link box,
  so the notice is visible next to it. The analytics pop-up closes after either
  choice; a failed save still applies the choice for the session.
- Refused links (empty, incomplete, or a playlist link while playlists are
  ignored) report `invalid_input` at the preparation stage instead of `unknown`.
- `tests/test_qt_preview_refusal.py` presses the real buttons with the pop-ups
  open and checks the pop-up closes and the notice shows the message. It also
  checks the reason for each refused link. All of it failed against the old
  code.

Limits: a pop-up that keeps itself open on failure must show the message
itself, as the private note editor does; this isn't checked automatically.

## Saved files survive a reader on another thread on Windows — 2026-11-10

Defect: on Windows, saving `installation.json` could fail with access denied
while another thread read it, and a read could fail while a save replaced it.
Writes held a lock in this process; reads didn't. macOS and Linux let a file be
replaced while it is open, so it never failed there. In the app, a failed save
or read could stop the installation link from opening ("could not be opened"),
leave usage sharing off until the next try, or start a session with default
settings. A real-thread trial on the Windows PC: 116 of 313 saves and 33 reads
failed.

Why it was missed:

- Every save test ran one thread at a time, and the harness profiles run on the
  Mac, where the behavior can't occur. Windows coverage was CI and native
  journeys, both sequential. The private-file rules covered permissions and
  redirects, not Windows sharing.
- CI did catch it, six times from November 9: `test_qt_automatic_attribution`
  and `test_qt_analytics_session` failed on Windows, four of them with
  `PermissionError ... installation.json` in the log. Around the 0.2.6 release
  the same Windows jobs were already failing on the certificate-trust test, so
  the extra failures were read as that known problem. After that test was
  fixed, the next failures were taken for timing noise because other runs of
  the same code passed.

What covers it now:

- `private_files.retry_while_file_is_busy` retries a Windows `PermissionError`
  for up to a second (`replace_file`, `read_text`). Settings, installation
  state, history and its pending journal, the activity log, the file-move
  journal, local conversion records, thumbnails, finished media and the update
  download use it, along with everything already saved through
  `write_private_bytes`.
- `tests/test_busy_file_retry.py` saves installation state, settings and a
  private document while a second thread reads it, on every CI platform. On the
  Windows PC all three failed against the old code and pass now. It also fails
  if app code calls `os.replace` or `Path.replace` directly (only
  `private_files.py` and `safe_output.py` may).
- [RELEASE_GATE.md](RELEASE_GATE.md) now requires a cause for any failing CI job
  before a release, and a check of every failure in a job that is already red.

Limits: a second app instance or a scanner holding a file open for longer than a
second still fails the save, as before, with the old file kept. `safe_output`
commits media with its own checks and isn't routed through the retry.

## Native visibility spans current displays — 2026-10-30

A visible native view does not lose ownership or input readiness when it crosses
a display boundary. The shared AppKit visibility reader now encloses every
nonempty intersection with current screen frames. This is the bounding envelope
of visible fragments, not a painted region or pointer hit mask; gaps between
displays may lie inside it. Native-control clearance continues to use each
control's independently measured full bounds, and visible envelopes outside
those bounds remain refused. Offscreen and zero-opacity views remain hidden.

Previous opacity checks used one view on one actual display and missed a second
screen intersection. Five maintained no-application native cases fail before
the correction, covering adjacent/vertical/overlapping/gapped displays and the
packet consumer. Additional cases cover negative coordinates, mirrored screens,
partial clipping, a view wholly inside a screen gap, staggered display edges,
reversed screen enumeration, empty/offscreen layouts and opacity. A focused actual Qt owner
test consumes the compiled reader's visibility through a single-display,
spanning, offscreen and spanning-again sequence without retiring the native
generation. The opacity fixture now supplies its own screen: this restricted
executor returns no actual screens, which made two original positive-opacity
tests fail even on the prior source. No assertion was relaxed.

This is bounded source evidence using modeled public display/view properties,
not physical multi-display or packaged fullscreen acceptance. The existing
endpoint requirements remain failing and separate. Native visibility ownership
stays in the same reader; no display service, timer, global input route or
DownloaderApp responsibility was added.

## Native allocation refinement preserves motion — 2026-10-20

A coherent native geometry update may refine an animation destination while it
is already moving. Restarting ease-in for every update can produce a stall and
second movement even when endpoints and final pointer mapping are correct.
The header now derives its screen destination from one immutable packet and
uses the existing Behavior with velocity-preserving SmoothedAnimation. Reveal
retains220ms duration with40ms maximum easing; dismissal uses70ms and immediate
reversal. There is no additional geometry authority, allocation cache, timer or
native frame mutation.

The earlier fixed-destination/aperture-compensation and settled-return tests
missed a destination refinement during an active reveal. Actual offscreen Qt
regressions compare displacement around early and late target updates, verify
live translated pointer geometry, faster dismissal, reduced-motion snapping,
and retirement/modal guards. Prior NumberAnimation source fails the moving
refinement and earlier-return regressions. The first unrestricted smoothing
candidate also failed the continuity bound; bounded easing passes. These are
representative animation/native-allocation/Qt-input handoffs, not physical
paint-latency measurements or native Mac acceptance. Later Apple silicon
visual feedback is separate from the earlier automated OS-reveal prerequisite
failure; neither substitutes for observing this exact private successor.

## Native completion follows current presentation intent — 2026-10-17

Main-window native decorations must also survive toolkit-owned transitions.
The universal424 Intel user observation exposed a pale native toolbar and clipped
bottom labels after main-window fullscreen entry/exit. Startup-only AppKit
FullSizeContentView/transparency mutations were not represented in Qt flags;
Qt6.11's Cocoa owner reconstructs both on each fullscreen boundary. Main.qml now
declares ExpandedClientAreaHint and NoTitleBarBackgroundHint on macOS. A separate
window-scoped Escape shortcut exits the main window only when no popup owns
dismissal; it does not compete with the external player's shortcut. Prior menu
tests exercised a return command and offscreen geometry, not native decoration
restoration or Escape. Two prior-failing regressions cover actual production
flags and key dispatch with modal priority; physical repaired pixels and content
bounds remain a successor acceptance gate. Do not repaint over native insets or
relabel offscreen results as native recovery.

The same user investigation separately exposed Forge's outer scrolling policy:
its root grew to max(viewport, implicitHeight), even though Forge must remain a
fixed responsive dashboard. Idle source geometry independently measured608px in
a556px viewport and486px in476px. The dashboard now uses viewport height, removes
the hard live-row floor in favor of actual child minimums, and aligns compact
height with the690px density boundary. Compact gaps yield space; inner activity
and details scrolling remain. Only Forge's outer flicking/scrollbar is disabled.
Twelve idle/active size cases at820–1280px widths and560–800px heights check
visible root children, live-pane controls and the full Run Deck/footer. The old
compact-notice test explicitly required whole-Forge scrolling; that expectation
is superseded by the fixed-dashboard requirement, rather than being retained
as an unrelated failure. Library/sidebar sizing is unchanged; the initial
sidebar-shrink report was retracted.

A toolkit-hidden window is not proof that an asynchronous native fullscreen
transition has retired its on-screen window. Qt-only visibility regressions missed
this boundary in the signed ARM904 fullscreen/Escape observation. The existing
macOS window owner now listens for fullscreen exit on the exact presentation
NSWindow and orders it out only when current intent is embedded, Qt is hidden,
and native fullscreen has ended. No global window search, private API or timer.
Bridge close removes the observer; latest floating/fullscreen intent and foreign
windows remain protected. Headless native-adapter tests independently model Qt
hidden/native visible, with removal/intent/fullscreen negative controls. They
qualify the source boundary, not the incident's unobserved native cause or a
rebuilt package's behavior. See the change log and
`build/automatic-updates-20261016/04377b6/fullscreen-retirement-fix/`.

## Attribution authorization precedes identity transmission — 2026-10-16

Browser consume permission cannot authorize an earlier installation-ID/capability
request. Existing independent browser-handoff tests missed that earlier boundary.
The current invariant gates issue, persistence, browser dispatch, status and
confirmation against fresh feature policy/current explicit permission, including
Off/regrant and replaced policy. Blocked work must not consume a one-time attempt.
See [the app contract and rights protocol](history/ATTRIBUTION_PERMISSION_AND_RIGHTS.md)
for prior failures, representative cross-owner coverage and unqualified live gates.
Rights requests use existing ownership only; page opening is not deletion proof.

## Rendered checks follow the intended owner — 2026-10-15

Component pixel checks must isolate the component's surface: an application caption painted above a synthetic icon probe contaminated the old top-left crop with title glyphs. The strict connected-silhouette and extent assertions now sample a separate96x96 window containing the actual SceneIcon. Main-scene coordinate assertions retain exact bounds while explicitly including the integrated Windows32px caption; its button height is independently asserted. Actual prior native Windows pixels and byte-identical frame source establish that origin. Continuous-inset endpoint expectations must match the accepted layout rather than reintroduce removed breakpoint padding. Original CI failures, real rendered scenes, isolated icon pixels and focused outcomes are retained under `build/recovery-20261011/posthog-release-20261015/composer-render-evidence/`. These checks do not substitute for physical drag/timing or new frozen-native acceptance.

## Runtime compatibility follows every bundled dependency — 2026-10-13

An older-target bootloader or Qt framework does not establish a bundle's minimum OS. The ordinary local889 package declared27 through Homebrew OpenSSL/libvmaf, while Python/FFmpeg declared26. Existing source/native current-host tests passed because they do not test an older host or inspect every transitive load command. The first compatible-input successor still collected SQLite26 through host dependency discovery; inspecting only its chosen Python and FFmpeg would have missed that instance.

The bounded correction supplies verified compatible dependency inputs, audits all runtime Mach-O files and unexpected external absolute links after packaging, and makes bundle minimum metadata match the highest declared runtime target. The failed SQLite26 audit remains the real negative outcome; the corrected384-file audit passes15 with zero errors. Independent affected updater, real encode/probe/decode, SQLite transaction and frozen-tool checks verify representative outcomes across those owners. Complete dependency targets remain necessary conditions, not older-OS/architecture/ABI runtime proof. Receipt: `build/recovery-20261011/macos-floor-20261013/REPORT.md`. Public support claims require the exact compatible package on the intended oldest OS and architecture. No blanket broad campaign restart or target-load-command lowering.

## Background results remain discoverable — 2026-10-13

A successful background availability check must leave a visible main-window
entry without interrupting active work or opening a modal automatically. Closing
the offer with Later retains that entry while the existing updater owner still
reports availability. Opening the entry must not initiate a check, download or
restart; repeated clicks cannot create duplicate work or offer exposure.

Existing updater popup tests opened the modal directly and missed the hidden
automatic offer. `tests/test_qt_update_check_guidance.py` now exercises automatic
check/poll transitions, all four main routes at narrow/normal widths, pointer
repeat/Later/reopen, keyboard activation, preserved active/queued jobs and 11
owner states. It captures the existing operation boundary without sending events.
These offscreen checks do not establish packaged native visibility or adoption
improvement; those remain distinct qualification tasks.

## Native decoration respects public view ownership — 2026-10-12

A native decoration may attach only inside an accessible content owner. It must
leave private framework frames untouched and keep readable opacity when the owner
is absent or insertion fails. The macOS public-owner matrix exercises independent
insertion/state outcomes; the original Intel SIGBUS exit failure is retained.
This owner correction has not yet established that crash's cause. Exact successor
native startup and normal exit remain required; no crash dump/replay was collected.

## Recovery feedback follows the blocking owner — 2026-10-12

Damaged main/pending Library ledgers must remain untouched and block durable work,
while admission feedback tells the user to restore a compatible ledger pair.
A generic recovery exception must not turn that condition into disk-space advice.
`tests/test_qt_history_startup.py` exercises the actual Bridge feedback for three
ledger failures and checks bounded guidance across ledger, journal-write and
missing-source failures. Prior native and source failures are retained in the
change log. This representative classification does not cover every filesystem
failure; exact successor native restoration is still required.

## Recovery, Watch and batch presentation gaps — 2026-10-10

The private Qt pass exposed gaps that membership-only and object-existence tests
missed. These are now explicit regressions in `tests/test_qt_scene_port.py`, which
is already in the macOS build's scene-test partition:

- Issues inspector dimensions must settle inside the browser after selection and
  retry expansion; merely finding its controls did not detect runaway layout.
- Retry Save to must use the shared interactive path field and folder emblem.
  Changing retry mode must not collapse the settings through a stale selection key.
- Recently Added and See All preserve newest-first history across playlist/title
  ordering and multiple output variants; playlist browsing keeps playlist order.
- Watch See All links sit beside headings, use text-only backgrounds, and retain
  route actions. Native hover aesthetics still require visual acceptance.
- The real batch coordinator sends explicit child boundaries. Qt must accept only
  the current child's title/thumbnail, reject prior-child metadata, retire the old
  artwork at boundaries, and show monotonic equal-URL batch progress (25%,75%,100%
  for two half-complete sources). Success, failure and skipped outcomes are covered.
- Confirmed run removal checks exact owned files, changed files, active work,
  failed Trash, cancellation and unrelated-file retention. Unindexed partials are
  explicitly retained. Native OS Trash is not claimed by the temporary adapter.
- URL-list composer edits/toggle and Create Video footer bounds are checked in QML;
  short control help checks one-line text and clamping at both window edges.
- Updater poll-failure injection proves the shared timer stays alive while unsafe
  installation remains blocked; this does not prove the historical incident cause.

`quality_harness/workflow_coverage.py` maps the new removal-review entry points.
Source/offscreen results do not replace frozen Mac or native Windows receipts.

The impersonation warning exposed a second gap: imports/version checks alone did
not prove browser targets existed. The compatible yt-dlp curl-cffi extra is now
explicit, both build scripts collect its native payload, and `--runtime-smoke`
requires the pinned yt-dlp handler to expose actual targets. Tests reject missing
or wrong handlers and verify the probe never forces impersonation on requests.
Existing smoke gates cover FFmpeg, ffprobe, Deno, TLS roots, pinned extractor/EJS
versions and readable solver resources. Hardware NVENC is optional on Mac; libVLC
is required only by the legacy Tk player, not the Qt Multimedia build.


## Popup gesture and focus restoration — 2026-10-06

A popup close must survive the remainder of the same held trigger gesture and
must not become a fresh open request when Qt restores editor focus. The
[popup reliability audit](history/POPUP_TOGGLE_RELIABILITY.md) documents reproduced
category/hover defects, the narrow fixes, prior-failure evidence, a cross-surface
pointer/keyboard matrix, and untested native acceptance. These changes do not
explain the separate persistent physical Done-click report.

## Inline Library notes report successful durable changes — 2026-09-30

The signed `e5d49d1` preview journey saved a note through the visible inline
editor, but D1 had no `organization/notes_saved` event. The annotation popup
already reported the same action; the inline route omitted that shared event.
The inline save now emits the existing bounded feature/action after durable
persistence and only when the note changed. It never includes note contents.

Earlier coverage checked inline persistence and popup telemetry separately,
so neither covered telemetry from the actual inline route. The new regression
fails before the fix and checks successful change, unchanged save, invalid
owner, over-limit input, failed persistence, and closed detail. The original
package evidence remains under `build/watch-progress-proof/packaged-telemetry-final-de-e5d49d1`;
a successor package must prove the new event in preview D1. This does not
promote the predecessor's failed full-journey receipt to a release pass.

## Idle Qt telemetry retries durable pending events — 2026-09-30

The exact `7fde501` packaged preview session left startup events queued after
its initial enrollment failure, even after the persisted backoff expired and
the preview version was admitted. Qt's existing continuous analytics poll now
wakes the existing product outbox at a bounded 30-second interval. The durable
owner still controls consent, transport backoff and immutable event identity;
no new event or retry owner is introduced. Closed sessions cannot wake it.

The previous retry regression called the startup producer a second time, so
it never exercised an idle Qt session. The new session-level matrix uses the
real durable outbox and failed-then-successful transports for startup and
feature events, with uninterrupted, consent-withdrawn and closed sessions.
Both uninterrupted cases fail before the fix and pass afterward without a
second producer callback. The failed packaged attempt remains under
`build/watch-progress-proof/packaged-telemetry-7fde501`; a new immutable package
must prove idle delivery before continuing the full telemetry journey.

## Ended video keeps its frame across player surfaces — 2026-09-30

The successor `03d8f49` native package retained the ended mini-player frame,
but its visible Watch hero Play was rejected after completion changed the
ranking of a freshly computed hero. The retained projection is deliberate;
actions now validate the displayed saved owner through the existing canonical
owner resolver. The retained-hero scene regression covers visible and hidden
scenes through completion, checks that a fresh hero differs, and asserts Play
admits the displayed item's index. Both cases failed with the former guard.
The existing progress-only test missed this because it replayed through the
provider directly instead of invoking the hero action. A new package must
verify this action before any install claim; predecessor images cannot do so.

Exact signed package `5ea8c0e` left a blank mini-player after Back and natural
completion. Its full-frame before receipt is
`build/watch-progress-proof/package-5ea8c0e-frames/07-mini-return.png` (also
visible in the two My Files captures). The existing decoder and progress tests
asserted Ended/completed and replay, but did not inspect the composed frame
at EndOfMedia. Qt VideoOutput defaults to ClearOutput; all three existing
surfaces now request KeepLastFrame, with explicit clearing when the playback
owner is replaced or closed so an old title cannot remain on a new session.

The maintained native test covers embedded, floating, and mini output with a
real decoded blue MP4, a rendered pre-end frame prerequisite, rendered end
frame, completed progress and replay to a new incomplete position. This is
native opt-in coverage, not a software-renderer proxy: Qt Quick's software
backend did not compose the video, and an offscreen Metal attempt crashed.
Both failed attempts are retained. The video sink itself becomes invalid at
EndOfMedia even when the output retains its texture; sink validity therefore
cannot stand in for composed frame acceptance. Native current and ClearOutput
negative-control runs are required before accepting this fix. A new package
must repeat the observed ended-mini journey before installation or release.

## Issues retry keeps its configuration and durable place — 2026-09-28

The Issues list previously sent a selected stopped run to Forge without
carrying its saved source or output settings. The new inspector reuses the
existing retry admission and manual MP4 settings controls. Its draft is scoped
to that issue, validated before admission, and leaves Forge's defaults alone.
The earlier route tests checked where a click navigated, but did not start a
retry from the selected issue or verify its settings at the admitted job.

The Qt scene journey now checks a stopped issue through Custom controls,
invalid CRF refusal, successful admission, failed retry retention, completed
retry removal, intentional queued retry removal, and ordinary active-run
exclusion. Separate archive and durable state checks cover active and queued
issue retries and restart persistence. Removing a queued retry removes it from
Issues because the user removed that run rather than stopping an active one.
These tests bound the shared run-state invariant; a new packaged Mac
interaction remains necessary for visual and native picker proof, and Windows
native parity remains open.

## Mini-player close preserves the visible page — 2026-09-28

Closing the corner player used to broadcast `historyChanged` even though it
changed no Library history. That broadcast rebuilt Watch's visible home scene;
its progress-based featured-title selection could then replace the title the
viewer was looking at. The existing mini-player regression covered moving,
pausing, expanding, and resuming, but never the close action while Watch home
was visible.

The Qt scene test now exercises the actual mini-player close button with two
saved titles. It establishes a visible featured title, changes playback
progress so a fresh projection would choose the other title, and verifies
close leaves the current Watch route and featured title intact. It also
verifies that an explicit history invalidation still refreshes the scene. The
test failed on the original close path and passed after the close path stopped
sending an unrelated history invalidation. It runs in the existing Qt scene
native-surface harness; a newly built desktop package still needs its own
interaction check.

The Folders browser's former "Run Deck" route showed projected runs and
previews without an export directory, while Forge's Run Deck included saved
completed exports. Its focused route is now "Issues": failed, stopped, or
skipped runs without a saved export. A rendered scene check holds a completed
saved run in Forge, verifies that Issues is empty, and checks its heading and
empty state. A model-level class regression proves active, queued, and preview
rows stay out while all three terminal issue statuses appear. The existing
metadata-preview check continues to cover the broader internal activity mode
used by the native browser. This distinction preserves a complete Forge deck
without labeling work in progress as a failure.

## Missing-media recovery keeps the saved item until replacement — 2026-09-24

The exact signed `761c878` Mac preview journey found a real failure: after a
saved MP4 was moved aside, Redownload synthesized a YouTube watch URL from the
item ID even though the original, single-item source was a different page.
That source could not be downloaded. Qt also removed the old Library record
as soon as the retry was accepted, before a replacement file or history write
existed. Tk used the same shared plan and early-removal method. A failed retry
could therefore erase the only saved Library card for missing media.

The shared plan now reuses the validated saved input only when the committed
row and original preview bind it to the same single item; playlist and batch
recovery still target the selected video ID. Both Qt and Tk review actions use
that planned source. Both UIs retain the old card through admission, failure,
and cancellation. The existing history upsert removes a missing old card only
when a validated replacement is durably recorded. Focused tests exercise the
single-source and playlist decisions, both UI review paths, retained Qt and Tk
history after admission, annotation lineage across failed attempts, and
replacement-on-commit. The prior Qt and Tk tests asserted the wrong early
deletion; the packaged failure and those prior assertions explain why existing
coverage missed the loss. All 137 focused cases pass in the repository
quality collection. The signed `761c878` artifact is still a failed recovery
gate; a new signed package must prove native redownload, failed retry retention,
and preview-D1 outcome before release.

## Qt composer terminal-state visibility — 2026-09-24

The first signed preview-D1 Mac journey exposed a local conversion failure
that was logged and counted, while the visible composer remained on "Checking
local files…". The bridge updated the global status but left its local progress
property nonempty; QML always prefers that property over global status. The
shared local conversion handoff now replaces progress with the friendly
terminal message for both worker failures and admission failures. A test first
failed against the prior bridge, then passed after the fix. It covers the
bridge terminal transition and actual rendered composer text, plus the
admission path. The signed `5dedd9c` package remains a failed visual gate;
the next signed Mac and Genesis packages must verify this user-visible state.

## Qt run progress semantics — 2026-09-24

The prior Qt scene checks verified run selection and status text, but never
checked the rendered tone or progress track. That let Forge keep a purple
percentage and the Run Deck keep muted text for failed, stopped, and skipped
runs. `RunStatusTone.qml` owns the status-to-color and terminal-label mapping;
`RunProgress.qml` owns the thin track. The rendered QML regression checks red
Failed, orange Stopped/Skipped, a red preview failure, the filled terminal
track, and the visible Run Deck labels after selection changes. A controlled
change from red to muted in the shared tone made the regression fail
(`build/qt-port-package/qt-status-tone-mutation.log`). The coverage is bounded
to representative statuses and rendered source QML; signed Mac and Windows
package visuals remain separate gates.
The Qt port exposed a telemetry ownership gap: `--ui qt` selected the Qt native
surface gate, while the presentation transport gate still constructed Tk
canvases. Its first `cold_ready` case failed before the Qt renderer was observed.
The Qt gate now reads actual QML `Image.status` through the existing bounded
`PresentationObservations` owner; image URLs remain in QML. Four rendered tests
cover a shared button, shared field, Library artwork, resize, and consent.
Five source-bound producer cases traverse the real local Worker and migrated D1
with 21 stored events, fault recovery, replay deduplication, and denied delivery
checks (`build/qt-port-package/qt-presentation-local-d1-repeat/receipt.json`).
The first Qt D1 attempt caught artwork recovery being split across two
operations when a Library data signal arrived between fault and repair; the
observer now retains that operation, and the regression asserts its identity.
The shared bounded owner also imports without Tcl; Tk's adapter loads Tcl only
when a Tk view is constructed. Other Qt runtime imports still reach `app.py`
helpers and their Tk dependency, so this check is scoped to the presentation
owner rather than a claim that the entire Qt bundle is Tk-free.
This is representative image-status coverage, not proof of every visual pixel
or of delivery from a final signed preview-telemetry package.

The first exact Windows package capture then exposed internal "staging files"
wording on an interrupted run. Shared recovery guidance now says unfinished
download files were removed and asks the user to try again; the durable
recovery test checks the actionable wording and excludes the internal term.
The first final Qt candidate-freeze attempt also failed before copying its
archive because the receipt allowlist omitted the two existing build selectors
(`VODFORGE_UI` and `VODFORGE_BUILD_TELEMETRY`). Their closed values are now
reviewed in the candidate owner and tested alongside rejection of arbitrary
keys and values. This records the actual Qt build settings without admitting
secrets into candidate metadata.
The first signed Windows Qt release-draft run `36060600829` installed the
candidate and its handoff receipt reported `relaunched`, but the QA runner
checked `MainWindowHandle` immediately. The app process existed while its Qt
window was still starting; the runner failed before measuring visibility over
time. The existing updater fault tests covered helper/installer outcomes, not
that post-handoff transition. The Windows QA runner now waits up to 30 seconds
for a visible window from the exact relaunched PID and executable, and records
the bounded wait in its receipt. The native PowerShell regression exercises
delayed visibility, a wrong executable, and a window that never appears. It
passed on Genesis; the failed CI receipt and handoff remain retained. A new
signed-artifact upgrade journey is still required before clearing this gate.

The signed Qt 0.2.2 QA baseline exposed a separate macOS handoff defect: the
helper installed and relaunched 0.2.3, but `open` gave the new process the
login environment. It opened the normal user profile, while the isolated
preview-D1 installation stayed on 0.2.2. Existing helper tests asserted
relaunch and rollback, and QA-feed tests asserted the original process's
isolation; neither crossed the handoff boundary. The existing macOS helper now
executes the verified app binary directly only for a previously validated QA
feed, inheriting the isolated HOME, profile, telemetry policy, feed and key
without writing the key into a script or command argument. Normal updates keep
LaunchServices. A native helper test executes the generated swap script and
checks the child environment and installed target; it fails against the old
path. The next signed baseline-to-candidate attempt exposed a second handoff
invariant: the isolated relaunch inherited the prior launch's exclusive
attestation nonce and exited at startup. The helper now generates a fresh QA
nonce, window token and launch ID before the new process starts. The native
helper test asserts both continuity of the private profile and rotation of
that identity. This covers the macOS QA handoff and its production/QA boundary,
not a Windows installer or a final signed update. Rebuild and repeat the real
baseline-to-candidate update, Repair, D1 and user-data checks before release.

## Qt artwork and Forge visual ownership — 2026-09-24

The earlier Watch/Library source tests counted bounded artwork requests and
checked the projected owner, but did not require an image to appear after the
asynchronous artwork worker completed. A native Library/Watch inspection
therefore exposed blank cards even with a usable cached thumbnail. The
four-case rendered QML regression now resolves one local JPEG through the
real artwork owner in Watch/Library group and media routes and checks the
final image source. Watch media also reached a Library-only bridge gate; the
test failed with the image still empty after five artwork results were ready.
The bridge now admits the Watch route and the QML bindings depend on the
notified scene projection, so completion repaints the cards. This covers
representative local-cache paths; native packages and remote thumbnail
acquisition still need separate evidence.
An exact Mac `88f6700` package then showed that the source regression was
insufficient for a real profile: an artwork worker remained in an OS file
open while the visible Watch groups had valid private cached JPEGs. The
single queued artwork lane prevented those later jobs from finishing. The
existing `QtArtwork` adapter now exposes only the bounded app-owned stable
thumbnail cache path immediately, while its background owner remains
responsible for role-specific and acquired art. A blocked-lane test asserts
media, playlist and avatar requests all return their real cached image URL
before the first job can finish. The first package remains a failed visual
gate. The corrected exact `677aa6a` Mac package visibly renders the Watch
hero/group and Library collection images, and its welcome first/third slides
show the emblem rows and slider. The exact Genesis package passed a synthetic
cached-image pixel check in its interactive desktop: both red/green channel
images and both Library media images appear. These are focused visual gates;
the remaining package, installed, telemetry and release journeys are separate.

The Forge/Welcome scene test previously verified the slider object and emblem
URL but not the final arrangement. It now checks the Tk-derived Activity to
Source Details split, popup size, centered heading and exhibit order. The
rendered captures are in `build/qt-port-package/parity-*.png`. Mac/Genesis
package visuals remain a separate release gate.

## Qt consent and lifecycle ownership — 2026-09-23

The Qt presentation binds the existing analytics consent, product telemetry,
run-recovery, shared download worker, and local conversion owners. It must not
derive permission from a region timeout, create an outbox in a disabled build,
record a playback attempt after consent changes, or report a local conversion
complete before Library history is durable. The Qt adapter's old product
outbox path call used an unsupported `data_dir` argument; this would fail in
an enabled packaged build while disabled source smoke stayed green.

`test_qt_analytics_session.py` covers disabled policy, both opt-in and unknown
prompt modes, grant/revoke, existing consent with recovery reporting, exact
private state paths, and failed consent writes. The worker-owner and local
conversion cases cover actual queue/terminal event order, URL-free dimensions,
and completion only after Library commit. Existing consent/telemetry owner
tests remain authoritative for outbox delivery and revocation. These are
representative cross-owner handoffs; source-native tests cannot prove the
packaged preview-D1 journey, installed platform UI, or production policy.

The Qt Library action test also removes a projected saved row after its owner
was captured: Play refuses to bind it to another history index, and Copy path
does not substitute another file. The Qt queue test verifies the removed run
is absent from durable recovery and never starts after the active run ends.
The Stop/Skip test checks the actual shared-worker flags and child interruption
handoff. It does not substitute for packaged mid-download cancellation and
Skip results on both platforms.

## Full-cover shared artwork during resize — 2026-09-22

`MatteBackdrop` owns one display-sized motif image per window and theme. The
image is shared by scene underlays and projected labels, and normal resize
events only move the image; they do not resample it. The old 1200×800 image
left a 150 px uncovered strip in a 1350 px Mac window. The expanded-window
native case failed before the repair and now checks coverage across three
sizes, unchanged image identity, and the final captured surface. The same
coverage case is required on Mac and Windows through
`test_matte_projection_resize_native.py`. This is a structural and rendered
native check; the held-pointer test below remains a separate release blocker.

## Windows live-resize paint gate — 2026-09-22

`test_windows_resize_inflight_native.py` is required by the Windows
`native_surface_contract`. It runs the real Forge window in an interactive
session, injects two OS window-edge drags, and samples a fixed, verified
interior crop of its owned HWND from a separate process every 50 ms. A sample
is discarded if native bounds change during the grab; foreign top-level
overlap is checked before and after it. The static fixture fails when an interior frame
is still more than 2% different from the end of the same-size interval after
200 ms. Both drags must change native window width by at least 80 px, and at
least four distinct window sizes must be captured. Empty or missing transition
evidence fails. The pure oracle test has a
synthetic delayed-control negative control; a normal static sequence passes.

This gate was added because the earlier Windows probe recorded geometry and
callback gaps, but no rendered frames. On `desktop-genesis`, the pre-change
Forge held one window size for up to 1.9 seconds while the composer, labels,
buttons and Run Deck repainted in stages. A plain Tk baseline followed the
same drag without the long holds. Restricting the existing shared matte
projection to redraw text on actual widget/content changes improved callback
gaps and geometry cadence, but the exact Windows native gate still fails. The
`4427088` source-native Genesis run had two admitted native drags (315 and
327 px), a maximum overlapping timer gap of 98.8 ms, and a same-bounds
Forge epoch still 5.4% different after 403 ms. Root Configure was delivered
before that epoch, but the old breakpoint layout remained visible. Narrowing
the existing layout owner to visible-view and changed-placement work made the
pixel gate pass twice at `d0e1412`, with 111.4 ms maximum UI timer gap on the
first run. The separate pointer/edge gate below still fails.
The resize remains a **release blocker**; sampled HWND frames are server-side window
pixels, not physical display refresh or packaged-app proof. Do not claim the
resize is fixed from a settled screenshot, an empty capture, or the improved
timing alone.

The diagnostic recorder saves only a fixed interior of the attested VODForge
HWND. An earlier moving desktop crop could include pixels outside the window;
those frames were removed. An earlier recorder also associated pixels with
bounds read before a 60–70 ms grab, even if the window resized during it.
`test_window_capture.py` now rejects that mixed-size case. Win32 descendant
compositing was tested in an isolated QA candidate; it failed both pixel and
timer gates and was removed. Keep physical display and packaged validation
separate after the source-native gate passes.

### Held pointer must track the native edge

The paint gate cannot detect a window that moves in large jumps while its
controls remain together. `assess_pointer_tracking` now pairs independent
held-pointer and native-frame observations during two real OS drags. Each drag
needs at least 30 sound samples and 80 px of both pointer and edge travel; its
95th-percentile edge lag and largest pointer travel while the edge is stationary
must each stay within 24 px. Samples whose pointer/frame query spans more than
20 ms are excluded. Synthetic smooth and jump cases and actual plain-Tk
baselines establish the oracle: Genesis baseline p95 4 px and Mac baseline
p95 3 px. A failed or unobserved drag cannot pass.

The exact `d0e1412` Forge source still fails: Genesis corner-drag p95 lag was
67/66 px, with 78/70 px stationary-edge pointer travel; Mac right-edge p95
lag was 90/87 px with 47/49 px stationary-edge travel. A clean `e31d6e1`
Genesis right-edge run without pixel capture still failed at 44/47 px p95,
versus the 4 px plain-Tk baseline. Mac Library without records also lagged
40/43 px. Windows runs separate required pixel and right-edge pointer tests;
`test_macos_resize_pointer_native.py` is required by the Mac
`native_surface_contract`. No packaging or release promotion can use
the paint-only pass to clear this live-drag defect. The next fix must reduce
the frame motion lag without bypassing either shared rendering or native edge
authority.

## Header action material ownership — 2026-09-22

Invariant: a visible navigation action must receive one complete shared stone
face at its final size, with its icon and label on that face. Resting is raised;
hover and selection are recessed. The Forge composer remains the shared recessed
field with a continuous face behind its children. The prior header routed a
nonstretchable full button image through ttk's nine-slice layout, so ttk could
repeat fragments and produce seams. A later style application could also replace
the material layout. Style-name and producer-image checks missed the consumer's
actual image, label, and screen pixels.

The header now uses the existing canvas action adapter and renders
`action_button_image` at the allocated control size. The shared button metrics
provide its height and content allowance; its label, icon, and surface are
owned by that one control. `test_shared_header_action_native.py` is required
by `native_surface_contract` on Mac and Windows. It checks owner, item count,
full-size image, icon/label, idle/hover/selected pixels, compact width, theme
reapplication, and a producer mutation that the selected-depth oracle rejects.
`test_matte_native.py` also checks the composer and a separate scene navigation
consumer with a flattened producer. The Library inline-copy test now observes
the scene owner's actual image replacement on hover and press; its old
`pointer-state` border oracle described a retired rendering path. These are
representative cross-owner checks, not proof of every control or Windows packaged rendering. Native source
passes still require exact packaged visual and interaction qualification.

The Mac player overlay keeps its static lower control gradient and keyboard
focus stroke. `test_player_control_hover_keeps_static_gradient_without_filled_state`
exercises the AppKit drawing owner for hover, press, and keyboard focus; a
transient filled path fails it. Native playback and packaged video compositing
remain separate acceptance gates.

## Material states and first-map geometry — v139

Invariant: each enabled hover role must change rendered material, and every
projected backdrop/scroll body must match actual settled geometry on first map,
ancestor movement, and remap. Mac Done exposed a default ttk role omitted from
recessed shading; previous scene-renderer and color-role tests did not execute
that owner. `test_ttk_owner_renders_raised_to_recessed_hover` failed before the
one-role fix; actual Settings Enter/Leave raster tests reproduce and verify the
response plus secondary action and own-popup192. Raised resting is preserved.

Windows packaged evidence exposed correct Canvas item width but stale actual
child allocation, plus an unchanged-size matte canvas moved by an ancestor.
Previous Settings bounds tests resized before checking, masking first-map failure.
`test_native_initial_geometry.py` checks first-open before any resize, ancestor
movement/remap/retirement, and deliberate allocation/projection mutations. Fixes
extend existing owners; no independent geometry or rendering subsystem. Bounded
coverage is default and injected192 locally plus targeted actual Windows192;
fractional/mixed-monitor and full package release qualification remain separate.

## Constrained high-density Welcome — v142

Invariant: scale fonts and their containing layout together, and keep complete
actions reachable without shrinking text. The enabled Welcome entry shared a
frame carousel with disabled automatic showcases, but its fixed590x560 shell and
135px caption did not scale with inherited buttons. Earlier carousel tests covered
only default units. New enabled-entry tests independently measure fonts and every
visible action's requested width over all six slides, default/192, minimum/wide/
return; rendered review caught a clipped Skip label missed by rectangle containment.
Native text requests now drive footer reflow. The existing scroll surface handles
constrained high-density content, including caption reach and descendant wheel
routing; default centering and explicit Try it dismissal remain checked. No new
onboarding behavior or automatic invocation. Physical Windows192 is separate from
local injected metrics, and neither proves fractional/mixed-monitor qualification.

## Guides and the fine-tuning harness

Use the [harness operating and maintenance guide](HARNESS_GUIDE.md) for how the
harness works, how to run and extend checks, and the required before/during/after
evidence standard across every behavioral domain, including restrained controls,
clear task flow, and explicit usability review throughout UI interactions. It also identifies current
enforcement gaps: existing passing reports must not be mistaken for complete
interaction coverage. [Release gates](RELEASE_GATE.md) define artifact promotion.


Encoder quality, size and speed calibration lives in the companion
[fine-tuning harness](../fine-tuning/README.md). Its measurements select settings;
this harness verifies production behavior. Set `VODFORGE_NVENC_TESTS=1` on a
supported NVIDIA Windows host to include the real preset worker GPU tests.
A skipped GPU test is not hardware verification.

## DPI caller overrides and fitted artwork — 2026-09-20

Canonical dimensions must convert once at the actual window owner; measured child
requests must remain measured. Primitive-only DPI tests missed Forge and Output
Details callers overriding scaled font defaults and width, run-deck capacity
using physical width with canonical tile size, and PRO artwork fixed at20 pixels.
New root default/192 checks cover the actual820 minimum, narrow/wide/return, URL
usable allocation, destination/action reachability, capacity and empty copy.
Output Details covers its own popup units independently of root, lossless scroll,
section tags and protected Done. PRO tests require window height and native backing.
All have retained prior failures. Root brand/icon and Library field/sidebar/card
checks provide representative cross-owner coverage, not every consumer/platform.

Media image logical bounds must preserve aspect when physical backing is larger.
Square/landscape/portrait matrices caught a native-adapter intermediate stretching
fitted pixels into the full slot. Native real portrait and brand-placeholder cases
now verify fitted and full-slot dimensions independently. Existing image ownership
and renderer are reused. Actual Windows v136 card/menu/search/Forge proof is separate
from local injected DPI and from outstanding packaged Dock/taskbar qualification.

## Native list focus is distinct from selection — 2026-09-19

Three current readonly list consumers (Library locations, folder ancestry and
player ChapterList) had selected-only style maps. Actual keyboard focus moved
and OS Down selected the next row, but focused/unfocused RGB captures were
identical. Existing chapter selection tests asserted values and selection only;
they could not detect missing focus presentation. Settings contains no Treeview;
that earlier inventory label was incorrect.

The existing ui_styles owner now shares focused-selected accent-dark/on-accent
and unfocused-selected accent-surface/text maps across these three styles. No
list implementation, keyboard behavior or data owner changed. New maintained
shared-controls cases measure the selected-row RGB region with true focus states,
OS Down, readonly OS typing, and focus-withheld/restoration negative. All three
fail before the style change. Existing segmented-control and player-volume focus
cases provide representative cross-owner coverage of the invariant: selection
or a stored value is not keyboard focus, and losing focus restores presentation
without changing content. Results are source-bound in the worker handoff. One
current theme is qualified, not all themes/platforms/physical input or external AX.

## Reveal readiness excludes intentionally undisplayed content — 2026-09-19

Default Library missing-media dismissal exposed an indefinite restore cover:
`WidgetReveal._managed` treated an offscreen canvas Entry and its placed hint
as required mapped descendants. The logical overlay retired, but the visible
error frame remained and intercepted a fresh intended click. Readiness must
wait for required visible work, never for work excluded by the current viewport.
The existing shared reveal owner now recognizes hidden/offscreen canvas windows
and hints placed relative to them. Visible children retain geometry checks;
owner-supplied readiness, cancellation and lifetime guards remain unchanged.

`test_default_library_missing_media_dismissal_does_not_activate_underlying_item`
uses the default Library fixture (not the legacy folder autouse fixture), two
isolated subjects, OS Play/Back input, observed new playback intents, durable
history/queue comparisons and fresh intended second-subject input. Initial
fixture registration, offscreen driver target and duplicate accepted-operation
counting errors are retained separately from the confirmed surviving-cover
failure under `mac-resume-v60`. The prior generic reveal test excluded only an
unmanaged Frame: it missed canvas-managed yet intentionally unmapped content.
Three added shared-owner cases cover offscreen windows, hidden window items and
placed hints; all fail with the prior implementation. Each also keeps a genuinely
visible one-pixel control unready, then verifies completion after usable geometry.
Existing reveal lifecycle cases cover cancel, destroy, replacement, Escape and
stale callbacks. Representative composed consumers are playback and relink
entry/return; cross-owner latest-intent/settings and telemetry-revocation matrices
remain separate safeguards for excluding retired work from active progress.
Executed source-bound outcomes are recorded in the worker handoff; this is bounded
representative coverage, not every visibility/interleaving or packaged proof.

## Viewport work must preserve reachability without rendering invisible rows — 2026-09-19

The full-app native resize profile exposed home Recent Downloads rebuilding
four offscreen cards at y669 on every changed Configure. Catalog and Watch
virtualization already bounded visible rows, but home used a fixed one-page
loop; existing count/paging tests did not compare that page with the viewport.
The same Library catalog row, scroll-notification and anchor owner now handles
the bounded home recent row with zero overscan. A wholly offscreen row has no
rendered card or hit target, while its full extent and matching count remain.
Scrolling admits the canonical row; its context identities and Details action
remain current. No visible layout is deferred and no redraw debounce is added.

The actual home regression fails before the fix and passes afterward across
three widths, scroll admission and Details. Shared row-window tests cover both
boundaries and retain ordinary catalog overscan/removed-tail behavior; existing
Library/Watch pixel/aspect fault cases provide representative cross-owner proof.
The native before failure is resize-home-v107-before. Current exact-source
results remain in continuity. This fixes excess invisible work; it does not
establish fluid native-frame tracking or waive the original resize gate.

A native-backed large-background experiment improved frame cadence but failed
bounded theme-replacement RSS checks, including the real mainloop. RGB/RGBA
and explicit cache-policy controls did not resolve it. Both runtime experiments
were removed; the original PhotoImage background passes the same memory bound.
Keep this failure visible before expanding native-image adoption to large
textures. Small-surface/native lifetime checks had not covered that workload.

## Native drag observations must retain crossing intervals — 2026-09-19

The v104 full-app/baseline native drag comparison exposed a diagnostic omission:
heartbeat gaps were included only when both callbacks fell inside the gesture.
A timer deferred until after mouse-up therefore disappeared from the summary.
Original app/baseline traces show overlapping gaps of3107.51/2967.36ms; legacy
contained-only summaries reported about17ms. Neither metric measures native
frame tracking; independent cursor/frame observations remain separate.

The invariant is that an observation spanning an interaction boundary must not
be discarded precisely because the event loop was unavailable. The existing
resize_observations owner now selects overlapping callback intervals without
double-counting a gap spanning multiple gestures. Tests vary down/up crossings,
whole-gesture stalls, ordinary interior samples, unrelated callbacks and no
intervals, alongside the existing first-released-geometry checks:9pass. The
prior contained predicate drops all3crossing examples; the corrected predicate
retains them. Evidence is resize-frame-v104-heartbeat-{reconciliation,mutation}.json.
Existing release-geometry tests inspected spatial samples only and never tested
timer interval selection. Original receipts and legacy metric fields are retained;
the runner adds explicitly labeled overlapping statistics. This is a diagnostic
repair, not a performance fix, new latency threshold or release-gate promotion.

## When and how to strengthen the harness

September 29 file navigation design follow-up: the location trail must stay on
one line while keeping every parent reachable at narrow and wide widths. The
existing shared StoneButton now supports quiet breadcrumb links; the current
folder has stronger text, long names elide, and hidden ancestors use the existing
anchored popup. Back follows below the trail and uses the same compact treatment
across Library detail, Watch, and Player. Earlier column geometry checks missed
multi-line path growth and gave every breadcrumb the weight of a primary action.
Four rendered cases exercise root and deep paths at 1,025 and 1,600 pixels,
including opening a hidden parent and root Back. All four fail against the prior
layout (`build/file-navigation-design-proof/prior-path-layout.log`); the complete
interaction suite passes 26 cases. The first narrow-layout receipt caught a real
overflow: ancestor rows now shrink within the available width and the compact
trail reserves space for the current folder. Native screenshots must verify the
packaged material and navigation; these source cases do not establish native
transition timing or Windows packaged parity.

September 29 folder loading and player return follow-up: pending filesystem work
must not be published as verified empty content, and Back must preserve the
originating browse route regardless of playback state. The folder scan retains
known routes or the last same-folder listing until a result arrives; empty/error
results still replace that content. Loading copy waits 300 ms and resets for each
navigation, including a second path while the prior delayed message was visible.
The player reuses its retained origin when Back creates the corner player,
matching its paused-player return behavior. Earlier geometry tests verified
column boundaries but missed disappearing rows; earlier player tests asserted
the old hardcoded Watch return rather than the user's actual Library origin.
The new rendered cases cover known routes, fast and slow empty/file/error results,
playing and paused Library detail/folder and Watch group origins, and mini-player
closure after return. Against the prior runtime, seven of ten cases failed
(`build/folder-player-return-proof/prior-behavior.log`). The existing real Mac
playback test also now checks return to Library and continued corner playback.
The short-delay test warms initial scene rendering before timing navigation;
the retained first attempt includes the cold scene exceeding that delay.
The Mac Python 3.11 CI receipt also preserves delayed Qt timer delivery past a
fixed 320 ms wait. The test retains its fast-navigation no-flash assertion and
waits up to one second for the slow-navigation visible outcome; the product's
300 ms delay is unchanged.

September 29 Run Deck, terminal activity, folder geometry, and path follow-up:
the invariant is that a change in content or terminal state must preserve the
user's context and the evidence of work already performed. The shared visible
Run Deck now applies the all-runs priority to interrupted records; the bounded
terminal journal retains one witness for each reached activity step. Earlier
deck coverage checked backend order and the expanded popup, but omitted the
four visible slots. Earlier journal coverage verified the failure cause after
restart, but did not verify reached steps. The expanded cases in
`tests/test_qt_interaction_invariants.py` and `tests/test_run_state.py` check
failed/stopped/skipped outcomes, child and parent attempts, durable reopen,
omission of unreached steps, stable columns throughout asynchronous folder
scans, and retained selection as scrolling grows the Library list from 48 to 100.
The prior implementation plus a bounded removal of the fixed column widths
failed 12 of 14 selected cases; the corrected focused four-file suite passed 358.
The initial geometry test passed a native Path where ArchivePath was required;
that fixture error was corrected before recording the prior-behavior result.
Native packaged inspection then exposed an artwork boundary: visible cards use
interrupted-first order while hero selection and eager artwork use history order.
Visible cards now reuse the existing on-demand artwork slot, as the all-runs list
already does. The three terminal-state cases include more completed records than
visible slots and verify the visible interrupted card's actual local artwork URL.
They fail against the prior QML binding (`artwork-prior.log`). Existing artwork
coverage tested completed-only ordering and therefore missed this disagreement.
Both Windows CI jobs then caught the new assertion comparing Qt's forward-slash
local-file spelling to native backslashes. The assertion now compares Path
objects for the same exact file; the application code and missing-artwork oracle
are unchanged. The failed CI log is retained (`ci-500b05f-failed.log`).

The path invariant is shared by MP4, MP3, and original-audio naming: generated
names respect both Windows UTF-16 path budgets and UTF-8 component budgets,
retain the channel/playlist/title hierarchy and provider identity, and never
create a path-safe fallback destination. Unicode cases exercise both path
styles, three media extensions, and actual filesystem writes/readback. Existing
ASCII path-budget and legacy-output discovery cases missed multibyte component
limits; both remain in the focused suite. A representative long Windows path
also exposed title-first allocation reducing the folder title to four characters
while keeping a long filename. New output allocation now shortens the longest
editable names first; the readable-name assertion fails against that prior
allocator (`balanced-prior.log`). Fixed-filename discovery retains its existing
allocation order, and legacy paths remain read candidates for older downloads.
These checks establish local filesystem and source/Qt
behavior; they do not prove Windows packaged exports or recover steps absent
from an older terminal journal. Native packaged Mac visual proof is recorded in
the repository's ignored continuity record.

Every confirmed product bug is an input to harness improvement, whether discovered
by a user, telemetry, support, development, or a release run. Do this as part of the
same fix, before describing that work as complete. A specific regression test and
a harness improvement serve different purposes; one is not a substitute for the other.

The public-source download check accepts a typed no-video refusal only when
the retained rows and the extractor's reported list agree. Older receipts can
omit the input-list facts. The desktop failure tests send controlled extractor
responses through the ordinary worker and both analytics settings. The Qt tests
exercise report, dismissal and attachment choices against a local receiver,
including a second failure arriving while the first invitation is open.

September 30 popup/scroll/presentation follow-up: retirement must release the
underlying owner, not merely remove its visible content. The installed preview
still contained the older hover-based popup dismissal; all three existing actual
press/explicit-close regressions fail with that installed QML. Current shared
pointer-based dismissal passes those regressions and scroll-away/back cycles,
including a held press whose release must not consume a later activation.
Source fixes must be checked against the installed artifact before attributing a
fresh report to another focus bug. Watch home, channel and video routes also have
monotonic wheel-notification checks; projection refresh retains scroll geometry.
The reported intermittent vertical reversal has not been reproduced by these
bounded cases; they do not establish physical trackpad timing coverage.

Earlier player-surface coverage asserted QML binding and hidden visibility with
an offscreen platform, which cannot detect a surviving native fullscreen Space.
The new opt-in macOS test checks AppKit's actual fullscreen flag, presentation
visibility and real media playback across playing/paused Back and floating
transitions. The previous implementation fails native Back: the hidden window
still has the fullscreen style. The shared Player scene now requests normal
presentation before hiding, allowing Cocoa to retire its fullscreen Space.
No native replay, new window owner, timers or platform-specific polling was added
to product code. Native Windows presentation remains a separate evidence tier.

September 30 retained-progress follow-up: a retained browse projection must keep
its item/rail identity while reflecting changes accepted by its existing progress
owner. The prior hero test read a newly computed projection, and the mini-player
test deliberately retained the old hero; neither checked its painted progress.
The new visible/hidden scene cases fail on prior source after natural end, replay
and a backwards position. They check actual label text, completion/resume state,
stable projection/rail identity, retired-generation refusal, and a reopened durable
ledger. The Bridge publishes only accepted progress changes for that owner; Watch
updates its small progress projection without rebuilding catalog delegates.
Existing player binding/ledger tests retain provider-readiness, wrong-path and
failed-persistence coverage. Native packaged replay/Back remains a separate proof
from controlled provider snapshots. Captions placement was withdrawn as a defect;
the transient fullscreen white strip has not been reproduced and receives no
speculative runtime patch.

The real native replay case caught a second owner boundary the synthetic sequence
missed: Qt stop() emits a transient zero position while still paused. Both paused
Back and mini Close previously stopped the provider before retiring the progress
binding, saving that zero as resume progress. Both now use the existing Bridge
close path, which flushes/retires progress before its URL notification stops the
provider. Two real-decoder Cocoa cases verify natural end, actual Play replay,
fullscreen/floating/Back transitions and reopened ledger position; the prior
mini-close implementation fails the durable readback. Transport emblems have a
separate rendered topology check: ignoring the central numeral, the arc and its
arrowhead must be one connected silhouette. Both old directions fail at enlarged
inspection size. This is targeted coverage of a reported aesthetic defect, not
general automatic discovery of unknown visual defects.

The approved captions spacing follow-up uses the shared menu's actual column
height plus its intentional 5px padding, retaining its 250px cap and vertical
scrolling. Prior zero/one-track cases measure 94/136px rather than the required
76/92px; both regressions fail before the change, and the eight-track case checks
the retained cap. Placement and close behavior stay with AnchoredPopup. The first
full build also caught the analytics test's synthetic playback context missing
the newly required record field; its denied-once event assertion is preserved.
The next full scene process captured an unpainted transport Canvas after a fixed
150ms delay. The visual test now waits for its actual painted signal and composited
pixels within two seconds, retaining the connected-silhouette and extent assertions.
The original failed build receipt remains under build/watch-progress-proof.
Linux CI also captured an 11-pixel numeral edge outside the Mac-sized exclusion
mask. The central exclusion now covers both platforms' numeral widths while
leaving the actual outer arc and the prior detached arrowheads exposed. Retain
prior-source rejection and native whole-icon inspection; this mask is only for
the arc connectivity assertion, not approval of typography or overall aesthetics.

1. Preserve the concrete reproducer and add a regression for the reported failure.
2. Identify the invariant that failed, independently of the affected screen or tool.
   Examples: accepted intent survives delayed readiness; only the current owner may
   commit a result; failed effects never report success; retries preserve identity;
   cancellation/consent withdrawal stops future effects; teardown cannot deadlock.
3. Review where that same invariant applies across existing subsystems. Select a
   bounded, risk-based set of representative owners rather than auditing the whole
   application. For lifecycle/sequencing bugs, consider player/provider readiness,
   settings persistence, queued work, telemetry transport, updater handoff, and
   asynchronous UI results—not just another control in the original screen.
4. Extend existing scenarios with meaningful variations: ordering, delayed readiness,
   failed-then-successful effects, repeated commands, owner replacement, stale/late
   callbacks, shutdown, restart, and permission changes. Choose only variations that
   apply to the owner's contract. Do not invent behavior for an unsupported operation.
5. Assert independent observable outcomes: provider state, durable files, identity,
   delivery receipts, or absence of external effects. A displayed value or successful
   method return alone is insufficient. Exercise production owners with controlled
   faults; avoid testing only a parallel toy implementation.
6. Verify the exact regression fails before the fix when feasible. Demonstrate that
   the generalized checks detect the broken invariant using the prior implementation
   or a bounded fault/mutation, then pass with the fix. Record any unexecuted tier.
7. In the fix's evidence/continuity record, identify the root cause, invariant, affected
   owners, added or reused scenarios, variations, executed results, and remaining
   coverage limits. If existing harness coverage already exercises the class, name
   that coverage and explain why it missed this instance; update its fixture, gate,
   or execution requirements as appropriate. Never say “covered” solely because a
   new regression lives under pytest.

Apply this process when a bug exposes a coverage gap, a new lifecycle/provider
boundary is introduced, or a supported behavior changes. Preserve the bounded
review budget: extend the relevant class, do not automatically rerun every E2E
journey or build a generalized runtime framework. Final publication still follows
its existing exact-artifact release requirements. Previously passed evidence does
not prove newly changed behavior.

Current cross-owner sequencing coverage is in
`tests/test_cross_owner_lifecycle.py` and `tests/test_playback_control_lifecycle.py`
(relative to this directory). The required repository suite runs these through
`pytest_harness`. They vary debounce/write failures, delivery retries/withdrawal,
readiness delays, replacement/replay, latest intent, and callback lock ordering.
The packaged playback probe additionally verifies actual provider volume after
pre-play changes and file switches. These are representative checks, not a claim
that every subsystem or possible interleaving is covered.


## Original reuse must share the fresh preservation contract (2026-09-16)

The independent persisted-first H audit found two same-intent Original commits,
with a directory count increasing from one to two. Independent artifact probes
confirmed two identical, fully decodable M4A files. H is immutable evidence of
the bug, not a successful Original reuse run. The first driver only asserted
successful export outcomes, so it missed the duplicate despite recording it.

Reuse omitted the source-preservation plan required by Original validation.
Its shared AudioExportPlan matcher also assumed MP3 codec, CBR targets, and MP3
metadata controls. Fresh Original validation followed a separate preservation
branch and passed. Four AAC/Opus regression cases fail on the prior source:
see original-reuse-before.log under build/variant-help-20260916.

The invariant is that a valid artifact accepted at commit must remain eligible
under the same source-preservation intent, while changed codec/container,
sample rate, channels, unexpected video, truncated duration, or corrupt media
must still fail closed. Fresh and reused Original audio now share the same
preservation matcher. Advertised source bitrate is not a CBR encode target;
Original source metadata is not an MP3 metadata toggle. Reuse receives the
actual plan. Tests vary AAC and Opus across both owners and isolate diagnostic
callback failure from candidate validation.

The existing reliability.duplicate_artifact_transitions gate now generates
audio-only AAC HLS and Opus DASH fixtures, uses actual yt-dlp/FFmpeg/probing,
persists and reloads real history, then repeats and repairs a missing sidecar.
It asserts an explicit reuse receipt, no media download progress, unchanged
physical namespace and hashes, readable outputs, restored metadata, and cleanup.
The expanded gate passed all 14 actual jobs, including MP4/MP3 variant/retry
checks and six Original jobs. The producer follow-up must additionally assert
persisted reused_count and unchanged media files, not just success_count.

Miss observations now report the last bounded candidate rejection category
with privacy-safe validation provenance where available, or explicitly report
no eligible candidate / unavailable probe. This is not a reconstruction of
every rejected file or a guaranteed root cause. Existing coverage missed the
class because it tested fresh Original preservation and MP3/MP4 reuse separately;
it had no real audio-only source feeding Original fresh -> history -> reuse.
No existing duplicate user files are deleted. Source/harness and preview
evidence do not certify new signed packages or native resize smoothness.

## Observed output facts must survive later projections (2026-09-16)

The independent MP3 producer/D1 audit found that requested settings and a variant
label did not establish the actual output properties or physical separation.
A second regression exposed a sequencing error: validated bytes were physically
committed, then a metadata projection failure prevented the commit observation.
The pre-fix test in build/variant-help-20260916/download-postcommit-observation-before.log
fails with an existing destination file and zero committed observations.

The invariant is that a durable effect is observed at its boundary, independently
of later presentation/history work, and optional observations never own media
success. Download fresh commits and validated reuse now project only the existing
successful ffprobe facts. Local conversion sends its actual committed path and
validation probe through its existing local event queue. Observation failures are
isolated; consent is checked before adding filesystem work and again by the
telemetry owner before recording. No new probe, timer, subsystem, or fallback to
requested settings was added.

tests/test_output_observations.py varies MP4, MP3, and Original containers;
fresh commit and reuse before a metadata fault; local conversion; absent,
multiple, malformed and out-of-range probe values; identical bytes in distinct
directories; shared directory and hardlink identity; same-intent reuse; missing
or unreadable peers; symlinks; malformed history; and independent scan caps.
It checks physical files, field absence, privacy, and continued commit recording
when enrichment fails. tests/test_local_audio_video.py also proves a broken
commit observer cannot prevent history metadata or cleanup. Backend integration
persists the new facts in D1, rejects private/unbounded fields, and retains
cross-language vocabulary parity.

Bounded in-memory mutations detected both removed physical identity comparison
(two failing collision cases) and falsely substituted bitrate (four failing
fresh/local observation cases). See observations-mutations.json and its logs.
These mutations do not change repository source. The original sequencing case
and the generalized variants pass with the fix. Earlier coverage asserted
requested intent, folder names, and aggregate commit/reuse counts; it did not
compare persisted outcome properties or insert a fault between commit and
metadata projection.

Scope is deliberately limited. Stream bitrate is the probe-reported value
rounded to kbps, not an instantaneous VBR claim. Directory counts cover recognized
regular media files in a shallow scan of at most 128 entries, not a universal
principal-artifact count. Physical comparisons cover at most 32 comparable
retained peers within 5,000 history rows. Missing, capped, unreadable, unknown,
multiple, and no-comparable states remain explicit. A distinct result is a
point-in-time observation, not race exclusion or proof that no overwrite occurred.
Source fixture tests and local D1 checks do not replace the fresh preview
producer packet, native GUI checks, or exact signed-package acceptance.

## Forge geometry must not replay data projection (2026-09-16)

The native unprofiled Forge5000 comparison still had a491ms maximum heartbeat
gap after the earlier selected-view fix (baseline760ms). Forge rebuilt persisted
run history both for its header and for capacity changes. The renderer's existing
snapshot no-op check came after that expensive work. Geometry now reuses its last
data projection and summary; ordinary data/progress refreshes replace it, and
forced view entry reacquires current history. Only four display candidates plus full-history summary/count are retained.
No list-identity invalidation, additional polling timer, or new data owner is introduced.

The broader invariant is that presentation-only changes must not replay data work,
while actual state transitions must remain authoritative. The25/5000record
state-authority regression failed before the fix: one initial render plus three
capacity changes made four projections. It now makes one. The same production
renderer checks queue promotion, active57percent progress, completion, and removal,
including mutation of the same list/record. Existing Library phase reconciliation,
padding burst/latest intent and RunDeck active progress tests provide the bounded
cross-owner comparisons; all132state-authority tests pass. Earlier renderer tests
asserted widget rebuild counts, so they missed work before the no-op decision.

The required native surface suite now varies empty/25/5000history, real root/deck
geometry, hidden-history mutation, re-entry, and removal-to-empty; it asserts
visible tile text, mapped geometry and capacity. Windows source-native execution passed all seven focused cases. Unprofiled
measurement on sourcef7 recorded5000row max100ms versus7c948ms;25rows108ms,
empty43ms. All four runs subsequently hit the existing thumbnail destruction
callback fault, so these are pre-shutdown measurements, not clean completion.
Full raw geometry/gap/CPU traces remain in build/variant-help-20260916/native-forge-f7af1a8.
CPU remained high (large9.875s before versus10.56s after per12s drag). Programmatic Tk geometry,
headless owner tests, source native drags and exact-package acceptance remain
separate evidence; no CPU-efficiency or Chrome-equivalence claim follows from
projection counts. Active job event frequency and very large-history projection
on actual model changes remain outside this geometry-only optimization.


### Thumbnail teardown and measurement lifetime

The native resize runs exposed a Configure callback accessing an already-destroyed
sibling thumbnail label. Python widget existence did not imply a live Tcl command.
The production thumbnail owner now rejects a closing application or missing Tcl
surfaces before image work. The prior source owner fails both closing and removed
sibling variations with TclError; current source passes. The required native test
removes the sibling, generates the bound Configure event, and exercises the normal
application close protocol, checking no callback errors and actual window exit.

The broader closed-owner invariant already appears in choice popover anchor
destruction and delayed player/telemetry callbacks. Those tests did not cover
Configure delivery during recursive sibling destruction. New coverage extends
that concrete lifecycle boundary without changing the renderer or shutdown owner.
Separately, the probe's error callback recursively called destroy and amplified
the product error into an access violation. It now exits the loop without recursive
destruction; normal completion uses the application's existing close authority,
and the final receipt is written after shutdown with all late callback errors.
An intermediate measurement file is explicitly not a clean-completion receipt.
Fresh native execution of the new guard/probe is pending; no old receipt is relabeled.

### Thumbnail render admission during resize

Background-only programmatic profiling on f041 isolated repeated thumbnail image
work during Library resize. The mapped thumbnail wrapper emitted Configure for
position changes while its render inputs stayed identical. The existing owner
rebuilt both the Library and active-job images anyway. Two reversed-order
experiments skipped 206 identical render requests per run: Library request
lateness p95 fell from 259/262 ms to 9.30/8.85 ms and heartbeat p95 from about
52 ms to 25 ms. All 360 requested geometries were observed without mismatch.
These are controlled source experiments, not OS-drag or presented-paint proof.
Total CPU stayed near one core; the common Tk layout/native drawing cost and
Windows drag qualification remain open. Root Configure filtering and rounded
button image reuse did not resolve that CPU cost and were not landed.

The production thumbnail owner now retains only its last committed input/output
snapshot. It checks source object identity, target dimensions, placeholder mode,
source paths, palette, actual label bindings, and live Tcl image resources before
reusing pixels. Source references prevent object-id reuse; failed renders never
advance the snapshot. New source content at the same path, palette/size changes,
cleared labels, and retired native handles still require new images. It neither
defers real changes nor freezes the display during resize.

The broader invariant is that presentation events must not replay expensive work
when the semantic state and committed effect still agree. The existing Run Deck
projection/capacity checks in test_state_authority and the SegmentedSelector
snapshot behavior are representative comparisons. They missed the thumbnail
owner's unconditional rasterization before any no-op decision. The new required
test_native_thumbnail_rendering module extends that boundary with real Tk image
identity and pixel checks, mapped Configure delivery, independent active/Library
source replacement, same-path replacement, geometry/palette changes, failed then
successful rendering, cleared labels, retired resources, and normal application
shutdown. Its generalized same-intent matrix also exercises SegmentedSelector.
Eight of thirteen cases fail on the prior thumbnail owner. The focused checks
also verify externally changed label text before admitting render reuse. The native gate explicitly enrolls the module, so headless skips cannot hide
it. Existing teardown and Run Deck state-authority checks remain in the gate.

The string-image lifecycle case uses real Tcl photo resources through the
production native-image ownership/deletion path; it does not qualify the AppKit
decoder. Source images are refreshed through the existing source owner, not a new
filesystem watcher. Very large image decoding, all timing interleavings, exact
signed packages, foreground native drag, and Chrome parity remain outside this
bounded proof. Early profiling observer overhead, a test fixture that initially
did not pump asynchronous shutdown, and a hidden-wrapper fixture were preserved
as invalid evidence and corrected before the fail-before run.

## Native control lifecycle gate

`unit_static.native_surface_contract` runs the rendered Qt scene and component
suites offscreen (see [Commands](#commands)). NORMAL/DEEP release evaluation
requires this scenario. Missing, empty, skipped, or failing native evidence is not
a pass. These checks complement, not replace, packaged Mac/Windows interaction
evidence and actual cross-application switching.

The runner supplies the intended source and harness roots to its child process,
ahead of inherited Python search paths. The native report plugin records actual
imported production/harness module paths, executable, arguments and working
directory in native-imports.json and rejects imports outside those roots before
tests run. Run from an unrelated directory or an inherited Python path must not
silently select a different checkout. Bound freeze executions also retain source
manifests before and after validation; an import receipt alone is not a source hash.

Each setup, call and teardown result is written immediately to
native-results.jsonl, preserving failures even if a later case times out.
The final native XML and process result remain the completion gate. Partial logs,
split focused reruns and an interrupted process cannot substitute for a clean,
uninterrupted combined execution and teardown. Keep OS-injected and physical
input claims separate. Only one native GUI owner may run on a host at a time.

This directory is an isolated adversarial test system for answering a bounded question with receipts:

> Is VODForge actually well engineered, performant, reliable, secure, and maintainable under the scenarios we executed?

The harness is intentionally not another downloader. Its high-volume integration layer constructs a real production `DownloadJob` and calls the shared `DownloadWorkerCore._download_worker_single` owner without constructing the UI. From that point onward VODForge performs its own yt-dlp preflight/download, export planning, `.vfstage` ownership, FFmpeg post-processing/transcode, ffprobe validation, atomic final commit, metadata/thumbnail sidecars, and worker events. The Qt app consumes this same worker owner.

## Evidence tiers

Every scenario has one of three non-interchangeable evidence tiers:

1. `unit_static` — existing/unit/property tests plus direct production-helper contracts, lint, type, security, dependency, dead-code, complexity, mutation, and change-surface signals. These scenarios do not claim to execute the complete worker.
2. `headless_production_pipeline` — real VODForge worker orchestration with real yt-dlp, FFmpeg, ffprobe, files, local HTTP faults, and process/resource measurement, but no UI.
3. `packaged_app_e2e` — an exact packaged artifact driven through its visible UI, real worker, yt-dlp/FFmpeg, final media, shutdown/restart behavior, and independent artifact/output receipts.

A headless pass is never reported as full-application proof. If the packaged tier did not run, the report says `skipped` and leaves UI/settings/queue/lifecycle integration unproven.

### Analytics permission journeys

The repository suite covers bounded region retries, late response rejection,
one-shot browser opening, durable refusal and permission-dependent telemetry.
The `unit_static.telemetry_local_contract` scenario explicitly tests unknown and
denied permission before granting permission and exercising real Python HTTP
serialization against the loopback Worker/D1. No claim receipt substitutes for
analytics permission.

The Qt consent and refusal journeys are in `tests/test_qt_analytics_session.py`
(real transports, every request recorded). The former Tk event-loop timing check,
`tests/test_analytics_native_journey.py`, was removed with the Tk interface.

(The app no longer opens a browser page on first launch, and
`quality_harness/analytics_browser_journey.js` was removed with it; the rest of
this paragraph describes how that page was checked through 0.2.9.) The browser
regression QA started the companion site on loopback port 4321 and ran that
script through Playwright's `browser_run_code` filename input. It uses isolated browser contexts and
intercepts every API and external HTTPS request, covering browser consent,
GPC, closed tabs, source persistence, separate profiles, transient errors,
claim expiry and the final ten seconds of the permission window. Boundary
tests use the browser's virtual clock. This is an explicit manual browser
regression step, not an automatic NORMAL or packaged-app pass. A real-clock
two-minute run and OS/default-browser behavior require separate receipts.

### Original audio verification

With the harness dependencies installed and `ffmpeg` / `ffprobe` on `PATH`, run:

```sh
PYTHONPATH=.:engineering-quality .venv/bin/python scripts/verify_original_audio.py
```

On Windows, set `$env:PYTHONPATH = ".;engineering-quality"` and use
`.venv\Scripts\python.exe scripts\verify_original_audio.py`.

This networked probe downloads a single public test video through the production
worker with telemetry disabled and isolated persistence. Controlled source-family
filters exercise Opus and AAC availability separately; production Original audio
does not force either codec. It compares compressed packet hashes before and
after packaging, fully decodes the result, and records output counts, child
processes, and staging residue in `build/original-audio-verification/receipt.json`.
This is headless pipeline evidence, not packaged UI or playback proof. Use an
empty probe output directory for a fresh run; preserve older receipts separately.

## Setup

From a clean checkout:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r engineering-quality/requirements.txt
```

Production dependencies remain in the repository's existing requirements files. Harness-only tools are isolated in `engineering-quality/requirements.txt`.

A complete FFmpeg installation containing both `ffmpeg` and `ffprobe` must be on `PATH` for headless runs. `imageio-ffmpeg` alone is insufficient because it does not supply the independent `ffprobe` executable. On macOS, Homebrew's `ffmpeg` package satisfies both. Verify the environment before spending time on a run:

```sh
./engineering-quality/run doctor
```

The packaged tier additionally needs an existing VODForge artifact. Use a locally built exact-checkpoint artifact or an independently checksum-verified release extraction; the harness does not silently build or download one and then treat it as the artifact under test.

## Commands

The release-facing FAST/NORMAL/DEEP commands and immutable candidate workflow are documented in [RELEASE_GATE.md](RELEASE_GATE.md).

FAST pre-commit gate:

```sh
./engineering-quality/run fast
```

Normal adversarial run (generated local corpus, real pipeline, faults, short soak, concurrency attack, security probes, repository tests, a bounded mutation campaign, and static signals):

```sh
./engineering-quality/run normal
```

`normal` and `deep` run the Qt contracts (`--ui qt` is the only, and default,
choice). The native-surface scenario executes the rendered Qt scene, metadata,
terminal, preview, relink, and interaction-invariant contracts and records
`metrics.ui=qt`. The interaction suite exercises collection item versus batch
selection, nested Library filters, aligned detail panels and copy actions, and
separate settings/help menus. The scene suite additionally checks momentum
wheel deltas, menu anchors, header geometry across tabs, and mini-player
continuity. The offscreen gate pins Qt Quick's software backend, matching the
package-build source tests. Both scene and component groups must pass in
separate processes; either failure fails the native-surface gate. The Tk
contract was removed with the Tk interface. The separate
signed packaged-app and preview-D1 journeys remain required; an offscreen QML
source test cannot establish an installed desktop journey.

The Qt-port gate correction followed an actual `--ui tk` NORMAL run with 29
Tk-only native failures while evaluating a Qt package. Earlier Qt scene tests
passed in the repository suite but were not the native-surface owner selected
by NORMAL. The renderer selection test fails if Qt selects the Tk suite, and
the rendered Qt native-surface contract passed 297 cases with no skipped cases.
This coverage does not qualify macOS or Windows package painting by itself.

The Qt candidate NORMAL run at `fb0ea22` then exposed independent harness
drift. The internal QA workspace name could push valid media output paths past
the production 240-character guard; the workspace now uses a random 16-digit
hex name while the report keeps its full run identity. The staging scenario
called a Tk UI method on the shared worker after the Qt split; it now calls the
actual selected Library removal owner and verifies an unrelated active stage
survives. The disabled-embedding probe now accepts FFprobe's valid null `tags`
value. The window-chrome required-node list tracks the current stronger test
names rather than names removed by the transition refactor. The local player
telemetry probe now drives the actual visibility producer instead of removed
notebook controls. Focused reruns independently passed all seven affected
scenarios and the Tk staging variant. The Qt Library source test also covers
active-stage preservation. A source-native diagnostic presentation probe still
targets Tk and does not qualify Qt presentation telemetry; preview-D1 and
signed-app observation remain open release gates.

Qt Python failures now use the existing closed first-party source-location
contract: twelve named `qt_quick` modules are accepted by both desktop and
the site validator, while arbitrary nested module names, filenames, exception
messages, paths and user content remain excluded. The earlier location tests
covered shared/Tk and relocated macOS owners but missed Qt frames. Paired
desktop and Worker tests verify accepted Qt labels and rejected private module
names. This improves localization for observed Qt exceptions; it cannot
reconstruct failures that the client never captures or verify on-screen pixels.

Deeper run (longer fixtures/soak plus the first default-download W3C public boundary; the larger manifest remains an explicit candidate set rather than implied coverage):

```sh
./engineering-quality/run deep
```

NORMAL compares a one-reader control with the production transfer policy for
a multi-segment HLS-to-MP3 export and a direct YouTube range transfer. The
direct case feeds synthetic provider metadata to the production downloader
and routes its media requests to loopback. The origin records each outstanding
media request before sending its body. Segment coverage, range boundaries,
version validators, file hashes, decoded MP3 audio and cleanup are checked.
The report retains the per-trial evidence and the first failed output for each
transport. This check measures concurrency and integrity. Throughput on a
particular connection requires a separate timing comparison.

DEEP repeats each transfer 50 times by default. For the release receipt, run
100 of each alongside the independent worker lifecycle soak:

```sh
./engineering-quality/run deep --soak-jobs 100 \
  --scenario lifecycle.repeated_job_soak \
  --scenario concurrency.parallel_media_transfers
```

The lifecycle soak tracks resource growth across repeated jobs. The transfer
soak requires overlap on every eligible trial and the full available concurrency
at least once per transport. Each serial control must measure exactly one.

Add the W3C public-media boundary to a normal run:

```sh
./engineering-quality/run normal --include-public
```

Run one exact scenario:

```sh
./engineering-quality/run normal --scenario reliability.cancel_during_slow_download
```

The NORMAL gate includes `lifecycle.staging_transaction_transitions`. It polls
the real output root while the production worker downloads and transcodes,
records the `.vfstage` topology without reading media contents, skips an active
item, completes a fresh successor, and invokes the real Library-removal path.
The scenario requires private run directories and partial files to appear only
while owned, exact item-level terminal receipts, no idle `.vfstage` root after
skip or completion (including Finder-created `.DS_Store`), and proof that
removing an unrelated Library record cannot delete another active transaction.
Raw timestamped topology traces are retained with the ignored case artifacts.

Compare with a prior machine-readable result:

```sh
./engineering-quality/run normal --compare engineering-quality/reports/<baseline>/results.json
```

Start a full packaged-app session from a frozen candidate:

```sh
./engineering-quality/run packaged-e2e \
  --profile smoke \
  --candidate engineering-quality/candidates/<candidate-id>/candidate-artifact.json
```

That command re-hashes and freshly extracts the frozen ZIP, verifies the declared development or release policy, rejects any pre-existing VODForge process, creates isolated state paths, launches the exact executable in its own process group, and waits for the app's startup attestation before setting `driver_ready=true`. A visible UI driver performs the journey. Record each event with the versioned recorder rather than hand-editing JSON; the native window ID and owner PID must come from the observed window:

```sh
./engineering-quality/run record-e2e-event \
  --session engineering-quality/reports/<e2e-run>/session.json \
  --event app_visible \
  --screenshot /path/to/current-vodforge-window.png \
  --window-pid <attested-pid> \
  --window-owner-pid <native-owner-pid> \
  --window-id <native-window-id> \
  --window-title-token <session-window-token>
```

For a separate player or dialog window, keep the main session window arguments
and replace `--screenshot` with `--capture-window-id <actual-window-id>` and
`--capture-window-title <exact-native-title>`. The recorder verifies the separate
window belongs to the same attested process, captures that window directly, and
stores both window identities. Do not attribute a player screenshot to the main
window or substitute an image from another process.

For Qt, return to Library > Folders > the saved item > Description after the
driver-requested restart. Record `restart_observed` there with
`--observed-text` set to the exact fixture Description. The verifier binds that
event to the second launch's private Qt visibility receipt and checks rendered
geometry, selected owner and projection identity.

If a UI surface cannot be reached, keep it missing and use `--allow-gap` only
when recording the next later event. The recorder adds the skipped event names
to the receipt; it never turns the gap into a pass.

Normal shutdown finalizes `e2e-result.json`. It passes only when ordered timezone-aware UI events, CoreGraphics window ownership/title receipts, screenshot existence and hashes, candidate/archive/bundle identity, real production stage diagnostics, output readability using the artifact's own bundled `ffprobe`, two clean launches, history/output hash persistence, cleanup, and process exit all agree. See [the driver protocol](runners/README.md).

Include a completed packaged receipt in a normal/deep comparison:

```sh
./engineering-quality/run normal --e2e-result engineering-quality/reports/<e2e-run>/e2e-result.json
```

## Full-app driver protocol

`packaged-e2e` writes exact paths and URLs to `session.json`. The required first journey is:

1. observe the packaged window;
2. enter the provided loopback URL in the visible URL field;
3. open and observe/change real Settings;
4. start Forge through the UI;
5. observe progress produced by the real worker;
6. observe truthful completion;
7. use `Command+2` (`Ctrl+2` on Windows/Linux) to open Library and inspect the committed item;
8. open Library → Folders, select the saved export, open its Description tab, and prove the known nonempty fixture Description is visible there;
9. request normal app shutdown.

Each observation is a structured event in `driver-events.json`: `app_visible`, `url_entered`, `settings_observed`, `forge_started`, `progress_observed`, `completion_observed`, `library_observed`, `library_description_observed`, `shutdown_requested`, `restart_requested`, and `restart_observed`. The recorder copies screenshots under the session's `ui/` directory, hashes them, timestamps the event, and rejects duplicates or wrong order. `library_description_observed` must include the exact visible fixture text. A private, launch-bound Qt visibility receipt independently proves that the Description heading and body are mapped and inside the Folder Inspector, and records their geometry, the selected owner and the projection identity. The `control.json` action `relaunch` makes the session reopen the same exact artifact with the same isolated app data so restart/history and media hashes can be checked before the final quit.

The deeper packaged profile is first-class rather than an implied consequence of the smoke journey:

```sh
./engineering-quality/run packaged-e2e \
  --profile deep \
  --candidate engineering-quality/candidates/<candidate-id>/candidate-artifact.json
```

It additionally requires visible receipts for a throttled active run, a second run queued through the UI, cancellation requested through the UI, a clean cancelled state, the queued job advancing, and that queued job reaching completion. A smoke pass therefore proves only the happy path plus restart and does not claim queue/cancellation coverage.

The UI driver is observation/control only. It does not call production Python helpers, forge outputs, or synthesize worker events. VODForge exposes real-user view shortcuts (`Command+1/2/3` on macOS, `Ctrl+1/2/3` on Windows/Linux) through the same canonical view authority as the visible navigation. This gives native drivers a stable route that does not depend on clicking the navigation buttons. Missing Library evidence still fails the tier instead of being replaced by shortcut existence or headless evidence.

### Native driver keyboard fallback

If a coordinate click only changes hover and does not invoke the control, stop
repeating it. A hover screenshot is not proof of activation or an app click defect.
Find the control by its accessible name, as `runners/release_journey.py` does, or
use ordinary keyboard navigation, and observe the resulting window before
recording an event. Use the view shortcuts above for Library and Activity.

Do not assume Command-comma is implemented or use invisible callback invocation
as a substitute. Keep failed/limited runs intact; retry with new session evidence.

## Corpus policy

The tracked [manifest](corpus/manifest.json) separates generated, default-download public, external-boundary, and optional platform candidates.

- Generated fixtures come only from FFmpeg `testsrc2` and `sine` filters.
- W3C media was explicitly published for HTML media testing and is the preferred public default-download boundary.
- Blender-hosted open-movie files carry explicit Creative Commons terms.
- YouTube Creative Commons candidates separate copyright permission from platform automation authorization. They are metadata-only/download-disabled by default; a Creative Commons label alone is not treated as unconditional authorization to automate YouTube.
- Cookies, browser profiles, authenticated/private media, DRM, commercial music, and random creator uploads are out of scope.

External format IDs, exact bitrates, item counts, and hashes are not pinned unless the publisher supplies an immutable artifact. Source properties and generated-output properties are stored separately and compared from evidence captured in the same run.

## Fault and measurement model

The loopback origin injects HTTP errors, retryable failures, throttled transfer, connection interruption, metadata/thumbnail stress, Unicode, punctuation, and long titles. Other probes use controlled unwritable paths, symlinks, deliberately wrong ffprobe contracts, child failures, cancellation, repeated jobs, and simultaneous unsupported worker attacks.

The harness records:

- source-analysis/job-initialization, download/post-process, transcode, validation, commit, cleanup, and total time where available;
- progress bytes, effective throughput, CPU, process-tree RSS, child count, zombies, file descriptors, threads, output bytes, peak disk, and staging residue;
- independent ffprobe container/stream/codec/bitrate/duration evidence;
- scenario status, raw evidence paths, classified findings, and suggested fixes;
- machine, load, disk, Git SHA/dirtiness, tool versions, and optional baseline deltas.

The controlled deep soak additionally writes incremental post-GC observations
for root RSS/USS where available, traced Python allocations, GC-tracked object
types, FDs, Python and OS threads, process children, private thumbnail-cache
state, on-disk history state, isolated temp files, and staging residue. It reuses
one exact source identity and releases each full pipeline result before sampling
so harness receipts do not create a linear retention signal. Tracemalloc keeps
only baseline/final raw snapshots and bounded intermediate deltas.

This headless tier never constructs Tk or pumps UI events. Tk image counts,
in-memory Library history, and completed-run image ownership are therefore
reported as unavailable, not zero. Those require packaged/UI evidence.

Performance values are not universal pass/fail constants. Compare like-for-like machines and corpus conditions; comparison refuses metric deltas when profiles, scenario/tier sets, or explicit workload contracts differ and reports commit/machine equality separately. A soak records memory/FD trends but does not convert a single machine's arbitrary byte threshold into a leak conclusion.

## Result contract

Each run writes:

```text
engineering-quality/reports/<run-id>/
  results.json
  summary.md
```

Raw case diagnostics and media stay in ignored `engineering-quality/.runs/<run-id>/`. The JSON contract is defined in [run-result.schema.json](schemas/run-result.schema.json). Every negative finding includes an area, reproduction, evidence, severity, classification, and suggested fix. Findings use only these requested classifications:

- correctness defect
- reliability defect
- security defect
- performance defect
- maintainability risk
- code smell
- stylistic preference

Static-tool output is a signal, not proof. A security issue is reported only when a safe reproducer demonstrates the broken property and its preconditions are stated.

## Maintainability change probes

[change-probes.json](maintainability/change-probes.json) measures the current reference/test surface for adding an output mode, changing filename organization, adding metadata, altering playlist behavior, and extending the downloader backend. These probes do not pretend to be completed changes; they identify coupling and protection surfaces. Deep evolution benchmarks should apply each change in a repository-owned temporary worktree, run the full relevant gates, record actual files touched/regressions, and then remove the worktree only after clean containment verification.

## Current first-version boundaries

### Telemetry contract checks

Ownership is a cross-entry-point invariant, not an enrollment-only test. The local
contract exercises fresh, claim, cloud-seen, cloud-click, legacy-launch and waitlist
creation before enrollment. It requires authenticated retries, second-credential
rejection, exactly one durable credential, and no legacy mutation after enrollment.
An omitted matrix case fails the receipt. Harness self-tests reject green delivery
results with duplicate credentials or unauthorized writes. The site suite adds
reverse order, concurrent enrollment and revoked-credential coverage.

The gap addressed here was split fixtures: claim-first tested metadata while
exclusive ownership was tested only on a fresh row. The old loopback probe never
issued a real claim and read only version/event counts. Future identity or durable
row creators must be added to both matrices; these checks do not imply exhaustive
security verification or official-binary attestation.

NORMAL/DEEP include the sibling `vodforge-site` backend suite and a local-only
Python client → production Worker owner → ephemeral D1 contract check. Set
`VODFORGE_SITE_REPO` if the site checkout is elsewhere; it must be clean with its
Node dependencies installed. Receipts record the site commit before/after.
The contract exercises first launch, version updates, event deduplication, and
real injected HTTP failures serialized through the product-event owner. It is
source integration evidence, not deployed routing or packaged-app proof.

Headless profile runs force telemetry suppression. Public releases additionally require the [packaged preview-D1 telemetry journey](TELEMETRY_RELEASE_GATE.md) on macOS and Windows; use `packaged-e2e --profile telemetry --telemetry preview` for that separate positive gate. A harness-process audit guard
blocks production telemetry hosts and fails the isolation receipt even if a
caller swallows the exception. The local Worker denies outbound fetches and
uses only explicitly supplied local bindings/migrations; no production D1 is
accessed. Child processes inherit suppression; the Python audit hook itself
does not cover child processes. FAST also checks the isolation receipt.

The first version makes real local MP4/MP3 output, same-run source-quality selection, HTTP 404/503, connection interruption, slow transfer, download and transcode cancellation, unwritable destinations, FFmpeg dependency failure, fresh-output validation, symlink/path, URL-secret, soak, defensive simultaneous-worker attack, static/test, bounded history mutation, maintainability, and packaged happy-path/restart journeys runnable. The packaged deep protocol includes queue and cancellation but still needs a stable repository-owned native UI automation engine.

Highest-value additions are forced process-kill/restart with stale-stage accounting, low-disk volumes, real provider playlist scaling, duplicate/queue mutation through packaged UI, active-run updater shutdown, blocked-analysis slot exhaustion, multi-hour soak, actual temporary-worktree change implementations, and a wider mutation campaign.

Expanded feature telemetry is documented in
[`docs/telemetry-features.md`](../docs/telemetry-features.md). The backend gate
checks cross-language vocabulary parity, and the preview release gate checks
feature/action coverage and attempt relationships as well as event counts.
`python -m quality_harness.telemetry_feature_probe --site ../vodforge-site
--version <registered-version> --output <fresh-evidence-directory>` is an opt-in
preview serializer/D1 contract check. Supply the QA key through the environment.
It is not native UI or release proof; final artifacts must follow
[TELEMETRY_RELEASE_GATE.md](TELEMETRY_RELEASE_GATE.md).


### Pre-publication update fixture

`quality_harness.update_fixture` serves only explicitly listed final release
archives on a scoped loopback URL. The existing isolated preview mode can use
that feed for native update and Repair journeys without publishing first or
changing signed bytes. It records hashes and requests, supports a real HTTP503
fault, and preserves normal publisher verification. See the
[telemetry release gate](TELEMETRY_RELEASE_GATE.md#isolated-updater-feed-before-publication)
for the baseline, launch environment and required D1/UI evidence.

### Consent withdrawal and prospective operation evidence (2026-09-16)

The telemetry owner must not recreate an outbox after withdrawal or resume a
pre-withdrawal observation after a failed purge, restart, or rapid re-enable.
The prior owner fails test_revocation_survives_locked_outbox_and_restart_without_replay:
an independently recorded sink receives the old row after denied consent and a
locked outbox. Prior-source receipt:
build/variant-help-20260916/privacy-revocation-before.log. A private epoch in
existing consent settings/outbox now invalidates old observations; it is excluded
from the wire. Separate tests cover permission-to-write ordering, revocation
between the two sinks, immutable replay and fresh post-enable observations.
An already in-flight request cannot be unsent. Previous tests assumed successful
purging or stopped before re-enable, so they missed this cross-lifecycle defect.

Operation observations are prospective, separate from session feature presence.
The actual local converter captures failure facts before formatting display text;
controlled failures at preparation/image/transcode/validation/commit assert the
independently observed exception, final files/staging state, and persisted typed
event. Playback checks provider failure followed by actual Playing and Ended.
The source-native Windows Help runner pairs OS input, visible modal/grab receipts
and local outbox events; the injected collection policy and local sinks are
explicitly labeled, never packaged/preview proof. Its first instrumented matrix
caught missing forced-tour closure telemetry even though the tour was visible;
forced teardown now retires the existing operation owner.

The resize invariant is that hidden primary views do not consume geometry work or
history projection, while selected views restore current layout on re-entry.
The actual native view-allocation test fails on old source and passes after the
change. Profiled quiet drags reveal the expensive hidden history path; absolute
performance qualification still requires unprofiled before/after comparisons with
runtime/driver hashes, CPU intervals, commanded and delivered geometry, and no
screenshots during measurement. Empty/normal/large Library, Forge, panel/focus/
scale/teardown variations and Mac/exact signed artifacts remain distinct required
tiers. Event counts are not frame rate or Chrome parity.

Backend migration tests preserve historical columns, indexes and FKs, reject
null/non-failure action diagnostics, and exercise immutable replay through the
enrolled route. CRM tests use mixed legacy/new/source/channel fixtures,
out-of-order arrival and incomplete sequences; commits/reuse count only at their
actual observation, never again in completion summaries. These are source checks;
fresh preview D1, blinded investigation, native consent-positive and denied/off
signed artifacts, Update/Repair and full release gates remain required.

Production D1 counterfactuals now seed three required diagnostic regression
classes in the normal repository/backend/CRM harness: generic HTTP 403 with no
invented login or region cause while a supported specific challenge takes precedence;
playlist extraction failure or user stop before the first
item; and updater check, repair download, and handoff failures whose exception
facts survive the Qt event queue.
The producer tests assert correlated operation steps and absence of private
text, the enrolled Worker test asserts accepted D1 facts and rejection of an
extra URL field, and the CRM test distinguishes an observed denial from its
unknown cause. Existing generic failure tests checked serialization and item
operations, so they missed the earlier playlist boundary and the updater's
exception-to-display-string conversion. RuntimeError still requires the
recorded operation stage and source frame; this class does not claim a typed
root cause from RuntimeError alone.
The six-platform PR matrix first failed because its real export/reuse oracle
counted only item completions and its updater queue oracle expected two-field
observations. The export oracle now asserts two complete source-expansion
operations and two item completions with distinct IDs and preserved commit/reuse
counts. The updater oracle asserts the new optional diagnostic field is `None`
for an injected legacy string event. These checks keep the independent media
outcome and privacy assertions while covering the expanded contract.

The local converter also observes the successful physical commit before later
metadata construction, using its existing worker event queue. A prior-source
case produces an independently verified file but no commit observation when
metadata then fails (local-commit-observation-before.log). The regression checks
preserved bytes, one observation, history-stage failure and cleaned staging.
Earlier conversion tests stopped at commit failures or fully successful results,
so they missed the committed-file/later-history boundary. This complements the
download sidecar-partial case; neither proof infers an absent event means zero.
The Qt bridge then exposed another part of that boundary: when Library history
rejected an already saved MP4, its terminal event reported a failure without
the caught exception facts. The bridge now passes that exception to the existing
closed diagnostic extractor at the history stage. A focused bridge test forces
a HistoryError with private title and path text, verifies the saved-video status
and typed history failure, and checks that neither private string enters the
telemetry event. The earlier Qt telemetry test covered converter failures before
the Library write; it did not drive the post-save history catch.

Native support testing also found reply-enabled Feedback at bounded small window
sizes collapsed the message field to 17px. Existing modal layout ownership now
allocates reply-field height while retaining the parent bound. The unchanged
independent field-height/footer/backdrop checks failed twice before and all
25 native cases passed afterward. Exact packaged visual checks remain required.

### Blind packet follow-up: observations cannot interfere with work

The coordinator assessed only persisted preview-D1 events and approved context
before the fixture was revealed. It identified the failing app frame and explicit
retry, distinguished two commits from two reuse observations, and explicitly
could not establish exact trigger, sidecar cause or same-source settings history.
The locked assessment is maintained in the separate coordinator audit workspace.

The revealed malformed in-memory history row fault occurred inside the newly
added observation comparison. The normal durable loader already discards
non-mapping rows, so this injection does not establish a reachable on-disk user
failure. Observations now return unknown for absent/malformed evidence, and the
existing legacy-ownership lookup skips non-mapping rows while retaining exact
signature/path requirements. Cross-owner CPU pipeline tests deliberately carry
invalid rows through actual transcode, validation, commit, reuse and optional
sidecar failure; 35 focused cases pass. No actual media error is swallowed.

A separate independently verified bug mislabeled new variant reuse as owned
legacy by comparing a suffix with a whole path component. Namespace observations
now compare the actual validated artifact directory with the existing output
planner's target and require actual legacy-path membership otherwise. The prior
real-pipeline test fails (namespace-sidecar-before.log); the corrected cases pass
across every CPU preset. Optional artwork, metadata and thumbnail failures now
emit a bounded sidecars-stage diagnostic at both fresh and reuse boundaries,
with failed media count zero and sidecar count one; completed partial observations
remain separate. This closes a blind-investigation limit without raw messages.

The initial producer driver mistakenly tried to populate history from the
content-only metadata sidecar; it therefore retained empty history, making its
first_observed values accurate but useless for same-source claims. Follow-up
must consume actual history_record events through the existing history owner.
Never reinterpret the original packet as stronger evidence.


### Reuse-candidate diagnostics must survive every real boundary

The controlled corrupt AAC candidate in producer I completed a valid replacement
while preserving the rejected file, but the proposed rejection observation was
lost. The app passed typed failure detail with action stage; the real telemetry
owner correctly rejected that combination. Its allocated ordinal was absent and
the next event incorrectly reported zero drops. Two pre-fix regressions failed
in reuse-rejection-transport-before.log. Earlier reuse tests used a permissive
collector and therefore bypassed the actual outbox validator.

The existing operation owner now records candidate_rejected for actual candidate
rejection and keeps ordinary no-candidate misses as stage observations. This is
not an operation failure. Typed details remain bounded and apply only to this
explicit action or existing failure actions. Exceptions after ordinal allocation
increment the bounded observation-drop count; the next retained observation
reports the gap and a later retained observation resets the counter. Nine real
owner cases cover typed and untyped candidate rejection, a normal empty lookup,
and drop/reset behavior across download, conversion, Help, playback and resize.

The first enrolled-route persistence regression also failed against the previous
database constraint. Migration 0020 expands only the download-candidate boundary,
preserves every existing event column and index, and retains foreign keys and
cascade behavior. Actual enrolled-handler tests verify immutable replay, later
successful completion, exclusion from failed-action counts and rejection of
private messages or wrong feature/action combinations. Cross-language vocabulary
parity remains required. CRM labels the fact as a rejected reuse candidate.

Source checks do not establish delivered production data or packaged behavior.
Producer I is preserved as incomplete evidence; a fresh preview run must verify
real media reuse/repair, the retained typed rejection and natural outbox delivery.
Missing facts remain missing; a drop count does not reconstruct their contents.


### Optional companions need explicit outcomes, not absence-of-error inference

The J persisted-first review could identify commits and reuse but could not tell
whether missing metadata or artwork was repaired. Five real-owner outbox cases
failed before this patch (sidecar-outcomes-before.log). Existing reuse coverage
proved preserved media and recreated files, while sidecar telemetry described
only failures; neither absence of a failure nor overall media success established
an actual companion-file action.

The existing metadata, thumbnail and private artwork owners now optionally report
their real write or validated-cache-return boundary. No new durable owner or
sidecar identity is introduced. Closed kind, outcome and media-context fields
distinguish created, repaired, rewritten, already_present, not_requested,
unavailable, failed and unknown. Repaired means filling a missing companion next
to validated reused media, or replacing an unusable private cache entry. It does
not reconstruct whether a companion had existed earlier. Rewritten means an
existing regular file was written again; it does not assert bytes changed.
Already_present applies only to an actual validated cache return. Unknown
filesystem observations never become asserted creation. These are best-effort
point-in-time facts, not cross-process race guarantees.

Fourteen new cases use the real telemetry owner and independent files: fresh and
repeated writes, all three missing companions on media reuse, disabled settings
versus unavailable artwork, invalid cache recovery, both fresh/reuse optional
write failures, unavailable prior state, collection disabled, unexpected
observation errors and callback failures across all four writers. Media bytes
remain unchanged during repair and optional failures. Production write/validation
errors retain their behavior; optional diagnostic exceptions cannot break writes.
The callback is admitted by current consent and collection is checked again at
the telemetry owner. An already-started observation cannot be retrospectively
undone. A successful write may precede a later cache-maintenance failure, so
success and failure observations must retain their sequence rather than be
collapsed into one inferred final state.

Backend tests persist/replay all 24 kind/outcome combinations and reject private
paths, filenames, hashes and arbitrary outcomes. CRM explains historical gaps
without backfill. Source checks and fixture assertions are not packaged proof;
fresh preview evidence is required for prospective repair/failure diagnosis.

### Keep intentional diagnostic isolation explicit in every static gate

The frozen aab31d5 FAST receipt exposed seven Bandit B110 findings in the
previously reviewed reuse, download, local conversion and namespace-observation
boundaries. Ruff BLE001/S110 comments did not annotate Bandit's independent rule.
Each boundary was reviewed: it catches optional diagnostic work only, preserves
unknown facts where collection fails, and leaves actual validation, write and
commit failures outside the catch. Existing observation-noninterference and
rejected-candidate transport tests cover the behavior; their earlier passes could
not establish that a different static tool accepted the documented exception.

The fix adds only narrow B110 annotations with the existing boundary reason.
Before/after Python ASTs are identical for all three files. No global severity
filter, disabled gate or runtime rewrite is used. Preserve the failed FAST receipt
and rerun the mandatory gate; complexity debt remains separately visible.

### Typed safe-output refusals must survive diagnostic boundaries

The K persisted-first review identified an optional metadata failure but only
stored reason=unknown and safe_output:342. Physical truth later established a
directory at the requested metadata leaf. Existing optional-write tests used a
PermissionError double, and path-containment tests proved refusal/preservation
without inspecting the real durable telemetry owner. Eight new assertions failed
before this fix, including actual metadata/thumbnail conflicts on fresh and reused
media and both POSIX and portable commit owners.

The existing UnsafeOutputPathError now contributes its actual closed type and
output_conflict reason. Its local message is not parsed; misleading wrapper text
cannot supply a fabricated failure code. Actual nested OS evidence still
distinguishes permission denial, disk full and I/O errors. An unrelated exception
with the same class name does not acquire this classification. No raw path or
message is serialized, no write/containment behavior changes, and no new owner or
schema migration is introduced. Thirteen focused variations cover these invariants, retained
media/blocked destinations and opaque exception text. The backend route persists
and replays the real bounded shape; its first regression failed before the
allowlist addition.

This class reports an unsafe output-path refusal, not the exact leaf type or
whether a redirect was malicious. Unknown nested causes remain unknown. K is
immutable; historical unknown events are not relabeled. Source tests require a
bounded prospective preview proof before claiming delivered diagnosis.


### Native click intent and late media facts (2026-09-16)

The exact signed Windows a0434ee candidate exposed two readiness errors. A pointer
could enter a ChoiceMenu and click without a preceding Motion event; commit then
used an older keyboard/hover selection. A generated MP4 had no extractor duration
but libVLC later reported six seconds; Preview Moments had already extracted five
zero-second images and never refreshed their captions. The transport and preview
click targets used the later duration, so visible evidence disagreed with behavior.

Shared invariant: a committed action must bind to the current event's intent, and
derived asynchronous UI must bind to the current media facts and owner lifetime.
Hover is presentation, not a prerequisite for selecting the clicked row. Unknown
duration must remain unknown rather than becoming five apparently valid zero
timestamps. When facts change, timestamps and images refresh together; obsolete
worker results cannot replace the current generation. One preview worker runs at
a time, and an unavailable/invalid image does not trigger an unbounded retry loop.
These changes extend the existing ChoiceMenu and MediaPlayerWindow; no new owner
or telemetry vocabulary is introduced.

Coverage gap: prior native Settings and Feedback tests explicitly called
selection_set before ButtonRelease, bypassing the user input boundary. The
shared menu test exercised hover and keyboard separately. Existing player tests
covered fixed metadata, volume/readiness and shutdown, but not delayed duration
invalidating already derived imagery. The new native interaction matrix includes
four inline/form/scrolled click cases, unknown-to-known duration, in-flight
replacement with independently checked image pixels, seek/caption agreement,
unchanged-snapshot deduplication, pending-close retirement, and two extraction
failure cases. The existing real Settings quality-selector and modal Feedback
tests now click coordinates instead of preselecting their answer. This extends
the contract across output planning, support forms and playback. Existing
settings/telemetry latest-intent and player readiness harness matrices remain
complementary coverage.

Prior-failure evidence: seven new assertions fail against a0434ee, and both
strengthened real Settings/Feedback cases also fail with the old ChoiceMenu.
Windows receipts 037/065 and separated pointer move/click 077-079 preserve the
native symptom, including the actual stationary click; keyboard selection passed.
Generated-video playback and the six-second end state are independent of the
preview strip. Limits: native Tk regressions use controlled backend/preview
boundaries to schedule races; they do not qualify a newly signed artifact,
physical pointer behavior on both OSes, every possible scheduling interleaving,
or frame presentation performance. Exact rebuilt-package checks remain required.


Validation checkpoint: 121 native Tk cases passed together; after preview state
initialization was grouped with its existing strip builder, the focused
interaction/backend suite passed again. Full source suite: 1653 passed,
166 environment/opt-in skips in the isolated worktree. Canonical Ruff/format,
mypy (79 files) and Bandit (zero findings) passed. Complexity findings remain
191, identical to a0434ee; this is not an all-green maintainability claim.

### Choice admission must be checked when the action commits (2026-09-16)

Independent review of de92d0b found pre-existing cancellation/admission gaps:
ButtonRelease ignored its own coordinates, and an already-open dropdown could
still commit after the field became disabled. The review used extracted methods;
the product Tk boundary then reproduced both, plus a queued retired-menu callback
that emitted a selection and closed a replacement popover. These are residual
bugs, not regressions attributed to the preceding press-coordinate fix.

The shared invariant is that an effect needs current intent, permission and owner
at its commit boundary. ChoiceMenu now shares coordinate hit testing between
hover/press and release; a release outside a visible row cancels. Disabling a
ChoiceDropdown immediately retires its popover, and commit rejects a disabled
field or a callback from a retired menu. Valid keyboard Return still commits;
Escape, outside release and permission withdrawal emit no selection. Re-enabling
the field creates a fresh usable menu. No new runtime owner is introduced.

The native matrix adds 15 fail-before cases across inline and form fields:
horizontal exit, both vertical padding regions, release at a new row without an
intermediate Motion event, queued mouse/Return after disabling, re-enable and
selection, and a late callback after owner replacement. It checks the independent
StringVar outcome and actual ComboboxSelected delivery, not just popup visibility.
The existing Return/Escape focus-and-Tab test now also changes the selected row
and checks value/event preservation. Settings preset selection now sends actual
press/release coordinates; its previous zero-coordinate release depended on the
same bypass. The shared hover test likewise dispatches a real Motion event. Prior positive click coverage missed release
cancellation and dynamic permission changes; prior lifetime coverage checked
popup destruction without asserting absence of committed selection.

Representative cross-owner checks are the existing settings durable-commit and
telemetry retry/permission-withdrawal matrix in
tests/test_cross_owner_lifecycle.py and player replacement/closed-callback matrix
in tests/test_playback_control_lifecycle.py (paths relative to this directory).
These retain independent durable files, delivery attempts and provider outcomes.
They did not exercise the native menu's event admission boundary. The new native
cases extend that broader class rather than substituting one local regression.
The de92 before-fix log preserves all 15 failures. Native generated events do not
prove physical drag delivery on Windows or macOS, painted-frame performance,
every possible callback interleaving, or a rebuilt signed artifact. Those tiers
remain separately identified in the release evidence.

Validation checkpoint: 136 native cases pass together, and the existing 72
cross-owner lifecycle cases pass. Full source suite: 1653 passed, 181 opt-in or
environment skips; Ruff/format, mypy (79 files), and Bandit (zero findings) pass.
Complexity remains 191 findings. A prior native batch's sample showed
off-thread garbage collection entering Tk while the main thread waited for an
import lock; the sample does not identify the exact collected object graph. The
test fixture now collects unreachable test-process objects on the Tk thread before
creating the next root and explicitly acquires focus for its owned window. The
crashed and intermediate failing runs are retained. This is fixture hygiene, not a
product lifecycle repair, and does not relax application lifecycle assertions.

Final gate review found that the explicit native_surface_contract file list did
not include the new interaction matrix. The headless repository suite skipped its
opt-in cases, so adding the regression file alone did not enforce the new class.
The required NORMAL/DEEP source-native scenario now includes that matrix alongside
the existing popover, polish, support, activity and consent tests. Its existing
JUnit verifier rejects empty, skipped, failed or errored reports. FAST remains a
headless gate and cannot substitute for executing this native scenario. The new
case list is not a waiver for exact packaged-artifact or OS-input qualification.

## Archive, Watch and embedded-player boundaries

The native
surface gate now enrolls test_archive_native.py and test_archive_actual_playback.py;
skipped cases cannot count as
source-native acceptance. Current WIP evidence and unexecuted tiers remain explicit.


The existing bounded history mutation gate also exercises pending-delta staging
and restart replay through test_history_pending.py. Its unmodified copied suite
must pass first; all five targeted mutants must produce actual JUnit test
failures. Import/collection/setup errors, skipped cases, empty reports, timeout
or unavailable runners cannot qualify as detection. This is a bounded
history/privacy/recovery score, not a repository-wide mutation score.


## Recovery and presentation regression gates

The five classes in [RECOVERY_REGRESSION_CLASSES.md](RECOVERY_REGRESSION_CLASSES.md) are mandatory NORMAL/DEEP scenarios. Run the maintained before/after source contract and retain exact-artifact code binding separately from native/packaged GUI evidence. Source checks never waive the packaged journey gate.


### Fixed-DPI shared-control prototype (v65–v66, bounded qualification)

The observed Windows 200-percent virtualization and flag-only clipping share an
invariant: intended geometry, font pixels, contour geometry and native pointer
coordinates must describe the same admitted window. Earlier Mac backing-density
checks validated raster transport but did not exercise a Windows PMv2 physical
coordinate domain. The bounded opt-in metrics contract keeps measured positions
physical and converts only canonical dimensions; default windows are unchanged.
`test_window_logical_metrics.py` compares target-pixel chrome to the independent
existing density rendering recipe and detects an unscaled-edge negative. Native
shared-control checks cover editing, text fit, menu bounds and lifecycle at
baseline/2x geometry; these are not Windows physical-resolution acceptance.
Independent Windows capture, actual awareness/DPI and native hit provenance are
required separately. Fixed 96/192 DPI only; mixed-monitor changes, whole-app
adoption and installed packages remain outside this prototype.


The v66 review strengthens two independent checks: RGBA equality now compares
RGB and alpha separately and rejects a color-only/same-alpha negative (RGBA
`getbbox()` alone can miss it). A surviving-interpreter native case destroys and
recreates Toplevel entries at both admitted scales, queries live Tcl images and
editing behavior, and checks no new images after warm-up. Density variants live
in the existing interpreter ProductChromeOwner, not retired Toplevel objects.
Earlier whole-root teardown could not expose stale per-window style images.


The final fixed-192-DPI Windows fixture now has independent physical-client
capture and native pointer/keyboard provenance, including the actual focused
native ancestor and exact Tk leaf. OS long editing changes only the intended
value; one effective palette change restores contour pixels/image handles.
Actual wrong geometry, double font and downsampled checker/gradient faults are
rejected, with positive restoration. Original receipts live in
`mac-resume-v66/windows-remaining-passed`, bound by `remaining-proof-binding.json`.
This covers the explicit prototype only: production awareness stays off, Windows
100-percent/mixed-monitor/all-consumer and packaged behavior are not inferred.
Synthetic focus/confirmation predicates remain distinct from native outcomes.


### Continuous control material, September 19

The hover navigation checks previously accepted any changed pixel plus one
unchanged face pixel. Thin disconnected contour strokes passed those checks
without producing a concave well. The top ttk adapter also tiled a small image
with a zero-border layout and painted selection on a separate narrower canvas.
The existing material owner now uses the same diffuse recessed rim as the Forge
selector, with fixed corner regions and a stretched interior; canvas navigation
consumes that same recipe at its actual bounds. The user's latest direction
removes all navigation underlines. Persistent concavity and semantic icon/text
roles indicate selection; focus remains a separate accessibility contour.

The native matte case observes upper inner shading across both halves, records
unresampled physical idle/hover/selected/focus captures, and injects a producer
fault removing the shared rim. It verifies the physical shadow disappears and
returns after restoration. The initial injection did not invalidate the native
display until a state transition; that failed observation is preserved separately.
These checks and independent scene review cover representative ttk and sidebar
owners, not all consumers, themes, Windows, physical input or packaged artifacts.


### Owned capture must contain the composed children

Windows PrintWindow success did not establish usable pixels: the old client-only
path returned an almost black view while the independently observed Library was
fully rendered. The transition then displayed that buffer as its blur cover.
The existing Windows capture adapter now requests full content from the same
owned HWND. It never captures desktop pixels. The speculative RedrawWindow
mitigation was removed because it did not repair this source-buffer defect.

The maintained Windows native capture test samples independently chosen regions
of a Frame, Canvas and nested child, including legitimate black content; it forces
the actual former print flag, observes missing composition, restores exact pixels,
and verifies an unavailable capture returns None. Facade tests keep invalid
geometry out of the native adapter. The actual full-app before/after captures
and source binding are under windows-transition-v74. The first independent
physical temporal observer refused to capture after foreground ownership was
lost; it yielded zero frames and cannot qualify transition growth or continuity.
No generic dark-pixel heuristic rejects legitimate media. Prior settled-pixel and
Mac transition tests missed the Windows-specific incomplete capture path.


### Canonical units and the exact font used by a native control

The opt-in button adapter initially measured a newly copied font rather than the
font tuple given to ttk. Python Font(font=tuple) resolves actual attributes first;
on Mac the pixel-to-point-to-pixel round trip changed line height, producing86px
instead of the required88px. Querying Tcl metrics for the original tuple fixes
that discrepancy without weakening geometry. The bounded native metrics suite
now covers buttons alongside fields/menu owners: default sibling44px, opted-in
88px, wrong-base-style negative, disabled callback exclusion, Toplevel retirement,
image identity, rendered focus, effective theme change and exact pixel restoration.

Canonical dimensions convert once; measured owner coordinates and recovery
content height stay unchanged. Checkbox box, label and glyph now share those
window units and use the existing backing-density image adapter. Native default
and2x checkbox captures and valid-release/disabled cases support that consumer.
The old source-string assertion requiring literal size12 was updated to its
canonical12-through-metrics expression; actual native dimensions are the outcome
check. Mac metrics tests and Windows composed-capture tests are enrolled in their
respective existing source-native harness branches. Production DPI awareness is
still off; fractional/mixed-monitor/full-consumer/package qualification is absent.


### Native storage capability is separate from pixel format

A 2x tooltip capture exposed PyObjC `objc.varlist` storage despite ordinary
RGBA8 metadata. The existing fast capture guard assumed every bitmapData result
had a length. It now requires contiguous buffer-protocol storage and sufficient
byte capacity; unsupported storage uses the existing native PNG encoder. The
unsized-storage case fails before the repair and passes afterward alongside
opaque, alpha, alternate-format and truncated-buffer cases. Existing coverage
missed this because every fake supplied a memoryview and the full-app native
fixture supplies supported storage. The separate real full-app pixel-fidelity
check still passes without invoking the encoder. Tooltip default/2x native
captures pass after the repair; no universal native-storage or performance claim.


The same units boundary now covers FactsText and ActivityLogText. Their native
fixtures preserve source text, selection/reflow, no-op snapshots and decoration
retirement while canonical fonts/gaps scale once. Density changes also update
embedded severity labels: the prior default-metrics case failed because only
the containing Text font changed. Existing spelling/wrap tests covered creation
but missed that transition; the new default and injected2x cases exercise it.
Host macOS, injected192 per-window metrics, native backing/capture ratio2.0;
physical OS DPI unmeasured. This is not Windows DPI or full-app qualification.


Scrollbar unit coverage tests both orientations with default and injected2x
metrics: canonical track/minimum thumb/stroke scale; measured pointer travel
produces the same fractional scroll result. Existing cross-axis drag and
retirement checks remain enrolled. The integrated shared metrics native suite
passes19 cases across fields, choices, buttons, toggles, segments, hints,
documents and scrollbars. This remains bounded Mac fixture coverage.


### State material, resting depth and nine-slice continuity

A nonzero focused pixel difference did not exclude legacy perimeter rings, and
an unchanged edge sample encoded the old flat-navigation assumption. The current
contract requires raised resting interactive controls, concave interaction
states and distinct focus without bright outlines/underlines. Tests now cover
actual Tab/Shift-Tab, selected+focused state, restoration, unchanged values and
foreground roles across five presets. Original ring captures and failed
editor/list/volume cases remain. The scene action owner changes its base image
for focus; adding a shaded surround over a still-raised action produced a double
contour and was rejected by independent visual review.

Feeding an unflattened raised source image into the existing nine-slice element
produced a repeated grid. The fixed producer uses the existing stretch contract.
The independent native oracle samples horizontal continuity over the blank area
above the label at three widths, default and injected2x metrics; the old
stretch=False producer mutation must violate the same<=1 channel-variation
criterion and restoration must be exact. The first single-row mutation-strength
check measured3 but required>3; it remains a failed test attempt. The corrected
oracle strengthens the positive check to the whole blank upper band; old grids
reach7. Six cases pass, including actual prior-renderer mutation. Source image
flags or successful geometry alone are not visual proof. Mac injected metrics
remain distinct from actual Windows DPI. No broad release journey was restarted.


### Search-field children share their owner's units and material

The v95 finite-consumer pass found LibrarySearchField's chrome already using the
window metrics while entry, placeholder, shortcut hint, icon and padding retained
ordinary dimensions. The new injected192 native case fails before the repair
(point font11 instead of pixel font-29); default sizing passes. Existing
`test_shared_control_geometry_font_and_popup_lifetime` exercised ProductEntry,
ChoiceDropdown and PillAction, so it did not cover the search-specific children.
LibrarySearchField now reuses the existing metrics and backing-density icon
adapter, keeping character-count widths and measured coordinates unchanged.

Rendered focus inspection also found icon/hint rectangles retaining the resting
background after the entry adopted focus_surface. The same owner now applies its
semantic background to its labels. New background checks fail on both prior
sizes. Existing field-edge tests check obstruction at the contour, which cannot
detect a wrong interior child color. New native checks preserve Unicode text,
selection/caret through compact mode and theme refresh, placeholder return and
safe variable writes after retirement; existing cross-owner contour and lifetime
cases pass alongside them (26 native cases). This is bounded source-native Mac
proof, not physical Windows DPI, every palette, or packaged acceptance.

The suspected copied-font measurement issue in ChoiceMenu and PillAction was
NOT reproduced: six native width/ellipsis/measurement cases pass before any
runtime change. Their measurement implementations remain unchanged. ChoiceMenu's
forced smaller test canvas can clip when its requested width exceeds its actual
width; normal ChoicePopover refuses an oversized popup. That observation alone
is not a production regression or authorization for a popup redesign. Revisit
with an enabled constrained consumer if its labels demonstrably truncate.


### Placeholder and editable-section children inherit the same unit boundary

The v96 placeholder cases exercise the same font/inset/material invariant as
search, under a different owner (ttk ProductEntry). Default focus retained a
light hint rectangle; injected192 also retained the ordinary hint font. Both
failures are preserved. The fix reuses the entry's actual font and window metrics
and keeps the hint visible in an empty focused entry with a separate caret.
Existing `test_collection_footer_placeholder_scoped_keys_and_input_lifetime`
checked presence, content isolation, keyboard save and footer visibility, but not
hint-font parity or interior background. That actual OS-key dialog journey still
passes alongside the new density checks and cross-owner retirement checks.

The v97 editor checks add an independent durable-save boundary: failed save keeps
exact Unicode draft and editing state; successful retry sends the same owner/text;
cancel after another edit restores the last saved value. Existing ordinary
caption/footer and scoped cancel/owner-replacement checks pass. The prior
injected192 case fails at body font size, because buttons/scrollbar had converted
while labels, text and padding had not. The existing editor now converts canonical
sizes once, retains measured requested heights, and measures/draws one explicitly
pixel-sized font. No new owner or storage model. Native calculated-height footer
checks at injected192 are prepared but NOT executed because GUI ownership was
yielded. The first failed-save screenshot preceded a render pump: it proves
neither visible error feedback nor settled caption layout. A pump was added and
that rendered receipt remains pending. Do not promote source assertions to those
unobserved native outcomes.


### Follow-up qualification and native-window isolation

The v97 resume completes the previously pending injected192 editor checks:
11 native cases pass on unchanged source, including settled failed-save feedback,
calculated-height caption/footer bounds at widths760/1120, and cross-owner
placeholder/search cases. Earlier unpumped screenshots remain historical only.

The v98 dialog shell check fails before at injected192 because the existing
ActionDialogSurface retained24px shell padding instead of48px. It now converts
its canonical padding, footer/status gap and scrollbar spacing once using the
popup's existing metrics; all14 current callers provide canonical constants or
defaults. Existing protected-action tests exercised ordinary metrics only. The
new native cases independently verify child geometry and action visibility,
Save invocation and parent-metric preservation after popup destruction; the
actual collection keyboard/footer journey still passes (3 native cases total).

A separate native Toplevel intentionally does not inherit its parent's admitted
DPI merely through Python ancestry. The default child of an injected192 parent
remains ordinary, while an explicitly admitted192 child uses its own metrics.
In-window ChoicePopover is a Frame and already uses the same native window.
Production PMv2 remains off. Future native-popup adoption must use that popup's
actual PMv2/DPI admission before controls, with content fonts/minima/work-area
checks; Mac injection is not evidence of physical Windows monitor inheritance.


### Native list styles must remain local to their window units

The v99 finite list audit found PixelScrollTable has no production constructor
call (current Library creates ArchiveBrowser), so no speculative conversion was
made there. Active ChapterList retained38px rows and ordinary fonts/columns under
injected192. The new native row-height case fails before (38 instead of76).
ChapterList now derives a Dpi variant from its existing Player.Chapters.Treeview
style, scales fixed column dimensions and uses the window font tuple. Native
input, selection and inherited palette mappings remain owned by ttk.

Existing `test_readonly_native_list_selection_and_rendered_focus` exercised OS
Down, readonly rows and focus withholding across chapter/folder/location owners,
but only ordinary geometry. New default/injected192 cases verify actual row
bounds, exact font units, time/title columns, final-row scroll reachability,
selection/data preservation through style refresh and an ordinary sibling that
stays38px before/after popup retirement. All5 native cases pass; the actual old
38px implementation fails the new case. This does not establish physical2x OS-key
input, complete player geometry or Windows behavior.


### Slider geometry and pointer fractions share one conversion

The v100 volume case fails before because injected192 retains92x22 geometry
instead of184x44. PlayerVolumeControl now converts its canonical size, endpoint
insets, thumb/stroke and focus material together, while actual pointer coordinates
and0..100 values stay unscaled. The existing shared matte-track renderer accepts
an explicit unit_scale, default1 for unchanged other consumers. New native cases
assert actual0/50/100 endpoint/midpoint mapping and one callback per request,
5-unit step, exact track/thumb bounds, trace retirement and theme refresh.
Existing three ordinary volume focus tests additionally prove instance isolation
and exact restoration at0/50/100, but previously omitted the injected geometry
and pointer boundary. Five native cases pass after; original failing receipt kept.
PlayerTransportButton retains its native style/input owner; only its18px icon
request now uses window units and existing backing adapter at construction/theme
refresh. Pause/Play image dimensions are checked. Full-player/native-overlay
input and physical Windows remain separate qualification work.


### Conversion must include the clipping parent and pointer insets

v101 progress native cases retain actual400px width while25/75percent draw at100/300,
convert only canonical thickness/minimums and retire timers/traces. The old192
height fails5vs10;5native cases pass after with existing retirement coverage.

v102 extends the existing native-list style derivation used by chapters to actual
archive location/folder constructors. Before two ordinary cases pass and two192
row-height cases fail. After six row/font/selection/end-scroll/sibling checks pass,
but the actual location capture remains clipped because its parent sidebar kept
184px. Row-height assertions alone missed that parent boundary. Sidebar width,
padding and heading font are now converted together in source; native parent-width
and viewport assertions passed in the33-case v103 dependency suite after the lease.
The corrected2x capture was inspected. Preserve the initial clipped capture and
keep physical/platform-wide acceptance separate.

v103 timeline source tests show fixed10px pointer insets seek5.26percent instead of
zero at a doubled visual inset. The existing current-media guard is checked too.
Pointer insets, drawn track/handle/markers and transport spacing/labels/icons now
use one window metrics boundary while measured width/coordinates, durations,
fractions and heatmap bucket count remain unchanged.48focused headless checks
pass. Prepared native tests use the actual transport builder to inspect endpoint
containment, maximal heatmap, measured endpoint mapping and child bounds. They
passed in the33-case v103 dependency suite, including existing ordinary compact
timeline and stale-media retirement checks. Physical/platform input remains open. No global scene-font scaling was added:
ScenePainter text, caller card/footer geometry, artwork bounds and CanvasActions
hit targets must be converted together in their existing owners.


### Menu scale must preserve measured text, row targeting and owner containment

RunHoverMenu kept400px canvas width and31px rows under injected192 even though
its existing ChoicePopover and scrollbar already used the window metrics. Both
above/below192 cases fail before (400 versus800). The same menu owner now
converts its canonical width, rows, padding, scroll increments and text together.
It creates one explicit-size font object for both drawing and ellipsis measurement;
actual canvas coordinates and selected record identities are not scaled. A full
label that fits is preserved even when appending an unnecessary ellipsis would
overflow. No native-window owner or input subsystem was added.

Existing selected-material/Return dispatch proof only covered ordinary geometry
and short labels, so it missed the unit boundary. New actual native cases cover
ordinary/injected192 above/below placement, measured Unicode truncation, exact-fit
labels, final-row scroll/dispatch, image retirement and out-of-viewport dismissal.
Cross-owner ChoiceMenu width/ellipsis and existing scrolled-dropdown/command
lifetime cases pass alongside them:11native cases in6.40s, exact source unchanged
9c68fc59e83cfd7211c1e7bb6aba0510efb270889da6344ef9149474f8a9799f.
Restoring the prior unconditional ellipsis predicate fails the new exact-fit
assertion in a separate bounded native mutation; first helper-indent failure is
retained and the corrected mutation passes.69headless run-identity/material/unit
cases pass. This does not prove OS-key input at physical2x, native tk.Menu, all
platforms, monitor transitions or RunHover focus-return semantics.


### Native dialog units include content, minimum size and failure feedback

Collection Listbox text remained ordinary18px line spacing when an explicitly
admitted192 popup required34px. Its shell/buttons already scaled independently;
the prior ordinary OS-key collection test did not exercise native popup admission
or the font/parent coupling. The actual new default case passes before and the
192 case fails. The dialog now uses its own metrics for fonts, padding and wheel
row units, and reuses bounded_window_size for scaled initial/minimum dimensions.
Centering uses measured coordinates. An ordinary popup remains ordinary even
when its parent has injected192 metrics; production admission is unchanged.

Minimum-size validation exposed a second same-owner issue: feedback wrap width
remained492/984 after available width shrank452/904. Both native cases fail
before the local Configure binding; the description and feedback labels now
wrap to their actual allocated width. Current font/list/selection, screen bounds,
final-item pointer dispatch, failed-save draft/selection retention, minimum-size
feedback/footer and successful retry pass. Existing real OS Return/Escape, nested
grab/input-lifetime, ordinary editor/volume focus and own-window shell cases
provide representative cross-owner checks:8native cases in9.76s;47headless
shell/material/units/annotation cases pass. Initial wrong test-node collection
error is retained separately; the corrected suite ran all8. The scaled minimum
capture visibly retains full feedback and raised Save/Cancel controls.

This is Mac source-native default/injected192 proof; it does not establish
automatic popup DPI admission, physical Windows, mixed monitors, arbitrary long
error text or all dialog contents. Existing failures and original release gates
remain separate.


### Scroll chrome allocation and item endpoints share one units boundary

SceneRail previously reserved12px even when its SleekScrollbar requested16px plus
8px padding under injected192 metrics. Tk allocated the expanding canvas first,
clipping the scrollbar to8px. Existing scrollbar primitive and ordinary Watch/Player
rail tests did not cover this scaled parent allocation. The new ordinary case
passes before; the injected192 case fails on actual allocated scrollbar height.

The existing rail now reserves measured scrollbar request plus converted canonical
padding, and uses its converted14px item gap for content extent and focus reveal.
Caller y/width/height/stride remain measured. Native tests independently check actual
child allocation, exact extent, final target at the viewport edge, one Return dispatch,
measured resize and cache/target retirement. Existing Watch nested-scroll/endpoints
and Player related-row/viewport journeys pass alongside the two new cases:4 native
cases in19.18s with exact unchanged source a5e00067e6de41a590e0afcfd2330d8eb159fd941bfc6dd3ea0b83aa76463b91.
58 headless paging/metrics/material checks pass. Prior failure and ordinary/192
captures are retained. Full caller card/font conversion, physical DPI, actual
Windows and full-player native video/input remain outside this bounded proof.


### Editable dialog content must remain reachable at its bounded minimum

Annotation editor proof exposed both a units boundary and parent allocation issue:
ordinary popup geometry inherited192 parent sizing, injected192 note text remained
18px versus34px, and after conversion the bounded body could squeeze the note to1px.
The existing owner now derives its fonts/spacing/sizing from its own metrics and
wraps explanatory text to measured allocation. The original ordinary430px minimum
also clipped the note below the footer;500px preserves a visible editable area.

The existing ActionDialogSurface scrolling body is admitted only for enlarged
metrics, whose complete document cannot fit the measured screen. Ordinary layout
remains adaptive and non-scrolling. Local FocusIn reveals note/category fields;
footer actions remain protected. The source rule now names this explicit bounded
exception and asserts its admission condition, supported by retained native
failures. Initial unconditional-scroll candidate was narrowed after the existing
source rule caught it. No new input/selection/persistence owner was introduced.

Prior annotation/retry lineage cases covered real durable failures and identity,
but ordinary geometry only. Those12 parameterized cases plus collection OS-key
and4 new geometry cases passed17native cases on the first scrolling candidate.
Final enlarged-only/ordinary-minimum source passes6 native cases (4 annotation,
2 collection), covering both category constructors, exact text/font units, failed
save retention, final-line reach, focus reveal, measured wraps and footer bounds.
47 focused headless cases pass. Earlier source/constructor/minimum failures remain
retained. Physical Windows, native-popup admission, arbitrary heading lengths and
extreme work areas are outside this bounded default/injected192 Mac proof.


The v123 continuation consolidates the repaired editors' duplicate placement into
existing centered_toplevel_geometry(target=popup). The popup owns units/screen
limits; centering uses measured owner coordinates. Existing callers without target
retain their contract, and height_is_measured remains unscaled. Four parent/target
scale combinations and screen clamping extend the headless boundary;51 focused
cases and6 actual editor/collection cases pass. This does not automatically admit
other native windows or prove physical/mixed-monitor placement.


### Measured label width still includes native text insets

Missing-media recovery had the same parent-versus-popup geometry boundary and
unscaled body typography. Default/injected192 across reconnect, legacy folder
review and exact-profile redownload first failed width/font checks. Existing
actual relinked-media recovery covered identity/actions at ordinary geometry,
not separate popup admission. The owner now reuses target-aware geometry and
its own font roles/spacing; requested content height remains measured.

The first converted candidate exposed a second constraint: a ttk.Label wrapping
at its full allocated488px requested491px including native edge insets. Two real
ordinary prompts failed the independent requested-versus-allocated width check.
Local wrap calculation reserves4 canonical pixels, preserving the full copy.
Final10native cases include the6new variants,2existing actual relinked recovery
cases and2collection checks;92focused source cases pass. First precheck's wrong
FONT_UI expectation was corrected to the actual Muted FONT_UI_SMALL role before
runtime work, and both initial receipts remain. No text, action or recovery owner
was replaced. Ambiguous longest-heading/extreme-screen/physical monitor behavior
remains outside this bounded proof.


The first v124 containment pass was insufficient: full default screenshot showed
780px window height while settled content requested342px. The new content-height
assertion fails that candidate. A withdrawn Configure allocation had fed unstable
wrap width into initial requested height. Since this dialog is non-resizable,
its existing owner now sets bounded text width (including native insets) before
measuring height; the dynamic callback is removed. Heading uses that same wrap
boundary. Final12native cases include two ambiguous longest-heading variants and
exact settled height;92source cases pass. Current compact default and wrapped
scaled-heading captures were inspected. Initial overlarge capture remains a
rejected visual sample; containment alone is not layout acceptance.


### Informational word fit and action visibility are separate contracts

Consent's own192 metrics did not reach its benefit font/vector/spacing/layout;
ordinary geometry passed while192 text stayed16px versus32px. After conversion,
footer containment passed but narrow4column text split information across lines.
The existing grid now derives4/2columns from exact measured longest-word width;
enlarged content uses the existing document viewport while choices/privacy remain
protected. Tests reach each benefit row and compare every word to actual wrap
width. A temporary minimum-width0 predicate mutation recreates fixed4column
splitting and is detected; restoration returns2columns. Initial mutation got
corrected by normal Configure and is retained as a failed test attempt.

Six native cases cover both unit modes, two parent sizes, scaled vector bounds,
readable scrolling, repeated-finish single dispatch and focus/grab retirement,
plus existing ordinary native consent/backdrop and collection controls.75focused
source cases pass. No telemetry permission authority or copy changed. Physical
Windows/fractional/mixed-monitor and platform accessibility remain separate.


### Mode-control drawing, pointer midpoint and sibling viewport scale together

ActivityLogText already scaled, while ActivityModeSlider stayed30x116 with a58px
pointer midpoint and its parent retained8px gap. Existing ordinary disclosure and
retired-gesture tests missed the coupled192 boundary. New ordinary case passes;
192 size fails before. The same owners now convert shape/stroke/size/midpoint/gap,
keeping event coordinates and log contents measured/unchanged. Six native cases
cover actual midpoint transitions, released drag, hidden/replaced callback,
keyboard switching, resize, repeated draw stability and lossless log text.39
headless cases pass;7native cases explicitly skip outside the native runner.
This does not qualify the enclosing root layout, physical input or Windows.


### Retained icons must preserve unit dimensions during palette updates

The root loader and its existing live-theme callback both used canonical18/20px
sizes directly while their containing controls could be admitted192. Headless
actual-method cases with real Pillow assets pass ordinary and fail injected2x
before. Both paths now use the same root metrics; canonical per-root cache keys
and retained image identity stay unchanged. The strict image adapter rejects
wrong-sized theme paste, and tests verify a changed tint plus byte-exact reverse
palette restoration.46new/related headless cases pass. Native Tk image/paste,
control containment and actual root theme integration remain pending GUI lease;
this source proof does not qualify whole-app scale or physical backing density.

## Repeated presentation application preserves material ownership (2026-09-19)

Theme/style application must preserve a control's rendering contract and geometry
when the effective palette is unchanged. The v128 root live-theme sequence found
that legacy navigation layouts replaced material elements after first creation.
The existing material owner is retained; obsolete flat layouts were removed.
`tests/test_root_logical_metrics_native.py` now compares actual native control
pixels and dimensions before and after repeated application across root, Archive
and Media navigation aliases. The prior source fails; corrected source passes.
The v93 material/seam tests missed this because they installed styles once and
then changed states. Root integration also checks all header siblings and actual
URL children, beyond the earlier nav-only containment checks. This bounded class
coverage does not establish every theme, every consumer or physical Windows DPI.

## Transparent material must preserve its actual parent backdrop (2026-09-19)

An alpha-correct rounded raster can still form a square visible box when its
canvas uses a flat background over textured ancestors. Shared matte enrollment
now includes the existing URL/rounded-field/PillAction material canvases. Native
root tests expose the real parent independently by lowering each control, compare
transparent corners, remove the projected backdrop as a negative control, and
restore it across state/theme/width changes. v93 raster/seam tests and prior
projected-button tests missed canvas-owned fields because those were not enrolled.
Alpha interpolation and the single physical widget clipping edge are measured
separately; the actual material contribution and interior corners retain a
one-RGB-level bound. Existing projected-button and text lifecycle cases also run.
This proves bounded source-native continuity, not all materials or physical DPI.

### Window units, native artwork, and reachable root controls (v132–v133)

The invariant is that a consumer allocates room for the actual scaled control,
while artwork is sampled at window units times display backing density exactly
once. Shared control metrics alone do not establish caller correctness. Existing
brand source/export tests checked approved pixels and ordinary native headers;
existing field tests checked their own requests, missing the Library scene's fixed
200×40 allocation. New root actual-bound brand/placeholder tests exercise ordinary
and injected192 units; Library tests exercise real child requested/allocated/font
heights. Before fixes both brand cases and10 enlarged Library allocation cases
failed. Integrated18 native tests pass, including thumbnail identity, palette,
failed-render retry, and search child fit. Headless library regression85 pass.
Windows exact79fae9 actual192 measured400×80 outer and242×42 Entry,40px linespace;
physical search/filter/clear and Unicode Forge input passed. Native Mac P3 capture
is converted to sRGB and an independent rendered source reference retains exact
pixel comparison across quantization. Package/Dock/taskbar and full-scene units
remain separate; partial caller repair does not qualify every ScenePainter owner.

The related reachability invariant is that scaling cannot hide an enabled action
below the client viewport. Existing dialog overflow tests covered ActionDialogSurface
and native consent/settings; root Forge did not use that owner. At900×640 injected192,
Output details was unmapped. Enlarged Forge now reuses ActionDialogSurface with
ordinary density unchanged, and reveals only its own descendants on focus. Native
root reachability/header4 pass; lifecycle2 pass covers compact900/1180×640,
Violet/Cobalt, focus down/up, unrelated header focus, descendant wheel routing and
Library/Forge navigation. Shadow lifecycle2 also passed with the new parentage.
The first lifecycle fixture used1180×740, where Details is intentionally removed
in favor of the expanded summary; preserve failed evidence, test the real compact
launcher at1180×640 instead. Source tests alone do not prove physical Windows
scrolling or full-root typography. Resize performance remains parked.

The Library search follow-up also exposed the remap boundary: a caller that owns
its own scene texture must project that texture into nested rounded chrome. The
Forge-only v131 enrollment matrix missed this independent Library scene owner.
Actual Windows inspection proved the backdrop absent; local projection fixed the
missing enrollment. Default-DPI native movement/theme then caught a stale old
position and old image after a same-sized field remap. The production field Map
hook now refreshes projection after mapping; Configure alone cannot establish
that invariant. Actual image black/white draws independently identify transparent
pixels for either native NSImage or PhotoImage. Both scales retain the strict
RGB1 interior oracle, deliberate missing-backdrop failure and exact restoration
across home/all routes, reflow, scroll, themes and retirement. This is representative
nested-owner coverage, not proof that every field in the app is enrolled.

### Activity rows preserve their complete rendered structure (2026-09-24)

The Qt Forge activity and welcome preview shared the correct emblem image, but
both omitted the thin divider drawn by the Tk `ActivityLogText` owner. The old
Qt scene test only looked for the success image URL, so a visibly bare row
passed. `ActivityLines.qml` now owns the divider, emblem and caption as one row.
The rendered scene regression checks their ordered positions in the welcome
exhibit and the divider's presence in Forge. Running that regression against
the previous QML fails; corrected source passes all 76 Qt scene tests. An
1100×740 source capture at `build/qt-port-package/activity-divider-welcome.png`
was inspected. This is representative cross-consumer coverage; exact native
Mac and Genesis packages built after this edit and every activity token variant
remain separate checks.

### Editorial examples render their actual control hierarchy (2026-09-24)

The Qt carousel advertised Library categories, tags and notes with one flat
`Text` item. Tk's preview owner instead composes a category dropdown and two
recessed entries; the shared visual material alone was absent in Qt. The same
flat-text shortcut existed for local video inputs/profile. `FeaturePreview.qml`
now uses the existing StoneButton and StoneField controls for both exhibits,
with illustrative values kept local. A rendered QML interaction test checks
three ordered Library controls, shared field backgrounds, example text and
category-menu opening; it also checks the local-video fields/profile. The test
fails on the prior bare-text QML and passes after the change. The 1100×740
Welcome six-slide matrix and Library/local-video frames were inspected under
`build/qt-port-package/welcome-matrix-5791e51/`. This covers these two exhibit
variants at source density; post-change native Mac/Genesis packages and all
other editorial previews still need qualification.

### Secondary-window close must not veto application Quit (2026-09-24)

After a packaged Mac video entered Floating mode and returned to Watch, both
Command-Q and the native Quit menu left the process running. A process sample
showed the main Qt event loop idle, not a decoder deadlock. The presentation
`Window.onClosing` unconditionally set `accepted=false`; source QML proved its
close still returned false after it was hidden. The floating window now returns
to the embedded surface without vetoing close. The presentation regression
checks close acceptance before showing, while floating, and after returning,
plus the one-player surface binding. It fails against the previous QML and
passes with the fix. This covers the close-event contract for floating and
fullscreen reuse; fresh packaged Mac/Genesis Quit journeys must still pass
before clearing the native lifecycle gate.

Exact `ccaaa17` packaged follow-up: isolated Mac playback then Floating →
Return → Command-Q exited 0. On Genesis, the exact clean-source EXE played,
floated, returned, restored embedded controls and exited 0 after main-window
`WM_CLOSE`. The Windows observer binds executable hash, embedded revision,
PID and visible-window identity in
`build/qt-port-package/genesis-ccaaa17-player-result.json`; the Mac journey
is recorded in `build/qt-port-package/mac-ccaaa17-player-result.json`.
Separate exact-package Mac and Genesis journeys directly closed the active
Floating window, observed embedded controls return and exited 0; receipts
`build/qt-port-package/mac-ccaaa17-direct-close-result.json` and
`build/qt-port-package/genesis-ccaaa17-direct-close-result.json`.
The first Genesis attempt stopped before Play because the saved item displayed
`Resume`; a native UI tree diagnosed the harness label assumption. The retry
accepted Play or Resume and passed without changing runtime code. Full
installed-app lifecycle remains unproven.

### Qt port static guard cleanup (2026-09-24)

The fast repository gate exposed six Bandit `B101` signals in Qt code already
being ported. They were real optimized-Python guard omissions: consent,
Library move, retry status and runtime-smoke branches relied on `assert`.
Those paths now use captured owners or explicit checks. The Qt-scoped Bandit
scan reports zero findings; two prior non-guard signals were checked against
their use and annotated precisely: importing only `SubprocessError`, and an
empty UI identity sentinel. The pre-change Bandit output and new scan are
retained in `build/qt-port-package/fast-be5c85b/engineering-quality/results.json`
and `build/qt-port-package/qt-bandit-after.json`.

The current PySide6 runtime accepts `QImage.fromData(data, "PNG")`; its type
stub incorrectly asks for bytes. Focused tests demonstrated that changing to
`b"PNG"` raises at runtime. The runtime argument is retained with a local
typing exception. Existing cross-owner Qt analytics/Library tests passed
15/15, Qt scene and quality tests passed 78/78, and the full source suite
passed 3688 with 813 skips. The repository fast gate still fails unrelated
format, complexity and mypy signals. Fresh exact `e16ee3e` Mac/Genesis
packages passed focused native routes; earlier `ccaaa17` receipts remain
historical.

The subsequent `aaa4c44` fast rerun is still failed, with 391 complexity
findings and 140 mypy errors. Ruff checks, formatting, Bandit, source tests,
bounded mutations and telemetry isolation passed. Exact receipt:
`build/qt-port-package/fast-aaa4c44/fast-gate.json`. Of the complexity
findings, 26 are in `qt_quick`; the remainder spans older owners. No static
threshold was relaxed and this receipt does not qualify release.

### Qt Library navigation telemetry parity (2026-09-24)

The existing Qt Watch navigation test checked its closed telemetry actions, and
telemetry vocabulary tests checked whether a declared Library event could be
stored. Neither exercised whether Qt Library navigation actually emitted those
events. Tk emitted `library/opened`, `searched`, `filtered` and `selected` from
its UI paths; Qt had no corresponding calls in those actions. Qt now reports
the same bounded actions through the existing consent-gated telemetry owner
when the Library tab opens, a nonempty search changes, a type/category filter
changes, or a saved item detail opens. The new cross-owner test executes those
real bridge methods with a saved annotation category and asserts the exact
sequence, deduplicated tab open, and absence of the private title/search text.
It failed on the old Qt path because those emissions were absent; its first
new-run fixture lacked a durable annotation category and was corrected without
changing the telemetry oracle. The focused Qt scene, telemetry vocabulary and
quality suite passed 128 tests. This covers those representative Library
intents and the existing Watch navigation test; native package/D1 delivery,
other Library action classes and consent changes still need separate proof.

A related saved-media parity check found that Qt did not emit Tk's bounded
`missing_media/offered`, `library/removed`, or `missing_media/completed` actions.
Qt now records an offer only after it prepares the actual prompt, removal only
after the history save succeeds, and completion only after the run recovery
owner commits a completed attempt. Focused tests cover the missing-file prompt,
confirmed card removal with saved title excluded from telemetry, completed vs
partial/failed recovery, and a refused durable finish that must not report
completion. The existing updater owner already emits download-completed and
failed observations through Qt's poll loop, so the lexical comparison did not
justify duplicating those events. These tests establish source behavior; D1
readback and final packaged platform paths remain open.

### Provider errors and legacy URL recovery in the Qt port (2026-09-24)

A public-app screenshot showed an entire provider explanation, a local log path,
and an unverified missing-runtime suggestion in the failure popup. The older
user log proves Deno was present in that bundle, so the exact reason the site
returned no selectable video is unknown. The current shared failure presenter
already reduces this class to a short action; the remaining leak was the
worker's technical cause in `job_log`, which both Tk and Qt can display. The
worker now writes that cause to private diagnostics and sends only bounded
user wording to the UI. Optional sidecar warnings no longer interpolate raw
exceptions. Metadata preview retains details for explicit review but does not
append them to the default visible log. An actual shared-worker no-formats
failure test asserts the event stream excludes provider names, paths, and the
raw cause while local diagnostics retain it; a native Tk panel test checks the
same visible boundary. Earlier presenter tests checked only the popup string,
and the previous native test expected the raw cause in the technical activity
pane, so neither guarded this shared worker-to-screen path.

The old popup listed missing Deno and rate limits as possible causes even
though the provided log recorded Deno in the bundle. The telemetry classifier
could have converted those speculative phrases into a false
`dependency_missing` reason. It now prioritizes the observed empty format
outcome and retains `no_video_stream` as the failure code. A focused regression
checks this exact ambiguity; actual runtime absence is checked by the package
smoke rather than inferred from provider prose.

The older `active-run.json` symptom was a missing safe retry URL. The current
durable owner rejects newly admitted jobs whose URL cannot be saved and can
restore an older damaged attempt without retry authority. Qt uses that owner.
A new Qt runtime test creates a valid journal, simulates the old missing-URL
record, then verifies startup retains it without blocking a fresh run and that
the new URL is saved before work starts. That test also queues a second distinct
URL and opens the journal through a fresh store reader, proving both executable
records still contain their respective sources. The two synthetic URLs include
YouTube video and playlist identity, matching the relevant source shape without
retaining a user's link. Existing owner tests covered damaged journals and Qt
tests covered clean retries, but not this combined port path. The old Tk
admission path already mapped a failed journal write to bounded guidance; Qt
still surfaced the underlying exception. Both now call the same message owner.
The Qt regression injects missing-source and write failures and requires a
plain-language status with no private error text and no source-accepted signal.
Replacing only the shared message function with the old raw `str(error)` result
made both Qt cases fail; the unmodified implementation passes them. The Tk
write-failure UI case independently checks the same guidance boundary.
The source checks do not replace a signed-package interrupted-run journey.
The Qt package smoke now invokes the existing dependency probe for FFmpeg,
FFprobe, Deno, pinned extractor/solver data, and TLS roots while exempting
libVLC, which Qt intentionally does not package. The earlier Qt smoke only
opened and closed QML, so a missing Deno could pass packaging. These are
source and local-native checks; rebuilt Mac/Windows packages, an affected
public user's site response, and signed release journeys remain separate.

The same user-facing boundary was missing in Qt local conversion: a worker
could put an FFmpeg/FFprobe exception directly into the visible status, and
its failure event lacked bounded diagnostic facts. Qt now sends a categorized
next step to the status, retains redacted technical detail in private local
diagnostics, and records the existing closed `failure_reason`/`failure_detail`
shape with the actual failed conversion attempt. A separate admission test
checks that an immediate FFprobe error also stays out of the Qt status. The
earlier Qt local telemetry test covered only a successful commit, which is why
it missed both failure paths. Preview-D1 and packaged UI proof remain open.

The signed Qt Mac smoke also exposed a shared progress defect: the provider's
floating ETA was copied verbatim into Forge and Run Deck, yielding many decimal
places. The existing coalescing test counted events but never inspected the
visible status text. The shared worker now rounds finite ETAs to whole seconds
and shows `?` for malformed values. One representative test covers fractional,
zero, and non-finite values through the event consumed by both Tk and Qt; the
signed 605 bundle predates this follow-up and needs rebuilding before final
visual acceptance.

### Cross-platform Qt collection and cleanup recovery (2026-09-25)

The 2026-09-30 expanded component sequence twice crashed Linux Python 3.13
while CPython collected unreachable PySide wrappers in an archive worker.
Retaining QGuiApplication alone did not govern cyclic signal/owner disposal.
The Qt test fixture now disables automatic collection within each Qt case and
collects on the test GUI thread before and after it, restoring the prior GC
policy afterward. Product cleanup and outcome assertions are unchanged. Both
failed CI attempts remain preserved; passing local Mac tests alone cannot
qualify this Linux correction. This is test-process lifetime hygiene and does
not claim to diagnose a user-visible scrolling defect or change product GC.

The Qt port made the existing six-job Tests matrix import Qt modules on Linux.
The Ubuntu image lacked `libEGL.so.1`, so collection stopped before any tests
ran. The workflow now installs Qt's Linux EGL/OpenGL and XCB runtime libraries
alongside FFmpeg; the full matrix, rather than a local Mac pass, is the gate.

With collection restored, the Ubuntu job exposed four failures. A native
AppKit overlay test had no platform marker although its `_role_color` helper
exists only on macOS; it now runs on the platform that owns the view. The Qt
header assertion assumed the macOS titlebar inset on every OS. It now checks
the platform's actual QML inset while retaining exact positions. The Forge
`Save to` label used font-dependent implicit width, shifting the adjacent
shared selector by five pixels on Linux. Its explicit width makes the measured
control bounds independent of font metrics; the same exact-bounds test remains.

The fourth failure was in archive cleanup recovery: after an interruption,
Linux reused a removed directory inode for a foreign replacement. The prior
identity check therefore passed, and `rmdir` raised `ENOTEMPTY` instead of the
owner's fail-closed `ValueError`. The owner now classifies `ENOTEMPTY` and
`EEXIST` as changed cleanup state and preserves the foreign file. The existing
replacement test now forces identity reuse on every platform, so it catches
the class without relying on allocator behavior. This proves the nonempty
replacement boundary; a broader adversarial filesystem race campaign is not
claimed.

The next Ubuntu run showed that the non-Mac navigation row also has a wider
implicit width under its platform font. The header test now uses that measured
width in the same centering rule while retaining the Mac measured absolute
reference and compact height. Two local package attempts then crashed in
Qt Quick's offscreen `grabWindow()` after earlier tests, though the isolated
scene file and an ordinary full suite passed. A full suite using Qt's software
offscreen backend passed 3,735/814 without the crash. The source and macOS
build test commands now select that backend only for headless tests; the app
bundle and signed native visual journey still use the normal renderer. This
separates deterministic headless test execution from actual package acceptance.

The first build-script retry still crashed at that screenshot because the build
process also inherited its `VODFORGE_UI`, build telemetry policy, version and
output directory into pytest. Those inputs are intended for the bundle, not
for source tests that create live Qt bridges. The macOS build now clears them
only in the test subshell. The build must finish with its **production**
telemetry policy before the signed preview-D1 QA route is admissible. This
runner correction is a causal hypothesis until the exact build completes;
the software-only full pass does not itself qualify a package.

CI then reproduced the same native crash on Ubuntu 3.13 with the software
backend, and the sanitized Mac build also crashed at the same offscreen
`grabWindow()` assertion. The scene module passes as its own 81-test process;
the failure requires earlier modules in the shared pytest process. The build
and CI now run every other test first and the full scene module in a fresh
process. The screenshot assertion stays intact. This bounds the observed
cross-module Qt state interaction without claiming a production renderer fix;
native signed-package visual checks remain required.

The first split Ubuntu 3.11 scene run passed 80/81 but found a rounding edge:
actual navigation x was 238.500px and a Mac-based reference formula gave
238.508px. Rounding each produced 238 versus 239. The assertion now retains
the exact Mac measured x values and, on other OSes, computes the authored
centering position from the actual header and navigation widths. It checks the
raw coordinate within 0.05px, so platform font and fractional layout widths
cannot turn a correct center into a false integer mismatch.
The CI matrix now keeps all six jobs running when one fails, allowing one
source revision to report the Mac, Windows and Linux outcomes together.

The same signed smoke failed its final restart gate despite clean exits and
stable media/history: launch 2 stayed on Forge, so the required Qt Folder
Inspector Description receipt was never made. The previous recorder checked
only launch 1 and the final verifier found the missing launch-2 receipt after
the app had closed. The journey now names the exact route on both launches,
and `restart_observed` requires the visible description and verifies its own
launch receipt before accepting the event. A focused recorder case rejects
both missing text and a missing launch receipt without appending an event;
the final verifier remains an independent check.

### Full telemetry outbox replay after credential recovery (2026-09-25)

The exact signed Qt preview journey reached the preview D1 enrollment limit and
filled its bounded 256-event local outbox. After one preview-only enrollment
slot was restored, D1 accepted the client and first launch, but the queued
events did not replay. The shared telemetry owner attempted delivery when a
new event was retained; at capacity it rejected that event and returned before
starting a flush. Existing replay tests called `flush_async()` directly, so
they did not cover this normal app-session path.

The invariant is that capacity limits admission, not delivery: with current
consent and a recovered sink, a full outbox must start replay when a new
observation arrives, without retaining an extra event. A regression fills the
durable outbox, starts a new owner session, calls the ordinary app-open record
path, and requires all retained event identities to reach the recovered sink
and the file to drain. It failed against the prior implementation (zero events
delivered) and passes after the shared-owner fix. Existing denied-consent and
delivery tests cover adjacent boundaries. This is representative source-level
proof; a rebuilt signed Mac/Windows package and direct preview-D1 readback are
still required for release acceptance.

### Qt compact geometry and cross-platform harness inputs

The b636bb6 six-platform CI matrix exposed two independent classes missed by
Mac-only checks. Qt's Windows font metrics made the Forge scene's implicit
minimum width 800 pixels inside a 756-pixel allocation at the 820-pixel window
minimum. The parent header grew to 840 pixels, clipping Settings; the local
action row also put Create video beyond the right edge. The shared layout now
allows the scene and its rows to shrink, while the optional explanatory label
is hidden only below 880 pixels. The actual Forge controls retain their shared
materials and fixed button sizes. The native accessibility regression asserts
the header, both Forge rows and every Forge action fit the minimum window. The
prior b636bb6 Windows failure and direct Genesis QML probe supply the failing
evidence; the same probe and new test pass after the fix. This covers the
compact Forge and header controls, not every popup or display scaling mode.

The same matrix found tests and inventory reads that assumed POSIX paths or
UTF-8 as Windows' default text encoding. The corrections compare paths as
paths and explicitly decode repository text as UTF-8. A storage test had also
patched the process-global `os.name`, which changed pytest's own path factory
on Windows 3.11; it now replaces only the storage module's OS facade. These
are cross-owner test-harness invariants: fixtures must model the target module
without mutating the test process, and repository text/path checks must be
platform independent. Mac focused tests passed; final full-platform CI remains
the release gate.

Genesis Qt offscreen tests additionally exposed a missing Qt font directory:
without `QT_QPA_FONTDIR`, Qt reported no fonts and the header became 100 pixels
high instead of 44. Setting it to the installed Windows Fonts directory made
the four measured header, Forge, sidebar and settings-column scene tests pass
without weakening their geometry assertions. Windows CI now supplies that
directory for its headless test process; packaged native visuals still require
separate acceptance.

### Watch empty sections remain visible after the first saved item

The Watch welcome scene drew placeholder cards only when the whole library was
empty. After an unfiled download, the home scene replaced that scene but drew
no cards for its empty Playlists rail, leaving a large blank section and an
active See All action with no destination content. The existing fresh-home
test checked the welcome scene, while rail tests used populated playlists;
neither covered the transition between them.

The fresh and populated home scenes now use the same placeholder card. Each
home rail shows those cards when its own projected items are empty, and its
See All action is enabled only with at least one item. The Qt scene regression
checks the actual rendered placeholders and action state across empty home,
unfiled download, then a named playlist. It also checks that a populated
Channels section stays active. The condition is per section, independent of
whether other downloads exist. This covers the representative Watch home
transition; packaged native presentation still needs inspection.

### Floating surface elevation — 2026-09-29

The shared field-material contract covered popup faces but did not measure their
outer silhouette. Reusing the recessed field for a floating menu therefore passed
existing material and interaction checks while visually cutting into the page.
All custom popups now inherit StonePopup, directly or through AnchoredPopup and
EditorialPopup; embedded fields retain their existing material. One bounded
shadow renderer supplies the common elevation without changing input bounds.
The rendered regression compares pixels outside folder-ancestor, Run Deck and
modal-options surfaces with their shadows present and hidden, and checks stable
popup geometry and closure. All three reject the prior flat surface; receipts are
in build/popup-elevation-proof/prior-flat-failure.log. The source-wide contract
prevents raw Popup instances bypassing this shared owner. Native packaged Mac
appearance/interaction remains separate from this source proof; Windows native
rendering and arbitrary display scaling are not established by offscreen tests.
The native run-action inspection also exposed a ColumnLayout using its implicit
width inside the wider popup. Its options now occupy the popup's available width;
the existing rendered execution-menu test checks every visible option fills that
width before exercising progress updates and execution admission. That geometry
oracle rejects the previous layout (prior-menu-width.log). The first CI elevation
case raced asynchronous folder navigation and its menu closure; the corrected
fixture admits the completed folder listing, opens through the actual ancestor
trigger, and requires visibility in both compared frames. Runtime elevation is
unchanged by that test correction; the first failure remains preserved.

### Popup trigger intent and support form geometry — 2026-09-29

Qt closes an outside-press popup before its trigger emits clicked; unconditional
open in that later handler reopened the popup. Existing signal-only menu tests
missed the press/release ordering. StonePopup now owns trigger toggling and consumes
that same dismissal click, while separate outside clicks and Escape permit a
fresh open. Popup focus also makes its advertised Escape policy effective.
All trigger paths reuse that owner, including saved-media actions and nested
menus. The All N runs hover list now toggles on click as requested; Activity remains
available in run actions and top navigation. Active-run menu admission happens
only when opening, and closing retires the execution lease.

Real pointer journeys cover format, modal options, terminal and active Run Deck
actions, its hover list, and folder ancestors. They check repeated clicks,
Escape, outside dismissal and reopening, plus active-run lease retirement.
Interaction fixtures mark the separate welcome tour as already presented; an
unrelated delayed tour had overlaid folder clicks and shadow comparison frames.
That original failure is retained alongside the corrected focused receipts.

Support's existing bounded diagnostic consent was invisible without a current
failed-run context, while a fixed-height body left an empty lower region. A shared
StoneCheckBox uses native checkbox semantics, a vector indicator and plain label
without a button face; StoneButton remains solely a button.
Support always shows diagnostic consent, disabled with an explanation when no
context exists, and sizes its scroll body to the visible fields. Context/no-context
rendered cases verify visibility, opt-in defaults and contents-based sizing.
The existing sanitized failure-context payload and explicit URL consent remain
the data boundary; this change does not collect or send arbitrary raw logs.

### Popup focus and pointer trajectory follow-up (2026-09-29)

The Basic-controls CI journey revealed two gaps: a synthetic outside click had
teleported without the hover exit that a real pointer produces, and the delayed
welcome popup could claim focus while a user typed into search. The fixture now
moves the pointer outside before dismissal; the runtime gates editorial admission
while a TextInput/TextEdit has focus. The search regression deliberately waits
through the 700 ms editorial timer between keystrokes and still requires the full
query. Consent uses the native plain CheckBox owner, with pointer and Space-key
toggling and a null button background. Prior failed CI logs remain under the
private popup-elevation proof directory. These checks cover representative shared
popup/input owners, not every platform interleaving.

### Qt telemetry adapter omission learning — 2026-09-29

Shared playback progress tests verified the observer when supplied; feature-schema
checks verified legal labels. Neither required the Qt adapter to supply that
observer or serialize actual preview failures. Result: functioning UI behavior
with missing evidence, despite passing shared-owner tests.

Invariant: each active UI adapter must wire the existing authoritative producer,
keep original consent and identity through delayed work, and record observed
settlement rather than a successful command. New `test_qt_telemetry_coverage`
checks actual durable outbox records across preview success/error/empty output,
delay, denied/regranted/closed/broken observers, resume success/timeout/provider
failure and stale generation. Seven representative cases fail with prior runtime.
The existing Qt diagnostic surface gate now requires navigation, preview and
resume producers through authenticated local Worker/D1 alongside presentation
cases. Stored sequence/outcome assertions survive duplicate replay and reject
private facts. Controlled callbacks are not native decode, exact packaged,
platform-wide or deployed release proof; retain the full inventory gate.


### Qt update observation learning — 2026-09-29

The old session-presence metric and friendly error copy could not answer update
choice/cause questions. Extend the existing consent-bound operation owner with
explicit intent/visible offer/choice/outcome and retain machine facts before copy
conversion. Never infer refusal from no event or helper success from handoff.
Representative controls cover active-work startup, failed vs blocked install,
permission withdrawal/regrant, stale native callbacks and exact stored reports.
Three focused new cases fail on prior runtime. Existing tests missed these because
they asserted updater behavior/session engagement rather than the producer's
ordered observations and native error category.

The first follow-up CI also exposed test-owner isolation: the real Qt telemetry
file belongs in the fresh Qt process, not the general backend process. Build and
CI test inventories now match; an old fake playback owner must provide the actual
new observer contract rather than suppressing assertions. Preserve this failed CI
receipt and verify the corrected exact commit before claiming CI green.


### Telemetry context and attachment consent learning — 2026-09-30

Additional bounded environment/cookie/stack/path facts extend the existing event
contract. The original tests enforced no raw content and a last-frame callsite;
they did not require numeric system/resource context, multi-frame context or
independently selected source/folder attachments. Representative owner tests now
verify harvesting only after permission and replaying immutable persisted context.
Validator/enrolled-D1 tests cover exact stored fields, deduplication and raw-content
refusal. The Qt rendered support test binds selected preview to actual payload,
checks unchecked defaults, diagnostics dependency and protected footer geometry.

The first context suite caught a real typed-refusal regression: the cookie
classifier called str() on UnsafeOutputPathError despite its typed-only contract.
The existing refusal test remains unchanged and the shared classifier now skips
text inspection for that type. The failed first receipt is retained under
build/telemetry-completeness/context-first-tests.log. Initial server proof fixtures
incorrectly used the unenrolled legacy writer for schema-v2 and omitted mandatory
run fields; they were corrected to the existing authenticated ingestion route,
which remains enforced. Native dumps/replay and deterministic private-source
reproduction remain outside this change; rendered/source/D1 evidence does not
qualify a new installed or public-release artifact.

### Release type-contract and retired folder-highlight learning — 2026-09-30

The required FAST/NORMAL type checks found 31 errors in eight recently changed
Library, Qt and telemetry modules. Most were local variable reuse or untyped
optional observation handles. Fixes keep optional owners explicit, preserve
concrete saved manual settings, and enumerate the existing boolean recovery
settings when replacing a download job. No type-check exclusions were added.

One error exposed an actual retained Tk renderer/model mismatch: the renderer
still requested the removed `saved_media` property to add recent-export
highlights at the folder root. My Files now uses only the existing location
projection there. Existing model and Qt scene tests did not invoke the retained
Tk root renderer. `test_archive_root_renders_locations_without_stale_media_highlights`
uses the real native renderer with separate local and drive locations, directly
calls the render method so callback exceptions cannot be hidden, and verifies
folder-only cards and the absence of a Saved videos section. The prior renderer
raises AttributeError in that test; the corrected renderer passes. A preliminary
assertion excluding the word forest was corrected because forest is also the
legitimate drive-folder label; the folder-only and section assertions remain.

The invariant is that every retained UI adapter consumes the current projection
contract without inventing removed sections. Source-native Tk, Qt and static
checks have separate evidence; none replaces final packaged platform checks.

### Continue an interrupted packaged journey

`packaged-e2e --resume <session.json> --candidate <same frozen receipt>`
continues a finalized incomplete journey in its existing isolated profile. It
preserves the original wrapper, trace, logs and session in `continuation-N/`
before adding newly attested launches. Candidate archive and extracted bundle
must remain identical; prior launches must have clean exits, and prior trace
order, screenshots and process provenance must be valid. Profile and telemetry
mode cannot change. The result retains the explicit continuation boundary; a
failed original wrapper is never relabeled as passed.

The previous harness covered live restart control, but finalized immediately
when an app exited without a pending relaunch. That missed an intentional pause
for a separate updater journey. Continuation guards cover changed candidates,
non-isolated paths, live sessions, failed exits, surviving processes, changed
consent mode and invalid prior evidence. This is bounded evidence recovery,
not permission to adopt unrelated apps or manufacture missing UI actions.

Preview launch credentials and the telemetry/profile mode must be validated
before a continuation archives evidence or rewrites its control file. An invalid
launch request must preserve the original session byte for byte, so correcting
the request can still resume it. Existing continuation guards checked session
ownership and candidate identity, but missed launch prerequisites checked later
in the launcher. Four absent, empty, short and malformed-key cases fail on the
prior launcher because it creates `continuation-1/` before refusing the launch;
all pass after moving prerequisite validation ahead of that mutation. These
checks cover refusal ordering, separately from actual packaged restart proof.
Set the live control to `relaunch` before quitting for an ordinary restart.

### Encoder intent must agree with independently probed output

Custom `ultrafast` was reachable in both bitrate and quality modes. x264 treats
`-profile high` as a ceiling, so that preset disabled every High-profile tool
and emitted Constrained Baseline. The output validator correctly refused the
export. The shared encoder now explicitly enables the 8x8 transform in both
software modes; NVENC and the validator remain unchanged. Earlier encoder tests
inspected argv and used synthetic probes already marked High, so they missed
the actual encoder result. Six real encode/probe/decode cases cover ultrafast,
veryfast and medium across both modes. Both ultrafast cases fail before the fix
and pass after it; receipts are under `build/watch-progress-proof/custom-profile-*`.
This representative matrix does not establish physical GPU behavior or every
encoder build. Native packaged retry requires a new candidate containing the fix.

### Unreadable process ownership is not confirmed process exit

Windows CI exposed the recovery test's reliance on an unrelated launching shell.
The default command reader also returned `None` for failed or empty process
queries, allowing recovery to treat an unreadable live owner or child as absent.
The existing process lifecycle owner now uses the already required psutil native
query: only confirmed absence or zombie status means exited. Access failures and
empty live command identities fail closed. Run recovery retains its existing
`read_failed` / `owner_check` and `child_ownership` / `child_cleanup` diagnostics;
no process argv is sent to telemetry.

Earlier tests covered live readable owners, PID reuse and matching child identity,
but did not distinguish failed inspection from absence. Two unreadable-query
cases fail against the prior implementation. The bounded boundary matrix plus
owner and child recovery tests verify unchanged journals and staging bytes and
no termination or cleanup on uncertain ownership. The real liveness telemetry
test now owns a child Python process instead of assuming the CI parent shell is
readable. This keeps the actual production query and the live-owner assertion.
Receipts are under `build/watch-progress-proof/process-inspection-*`; local
results do not substitute for Windows CI or packaged platform qualification.

The subsequent Mac build retained a failed Issues inspector geometry assertion:
expanding Quality and Download options scheduled nested positioner work, but
the test calculated the scroll limit before that work finished. A single event
processing call is not a layout-ready oracle. The scene test now completes
scheduled child-to-parent polish before measuring that limit; the one scroll
and full Download-button visibility assertion remain unchanged. The original
failed build is retained as `build-macos-owner-6c3d49e.log`. This test correction
does not claim a new product layout fix or native scrolling acceptance.

### A successful installer is not a visible updated application

The signed Windows e5d49d1 upgrade installed and relaunched, but the exact
process did not expose a main window within the existing 30-second gate. That
failed receipt remains failed. The earlier gate retained the installer outcome
and timeout but lost the native process/window state when its CI runner ended;
runtime smoke and successful installation could not diagnose that boundary.
The existing upgrade runner now captures read-only root/child identities, owned
Win32 top-level window visibility and bounds, and bounded tails of the two app
logs in its isolated QA profile. Unreadable processes remain explicit inspection
errors. Settings, cookie files, environment and process arguments are excluded.

Failure capture never changes acceptance, retries startup, alters rendering or
extends the visibility deadline. Failed signed binaries are preserved in a
separate diagnostic-only CI artifact that the draft release job does not consume.
Representative tests use an actual owned process before/after exit, inaccessible
identity, bounded log tails and escaped profile symlinks. Native Windows capture
and the underlying startup cause still require the next exact CI receipt; this
instrumentation is not the product fix or packaged updater qualification.

### Integrated output-path recovery contract — 2026-09-30

A typed preflight failure must retain its approved plain explanation and recovery
intent across item wrappers, worker event transport and the Qt presentation
adapter. A generic friendly-string assertion missed the new typed action; path
allocation tests did not exercise the terminal consumer. The bounded regression
now checks direct and wrapped errors, refuses provider-text imitation, observes
the actual bridge signal and rendered Choose folder action, and applies the
existing folder setter. Retained failed integration tests caught an incorrectly
placed signal that never consumed terminal events. The footer remains separate
from the bounded message; folder selection does not automatically restart work.
Existing controls context/handoff and durable Note-only telemetry tests run in
the same scene suite. Everyday starts fresh and saved Streaming survives restart
through isolated settings, without normal user-profile access. Offscreen source
coverage is not packaged native folder-dialog, cancellation, preview-D1 or
Windows/macOS release qualification.

Presentation owns message/action projection and Qt owns signal/dialog routing;
path validation remains in its existing allocator, runtime cancellation and
settings persistence remain with their existing owners. app.py gains no new
responsibility from the recovery hookup. Coupling stays bounded to the existing
app/presenter seam (lazy typed-error lookup avoids import initialization cycles).
No new architectural debt is deferred by this integration.

### One-click Qt update intent and complete dialog review — 2026-09-30

Previous tests proved verified helper handoff and bounded text, but neither drove
the user's Download update click through verification into guarded installation,
nor reviewed the complete busy dialog. The fixed-height shell could pass those
gates while presenting an empty spacer, disabled discovery actions, two footer
rows and no progress. That was a missing acceptance gate, not visual approval.

Invariant: explicit update intent continues through verified completion without
requiring another install click, while never ending active, queued or local work.
QtUpdateSession owns the pending intent and successful-handoff latch; Bridge only
composes the existing verified install transaction once work is idle. The helper
still owns signature/integrity, durable receipts, data preservation and relaunch.
Failure clears automatic intent, retains the running app and offers recovery.
Repair remains independent of newer-version availability: fetch latest, reject
downgrade, download/verify and use the same guarded replacement. It requires a
running packaged app; it is not a promise to resurrect an app that cannot launch.

The same popup now fits its content, uses existing app artwork/theme surface,
shows stage hierarchy and an indeterminate bar when processing, and has one
footer. Hide closes only the popup; processing and pending idle installation
continue. No cancellation control or percentage is invented. Check/download
choices disappear during processing; recovery retains Repair VODForge and the
manual download page. That historical scope did not introduce a settings auto-update
checkbox; it was superseded on 2026-10-16 by one default-on
Update automatically control and normal-close installation. See
`docs/update-handoff.md#successor-automatic-updates--2026-10-16-unpublished` for
the successor contract and its separate qualification gates.

Three representative new popup/click regressions fail against exact predecessor
94d0256. Current source checks normal/minimum layout across checking, downloading,
Repair, available, waiting, error, current and manual states; Mac/Windows causal
cases preserve verification, safe idle waiting, duplicate-click idempotency,
failure retention and successful helper-before-quit ordering. Existing Qt update
telemetry tests retain consent/revocation and receipt deduplication. Offscreen
before/after renders use isolated HOME, create_engine/processEvents/grabWindow
as in the maintained scene workflow; they are controlled source-state previews,
not native package/update or production telemetry evidence. Final qualification
still needs exact signed packaged Mac/Windows Download→progress→automatic safe
relaunch and Repair with receipts, preserved data and native visual review.

No platform wrapper or updates.py transaction change. App.py is unchanged. Intent
ownership remains within the existing update session, with bounded Bridge
composition coupling. No broad architecture debt is introduced or deferred.

Settings accent integration enrolls its new `test_qt_settings_theme.py` in the
Mac build/CI backend exclusion and fresh Qt component process, plus the native
source component gate. This preserves the existing process-isolation invariant;
rendered tests must not enter the non-Qt backend suite merely because a new module
was omitted from explicit command lists. Maintained routing checks cover it.

### Summary provenance integration lifecycle check — 2026-09-30

The new history/admission snapshot tests passed alone but left the process-wide
child observer installed by DownloadRuntime. In the combined snapshot→metadata
sequence, fifteen process regressions failed because their synthetic processes
correctly had no admitted runtime PID. Their process protections were not relaxed.
A scoped fixture now closes each snapshot runtime after its presentation-only
synthetic job is cleared. The same combined sequence passes, independently
checking teardown across history persistence and process execution consumers.
The existing standalone tests missed lifetime after their module ended; retained
combined failure evidence records that boundary. New Qt summary checks join the
existing separate Qt build/CI/native-source test process. A None channel key is
normalized only for display typing, retaining Preserve source semantics.
Production process ownership/cancellation and retry cookie exclusions are unchanged.

### Final updater and summary aggregate contract correction — 2026-09-30

Focused updater state checks missed the repository-wide shared-renderer contract:
the progress track used a raw Rectangle background. The track now uses StoneField,
retaining its animated foreground and existing theme. The actual renderer contract
failed on the prior source and passes with the state checks after correction.
The new display-only allowlist helper used a production assert; aggregate Bandit
found that optimized Python removes it. An explicit ValueError retains the invariant
in optimized execution. Focused provenance/privacy tests and Bandit validate this
narrow correction. These checks establish source contracts, not native release QA.

### Artifact-only final qualification workflow — 2026-09-30

An existing v0.2.3 draft makes unconditional draft creation unsafe for candidate
CI. The explicit artifacts_only dispatch input retains signed Windows and review
Mac artifacts while skipping the entire release-mutating job. A workflow contract
asserts that no release mutation lives in the artifact jobs and that the default
draft behavior remains review-only. No existing release/tag/assets are altered.

Before scheduling a build or check, map the changed runtime,
dependency, configuration and observation method to the saved change-and-test
receipts. Carry forward each unaffected bounded result under its original source
and artifact identity. A wrapper failure, QA script, label, timing-only assertion
or documentation change does not invalidate completed queue/Skip, data/privacy or
updater transactions. Correct and reevaluate a defective evidence reader against
the original immutable observations first; rerun only if necessary evidence is
missing or contradictory. Do not require nonexistent product actions.

A new regression check must reject the known bad source/behavior before its pass
is accepted. Preserve failures and mark missing native/pixel observations
untested; a source or offscreen pass cannot close a native gate. Changed runtime
bytes still require one exact-binary packaged smoke and affected native checks.
This reuse policy retains safety-critical core/update/data gates and their actual
limits; it does not relabel old binaries as successor acceptance.

`build_macos.sh` now checks interpreter/native inputs and discovered sidecars
against the declared floor before its source campaign and packaging. This cheap
input check cannot replace the sealed-bundle dependency audit, architecture
verification or actual target-OS execution. Do not lower Mach-O commands to make
an incompatible dependency pass.

### Final updater animation evidence across Mac CI — 2026-09-30

Two Mac source CI jobs exposed a test's 60 ms single-sample assumption: a live
indeterminate animation need not advance in that sampling interval on a loaded
runner. Scene test application startup now selects Basic before loading QML,
matching production. The busy-state assertion still requires observed phase
movement; it requests a frame and pumps events within a bounded one-second wait.
It does not accept a merely configured animation or suppress a frozen phase.
All sixteen state/size combinations passed the isolated correction probe; retained
CI failures establish the missed scheduling boundary. Native visible motion and
exact signed package acceptance remain independent of these source assertions.

### Windows isolated updater launch identity — 2026-09-30

QA startup attestations are exclusive files. An updater helper that inherits the
previous launch nonce can collide with the preserved proof when starting the
replacement app. The validated isolated QA feed now opts the Windows helper into
fresh nonce, window-token and launch-ID generation, matching the Mac QA helper.
Ordinary updates retain their environment and all installer signature, version,
data-preservation and handoff guards. Never delete an earlier attestation to make
a relaunch pass. The helper runtime regression checks fresh consistent identity
and unchanged old proof; final native QA must still observe the new PID and window.

### Short QA roots with preserved orphan acceptance — 2026-09-30

Named worktree evidence paths left too little room for the intentional portable
240-character output budget. A shared private temporary workspace owner now
serves source profiles and fresh packaged journeys, with workspace.json in the
external report mapping retained evidence. Production allocation and selected
roots are unchanged. Final qualification uses VODFORGE_QUALITY_WORKSPACE_ROOT=/tmp
and VODFORGE_SITE_REPO=/Users/coop/Dev/vodforge-site to select existing local resources;
it neither copies credentials nor installs site dependencies.

Integration retains the original orphan-launch recovery requirement. The added
direct-child cleanup tests are supplemental and do not replace it. Initial orphan
identity inspection is inside the error/cleanup guard; unreadable or changed
identity refuses signaling and produces explicit failed evidence. The receipt
separates production reaping from fixture cleanup, records the launched PID even
on inspection failure, and never lets cleanup count as successful recovery.
Permission-denial, successful production reaping, and cleanup-only negative controls
cover the missed boundary. No production process ownership policy is changed.

### Conclusive orphan exit after signalling — 2026-10-01

The retained orphan phase trace showed readable owned identity before SIGTERM,
then macOS briefly denied command-line inspection while that process exited.
Recovery now waits within a bounded deadline for conclusive exit. Inspection
refusal never counts as exit: persistent denial raises before any SIGKILL, and
identity/staging checks before the first signal remain intact. The original
`lifecycle.quit_restart_recovery` scenario passes with a real orphan; direct-child
cleanup remains supplemental. Focused tests cover transient refusal, persistent
refusal without escalation, and readable live-process escalation followed by exit.
Prior failed receipts and the phase trace remain outside the worktree.

### Headless lifecycle baseline — 2026-10-09

The 945d025 100-job soak completed all jobs with no worker/child retention but failed the release contract with a persistent descriptor delta of one. A separate lsof diagnostic identified the process-owned diagnostics/latest.log opened during the first job. Normal startup initializes this sink before work; the headless sandbox reset it without initializing it. Sandbox setup now writes its startup diagnostic before resource baselines. No workload warm-up is discarded and no descriptor is subtracted from metrics. Existing post-job lifecycle tests missed the lazy process-owned resource. A new regression fails before the setup correction and verifies stable sink ownership across writes; a separate gate test keeps a genuine +1 descriptor delta failing. Original receipts remain valid failures; successor 100-job qualification is required. This does not establish native interaction acceptance or full DEEP success.


### Interrupted downloads remain paused

Regression coverage must restore an active single URL and a partially completed URL list after process exit, retain saved output settings, leave waiting runs paused, and start only on Resume. Explicit Stop remains Stopped. Finished-URL checkpoints follow durable Library writes; a failed Library write must not advance the resume cursor. Cover repeat restarts, malformed cursors, and the Forge Resume action. Current recovery resumes at URL/item granularity: incomplete staging is cleaned under existing ownership checks and the interrupted item may redownload; byte-level continuation is not claimed. Completed exported files are retained.


### Windows font evidence and inspector removal contracts — 2026-10-10

The Windows offscreen Qt plugin did not discover native fonts in the private QA
venv. The unchanged header regression failed with missing-font diagnostics, then
passed with QT_QPA_FONTDIR pointing at the installed Windows Fonts directory.
The test configuration now supplies that directory on Windows when it exists,
without overriding an explicitly configured font directory. Geometry assertions
remain unchanged; offscreen results still do not establish native GUI acceptance.

Inspector removal tests now exercise the shared file-action review instead of
the retired immediate-dismiss/card-only path. They verify review cancellation,
exact owned-file Trash with unrelated media retained, changed-owner refusal,
active-work refusal, and confirmation of Failed/Stopped/Skipped/Paused/Partial
run removal without deleting unindexed files. Deferred startup completes before
synthetic recovery state is inserted, and file-operation fixtures use normalized
persisted history so they exercise the production snapshot contract.


### Bounded real child-resource recovery — 2026-10-10

`tests/test_process_cleanup_soak.py` repeats twelve actual process captures each
for completion, cancellation and timeout. Every recorded PID must be absent
immediately after the operation, the active registry must be empty, weak
references must release within two seconds, and settled handles/RSS must stay
bounded without discarding any cycle. Windows pipe-reader threads briefly
outlive the reaped OS child; an independent twelve-cycle diagnostic showed
reference release by 10 ms. The original zero-scheduler-latency failure is
retained. Five real abandoned-launcher cycles persist a child identity and
staging transaction, then exercise production startup recovery to Paused;
children must be conclusively dead before staging is removed.

This coverage supplements native packaged normal-quit and force-interruption
acceptance; it does not establish an indefinite memory soak or byte-level
resume. The normal window-close regression now requires runtime shutdown
intent before cancellation so interrupted single/batch work becomes Paused and
the window closes after the worker settles. Frozen Mac acceptance includes
Cmd-Q, SIGKILL during the second item, restoration of the latest paused run,
resume without the source list, retained completed-file hashes and independent
media decode.

Batch resume also checkpoints the existing DownloadOutcome beside its processed-URL cursor. The adversarial regression retains earlier failed, skipped and optional-sidecar outcomes through durable reload and Resume, and covers interruption after all URLs were processed but before the terminal event. Fresh retry resets the aggregate. Counts are bounded and malformed saved values are rejected; older records without counts remain readable.


### First folder inspector geometry learning — 2026-10-10

The signed e614d20 macOS candidate's first My Files description had a five-pixel
viewport despite unused space below its action footer. Source reproduction found
the table's actual bottom at 694 pixels while the inspector retained 334 pixels.
Calling `mapToItem` inside a QML binding did not subscribe to the item and ancestor
position changes during layout settlement. The LibraryFolders render owner now
passes its tracked sibling/child coordinates to the existing inspector. No bridge,
history, download, or process-lifecycle responsibility changes.

Earlier recovery geometry tests mostly opened All media and checked the panel's
own target or a weak positive height; they did not navigate the first nested
folder and independently compare its rendered table and footer. The new six-case
regression in `test_qt_inspector_description_geometry.py` covers first folder and
All media selection at normal, tall, and wide sizes, followed by another resize.
It measures the table independently, requires a readable description viewport,
and checks the footer alignment and separation from the description. The prior
source fails the matching first-folder probe before any runtime change; native
failed screenshot and geometry receipts are preserved with the release attempt.

The broader invariant is that geometry passed across render owners must track
the underlying layout properties; a computed coordinate alone is not a reactive
dependency. Existing inspector ownership and test-process partition stay intact.
The focused inspector/path suite passes 14 cases; the two existing LiquidToolTip
edge/resize cases also pass after auditing other mapped-coordinate consumers.
The isolated source-native My Files journey now has a 271-pixel description
viewport and both its footer and independently measured table end at 634 pixels.
Source/native checks do not qualify a rebuilt signed package or close the
remaining telemetry and interaction release rows.


### Evidence enrollment and omitted Qt regressions — 2026-10-10

The interaction migration originally inventoried required scenarios but returned
`unproven` for every non-exempt domain. The release evaluator also discarded
reviewed statuses. A green functional endpoint and a raw trace still cannot
establish temporal coverage; an explicit domain oracle must evaluate its facts.

`pipeline_interaction.py` now owns the first seven reviewed real-worker
contracts: local MP4, local MP3 bitrate, MP4 without embedding, both source-height
selections, and cancellation during download or transcode. It rehashes the raw
receipt before evaluating the initial destination/staging inventory, monotonic
same-run worker interval, positive transfer into private staging, independently
probed committed media or cancelled absence, final staging inventory, production
child cleanup before emergency containment, and observer retirement. Duplicate
worker boundaries, foreign/traversal paths, backward clocks, retained children,
emergency cleanup, changed receipts, incorrect media and missing observations
have independent negative controls. Unknown domains still fail closed.

Further authority controls reject a content-bound receipt from a different
same-format case and reject an unrelated terminal error masked by the
cancellation flag. Both controls failed before the repair. Raw case identity
must match the enrolled scenario; cancellation requires the owned cancellation
terminal error as well as an in-flight request and absent committed media.
Missing case identity remains unproven.

The first source-height oracle checked the committed output but omitted the
observed source selection. It could certify a correctly resized output even
when the wrong source was selected. The two controlled source-quality contracts
now bind the requested ceiling to timestamped same-run metadata, the offered
360/540 format inventory before transfer, the highest eligible source observed
after transfer and before transcode, and matching terminal metadata. A preview
may initially describe the default high format; it is not accepted as the actual
selected source. Wrong ceilings, foreign owners/sources, late selection, wrong
source height/format/resource, altered inventory and contradictory terminal
metadata fail independently despite a correct output resolution. Missing
observations remain unproven. This strengthens the two existing headless domains;
it adds no new enrollment, native UX claim or release qualification.

A fresh bounded HTTP 404 analysis-refusal domain now adds an eighth worker
contract. Its independent fixture records the real listening origin, an empty
pre-worker request baseline and timestamped route/status responses. The worker
records dispatch after destination preflight. The oracle requires a same-job
404 during source analysis, no media transfer or staging creation, empty output
and staging inventories after return, and production child/observer retirement
before emergency containment. It cannot certify a generic failure or a local
preflight refusal as provider-error handling.

A fault-mutated real receipt initially passed with a different loopback port.
The missing listener authority was corrected in the producer and oracle; its
first incomplete receipt remains unproven and was not backfilled. A separate
fresh receipt passes all three temporal phases. Twenty-three contradictory
copies fail and thirteen missing-observation copies remain unproven despite
retaining functional pass flags. NORMAL/DEEP unreviewed mapping rows decrease
from 202 to 198 (98 NORMAL, 100 DEEP); this one-domain qualification makes no
full-profile, native usability, signed artifact or release claim.

These contracts contain no rendered user interface. Their reviewed usability
applicability is limited to that headless scope; they grant no exemption to the
separate native or packaged usability reviews. The release gate consumes the
maintained oracle result and continues to ignore receipt-supplied pass flags.

Real worker execution exposed a second observation defect: staging timestamps
were rounded to four decimal places while control events used six. A final clean
inventory could appear earlier than worker completion by two microseconds. The
recorder now retains its actual monotonic timestamp and captures its initial
inventory synchronously before the worker starts. Deterministic precision and
asynchronous-baseline regressions protect that broader causal-order invariant.
An unavailable raw receipt preserves the original functional failure and cannot
qualify interaction coverage.

NORMAL and DEEP also omitted 17 newer Qt regression files from their component
execution list. A separate required process group now covers the first selected
folder description, responsive folder columns, composer/custom options and
feedback, All runs hover seam, output paths, Run Deck labels, retry draft
retirement/membership, move dialog/root notice, recovery inspector, worker
control context, scroll ownership, artwork continuity and player resize
continuity. The enrollment assertions fail against the previous list. Its
metrics and evidence explicitly identify offscreen QML components; those tests
do not observe native windows, physical input or displayed-frame timing.

The initial newly enrolled worker run retains its original MP3 temporal failure;
a separate corrected-clock MP3 run follows it. Neither subset constitutes a full
NORMAL/DEEP release result. Existing signed artifact receipts retain their exact
source identities. Six native acceptance entries, remaining domain reviews and
the full signed-artifact telemetry/update journeys remain independent required
proof. No release gate, native acceptance entry or artifact identity is waived.

Ownership remains inside the engineering-quality harness. Observation capture,
domain evaluation and release decisions remain separate; app.py, DownloaderApp,
Qt Bridge, durable history and process lifecycle gain no responsibilities. The
unreviewed domains and native/device evidence are explicit outstanding work.


### Independent failure and lifecycle domain qualification — 2026-10-10

The five reliability domains (bounded 503 retry, interrupted-body range recovery,
permission refusal, malformed input and controlled FFmpeg child failure) now bind
actual preconditions, in-flight callbacks/fixture responses and terminal ownership.
A requested interruption counter did not prove a body was actually truncated;
the fixture now records bytes sent before closing that response. Likewise the
old FFmpeg fixture could pass because yt-dlp never discovered its executable.
The preserved prior capture shows that false positive. The successor answers
both discovery probes and requires a registered media invocation with independently
observed exit 17. Missing destination directories and absent dependent observations
remain explicit precondition failures or unproven evidence. No product owner changed.
Five original worker receipts pass independent review; 113 altered copies are
rejected (71 failed, 42 unproven). The 118 oracle cases passed across the initial
run and six targeted repairs; four separate functional FFmpeg guard cases pass.

Concurrency and repeated-job coverage now compose hashed original worker receipts
with actual shared monotonic clock origins, thread entry/return and post-GC samples.
A global child registry observed while another worker is active cannot prove that
worker leaked: the concurrency oracle requires the final registry after both return
and before emergency cleanup. It also requires actual worker overlap and distinct
run/output owners. NORMAL's three jobs do not stand in for DEEP's 50 jobs: each
workload was captured once. All 50 exports completed with unchanged descriptor
count, no owned surviving processes/staging and zero retained DownloadJob/YoutubeDL
objects. RSS/allocation trends remain comparison-required, never a universal memory
pass. Snapshot attribution found a large Python path-component intern-table
allocation; direct production allocations had the same measured delta at jobs
10, 25 and 50. Ninety component oracle cases pass and 87 actual altered composite
receipts are rejected (70 failed, 17 unproven). Existing receipts/source identities
are preserved; this is neither full-profile nor native/physical acceptance.

Three additional controlled transaction domains bind actual report reset refusal,
owned staging transitions and durable orphan recovery. The restart scenario had
an obsolete Failed expectation although production correctly retained Paused;
its original failed receipt remains unchanged. The successor independently
observes the recorded orphan and owned partial staging before recovery, and
production retirement before fixture cleanup, with saved selections/queue order
unchanged. This controlled recovery seam does not simulate physical power loss.
Staging review requires skipped item feedback to retain its distinct item ID and
explicit origin/execution links to the active run; equality with the parent ID
was an incorrect first reviewer assertion, preserved as a failed review. Actual
Library record removal preserves independently active staging and saved media
bytes. Ninety altered actual observations fail closed (81 failed, 9 unproven); 93 oracle cases and 12 enrollment guard cases pass.
Batch report refusal is a controlled unit seam, with no network/media dispatch.
Neither it nor offscreen Qt Library ownership qualifies native UX.

Three source/component domains now bind actual path/argv construction, descendant
symlink packaging refusal/private POSIX staging, and all 27 injected validator
calls (22 invalid, five matching). Previous probes only exposed aggregate flags;
the successor records each call's plan/probe inputs, entry/return time, actual
exception outcome and unchanged file hashes. The independent input matrix does
not call the product validator to judge its own outcomes. The path probe does
not execute a subprocess; synthetic ffprobe data do not prove real decoding or
fresh worker commit. POSIX 0700 evidence does not qualify Windows ACLs. All 132
altered actual receipts are rejected (122 failed, 10 unproven), and 135
oracle cases pass. Existing prior receipts remain unchanged.

Real duplicate-artifact review now binds fourteen fresh/reuse/repair worker
receipts to ordered pre/post file inventories and actual history updates/reloads.
Settings variants retain four physical namespaces; repeat/sidecar repair retains
selected media paths/hashes and existing media. The first capture omitted six
Original-audio phase inventories and is retained as incomplete; only its separate
successor is qualified. History publication names the selected item's containing
folder, not the caller's broader selected root; a mistaken equality assertion
was corrected to exact parent containment, without changing production history.
All 155 altered actual composites fail closed (151 failed, 4 unproven),
and 156 component oracle cases pass. This does not qualify packaged multi-select
or native interactions. Original worker receipts and failed reviews are unchanged.

The explicit mapping inventory is 142 outstanding rows (NORMAL 70, DEEP 72), down
from 198 before these fourteen domains were enrolled. The independent source-height
and HTTP404 domains remain qualified without replay. Separate packaged preview-D1,
Update/Repair, native usability and pending physical-input rows remain open.


Bounded security continuation: the synthetic credential/query/fragment URL passes through six observed sink values, with four actual closed-file text/size/hash observations and a durable reread. Three log modes are POSIX 0600. Two loopback HTTP origins record all three fetch intervals, exact allowed JPEG hash, direct refusal and first-hop redirect refusal with zero forbidden-origin requests before and after target closure. The aggregate-only predecessors had no independently reviewable sink text or per-call request ownership. All 111 altered actual receipts reject (failed or unproven); 113 focused oracle cases pass. This certifies controlled security components only: no live credential, external provider, Windows ACL or native acceptance. Sixteen domains qualify in this continuation; mapping gaps are now 134 (NORMAL 66, DEEP 68), separate from full-profile and artifact/native gates. Production sources are unchanged; no publication.


Maintained recovery/scene suite continuation: 27 explicit source domains have 1,259 actual per-case outcomes on a separately observed successor, all successful. Each domain independently verifies an exact selector and executed-test roster, absent admission report, content-bound command/JUnit/source-binding artifacts, return interval, and unchanged Python, QML/JavaScript/SVG/shader and probe authorities. Existing source suites checked aggregate minimums and omitted asset inventory; their predecessor functional receipts are preserved. All 1,053 altered actual receipts reject (972 failed, 81 unproven); 1,080 focused oracle cases pass. These phases describe suite admission, per-case execution and reobserved authority, not native UI interaction or user experience. Controlled providers, headless Tcl and offscreen Qt assertions remain distinct from packaged/native acceptance. Forty-three domains qualify in this continuation; mapping gaps are 26 (NORMAL 12, DEEP 14). No product source edits or publication.


Two durability domains qualify: controlled Activity failure/recovery/second-failure episodes and nine actual private-copy mutants, each with 76-case baseline/mutant rosters. All 182 altered actual receipts reject; 184 focused oracle cases pass. Forty-five continuation domains qualified; remaining mapping rows 18 (NORMAL 8, DEEP 10). Product sources unchanged. Skip-feedback reviewer disposition: original same-ID terminal expectation was wrong; linked distinct execution child retained with its own owner, actual production behavior was correct. No native input or publication. Next: three local telemetry domains using installed Node24; Node25 missing-library failure preserved.


Three local telemetry domains qualify: exact 263 backend case-name multiplicities on unchanged clean site source; real private HTTP/Worker/D1 lifetime with empty-before-consent, single installation/credential/update, 395 unique producer payloads and 396 exactly matched D1 rows, silence after consent withdrawal and six ownership entry points; private synthetic audit dispatch with four refusals and two safe cases without DNS/socket/HTTP I/O. All 478 altered actual constituents reject and 481 oracle cases pass. Initial reviewer scope-string and unique-display-name assumptions are preserved as failed review: six legitimate parameterized tests share one title, so exact case-name multiplicity is required. Node25 missing Homebrew library failure is preserved; installed Node24 succeeds without installation changes. Forty-eight continuation domains qualified, mapping gaps 6 (NORMAL 2, DEEP 4). These are local contracts, not deployed telemetry, native UX, audible output or public release.


Final eligible DEEP public generic-source boundary independently qualifies: actual W3C response was HTTP403 at source analysis, with no transfer, media, output bytes or staging directory; the same run owns ordered preflight/dispatch/analysis/return and child/observer cleanup. All 46 altered actual receipts reject; 47 focused oracle cases pass. This is clean explicit refusal, not successful public-media decoding or a provider-support promise. Forty-nine of the fifty continuation domains qualify; mapping gaps are 4 (NORMAL 2, DEEP 2), all from the native surface domain. Six native Mac acceptance rows remain held for unanswered alternate-input approval. Source/offscreen evidence is not substituted. Separate full signed Mac/Windows/preview-D1, consent-launch, Update/Repair and exact source/artifact integration gates remain open. No publication or product changes.


### Player rail identity survives recommendation fallback — 2026-10-10

The signed Windows player showed Recently added both beside and below the media.
When local recommendations were unavailable, its fallback also suppressed the
bottom chronological rail as soon as another saved item existed. Recommendation
source selection had taken responsibility for the identities of two independent
rendered sections. PlayerScene now retains More to watch beside the stage and
Recently added below, with recent cards and placeholders based on that bottom
rail's own inventory. Its existing owner filtering and duplicate refusal remain.

The existing fallback test verified deduplicated owners, aspect ratio and side
width, but explicitly expected the chronological rail to disappear. The standard
player layout test used populated recommendations and did not check headings.
The expanded fallback matrix now independently checks rendered headings, relative
geometry and actual recent-card counts with zero, one and three other saved items
at four supported sizes. The standard recommendation case checks the same section
identities and card count; the adjacent Watch home/group artwork matrix checks
complete cards across three widths and three artwork aspects. The new heading
assertion failed against the prior QML before the runtime change. These source
checks do not replace native final-candidate interaction or playback evidence.

The broader invariant is that a section's identity and visibility derive from its
own purpose and inventory, even when another section borrows the same data as a
fallback. This change stays in PlayerScene's render boundary; coupling is unchanged,
DownloaderApp/app.py gains no responsibility, and no new architectural debt is
deferred. Existing native interaction and release qualification gaps remain open.

### Asynchronous move regression completion — 2026-10-10

Windows Python 3.13 CI 38085291158 caught the legacy multiselect test polling
while its commit worker was still active after an unchecked five-second join.
The repeated legacy, loose-import and mixed-scope assertions keep their original
independent file, metadata, history and foreign-file outcomes. The legacy case
now uses the same bounded 30-second worker deadline as the loose-import case and
asserts termination before polling; a hung worker remains a failure. The original
Windows failure is retained outside the checkout. Existing scope tests missed
this because a timed join was treated as completion rather than checked. This
is test synchronization only, without a runtime timeout or move-owner change;
it does not substitute for native move confirmation or process stress.

### Configuration-dependent action applicability — 2026-10-11

The exact signed5854619 What's New tour ended Done, while the telemetry harness
required Try it for every non-silent mode. Existing gate fixtures synthesized all
vocabulary actions and only removed an entire feature, so they missed per-action
reachability. Existing Qt owner coverage selected Did You Know rather than the
shipped multi-slide configuration. The invariant is broader than announcements:
required action coverage must come from the verified shipping producer/configuration,
never from absence in observed rows or a receipt's self-declared exemption list.

The bounded harness correction binds editorial configuration and producer/UI source
to candidate manifest hashes, retains shown and genuinely reachable Try it, rejects
impossible actions and fails closed for unsupported or unbound configurations.
Focused tests cover normal and special catalogs, silent and unknown modes,
source/renderer rejection and actual legacy owner emissions; native Qt Done and
manifest evidence independently establish this instance. The retained prior gate
probe fails solely for unreachable try_it. These representative boundaries do not
prove all feature vocabularies, interleavings, or a complete native release journey.

### Read-only continuation planning

Before repeating packaged UI work, use `packaged-e2e --resume <session.json>
--candidate <same frozen receipt> --profile <original profile>
--telemetry <original mode> --plan-only`. This verifies the retained candidate,
artifact and trace and prints the covered observations, exact remainder and next
observation. It does not archive/rewrite receipts, read a QA access key, bind a
fixture or launch an app. Port/process readiness remains untested. The output is
planning evidence, never release acceptance or authorization to relabel an older
candidate's proof. Independent Update/Repair and unchanged-source behavior
receipts still need scoped reconciliation rather than another blanket journey.

### Native receipt composition

`native-compose --candidate <frozen receipt> --platform macos|windows
--selection <JSON references> --output <new JSON>` revalidates immutable native
constituents. Each constituent names `receipt`, `session` and `trace` as absolute
path/SHA256 references, optional selected `actions`, and original `snapshots`.
Exactly matching candidate/source/archive/tree and platform are required.
Independent presentation actions may compose. Export progression, queue/cancel
handoff and restart must remain complete within one original session; partial
chains are reported, never stitched across installations. Every original wrapper
keeps its actual status. Changed frames, wrong owners, forced/unclean exits,
staging and incompatible consent identities reject composition.

A release aggregate must also designate exactly one constituent `core: true` with
independent media/pipeline/history/cleanup evidence. The existing release evaluator
accepts only recomputed complete native coverage and that independent core; it
does not supply missing restart/worker predicates. This native scope does not
replace the separate preview-D1 release contract. Optional `updater_refs` retain
bounded helper transactions separately from main installation counts/privacy.
Original paged snapshots retain their offsets, ranges, counts and event identities;
missing rowid boundaries remain explicitly unproven and cannot become synthesized
complete/privacy checkpoints. Run the read-only plan before assigning more UI work.

October12 private review learning: sharing a durable preference owner does not
require sharing an entire visual form. Quick Options and Settings retain distinct
presentation contracts while using the existing Bridge setters. Bounded cases
now observe actual outer Custom morph values (including reduced-motion), shared
persistent toggles, active-job immutability, and access-popup return; earlier
full-form tests validated the wrong interpretation and missed loss of the quick
surface. Both prior-QML morph negative controls fail. Explicit optional output
requests must either preserve the selected artifact/language or visibly fail;
availability absence must not silently convert a requested translation to Off.
Prior subtitle tests intentionally accepted unavailable targets, missing this
request-integrity boundary. Missing target/source and transport429 guidance now
have prior-failure controls alongside existing actual two-track local roundtrip
and stream-count/language validation. This is bounded source evidence, not
provider availability/native package acceptance. Native frame reviews must bind
full window/client origin and pixels: UIA client-only captures missed header and
edge displacement at96DPI. Retained resize/fresh-start observations diagnose
scope but do not prove the blocked SW_RESTORE causal control.

October12 display-selection learning: information and activation need distinct
hit targets. Existing chapter timeline/hover tests did not check the chapter
section's placement/orientation or list-copy interaction, and existing
SelectableText used TextEdit without a standard context menu. Representative
checks now bind actual horizontal overflow/whole-list clipboard output/independent
seek, source/personal note groups, standard Qt menu clipboard behavior and
unchanged readonly/navigation state. Prior UI fails the new order/group/menu
checks. Source URL selection uses a separate opener, retaining exact owner
routing and copy-hit geometry. Accessing a deferred context menu during component
construction leaves its editor unset; keep Qt lazy creation intact. Native menu
preference failed the Cocoa source attempt and is not enabled; Basic's standard
Qt popup remains, with OS-native and packaged right-click acceptance explicitly
unproven. Native tool transport loss is not a user cancellation or a passed
normal-exit result. Preserve original failed source/CI/probe receipts; do not
promote counters or renderer screenshots to signed package/native proof.


## Secondary analytics transports preserve safe facts and event identity — 2026-10-15

A provider mirror must rebuild a closed payload, retain useful existing coarse
performance/outcome/failure-stage enums, and reject arbitrary dimensions or
private diagnostics. Separate consent and immutable admission epochs remain
necessary even when the release enables the provider. Do not upgrade existing
consent or backfill old first-launch acknowledgements.

Mock requests and an insert-ID property alone do not prove remote deduplication.
The real synthetic PostHog test produced two rows before adding its top-level
UUID. The corrected stable UUID5 payload, sent twice, read back once. Retain both
receipts; source tests check the actual provider envelope plus representative
invalid/private fields, consent withdrawal and failure independence. This is
bounded transport proof, not packaged/native user adoption or every crash retry.
Source changes require a new sealed candidate; never relabel the immutable
recovery.5 binaries as analytics-enabled release artifacts.

## Additive provider telemetry keeps independent outcomes — 2026-10-15

The comprehensive PostHog audit exposed two owner-boundary gaps: projecting an
allowlisted custom event did not retain a semantic session/QA classification,
and a custom acknowledgement discarded a failed provider attempt. Earlier
coverage verified payload exclusion and one-shot provider independence, which
missed durable secondary failure and production/QA misclassification.

The existing event owner now retains independent custom/provider acknowledgements
and bounded provider backoff in its current outbox. Stable event and companion
UUIDs survive retries; custom-acknowledged events are not reposted to the custom
endpoint, and provider backlog cannot block new custom admission. Consent epoch
changes discard pending provider observations rather than replay them after a new
choice. First-launch provider mirrors follow a new canonical acknowledgement and
retain retry context without reposting first launch. No existing custom names,
credential owner or endpoint were replaced.

Representative checks cover provider false/exception, acknowledgement/restart,
backoff, revocation, capacity, immutable session context, QA-only properties,
real dead/live/unreadable process markers, closed screen/exception categories,
hook chaining and restored ownership. Actual prior-source negative controls fail
at session/QA projection and provider-loss assertions; successor controls pass.
Qt consent and existing processing producers are checked separately. Native visual
replay is not inferred from web SDK support; Qt's alternative is a content-free
semantic timeline. Source and mock transport checks do not prove production
provider ingestion, native consent rendering, physical Intel behavior or adoption.

### Explicit browser handoff and asynchronous acknowledgement identity

The comprehensive analytics pass exposed an adapter gap: the canonical first-party claim owner worked in isolation, while Qt intentionally disabled automatic browser opening and exposed no explicit alternative. A successful browser-only claim therefore did not establish app-local completion. Preserve the startup no-browser policy; expose an explicit consent-gated action, prepare off-thread, dispatch only on the GUI owner and poll the canonical status. Never backfill flags to make acceptance pass.

Existing attribution tests covered a synchronous opener and a happy claim response, missing permission withdrawal during dispatch, replacement capabilities during acknowledgement, and the Qt user-action boundary. Both independent owner races fail on the predecessor. Token-conditioned atomic transitions now preserve a newer capability; withdrawn/replaced consent epochs and closed/cancelled work suppress deferred dispatch and acknowledgement. Representative coverage spans the shared owner, migrated/new profiles, worker-to-GUI scheduling, real QML button activation/scroll reach, failed browser dispatch, permission regrant and closed callbacks. The analogous website guard must be acquired before awaiting initialization; its retained controller regression demonstrated duplicate admission before correction. This is bounded owner-boundary evidence, not proof of every interleaving, real browser/OS success or a new frozen candidate.

### Diagnostic phase must precede a fallible prerequisite

The Windows upgrade runner reused Updated app error wording while measuring its published baseline, and saved baseline/candidate hashes only after success. A retained real baseline-window failure was consequently easy to misattribute to the candidate. Record phase and artifact provenance before each prerequisite; label baseline versus updated visibility while preserving the same timeout, PID and path checks. Injected-clock PowerShell coverage retains delayed success, wrong-target refusal and invisible timeout for both labels. Better diagnostics do not establish a startup cause or convert the failed native gate into a pass.

### Durable completion is independent of permission to perform new work

Actual cold-launch acceptance found a confirmed installation displayed as unlinked when analytics was denied. Same-process claim tests passed because completion had already populated the presentation; denied cold initialization never loaded that durable fact, and the refresh helper checked permission before confirmation. Read local completion when constructing presentation, then separately gate issuing, browser dispatch, polling and delivery. A saved completion label cannot grant or imply current consent. Six representative cases cross confirmed/pending/absent history with allowed/denied permission, reconstruct twice, assert unchanged installation bytes and forbid denied browser dispatch; five fail on the predecessor. Existing capability/withdrawal tests retain their network and acknowledgement guards. This lesson applies to persisted operation outcomes versus current action eligibility; it does not authorize historical-state backfill or replace actual successor cold-launch UI verification.

### Permission ownership must match the measured operation

The user's later October15 clarification explicitly supersedes the earlier no-startup-browser rule and app-consent requirement for browser attribution. Browser permission/referral eligibility belong to the website; app usage permission belongs to event/first-launch collection. Do not reuse an event opt-out as a browser-handshake gate, or let a successful browser claim enable usage. The revised cold matrix still checks durable facts and unchanged usage choice; its former denied-dispatch assertion is replaced by independent operational-policy/cancellation/once-only tests. Four actual automatic-opening cases fail before restoration. Representative coverage includes usage Off/On with claimed/pending browser outcomes, GUI-thread dispatch, no usage/provider enrollment, persistent one-attempt admission across reconstructed sessions, migrated histories, failed dispatch, global build-policy disablement, close cancellation and replaced capabilities. The website must separately prove refusal/no-ref produces no attribution, with shared campaign labels treated as nonunique context. Source tests alone cannot prove that deployed contract or genuine automatic browser completion.


## Build intermediates need an invocation lifetime — 2026-10-15

A single Git checkout does not limit retained binary outputs. PyInstaller --clean clears only its selected cache; unique per-candidate roots accumulated transformed binaries alongside sealed packages. The maintained macOS recipe now gives PyInstaller an invocation-private temporary cache and retires only that newly created cache on normal success/failure. Real child-process checks preserve caller caches and output receipts while observing cache disappearance. Work diagnostics, signed rollback packages and historical evidence remain separate protected retention classes; existing paths require their own approved retirement. SIGKILL/host loss can still orphan temporary state, so this does not imply sweeping old temp/shared directories or a universal bounded-disk guarantee.

### Native bridge startup invariants — 2026-10-17

A harmless-looking preference getter can import an entire native bridge while
QML is constructing its object tree. Test that preference reads and native file
operations use only the required typed public functions, preserve bool/pointer
and out-parameter ABIs, and do not introduce Python native callbacks or dynamic
AppKit/Foundation imports. Source/offscreen tests and ad-hoc binaries cannot
establish compatibility with an exact hardened signed architecture. Preserve
signed-runtime failures and obtain phase evidence before changing signing
permissions. The signed Intel incident sampled PyObjC struct registration in
system libffi closure allocation; previous mocked preference tests exercised the
reported value but never the import/closure boundary. Representative coverage
now includes both preference values, unavailable native services, native Trash
Unicode/result/error paths, and prior-owner import negative controls. Actual
signed Intel startup and full native-window behavior remain separate gates.

Installer verification is still UI work if called from the application-launch
callback, even when the eventual copy/replace transaction is safe. Show a truthful
checking state before dispatching expensive signature/hash/copy work onto a
serial worker; keep AppKit queries and completions on main. During confirmed
mutation, ordinary Quit/close must not interrupt the protected transaction.
The installer core harness now independently checks nonblocking admission,
worker thread, serial ordering and main completion. A temporary synchronous
scheduler mutation fails its actual async assertion with a bounded wait;
transaction-only tests previously missed this event-loop class. Actual visible
progress, responsiveness and signed-install interactions remain native gates.

The installer routine path must select the fixed system Applications destination
before asking for Install/Replace consent. A destination picker is an explicit
exception after a read-only unsafe/unwritable destination refusal, never a routine
setup step or an environment-controlled bypass. Exercise the actual delegate
routing method before its UI boundary as well as fresh, verified-existing,
foreign/newer, linked and unwritable destination admission. Pure transaction
checks cannot detect an unnecessary picker inserted before confirmation. Native
signed confirmation/default-path installation remains independent evidence.

Recovery guidance must combine a broad failure category with its approved
resource-specific diagnostic subtype. A missing cookie database is not repaired
by changing an output folder, even when the actual exception is FileNotFoundError.
The previous category-action matrix and cookie-diagnostic tests checked these
owners separately and missed their presentation precedence. Representative
coverage now pairs classification with visible/technical next steps for direct,
cause/context and provider-exc_info wrappers, retaining generic missing-file
guidance and stronger disk-full evidence. Use existing access-source controls;
do not infer expiration or ask for broader permissions from a missing database.

Native window chrome must be qualified during transitions and system-chrome
reveal, as well as at settled toolkit states. Qt's fullscreen visibility signal
arrives after AppKit begins its animation; an end-state-only toolbar assertion
cannot establish that the header stayed visible or that standard controls kept
their alignment. The retained fullscreen-transition-20261017 experiments expose
that gap: color-only and both toolbar-restoration timing policies failed distinct
visible outcomes. A toolbar-free public-button layout is the bounded causal
successor, with signed ARM/Intel entry/reveal/exit pixels still required.

Native frame changes are a transaction over exact current receivers. Validate all
three current standard buttons, their owning window, immediate parent coordinate
systems and complete finite target rectangles before writing any frame. Preserve
system spacing; never traverse undocumented ancestors or transplant a stale frame
snapshot onto a replacement button or parent. Refused transitional geometry must
remain inert and recover from the next current layout, without a pending toolbar
attachment phase. Compiled geometry/lifetime tests and Python loader/cleanup
tests complement actual native captures; neither substitutes for them. Package
the helper at one fixed path with versioned typed ABI, bound source/compiler
provenance and per-architecture closure/signature checks. Do not compile on
startup or fall back to native executable Python callbacks.

Native support geometry varies across OS versions. The fixed 32pt test parent
and ARM constructor missed Intel's actual 28pt parent with 16pt controls. If
current targets need additional support, a public immediate-parent adjustment
must preserve every immediate child's window rectangle before aligning buttons;
native autoresizing can move siblings differently, including zero-sized views.
Bind that transaction to exact receiver generations. Its inverse must preserve
the current resized width and top, rather than restore constructor dimensions.
Partial setters, temporary foreign receivers, replacement and residual bounds
need independent refusal/recovery cases. A hidden geometry pass establishes
neither OS hit routing nor visible fullscreen behavior; retain those gates.

Window ownership is not geometry ownership during a native transition. AppKit
may still return the same standard buttons while taking over fullscreen rollover
chrome. Relinquish only the exact owned windowed frames/support before takeover,
without restoring a toolbar or changing appearance. Suppress windowed alignment
through the pre-mask transition and actual fullscreen; rebaseline only at a
confirmed windowed completion. No completion signal means native baseline stays
deferred, not a timer-based claim of recovery. The prior geometry/generation
cases missed this phase boundary. Compiled cases now cover pre-mask reentrancy,
same-receiver fullscreen, cancellation, replacement, rollback and lifetime;
actual menu-revealed full traffic-light pixels and hidden-again captures on each
architecture remain a separate acceptance requirement.


Verification receipts must persist each independently achieved boundary before
ancillary diagnostics. An optional artwork comparison must not erase an already
observed payload/signature result or silently become a native visual oracle. Bind
each boundary to actual input hashes, scope and time; retain failed observers and
false comparisons. Unchanged renderer source does not imply identical generated
raster bytes: record measured differences and distinguish decoded asset review
from actual Finder pixels. If a diagnostic imposed a stronger condition than the
requested contract, document that distinction explicitly while preserving its
failure; never relax the required payload, trust or declared visual criteria.

## Early metadata and alternate-control parity — 2026-10-18

A valid offline saved-media policy must not accidentally govern active-work artwork. Test the actual metadata-event → admitted runtime owner → bounded async fetch/cache → model-notification path before terminal persistence, and independently decode a changed source. Negative/pending cache ownership must include the relevant source generation: new metadata invalidates a previous miss, old completion cannot retire or publish over the new request, and close refuses late publication. Retain bounded failure cooldown and independent warm-cache/offline checks. The early-run fix adds these invariants without relaxing Library's local-only policy.

Alternate preference views must expose format-independent choices through the same durable owner and retain active-job input snapshots. Enumerating only some quick-form controls missed Ignore playlists. Cover output formats, compact geometry, actual value-changing clicks, both directions between views, durable saves, and reachability of the canonical complete form. Do not duplicate general Settings owners or silently reverse a user's retained quick-form layout instruction.

Native embedded surfaces must keep a single logical UI owner and fixed body layout across native reveal phases. Observe exact owned view/window geometry and positive visibility states; unavailable metadata is not proof hidden. Retire Qt notification delivery and embedded platform children before closing borrowed native descriptors/containers; failed teardown must retain ownership for guarded closure. Headless foreign-surface tests and compiled NSApp-nil fixtures establish source contracts, never live Cocoa allocation or fullscreen pixel acceptance.

HTTPS helpers for optional artwork must use the maintained bundled-and-platform trust context, with certificate and hostname verification enabled, rather than a second implicit system-only opener. Optional sidecar failures remain durable warnings associated by stable run identity, never title-based deduplication or a fabricated media failure. Completion/queue-advance/late-event checks must preserve the next active owner and independently verified saved output.

Grouped presentation sorts must explicitly retain canonical within-group order. Do not assume the deployed Qt JavaScript engine implements stable Array.sort when a comparator returns zero; decorate with the original model ordinal and use it as a final tie-break. Preserve the correct history/Library/Watch owners and group priorities. Cover three/six-record tie sets, repeated projection refresh, stable selection identities and mixed status groups; two tied records can conceal the defect.

Hover admission and retention must use the current exact pointer geometry and current drag state, not cached containsMouse. Resize/capture/dismissal invalidate queued admission generations and the held visual face. Permit a new real pointer motion to re-admit legitimate hover; do not make width changes or release-only events manufacture hover. Keep observers scoped/coalesced and preserve menu-seam traversal and actual cancellation actions.

### Format-dependent popup layout and rendered presence — 2026-10-18

A control's QObject existence, effective visibility and positive mapped bounds do
not by themselves prove that the composed window paints that control. The Options
column correction exposed this boundary: a live access group moved between two
clipped scroll-content owners had valid metadata yet absent control pixels. Keep
one control definition and compose it inside the active static owner instead of
moving a live group across clipped content trees. This is a bounded ownership
finding, not a claim of a general Qt rendering defect.

For format-responsive forms, test the actual trigger and transitions in both
directions at normal and compact sizes. Check format-appropriate controls,
per-column reachability, uniqueness, representative left/right control paint in
the full window, durable preference effects and active-job immutability. A default
MP4 column test plus audio toggle tests cannot establish audio column policy or
live layout restoration. Preserve explicitly changed product expectations
separately from failures of the prior supported contract. These headless checks do
not qualify native header compositing or motion; those require actual current
geometry and timestamped frames after a coordinated GUI release.

### Interrupted resources are not the active download slot — 2026-10-21

An unfinished journal must never be replaced to admit a new download. Detach its
resource ownership durably before inspecting children, and distinguish the one
admitted execution from preserved jobs needing recovery. Persist attempt admission
before the first OS inspection: a crash or permission denial must leave an explicit
Retry item, not restart an automatic attempt on every app launch. A waiting user's
submission is durable queue intent, including across an interrupted recovery.

Process callbacks belong to the execution that registered them, not the current
global observer or a reused logical run ID. Bind callbacks to an execution token;
retain the registration-time exit observer. A matching PID/command alone cannot
authorize orphan termination: require the recorded creation time, preserve denied
or legacy unknown identities, and use the process-bound PID-reuse guard. Terminal
and dismiss paths must preserve unresolved child/staging records too. Allow new
jobs in the original output/channel, while rejecting destinations inside protected
staging pools. Cancel stops recovery without silently deleting partial files.

Previous coverage exercised immediate cleanup, normal sequential admission and
late worker events, but did not combine a blocked OS inspection, durable queued
submission, cold restart and retained resource identity. The new real-thread
runtime tests, cold-store tests, prior-source callback/PID-reuse controls, actual
owned orphan process test and offscreen Run Deck controls cover representative
boundaries. Saved current-item metadata must not inherit a previous video's image;
retain available collection context and explicitly label missing metadata. These
checks do not reproduce the original Windows host denial, certify every race, or
substitute for exact Windows package/native acceptance. Journal schema 2 protects
against older writers silently dropping retained ownership; backend admission of
its closed diagnostic value must be coordinated separately before telemetry QA.

## Selection, input and window ownership — 2026-10-21

Latched selection and transient pointer press may intentionally share a material,
while keyboard focus remains an independent visible/accessibility state. Shared
controls therefore opt in to selected pressed faces; Archive and top navigation
share the existing selection token/Canvas rather than separate theme accents.
Earlier header tests explicitly required flat selected faces; that design was
superseded. Replacement checks retain unselected rest/hover/press, selected
release, focus ring/Return/accessible selection and actual six-theme icon pixels.

Window shortcuts require both platform and window ownership. Existing native
menu/escape tests never dispatched Windows F11, which was absent. New actual Qt
cycles cover normal/maximized restore geometry, text focus, modal Escape priority
and a second focused presentation window. Windows offscreen key dispatch passes;
physical taskbar/frame/painting and native media presentation remain separate.

## Failure settlement must release only proven ownership — 2026-10-21

The independent failure audit exposed recovery output resolution outside typed
inspection catches and two Thread.start boundaries after durable/busy admission.
Earlier child-denial and clean terminal tests missed those pre-worker/outer-path
exceptions. Inspection failure is local to its durable recovery item; failure to
save/release that result remains a global safety block. Unstarted workers can
retire only after durable terminal settlement; unknown/live workers retain owners.
A cleanup exception must still release its own provider reservation while keeping
partial files and the original failure. Optional updater dispatch failure cannot
invalidate a verified payload. Prior-failing regressions plus real journal-write
failure counterexamples cover these four owners, explicit retry, queued intent,
preview admission and terminal Done/Partial/Stopped distinctions. They are bounded
fault injection, not exhaustive interleavings or original Windows-host proof.

## Durable document and annotation identity — 2026-10-21

Failure before entering a writer cannot model failure after destination truncation.
Independent ENOSPC fixtures proved notes and accepted queue bytes could be lost.
Private document commits now preserve old data until a complete private stage is
flushed and atomically replaced, with destination identity checks. Tests inject
partial/short write, flush/fsync/replace and postcommit directory-sync failure;
append semantics, private modes, foreign replacement and redirects are distinct.
Power loss, concurrent-process transaction isolation and Windows directory
persistence remain unqualified; complete postcommit data is not rolled back.

A successful replacement run must carry durable annotation lineage past the live
projection. Shared note ownership is a reference, not a card's exclusive data.
Prior tests covered live fallback and individual removals but missed publication
without provider-carried lineage and playlist siblings sharing a run owner.
New durable/restart and explicit-new-edit cases, plus saved/live/queued/recovery
reference checks, preserve identity without copying user text into media metadata.

Same-size/mtime media is not necessarily the same file. Probe-to-publication
checks now include device/inode and change time, with an internal transient token
checked before save. Atomic replacement fixtures fail before and pass after;
this is a bounded identity guard, not an exclusive lease on external media.

## Retirement is an effect boundary — 2026-10-21

Evidence taken before source retirement/journal writes is stale for a later
irreversible unlink. A Move must revalidate the destination after that boundary
and retain protected source bytes on uncertainty. Prior earlier-mutation tests
missed replacement/removal at source_retired; new before/after cases include
closed UI-owner publication. External-writer TOCTOU remains a documented limit.

Popen can return after shutdown snapshots the registry. Registration must precede
stale-result rejection so unsuccessful reaping cannot abandon a live owned child.
Previous tests covered successful late termination only. New denied-termination
cases retain registration and demonstrate later cleanup retries; real local
Python-child counterexamples confirm successful reaping, without native media.

## Bounded join does not establish shutdown — 2026-10-21

A cancellation flag cannot interrupt a blocked filesystem syscall. Returning from
a bounded join while a non-daemon worker lives is pending shutdown, not completion.
Normal window/menu/application Quit must retain the visible pending-close owner,
request cancellation and explain the stalled drive/network boundary. Only actual
worker exit releases close; even result-less exit must notify the existing pump.
Prior close-at-publication tests released the fixture I/O and missed indefinite
read. New real blocked-pipe + Qt tests cover both Quit routes/result-presence,
and bounded-close False retains ownership. No daemonization, forced thread abort,
new polling subsystem or universal claim about OS force-quit/power loss.

### Oct21 review: minimum allocations and state-stable text metrics

A fixed painted control can extend below its parent layout when the dashboard
compresses; testing the control's own116px height alone misses cross-owner overlap.
The activity dial now reserves its implicit height through its layout chain,
RunDeck allocates12px above its heading, and minimum dashboard content is584logical
pixels plus its owned Windows frame (616Windowsnormal,584Mac/fullscreen). Tests compare actual scene bounds/dial-to-heading gap and deck bottom,
including active controls and minimum native-allowed dimensions. Offscreen direct
resize can bypass native minimums, so fixture requests are clamped to the declared
minimum while the no-overflow assertion stays unchanged. Native Windows DPI still
requires review; scale-factor tests are not that proof.

Top navigation uses a fixed Normal label weight and explicit themeaccent text
while retaining the existing invariant selectionviolet SceneIcon. Shared-button
defaults remain for other owners. Tests compare font/implicitwidth/position/button
width across idle, hover, held and selected across six themes. Existing selected
material tests only compared the painted face and missed label metric changes.
New controls inherit shared behavior; no new fontweight transition or duplicated
color palette is introduced. User screenshots and negative controls retained.

### A retry must retire the attempt it replaces — 2026-11-04

Found by the unattended pre-release journey (`runners/release_journey.py`), not by
the existing suites: kill the app mid-download, relaunch, press Resume, let it
finish, quit and reopen. The original attempt was still listed as Paused with a
Resume button, and its partial files stayed in `Downloads/.vfstage` for good.
Startup recovery deliberately keeps a killed attempt's partial files, and
supersession deliberately skips records that hold files, so nothing ever retired
that record: every Resume starts a fresh staging folder, so the kept files had no
user, and dismissal refused the card because it held files.

Rule: when a retry or resume is accepted, the replaced attempt's lineage moves
to the successor. A settled record (recovery `ready`, no process records) is
hidden and linked with `superseded_by`; its files are released through the safe
staging owner once the successor's lineage ends (finished, removed, or found
finished at startup). Unsettled records keep today's behavior.

Why earlier coverage missed it: recovery tests stopped at "the interrupted run
is offered and a new download isn't blocked". None followed the resumed run to
completion and then looked at the run list and the output folder after a
restart. `tests/test_resumed_run_lineage.py` covers the lineage end to end, and
the journey's reopen step now fails on any stale Paused item or leftover staging.

### Tests that share process-wide state must reset it — 2026-11-04

The first CI run of the consolidated work failed in ways no local run showed.
Each failure came from one test's leftovers deciding another test's outcome:
- Six modules borrowed Qt scene fixtures without a `test_qt_` name, so they ran
  in the backend process, where Qt aborts on a display-less Ubuntu runner. The
  partition guard now treats any module importing a Qt test module as Qt.
- A download installs a process-wide child-process observer. A test that
  starts a run without finishing it left the observer behind, and later fake
  processes failed against it. Moving those six modules changed the order and
  exposed it. Both conftest files now reset the observer around every test.
- Animation tests used fixed waits tuned to local frame timing. They now poll
  for each state and judge movement against animation progress.

Rule: a test that touches process-wide state (Qt application, cursor, child
observer) resets it, and a fixture-borrowing module runs where its fixtures can.
Local passes in one order don't show these; the CI partitions and slow runners do.

### Tests must not reach the real user's profile — 2026-11-04

Running the Qt component tests directly on the Windows test PC (to see why they
failed on CI) overwrote that account's real VODForge `download-history.json`
with a test fixture and added seven test records to its `active-run.json`.
Tests isolate the app by setting `HOME`, but on Windows the data folder follows
`LOCALAPPDATA` and `Path.home()` follows `USERPROFILE`. On CI the same gap gave
every test in a run one shared data folder, so tests saw each other's records
and failed. The PC was restored from a Windows shadow copy (nothing real was
lost: its history already held only an Oct 22 test fixture, the same leak).

A second order dependency hid behind it: Qt picks its display platform when the
first test creates the application, so a test's own `QT_QPA_PLATFORM=offscreen`
counts only if it runs first. Later tests ran in real desktop windows.

Fixes: both conftest files give every Windows test throwaway `USERPROFILE`,
`LOCALAPPDATA` and `APPDATA` folders, and `tests/conftest.py` pins the offscreen
platform for the run (native opt-in runs choose their own).

Rule: run tests on a machine someone uses only with the profile isolated, and
check the real profile is byte-for-byte unchanged afterwards (the Windows
diagnosis script now does). A test that sets only `HOME` is isolated on macOS
and Linux, not Windows.
