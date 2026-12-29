# Welcome, feedback, and ratings

## First run and announcements

After the analytics choice settles, a new profile sees **Welcome to VODForge**
once. **Get started** focuses the link field in Forge. **Take the tour** opens
six short lessons in the same window. **Done** at the end of this first-run
tour also focuses the link field. Existing profiles keep their onboarding state.

Open **Settings → Help → Welcome tour** to replay the lessons. They cover
saving a video, audio formats, playlist review, YouTube access, collections
and the mini player. Replay starts on the first page and leaves the current
tab, download preferences and pending release announcement alone.

Both the welcome tour and **What's new** play silent recordings bundled
with the app. They use fictional media and require no account, download or
browser access. Windows and macOS show their own controls. Each clip loops
until you choose another page with Back, Next, the page dots or the arrow
keys. Escape closes the dialog. Switching to another app pauses playback.
Reduced motion shows a still of the key action. See the
[recording and verification guide](../engineering-quality/WELCOME_TOUR.md).

A release can select one announcement in `yt_downloader/whats_new.py`.
The 0.4.0 showcase uses `whats-new`. Its second lesson shows how to open a
saved playlist in Library, find new videos and choose which to download.
Users can revisit it from **Settings → Help → What’s new**. Existing users
see it automatically once per `SHOWCASE_ID`. Showing the first-run welcome
marks that release as seen.
Replacing a recording does not reopen a dismissed announcement. The
`did-you-know` mode offers a tip with **Try it** to open Settings.
The `none` mode omits release announcements.

## When automatic prompts appear

`Bridge.checkEditorial` waits for consent to settle and for the app to be
idle. It opens at most one prompt at a time. A pending failure report
takes priority, followed by welcome, rating, a release announcement and
any applicable notice. Editing a link, using a menu, playing a video or
running a download defers the usual welcome and announcement prompts.

## Entry points

- Open **Help** in Settings for Support, Write a review, What's new (in
  `whats-new` mode), Welcome tour, Request my data and Request data deletion.
- The menu bar Help menu includes Welcome Tour, What's New (enabled in
  `whats-new` mode), Contact Support… and Privacy Details.

## Support (feedback)

- After a download fails, VODForge offers **Report…** and **Dismiss** once per
  session when the app is idle. A partial playlist or batch qualifies when at
  least one video failed. Skips, cancellations, optional sidecar failures and
  errors with their own recovery prompt do not trigger this invitation.
  **Report…** opens an editable download-problem message for that run.
  Support remains available from Help with either analytics setting.
- A reason (Download problem, Playback problem, Interface problem, Suggestion,
  Other), a message of up to 2,000 characters, and an optional reply email. It
  does not enable analytics.
- **Include recent diagnostics** is unchecked by default and is enabled only when
  a recent failed run left failure context; otherwise the form says no recent
  diagnostics are available. **Review diagnostics** shows the app and engine
  versions, export mode,
  quality and classified failure details before sending. Process output and
  activity text stay on the device.
- The YouTube source link and the output folder have their own unchecked
  options, shown only when that context exists. The folder is attached only if
  diagnostics are also included. The review view and the sent payload use the
  same attachment projection and include only the selected options.
- A YouTube link is not evidence that a video is public; private or unlisted
  links can identify content. Cookies, credentials, whole logs, local media and
  arbitrary source URLs are never attached.

## Public reviews

- A review request opens once, after three distinct successfully completed
  download operations. A playlist counts once; partial, failed and stopped runs
  do not count. Reviews are always available from **Write a review**.
- One to five stars, an optional comment of up to 1,000 characters, and an
  optional display name of up to 80 characters. A blank name is sent as
  Anonymous.
- The form states that the rating, comment and display name may appear on the
  VODForge website, and the action is **Submit public review**. Submitting
  records publication permission; there is no preselected checkbox. Server-side
  moderation still gates publication. Support messages stay private.

## Privacy requests

**Request my data** and **Request data deletion** use the existing telemetry
credential (they never enroll one) to issue a request, then open the browser to
confirm it. Opening the page deletes nothing, and issuing a request is not proof
of erasure. If privacy requests are unavailable, the privacy page opens directly.
**Privacy Details** opens the privacy page. Both requests work regardless of the
analytics switch.

## Ownership

| Concern | Owner |
| --- | --- |
| Welcome and rating eligibility, the three-operation milestone | `EngagementState` (`yt_downloader/engagement_state.py`), stored in installation state |
| First-run layout and focus | `EditorialPopup.qml` |
| Tour and announcement rendering | `ReleaseShowcase.qml` and `RecordedFeaturePreview.qml` |
| Prompt order and gating | `Bridge.checkEditorial` (`yt_downloader/qt_quick/main.py`) |
| Support and review form, consent controls | Support popup in `yt_downloader/qt_quick/Main.qml` |
| Form session, request IDs, background send | `QtSupportSession` (`yt_downloader/qt_quick/support.py`) |
| Payload validation and limits | `yt_downloader/support_payload.py` |
| Failure context and redaction | `yt_downloader/support_diagnostics.py` |
| Delivery | `SupportTransport` (`yt_downloader/support_transport.py`) |

## Delivery

`SupportTransport` sends only on an explicit submit, using a separate private
support credential, not telemetry enrollment. The server accepts only a closed,
bounded schema, with independent credential ownership, revocation, edge limits,
atomic daily budgets and exact idempotency receipts. A failed send keeps the
text; resubmitting the same payload reuses its request ID, and a changed payload
gets a new one. There is no background upload and no durable queue: closing the
app during an uncertain send can lose the unsent form.

When the server requires human verification, submitting opens the trusted
VODForge browser check. After completing it, return to the preserved form and
submit again. The browser receives a short-lived one-use challenge, never the
report or credential. Verification alone is not a delivery receipt.

Before enabling submissions, configure the receiver's validation rules, storage,
moderation and retention. The receiver must reject a submission if the policy
or required schema is missing. A fork should direct support requests and
verification to its own service. See [service configuration](forking.md#give-your-build-its-own-identity).

## Tests

- `tests/test_engagement.py`: first-run eligibility, the three-operation
  milestone, diagnostics redaction and the public-link rule.
- `tests/test_support_payload.py`: consent options, payload validation and the `QtSupportSession` request identity.
- `tests/test_support_transport.py`: delivery, credentials, verification and
  retries.
- `tests/test_whats_new.py` and `tests/test_qt_whats_new.py`: showcase catalog
  and editorial prompts.
- `tests/test_qt_scene_port.py`, `tests/test_qt_interaction_invariants.py` and
  `tests/test_qt_popup_toggle_order.py`: the support popup and Help entry points
  in the Qt scene.

Test the receiver with a duplicate request, concurrent claims on the same
credential, a revoked credential and an exhausted quota. Verify both the
response and the number of records written. Check consent and delivery on
the signed macOS and Windows builds separately.
