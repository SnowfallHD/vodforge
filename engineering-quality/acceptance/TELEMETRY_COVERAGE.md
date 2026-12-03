# Desktop telemetry acceptance

Use this inventory to decide what to exercise on a particular signed desktop candidate. Record the platform, source revision, consent state, native outcome and isolated preview readback in its release receipt. The [telemetry release gate](../TELEMETRY_RELEASE_GATE.md) defines the signed evidence and the [desktop telemetry contract](../../docs/telemetry-features.md) defines the accepted fields.

| Journey | Question to answer |
| --- | --- |
| Startup/bootstrap/first paint | Did initialization finish and where did admission or readiness stop? |
| Consent/settings/migrations | Did the chosen setting persist and was collection authorized throughout? |
| Automatic/manual update | When was checking dispatched and was provider/offline/verification/handoff responsible? |
| Download recovery | Which typed stage/cause blocks start and did safe recovery preserve ownership/history? |
| Forge URL admission/preview | Was input admitted, rejected or abandoned and did preview become ready? |
| Local MP3-to-video | Did selection/validation/conversion/commit succeed and are failed steps distinguishable? |
| Presets/output choices | Are available choices understood and honored by actual output? |
| Queue/batch/playlist | What entered, waited, advanced or was removed and which item failed? |
| Download/retry/skip/cancel | Does each attempt resolve correctly and do retries preserve ancestry? |
| Export/validation/reuse | Was output independently validated and committed or safely reused? |
| Library discovery/search/filter | Did intent reveal matching content or a recoverable empty/no-op state? |
| Channels/playlists/collections | Do sparse and dense collections remain useful and navigable? |
| Notes/tags/descriptions | Did a meaningful edit commit without collecting its content? |
| Source/output details | Can users find relevant summaries and disclose needed detail? |
| Storage/volumes/import | Is unavailable storage distinguishable from invalid input or write failure? |
| Move/delete/relink/missing media | Were requested effects committed, refused or cancelled with safe recovery? |
| Watch home/hero/rails | Can users discover and start saved content and where do journeys stop? |
| Player readiness/playback/replay | Was provider readiness followed by advancing playback and truthful outcome? |
| Seek/volume/captions/chapters/preview | Was current intent applied and did replacement retire stale callbacks? |
| Fullscreen/floating/return | Did surface ownership transfer and return without losing controls? |
| Cast capability | Verify whether supported and exclude with evidence if absent rather than inventing events |
| Navigation/popups/Back | Did destination/context remain clear and are dead ends and no-ops observable? |
| Keyboard/focus/disclosure | Are controls reachable and labels comprehensible without hover? |
| Scroll/resize/render/artwork | Separate input receipt, callback cost, render completion and presented pixels |
| Persistence/history/annotations | Were writes atomic and durable and could an error poison future operations? |
| Workers/process ownership | Were requests scoped correctly and did cancellation and teardown prevent late effects? |
| Shutdown/restart | Were unfinished operations preserved and late observations retired safely? |
| Telemetry outbox/credentials/transport | Was an event queued, retried, rejected or delivered and can loss be bounded? |

## Evidence and privacy

Exercise each reachable operation through the application. Use the operation ID, attempt ID, bounded failure category and recorded build revision to relate the UI result to the stored event. For a retry, preserve its link to the original attempt. For counters, document the eligible population, repeated actions and consent gaps.

Run failures with analytics enabled and disabled. Include cancellation, closure before work completes, repeated callbacks, network loss and withdrawal before queued delivery. Inspect the isolated preview after the test to confirm the recorded IDs and the absence of optional data for refused or withdrawn consent. Keep URLs, paths, titles, entered text and screenshots out of these events.

An accepted field or action can still occur in an older release's outbox. Use candidate-bound source and a signed observation of the current control before replacing an obsolete action requirement. Record what the evidence covers in the candidate receipt.
