<p align="center">
  <img src="assets/VODForge.png" width="88" alt="VODForge icon">
</p>
<h1 align="center">VODForge</h1>
<p align="center">Save, organize and play media on your own computer.</p>
<p align="center">
  <a href="https://getvodforge.com/"><img src="https://img.shields.io/badge/Website-getvodforge.com-7067FF?style=for-the-badge&amp;logo=safari&amp;logoColor=white" alt="Visit the VODForge website"></a>
  <a href="https://github.com/SnowfallHD/vodforge/releases/latest"><img src="https://img.shields.io/badge/Download-latest_release-242833?style=for-the-badge&amp;logo=github&amp;logoColor=white" alt="Download the latest release"></a>
  <a href="https://github.com/SnowfallHD/vodforge/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/SnowfallHD/vodforge/tests.yml?branch=main&amp;style=for-the-badge&amp;label=Tests" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-242833?style=for-the-badge" alt="MIT license"></a>
</p>
<p align="center">Free and open source · Windows and macOS · No VODForge account required</p>

Paste a YouTube link. Save **MP4 video**, **MP3 audio** or the **original audio stream**.
Choose a few recordings from a playlist or bring in files you already have.
Browse them together in Library and play them offline in Watch.

**VODForge** · Find new videos in saved playlists, browse a channel’s
latest uploads and playlists, resume an interrupted selection, verify saved
files and search embedded captions. See the [latest release notes](https://github.com/SnowfallHD/vodforge/releases/latest)
for features available in packaged downloads.
Only save material you have permission to download.

![Forge saves an MP4 and resumes a playlist. Library verifies the files and Watch shows the local collection.](assets/readme/latest/forge-library-watch.gif)

This accelerated recording uses local sample videos. A simulated source lists
four playlist entries, one unavailable. The app closes after saving two videos.
Resume checks the saved files and fetches the third. Library verifies all four
files, including the first, separate MP4. [Recording notes](assets/readme/README.md)

<details>
<summary>VODForge 0.4.0 in light and dark mode</summary>

| macOS | Windows |
| --- | --- |
| ![Watch on macOS in light mode](assets/readme/latest/light/mac/watch.jpg) | ![Watch on Windows in light mode](assets/readme/latest/light/windows/watch.jpg) |
| ![Watch on macOS in dark mode](assets/readme/latest/mac/watch.jpg) | ![Watch on Windows in dark mode](assets/readme/latest/windows/watch.jpg) |

[All screenshots and backgrounds](assets/readme/README.md) · [Press kits](https://getvodforge.com/press/)

</details>

[Install](#install-a-packaged-release) · [Using VODForge](#using-vodforge) · [Contribute](CONTRIBUTING.md) ·
[Privacy](#privacy-and-usage-analytics) · [Welcome & feedback](docs/welcome-feedback-reviews.md) · [Development](#development) ·
[Architecture](docs/architecture.md) · [Forking VODForge](docs/forking.md) · [Fine-tuning](fine-tuning/README.md)

## The desktop app

### Forge: save and follow every run

Paste a video link and press Return for a straightforward save. **Paste link**
reads the clipboard only when you ask. Use **Preview** to inspect the source and
choose a language for a single video when the provider identifies multiple tracks.
**Original audio** preserves the delivered audio stream. That stream can be dubbed.
Forge distinguishes a provider-marked original track from one with no language label.

If a link includes both a video and a playlist, **This video** saves just that
video. It’s the default on a fresh install. Turn off **Ignore playlists · Single
videos only** in **Settings → Downloads** or **Forge → Options** to make
**Review playlist** the main action instead. A playlist link without a video
always opens for review.

**Review playlist** preselects new and missing videos, skipping repeats.
**Choose videos** starts with an empty selection. Search titles or enter a range
such as `2-4`. **Add shown** adds the matching videos to your selection. Clearing
the search keeps your choices. Confirm the count on **Download** or **Queue**.
A Mix is a snapshot and its contents can
change. Unidentified entries stay visible and cannot be selected. The run keeps
the selected IDs and positions.

Choose an output folder and format. **Options** holds quality ceilings, export
settings and access controls. Use **Load list** to open a text file with one link
per line. Use **Create video** to turn local audio and a still image into an MP4.

During a run, follow the stages or open the technical log. **Activity** searches
the retained log. After a save, check the measured resolution, file size and
folder, then play the result or show it in Library. The row of recent items also
shows queued and interrupted work. After a playlist run, the summary here counts
the positions you selected. It separates new saves, reuse, skipped items, failures,
unfinished work and optional extras. Hover over the **All items** count to
browse runs, or focus it and press ↑ or ↓. Click the count or press Enter to
open Library.

![Forge shows a finished MP4, where it was saved and how to play it](assets/readme/latest/light/mac/forge.jpg)

### Library: find it and keep the details

Browse saved video and audio, channels, playlists and personal collections. Search is
scoped to Library. Item details keep source descriptions, tags, private notes, saved
versions and output facts together. Copy controls preserve full source URLs and text.
Local description edits retain the original provider information.

To organize a title, type in **Collection** to narrow the list or enter a new
name. Use the arrow keys and Return to choose, then **Save** to keep your edits.
When the saved videos in a playlist share a channel, click its round picture
beside the title to open that channel. A channel page lists its saved
playlists above all of its media. Open one to see just that playlist.

### Catch up on playlists and channels

In **Library → Playlists**, open a saved YouTube playlist and choose
**Find new videos**. VODForge checks the current listing and selects videos
you haven’t saved from that playlist. Repeats are selected once. Uncheck
anything you want to skip, then choose **Download** or **Queue**. To replace
files as well, choose **New & missing**. A saved video qualifies as missing
only when all its saved copies in that playlist are missing.

In **Library → Channels**, choose a YouTube channel and select **Find new
videos & playlists**. **Videos** compares uploads with your whole Library.
**Playlists** marks a playlist as new if you haven’t saved any videos from it.
Open a playlist to review its videos. Scroll to load more results in batches
of 100. **Select new** applies to the videos already loaded.

New means new to your Library, so older videos you skipped can appear too.
VODForge checks YouTube when you ask and waits for you to confirm a download.

### Check saved files and export a playlist

**Playlist report** covers the whole listing even when you filter the view
or select a subset. JSON includes every position, gap and repeat. M3U8 uses
the newest verified copy of each video in playlist order, including repeats.
Verification compares each file with its original export checksum, independent
of the format, quality, captions and folder you choose for new downloads.
You can still select a verified video to download another version. Reviewing a
playlist preserves interrupted selections and local files.

Use **Check files** to compare saved media with its recorded size and SHA-256.
An older file without an export checksum gets a first measurement for this
report. Choose **Remember checksums** to review those files and save a starting
point for later comparisons. **Unchanged** means the file still matches that
measurement. **Verified** means it matches the bytes saved at export. Neither
can prove the source was complete. Save a JSON report or export an M3U8 playlist into
a folder that contains the checked files. The playlist uses relative paths.
Review names before sharing. Copy the checked files or drag the Copy button
to an editor that accepts local file drops.

If a folder has moved, check those files and choose **Find folder**. Point to
the new location of the folder shown. VODForge checks the same relative paths
there and shows which files match saved or remembered checksums. Confirm
to update just those Library locations. This leaves the media and any edited
copies in place. For a renamed file, use **Find this file** on its Library card.

![Library opens on recent saves, collections and local storage](assets/readme/latest/windows/library.jpg)

### Watch: a place for your saved media

Continue a video or browse saved playlists, channels and collections. Click a
**More to watch** card to play it, or use its info button for details. Reopening
a finished video starts it at the beginning. The center symbol shows what a
click will do while you hover, pause or reach the end.

The built-in player keeps the full picture in Fit mode. When a file has a supported embedded
text track, open **Transcript**, find a phrase and select the timestamp to jump
there. Copy a line to take its timestamp with you. Transcript search works
locally and requires no speech recognition service.

![Watch opens on a ready-to-play video and a row of recent saves](assets/readme/latest/mac/watch.jpg)

### Settings

On first launch, **Get started** takes you to the link field in Forge.
Choose **Take the tour** to see how to save a video, extract audio, review
a playlist, use your YouTube sign-in, organize a collection and watch while
you browse.

Open **Settings → Help → Welcome tour** to replay the six lessons or
**What's new** to see recent changes. Each demo loops silently until you
move on. Use Back, Next, the dots or the arrow keys. Escape closes the tour.
Windows and Mac include recordings of their own controls. With reduced
motion enabled, each lesson shows a still image.

Open the gear and choose **Downloads**, **Video & audio**, **Metadata & files**,
**Appearance** or **Privacy & updates**. In **Appearance**, use the sun and moon
switch to move between **Light mode** and **Dark mode**. VODForge starts in dark
mode and remembers your choice. Switching modes keeps your theme, custom accent
and background. The app adjusts the shades for contrast.

Pick a **Theme** and **Artwork** independently. Keep the matching artwork, choose
another design or use **Solid color**. **Edit color** previews a custom accent
until you apply it.

**Choose image** saves a local background copy of a JPEG, PNG or WebP file.
VODForge strips metadata and scales large images to fit within 1920 × 1200.
**Remove copy** leaves your original file untouched.

### My Files: browse locations on your computer

Open local storage from Library to browse My Files. Folder navigation replaces the
current listing without moving neighboring panes. The one-line path exposes hidden
ancestors through its overflow menu; compact **Back** sits below it. The right side
shows the current folder or selected file and **Open this folder** opens that exact
location. Select a video, thumbnail or metadata file for its relevant details.

![My Files browsing the saved folders](assets/readme/latest/mac/my-files.jpg)

### Issues & Recovery: resolve interrupted runs and missing files

Quitting with work in progress asks for confirmation. Paused selections retain
the original playlist order. **Resume** checks earlier outputs before deciding
what remains to download. If a file moved, locate it in **Issues & Recovery**.
Reconnect an unavailable drive before retrying. Review access settings if a
source needs permission. A failed optional extra can be retried separately
when the saved media is still valid.

**Retrying a list in 0.4.2** · If part of a playlist or URL list was saved,
select the list in Forge and choose **Retry → Retry remaining**. To review
your sign-in first, choose **Retry settings**. The retry uses your current
**YouTube access** choice and keeps the original output folder, format and
video selection. VODForge checks matching files on disk before skipping them.
A missing or changed file may need a new download.

Support offers separate choices for a reply and optional diagnostics.

## Install a packaged release

Download VODForge from the [website](https://getvodforge.com/) or
[GitHub Releases](https://github.com/SnowfallHD/vodforge/releases/latest).
Each package includes Python, FFmpeg and Deno.

| Platform | Download | How to install |
| --- | --- | --- |
| Windows | `VODForge-Windows-Setup-v<version>.exe` | Run the installer. It adds shortcuts and an uninstaller for your Windows account. |
| Windows portable | `VODForge-Windows-Portable-v<version>.zip` | Extract the entire folder and open `VODForge.exe`. Keep the `_internal` folder beside it. |
| macOS 15 or newer, Apple silicon and Intel | `VODForge-macOS-universal2-v<version>.dmg` | Open the disk image and double-click **Install VODForge**. |

The extra Mac ZIP files on GitHub serve [in-app updates](docs/release.md#why-the-apple-silicon-and-intel-zips-still-exist).
Official Mac releases are signed and notarized. Use the DMG for a new installation.
If an update from 0.2.5 stalls on a Mac, follow the
[manual update steps](docs/update-handoff.md#if-installation-fails).

## Run from source

The desktop app runs from this checkout without a separate backend or a
signing account. It can share local settings and Library data with an
installed copy. To start with isolated tests or distribute a version of
your own, see [Forking VODForge](docs/forking.md).

Use Python 3.13 for the steps below. CI also tests Python 3.11. Both
`main.py` and `qt_main.py` start the same Qt Quick interface. Install from
[requirements.txt](requirements.txt) so pip selects the tested PySide6
version for your platform. The [Mac build guide](engineering-quality/UNIVERSAL_MACOS.md)
explains the current difference.

### macOS

The setup script uses Homebrew to install Python 3.13, FFmpeg and Deno,
then installs the Python dependencies into `.venv`.

```bash
git clone https://github.com/SnowfallHD/vodforge.git
cd vodforge
./install_macos_dependencies.sh
.venv/bin/python qt_main.py
```

### Windows

```powershell
git clone https://github.com/SnowfallHD/vodforge.git
cd vodforge
python -m venv .venv
. .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
.\install_ffmpeg_windows.ps1
.\install_deno_windows.ps1
python qt_main.py
```

FFmpeg is required. Deno is strongly recommended because current YouTube extraction increasingly relies on a JavaScript runtime.

## Using VODForge

1. In **Forge**, choose a folder and format. **Everyday** is a good first MP4 preset.
2. Paste a video link, or review the entries in a playlist. **Preview** is optional.
3. Choose **Download**. If work is in progress, add the new request to the queue.
4. Play the result, reveal it in its folder or organize it in **Library**.

Quality ceilings preserve aspect ratio and accept the source's named tier. A source
labeled 1080p can have a frame height below 1080. VODForge does not add pixels merely
to match a tier name. A 4K ceiling does not upscale smaller footage.

For local audio, choose **Create video**. Its own saved profile is independent of
YouTube output settings. It renders the still image for the audio's full duration
and writes the result directly to the selected folder. Source files remain intact.

### MP4 output settings

In **Forge → Options → Output mode**, choose the task you need:

| Setting | Use it for | CPU video policy |
| --- | --- | --- |
| **Everyday** | Watching, keeping, and general reuse; the new-profile default | CRF 21, five-second keyframes |
| **Streaming** | Playback in reaction or presentation workflows | Capped CRF 20, constant frame rate, two-second keyframes |
| **Editing** | Cutting and exporting again | CRF 18, constant frame rate, one-second keyframes |
| **Sharing** | Smaller files when some detail loss is acceptable | CRF 25, five-second keyframes |
| **Source copy** | Preserving the supplied audio and video without another encode | Copy the selected streams into MP4 |
| **CTV** | An upload master for a TV distribution workflow | Source-informed constrained CBR, two-second keyframes |
| **Custom** | A known delivery specification | Your CBR target or explicit x264 CRF |

Choosing **Custom** in **Settings → Video & audio** brings **Manual MP4**
into view. In **Forge → Options**, the same controls open at the top of the
manual settings column.

**Source copy** keeps the delivered streams, including their existing compression.
Preview the codecs and language first. Supported combinations include SDR H.264,
VP9 or AV1 video with AAC or Opus audio. Some players have limited support for
these combinations. If the app cannot copy the chosen pair it stops. Choose
Everyday for broader playback compatibility. Captions, artwork and file metadata
can still change the MP4 container.

MP4 downloads automatically include original captions when VODForge can
identify and read them. Choose a language under **Translated subtitles** to
request a second track. YouTube can offer an automatic translation even
when the creator only supplied the original or the site generated it.

The video downloads first. If the site lists a translation but won't send
it, the MP4 keeps the original captions. If the original is missing or
blocked, the video still saves. Open **File details** to see the saved
languages or **No captions found**. The download stays **Completed** and
your language preference stays the same.

For a failed download from an earlier version, open **Retry** in Forge.
Keep the same settings, choose **Original captions only** when offered, or
choose **Without captions** to skip subtitle requests just for that retry.

The automatic encoding presets use a suitable SDR source within your quality ceiling and
produce H.264 MP4 with AAC stereo. They preserve source dimensions and aspect
ratio; choosing 4K does not upscale a smaller source. Streaming exports a local
file, not a live stream; Editing remains H.264, not a mezzanine format.

In one measured CPU export, a six-second static chart took **58 KB** with Everyday and **1.82 MB** with CTV. Everyday
compresses a still scene efficiently. CTV maintains the bitrate a delivery
specification may require. Motion and grain produce different results.
[See the preset measurements](fine-tuning/results/2026-09-10-nvenc-report.md#original-four-scenes).

CPU encoding is the default. Windows users can enable **NVIDIA GPU** for
separately tuned NVENC quality controls: CQ 24/23/20/27 for Everyday, Streaming,
Editing, and Sharing. CRF and CQ are different scales; GPU speed, file size and
quality differ from CPU results. Custom CRF stays on CPU. Automatic CTV allows
encoder-specific bitrate headroom while retaining the measured 2,000 kbps video
minimum for the 1080p tier. Quiet AAC can legitimately measure below its target.

Existing Auto CBR settings become **CTV**, and manual settings become **Custom**.
Your saved history and retry profiles remain interpretable. See the
[preset specification](docs/export-presets.md), [fine-tuning results](fine-tuning/results/2026-09-10-nvenc-report.md),
and [measured export guide](https://getvodforge.com/mp4-export-settings/).

### Failures and updates

Failures pair a plain-language explanation with a practical next step. Switch
to **Technical** for the recorded cause and process details; older records that
lack those details say so. NVIDIA failures explain how to retry with CPU encoding.
When YouTube's player check fails, the message says it is a YouTube change and
suggests checking for updates. If YouTube refuses a transfer partway through,
VODForge gets a fresh link once and continues. A dropped connection is retried with
short waits, keeping the parts already received; if three videos in a row lose the
connection, the playlist stops so you can retry later. When YouTube is limiting requests,
it says so and asks you to wait. A video that fails inside a playlist shows its
reason in Issues & Recovery and can be retried on its own.

Starting in 0.4.2, when signing in could help, VODForge explains **YouTube access** and offers a button
that opens it. This covers YouTube's bot check, repeated refusals (HTTP 403), and
videos limited by age, membership, Premium or a private share. A single refusal
suggests retrying first, because those often clear by themselves. A playlist or list of
links stops after three bot checks or refusals in a row, and one that finishes with
some of them explains it once at the end. If YouTube access is already on, the advice
is to wait or use a different sign-in.

If YouTube returns no video formats with the same player warning three times
in a row, the list also stops. Check for an update in Settings or wait before
retrying. A single unavailable format doesn't stop the rest of a playlist.

With automatic updates on (the default), VODForge downloads and verifies the
new release in the background. Quit normally to install it and leave the app
closed. Choose **Install now** to restart after installation. If a downloaded
update is still pending at startup, VODForge offers it again. Installation
waits for active downloads, queued runs and local conversions to finish.

If installation fails, choose **Repair VODForge** where offered or **Open
download page** for manual installation. Repair checks that saved app data
is preserved and leaves your media in place. See [how updates install and
recover](docs/update-handoff.md).

### A Library that stays yours

Notes, tags, collections and edited descriptions are saved locally. Library's file
and management actions remain scoped to the captured item. Moving carries saved
annotations and playback progress; deleting uses system Trash where available and
requires confirmation. Removing a Library entry alone preserves its files.

If a file moved, use **Find this file** to point Library to its new location.
For a missing file with a verified source and saved settings, **Redownload**
opens the replacement in Forge. Only that video is requested, even if it came
from a playlist. Your original entry stays in Library until the replacement is
saved. An unavailable external drive is treated separately from a missing file.

## Privacy and usage analytics

Library history, annotations, and downloaded media stay on your computer.
**Share usage analytics** in Settings controls all analytics: installation,
update and usage telemetry. With it off, VODForge sends no
analytics request of any kind, clears pending usage events, and no longer asks
the server for the region's analytics policy at launch. The same applies after
"No thanks" at the consent question, or after quitting while that question is
open; a later region default cannot turn analytics on.

Anonymous desktop counts are no longer collected. Versions 0.2.6 through 0.2.9
could send coarse totals (app started, run completed or failed, local
conversion completed or failed) in the US, Switzerland and Australia. Since
24 November 2026 the server tells every version that this reporting is
disabled and refuses any count that arrives, so no version sends them.

Two requests are not analytics and still happen with it off: the app checks
GitHub for updates and reads published announcements from getvodforge.com.
Neither carries an installation identifier. A privacy request started from
Help contacts getvodforge.com because you asked it to.

Onboarding evaluates the region policy once and saves the decision locally.
Opt-in and unknown regions require a choice before analytics can be sent;
eligible default-on regions may enable it unless the user has declined.
An explicit choice in Settings persists. Existing installations migrate their
local state and evaluate the policy if needed without becoming new installs.

When enabled, the official app can send usage events to VODForge and a
limited set of event properties to PostHog. See the [desktop analytics
contract](docs/posthog-desktop-contract.md) for identity and delivery details.
Permitted telemetry uses random installation identifiers, opaque attempt/retry
identifiers, and bounded app/system facts. It covers export presets and encoders, bucketed
media size/duration and processing time, queue/recovery outcomes, Library/player
feature use, and verified updater outcomes. Feature actions record usage only;
it excludes media URLs, titles, filenames, paths, searches, notes, tags, and
playback positions. See the [privacy notice](https://getvodforge.com/privacy/)
and [local-state ownership](docs/architecture.md#who-owns-what).

VODForge does not open a web page on first launch and does not link an
installation to a browser or a referral source. Versions 0.2.9 and earlier could
open a thank-you page on first launch for that purpose; the code is removed, and
the website removed its side for every version on 24 November 2026. The
website's own thank-you page now appears when a download is started from the
site, and is not connected to the app.

App-open and failure observations include numeric OS/Python/Qt/downloader versions,
processor architecture and logical CPU count, total/available memory in MB, and
the exact build revision when available. Windows NVIDIA driver context reuses the
existing capability probe; unavailable GPU facts remain unknown. Failures retain
a bounded first-party call chain and observed cookie failure category. Filesystem
errors can include path style, length and component sizes, never path contents.

Support reports have separate, unchecked options for recent diagnostics, a
canonical YouTube source link, and the output folder path (with diagnostics).
The review shows the selected attachments. YouTube links can identify private or
unlisted content; folder names can identify people or projects. Cookies, tokens,
whole logs, downloaded contents, native replay and memory dumps are not attached.


## Output and local files

Typical output:

```text
<output>/
└── <channel>/
    ├── playlists/
    │   └── <playlist>/
    │       └── <video title> [video-id]/
    │           ├── <video title>.mp4
    │           ├── metadata.json
    │           └── thumbnail.jpeg
    └── videos - no playlist/
        └── <video title> [video-id]/
            ├── <video title>.mp4
            ├── metadata.json
            └── thumbnail.jpeg
```

MP3 uses the same channel, playlist, and item folders, but its default output is intentionally a single file:

```text
<output>/<channel>/<playlist-or-videos-folder>/<item title> [video-id]/<item title>.mp3
```

The artwork shown for MP3 items in Forge and Library is kept in VODForge's private per-user thumbnail cache and is not written beside the MP3. A selected custom cover becomes the item's cached VODForge artwork; otherwise VODForge uses the YouTube thumbnail for its UI even when **No Art** leaves that thumbnail unembedded.

Original audio uses the same organized item folders with `.opus` or `.m4a`
according to the selected source codec. It does not apply MP3 bitrate, ID3, cover,
sample-rate, or channel conversion settings.

Diagnostics are written to `%LOCALAPPDATA%\VODForge\logs\` on Windows and `~/Library/Logs/VODForge/` on macOS.

Completed-download history is written to `%LOCALAPPDATA%\VODForge\download-history.json` on Windows and `~/Library/Application Support/VODForge/download-history.json` on macOS. It contains an allow-listed copy of display metadata, sanitized public URLs, media type, and the saved output folder. It never stores cookie files, cookie contents, authentication tokens, passwords, or browser-session data. If a power cut or disk error damages this file, VODForge keeps it as `download-history.damaged-<date>.json`, restores every item it can still read and says so in Forge. Your media is not touched. A file written by a newer version is left alone until you update. An unavailable external drive is not mistaken for deleted media. If media was actually moved or removed, downloading the same item again replaces the stale saved-location record instead of creating a duplicate.

## Build the Windows app

Install the portable dependencies, then build and smoke-test:

```powershell
.\install_ffmpeg_windows.ps1
.\install_deno_windows.ps1
$env:VODFORGE_UI = "qt"
.\build_windows.ps1
.\smoke_launch.ps1
```

The runnable folder is created at:

```text
dist\VODForge\
```

To build the primary per-user installer and the optional portable ZIP, install Inno Setup 6 and run:

```powershell
.\build_and_package_windows.ps1 -Version "0.1.0"
```

Use `-PortableOnly` only when you intentionally do not want an installer.

## Build the macOS app

Install dependencies, build the `.app`, and run its offline runtime smoke test:

```bash
./install_macos_dependencies.sh
VODFORGE_UI=qt ./build_macos.sh
```

To check dependencies and run the full test suite without packaging an app,
use `./build_macos.sh --source-checks`. The same macOS deployment target applies.
See [Mac release preparation](docs/release.md#performing-the-release) for the
universal build.

Local/source builds disable production telemetry regardless of their version string.
Only release builds explicitly set `VODFORGE_BUILD_TELEMETRY=production`; the
result is bundled as `VODFORGE_TELEMETRY_POLICY` on macOS and Windows. Keep this
unset when building a replacement app for testing, even with a stable version.
For journeys against a release artifact, set `VODFORGE_DISABLE_TELEMETRY=1` for
the launched process. The engineering-quality packaged E2E harness also suppresses
telemetry through its existing `VODFORGE_QUALITY_E2E` flag. These overrides never
mark a real first launch as delivered or change the user's analytics preference.

The local unsigned application is created at:

```text
dist/VODForge.app
```

To package an unsigned ZIP for internal testing:

```bash
./build_and_package_macos.sh 0.1.0
```

The Qt build bundles FFmpeg, ffprobe, Deno and Qt Multimedia for standalone playback.
The Mac and Windows recipes share a [PyInstaller hook](scripts/pyinstaller_hooks/hook-PySide6.QtQml.py)
that omits the unused Qt WebEngine and WebView plugins before dependency discovery.
When updating Qt or PyInstaller, check the resulting packages for these libraries and
exercise file dialogs, playback and captions with the bundled runtime. Public Mac
distribution requires a Developer ID signature and notarization.

## Release workflow

[Forking VODForge](docs/forking.md) maps the settings and services an independent
build needs. [Releasing VODForge](docs/release.md) covers signing, testing and
publishing the exact packages.

In short, the **Build Release Draft** GitHub Actions workflow builds and signs the
Windows files, builds the unsigned universal Mac app and creates a draft release;
`./finalize_macos_release.sh <version> <approved-run-id>` signs and notarizes the Mac app, installer
and DMG on the signing Mac; the exact draft files are
tested; then the draft is published. Packaged apps check the latest public release
at startup and every six hours (plus **Check for updates**), and verify size,
SHA-256 checksum and publisher identity before installing. Windows also checks the
Authenticode timestamp; macOS also checks notarization and Gatekeeper, then swaps
and relaunches the app with rollback.

## Development

Install the [public content hooks](CONTRIBUTING.md#public-content-check) and
review staged changes before every commit. The [privacy and portability
rules](docs/README.md#privacy-and-portability) cover code, tests, documentation
and assets.

See the [architecture map](docs/architecture.md), [UI catalog](docs/ui-components.md),
[current product guide](docs/current-design.md), [harness guide](engineering-quality/HARNESS_GUIDE.md)
and [release checks](engineering-quality/RELEASE_GATE.md).

Two complementary harnesses make changes reviewable.

- [Engineering quality](engineering-quality/README.md) verifies application behavior,
  failure handling, validation, and real worker lifecycles.
- [Fine-tuning](fine-tuning/README.md) measures encoder quality, file size, and speed
  against common fixtures, preserving commands, hardware identity and results.
  Its experiments select settings; they do not replace regression or packaged tests.

Windows:

```powershell
python -m venv .venv
. .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt -r engineering-quality/requirements.txt
python -m pytest -q
python -m compileall -q yt_downloader main.py
python scripts/fast_static_checks.py
```

macOS:

```bash
./install_macos_dependencies.sh
.venv/bin/python -m pip install -r engineering-quality/requirements.txt
.venv/bin/python -m pytest -q
.venv/bin/python -m compileall -q yt_downloader main.py macos_smoke_test.py
.venv/bin/python macos_smoke_test.py
.venv/bin/python scripts/fast_static_checks.py
```

`scripts/fast_static_checks.py` runs the same formatting, lint, type, security
and dependency checks as the FAST gate; fix anything it reports before pushing.

The suite covers export planning, output preservation, metadata, path safety,
queue and player lifetime, consent, and UI ownership/geometry. Native tests are
opt-in and separate from ordinary source tests; see the
[engineering guide](engineering-quality/README.md) for their environment and gates.
A passing source suite does not certify an installed application.

For a UI change, start with the [component catalog](docs/ui-components.md) and
[architecture](docs/architecture.md). The catalog's current design standard is
required for new features: choose controls by meaning, follow the shared owners
and composition rules, and complete its whole-view/state review. Checkboxes have
plain indicators and labels; action buttons never become checkbox containers.
Extend an existing owner, preserve a concrete
reproducer for confirmed bugs, and update the relevant mandatory harness class.
Test current-owner actions, cancellation, navigation, resize, and empty/small/large
content states. Keep technical details behind the action or view that needs them.
Record source identity and distinguish generated input, physical input, and exact
packaged evidence. Follow the [release gate](engineering-quality/RELEASE_GATE.md)
before producing a release.

Keep the `yt-dlp` and `yt-dlp-ejs` pins in [requirements.txt](requirements.txt)
in sync with the runtime checks in [download_service.py](yt_downloader/download_service.py).
Before release, run the full suite and the metadata-only probe
(`VODForge --debug-preflight <public-test-url>`) on the packaged app.
VODForge leaves YouTube player-client selection to the pinned extractor.
Test format availability across multiple videos before changing that behavior.

## Important notes

- Available resolutions and formats depend on the source video and YouTube.
- A larger output bitrate cannot restore detail that was not present in the source.
- YouTube audio is already compressed. The 320 kbps MP3 default minimizes additional encoding loss, but it cannot become lossless or restore source detail.
- Choose Original audio to avoid that additional lossy encoding step. MOV and other output containers are not currently offered.
- Browser-cookie and `cookies.txt` access run through `yt-dlp`; only the selected method is active, and VODForge does not upload or store cookie contents.
- On Windows, Edge, Chrome, Brave, Opera, Vivaldi and Chromium lock their sign-in so other apps can't read it, so VODForge offers only Firefox there; use `cookies.txt` for other browsers.
- Download only content you own or have permission to use, and follow the applicable platform terms and laws.

## Contributing

[Report a bug, suggest a feature, or find a first contribution](CONTRIBUTING.md). For private help, open **Settings → Support** in the app.

## License

VODForge source is MIT licensed; see [LICENSE](LICENSE). For use of the VODForge name and branding, see the [trademark policy](TRADEMARKS.md). Bundled runtimes have their own licenses and distribution notices; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
