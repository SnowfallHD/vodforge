# Current VODForge design

The Qt Quick app shares its screens across Windows and macOS. The
[UI component contract](ui-components.md) defines the design rules for new
features. [Architecture](architecture.md) identifies the code that owns each view.

## Workspaces and navigation

| Place | What belongs here | Primary actions |
| --- | --- | --- |
| Forge | Composer, current/selected run, full friendly activity or technical log, output facts, Run Deck | Download/Queue (Resume for a paused run), Options, Create video, run actions |
| Library | Saved video/audio, channels, playlists, collections, search and item details | Open item, organize, play, inspect files |
| Watch | Continue watching and saved-media discovery | Resume/Play, See All for a nonempty section |
| Activity | Recorded technical activity | Search, jump to results, copy where offered |
| My Files | Physical folders and files at their real location | Browse, Back, Open this folder, select file |
| All media | Saved media independent of directory hierarchy | Select item, open details, play |
| Issues & Recovery | Interrupted attempts without an export (including Paused and Partial runs) and missing saved media | Locate, recover, Resume, Retry |

Top navigation returns to its main screen. Back follows the recorded route that
opened details or the player. My Files Back returns through folder navigation.
Long breadcrumbs remain one line, with hidden ancestors in the shared popup.
On macOS the header is built from native AppKit toolbar items.
Opening a folder replaces its listing; neighboring pane widths remain stable.
Catalogs scroll vertically without unused Previous/Next controls.

## Composition

Forge starts with a link, output defaults and a route for local files. Clipboard
access and source preview require explicit actions. A completed save foregrounds
the file, destination and playback. Show the recorded stages in the log and
output facts on demand. Playlist scope is visible beside the link. Keep unknown
positions in the review and exclude them from submission.

Run cards retain identity, artwork and open menus while progress changes.
Hovering over the exposed **All items** count or pressing an arrow key on
it opens the recent runs list. Activating the count opens Library. The
floating player blocks hover on the part of the count it covers.
On a subtitle refusal, **Retry** shows the choices available for that video.
Use the saved language and keep retry choices separate from the next download.

Watch also retains its featured item and rails during playback, while its progress
label and Resume/Play state follow the current saved playback position, including
replay and backwards seeks. Progress updates must not rebuild the browse page.

The folder inspector uses a large recognizable folder emblem without a frame,
centered with the folder label below. Selected media and thumbnails use artwork;
metadata uses a file emblem inside the recessed preview well. Open this folder
lives in the right inspector. A missing-media route opens the specific issue in
Issues & Recovery rather than duplicating recovery controls in My Files.

Retry offers a choice: **Same settings** retries with the run's saved
configuration; **Change settings** opens the run in Issues & Recovery with its
retry settings. A Paused run, interrupted when VODForge closed, offers **Resume**,
which continues the remaining URLs.
In recovery, group identity/status, source, retry settings and actions. Reuse Forge's
output choices and Custom component. Expanded choices stay directly under their
trigger. Retry remains in recovery with live preparing/downloading/conversion
state and clears only on success. Removing queued work is removal, not a stop.
Library opens with recent files and collections. Its sidebar owns category
navigation. **Find new videos** in a saved playlist compares a fresh listing
with Library records for the same provider, playlist and video. Only the first
occurrence of each new video starts selected. It checks saved paths in Library order,
newest first. The first copy matching its export size and SHA-256 supplies the
file for every occurrence of that video in the report and M3U8. **New & missing**
suggests the first occurrence of a new video or one whose saved paths are all
missing. Download settings govern new transfers and resume eligibility.

A channel appears once in Library and Watch. Older exports saved a channel name
without an ID. Another copy of the same video settles their channel. Otherwise the
name must match exactly one identified channel in the Library. When identified
channels share a name, the unresolved older copies stay separate. A channel page
leads with the named playlists saved entirely from that channel, then all its media.

**Find new videos & playlists** checks a saved YouTube channel on demand.
The channel ID identifies the uploads playlist and the channel’s Playlists
tab. A legacy title can supply a matching YouTube video ID for an explicit
owner lookup. A shared display name alone cannot identify a remote channel.
Uploads match saved YouTube video IDs across playlists. Playlists match saved
playlist IDs. Neither match asserts file health or a publication date.
Both lists load in batches of 100. Only confirmed positions enter the normal
selection and queue path. Returning from a playlist preserves the loaded
channel results and selections.

**Check files** works locally and reports each copy separately. A first
measurement or a match against a remembered checksum cannot establish an
export checksum. File reports are disposable views of history.

Watch gives the first local video room for its artwork. Empty rails stay hidden.
A new profile offers a direct route to Forge and local import. Text caption search
belongs to the player. Closing a video retires its transcript and pending searches.

## Controls and overlays

Use the shared owners in the [catalog](ui-components.md), including StoneButton,
StoneCheckBox, StonePopup, AnchoredPopup, InlineSelector and SceneIcon. Boolean
consent is a plain checkbox and label, never a checkbox on a raised button.
Actions use verb labels. Dropdown choices must open a real list, not cycle values.
Persistent inline choices expand beneath their trigger and collapse on a repeat
activation. Floating menus have one shared outer shadow, content-fitting height,
and captured trigger intent: a repeat click closes without immediate reopening.
The analytics prompt preserves its four violet emblems and single-line privacy
summaries in a shared responsive grid, with content-fitting height and visible
privacy and consent actions. Informational summaries are passive, not controls.

Support separates reply consent from optional deeper diagnostics. Diagnostics
remain explicit and default off; unavailable diagnostics explain their disabled
state. Input focus stays with an active editor. The X utility link opens only the
fixed public account URL, without media or installation context.

## Public screenshots and reproduction

The current development preview and the historical release captures have
[separate recording notes](../assets/readme/README.md). The earlier release
has seven screens on macOS and Windows in
`assets/readme/current-design/mac/` and `windows/`: Forge, Library, Watch, the
player, Library details, My Files and Issues & Recovery. They are unmodified
window captures of VODForge 0.3.0 placed on a desktop wallpaper, made from a
fictional sample library (`scripts/seed_public_design_profile.py`); the JSON
manifest records each file's hash, platform and build. How to retake them is in
`assets/readme/README.md`.
Generated reference images guide website composition and are not public product captures.

`scripts/seed_public_design_profile.py` creates an isolated sample HOME using the
existing history/metadata formats. It refuses the normal HOME and existing targets.
It creates local playable nature fixtures and a fictional stopped run; it never
copies personal Library data. Launch the qualified Qt candidate with that HOME and
telemetry disabled, navigate the real app, and capture its window.

## Qualification

Review complete scenes at empty, single-item and populated states, minimum and
normal window widths, and keyboard/pointer interaction. Verify the changed journey
in the exact built app. Source tests, native packaged behavior, installed replacement
and public release are separate evidence tiers. New controls must pass the catalog's
whole-view checklist and bounded representative cross-owner invariants.

The website has a product narrative, three workspace tabs, My Files and recovery
stories, authoritative release download cards, FAQ and `/press/`. The press page
provides official logos, native screenshots, product overview, guidance and a ZIP.
Preserve existing download, attribution, consent and mobile handoff owners when
changing its presentation.
