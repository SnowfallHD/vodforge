# VODForge application architecture

How the desktop app is put together: who owns which state, how work flows from a
pasted link to a saved file, and where the security boundaries are. For screens see
[current design](current-design.md); for UI rules see the
[component contract](ui-components.md).

## Entry point and composition

`main.py` (or the equivalent `qt_main.py`) → `yt_downloader/app.py` →
`yt_downloader/qt_quick/main.py`. `app.py`
also dispatches two non-GUI commands (`--channel-artwork-worker`,
`--debug-preflight`).

`qt_quick/main.py` builds the QML engine (`create_engine`) and the `Bridge`, the one
object QML talks to. `Main.qml` lays out Forge, Library, Watch and Activity and shares
the stone controls (`StoneButton`, `StoneCheckBox`, `StoneField`, `StonePopup`,
`SceneIcon`, `ArtworkImage`). The Bridge composes existing owners. It doesn't contain
a second download pipeline, history writer or settings store.

## Who owns what

| State | Owner |
| --- | --- |
| Video and playlist identity, frozen positions | `playlist_selection.py`, with picker state in `qt_quick/metadata_preview.py` |
| Playlist comparison and restart evidence | `playlist_review.py` derives facts from history and run identity |
| Original and dubbed audio choices | `audio_tracks.py` checks the requested track against the current formats |
| Download execution, queue, cancel/skip | `download_service.py`, adapted for Qt by `qt_quick/runtime.py` (`DownloadRuntime`) |
| Optional MP4 captions | `download_service.py` defers subtitle requests until the media arrives, checks for readable text, and verifies embedded streams. `history.py` preserves the actual track list. `library_scene_facts.py` compares it with the saved language choice. |
| Interrupted-run recovery journal, including Paused runs and their Resume | `run_state.py`; Qt run controls in `qt_quick/run_controls.py` |
| Completed-output history (the only writer) | `history.py`, with startup recovery and durable publication in `library_history.py` |
| Library rows | `library_state.py` derives them from history, active/queued runs and annotations; `qt_quick/scene_projection.py` and `library_window_model.py` present them |
| Notes, tags, categories | `library_annotations.py` |
| File move, delete and relink | `archive_file_operations.py`, `archive_relink.py`, `archive_work.py`; Qt handoff in `qt_quick/library_files.py` and `relink.py` |
| File verification and portable reports | `library_verification.py` through `qt_quick/file_review.py` and the shared `ArchiveWorkOwner` |
| Embedded caption search | `subtitle_cues.py` through `qt_quick/subtitle_session.py`, scoped to the active playback generation |
| Watch catalog and playback queue | `watch_library.py`, `watch_queue.py` |
| Playback | Qt Multimedia in `PlayerScene.qml`; progress in `playback_progress.py` |
| Settings | `settings_store.py` (`settings.json`) |
| Installation identity and onboarding | `cloud_funnel.py` (`installation.json`) |
| Analytics permission, including the region check that decides whether consent is asked | `analytics_consent.py`; telemetry delivery in `product_telemetry.py` and `telemetry_*.py`; the optional consent-gated PostHog mirror in `posthog_analytics.py` |
| Updates and Repair | `updates.py`, `platforms/windows/update_recovery.py`; Qt handoff in `qt_quick/update_session.py` |
| Feedback and reviews | `support_payload.py`, `support_transport.py`; Qt session in `qt_quick/support.py` |
| Theme and materials | `product_theme.py`, `visual_materials.py`, `visual_chrome.py` |

Rules that keep this working:

- **Library is derived, never an authority.** Every row comes from canonical
  history and run state. Run ID is the key. Removing a Library entry changes
  VODForge's history, not media files, unless a file action is explicitly chosen.
- **Settings are next-run values.** A submitted job takes a snapshot; Forge renders
  the selected run's own settings, not today's Settings.
- **Selection is presentation.** Selecting a card never grants execution authority.
- **One render owner per surface.** QML components own their own drawing; callers
  pass data.
- **Required actions stay visible.** Dialog actions and progress live outside
  scrolling content at every supported window size.

## From link to saved file

1. Explicit selection records the playlist, positions and video IDs in the
   `DownloadJob` alongside the settings. A later listing cannot edit that job.
   On **Resume** or **Retry remaining**, the worker checks the source,
   destination, output settings and recorded bytes before skipping a transfer.
   A playlist item recovered separately must also match the original position
   and video ID. The current YouTube access setting applies to the new attempt.
   The journal and Library do not supply credentials. Retries share a list
   identity while retaining their individual run IDs. A new result replaces
   an earlier issue only after the result is recorded for the same playlist,
   position and video in that list.
2. The worker expands playlists, analyzes each item and builds an `ExportPlan` or
   `AudioExportPlan` from real source formats (`export_planning.py`,
   `original_audio.py`, `source_selection.py`).
3. Forge checks a saved file against the requested export settings. If the
   Library has a verified size and SHA-256 for that output, Forge reads the
   file and compares both. An older file receives a full stream check on its
   first reuse. A failed check preserves the original file and allows a fresh
   download under a distinct name.
4. yt-dlp downloads into a private per-attempt staging folder (`0700`).
5. FFmpeg transcodes or packages as the plan requires.
6. FFprobe reports the staged file's settings. FFmpeg decodes the audio and
   video through their recorded ends. VODForge records the verified size and
   SHA-256 in the private Library. The still-image converter applies the same
   stream checks and also verifies picture and audio timing.
7. `safe_output.py` commits validated files under the chosen folder atomically. It
   rechecks containment just before writing and refuses redirecting descendants.
8. Optional sidecars are written from committed paths, then history is updated.
9. A terminal event distinguishes success, partial success, cancel, skip and failure.

Open windows serialize Library writes and preserve unrelated changes. A
conflicting edit requires reopening the item. The Library checks both its
entry limit and its encoded size before replacing the saved file.

yt-dlp and FFmpeg child processes are tracked and must be stopped and reaped before
shutdown counts as clean (`process_lifecycle.py`). A hard crash is recovered on the
next launch from the run journal. A run or URL batch interrupted by closing VODForge
is recorded as Paused (`run_state.py`); Resume continues the remaining URLs.

## Worker-to-UI events

Background threads never touch QML objects. Workers put typed `(kind, payload)`
events (`worker_events.py`) on a queue. On the GUI thread, the Bridge's `_pump`
timer calls `DownloadRuntime.poll()`, which drains the queue in order. Events can outlive the run that produced them, so handlers
check the run ID before acting.

## Platforms

Screens and state are shared; only native integration differs. `platform_services.py`
is the dispatch boundary (folders, pickers, runtime discovery, subprocess policy).

- **macOS:** `qt_quick/mac_windowing.py` owns the window. The header is native AppKit
  toolbar items (`platforms/macos/header_items.m`, bridged by
  `qt_quick/mac_toolbar_header.py`); full-screen lifecycle is in
  `fullscreen_lifecycle.m`. Both compile into the same helper dylib so AppKit
  installs the toolbar and observes full-screen transitions in the same window.
- **Windows:** `qt_quick/windows_windowing.py` and `WindowsFrame.qml` draw the frame
  while Windows keeps resize, snap and system-menu behavior. Native helpers live in
  `platforms/windows/`.

Importing one platform's code must not load the other's native libraries.

## Security and privacy boundaries

- **Updates:** an update installs only after its size, SHA-256 checksum and
  publisher identity check out (Authenticode on Windows; Developer ID, notarization
  and Gatekeeper on macOS). macOS re-verifies before swapping. These checks stay in
  `updates.py` and the release tooling; see [Releasing VODForge](release.md).
- **HTTPS trust:** `tls.py` builds connections on the bundled certifi roots plus
  whatever the platform provides. On Windows, yt-dlp also trusts the Windows
  certificate store.
- **Telemetry:** needs both a production build policy (`telemetry_policy.py`) and
  the user's permission. Source and private builds never send. No URLs, titles,
  file names or paths are collected; see [telemetry features](telemetry-features.md).
- **Private files:** settings, history and receipts are written with private
  permissions (`private_files.py`, `private_json.py`). Malformed files are preserved
  and fail closed rather than being silently replaced.

## Testing tiers

`engineering-quality/` has three evidence tiers that don't substitute for each
other. Unit and static checks cover contracts. Headless pipeline scenarios run the
real worker. Packaged end-to-end runs drive the real app. A passing headless run
doesn't prove the packaged app works. See [the harness README](../engineering-quality/README.md)
and [the release gate](../engineering-quality/RELEASE_GATE.md).

## Repository map

| Location | Contents |
| --- | --- |
| `main.py`, `qt_main.py`, `yt_downloader/app.py` | Entry point |
| `yt_downloader/qt_quick/` | Qt Bridge, QML scenes and Qt adapters |
| `yt_downloader/` | Download, history, Library, playback, telemetry and update owners |
| `yt_downloader/platforms/` | macOS and Windows native code |
| `tests/` | Source tests; Qt tests run in separate CI partitions |
| `engineering-quality/` | Quality harness, release gate, acceptance ledger, change log |
| `fine-tuning/` | Encoder experiments behind the export presets |
| `scripts/` | Packaging and development utilities |
| `docs/` | Product, architecture and release guides ([index](README.md)) |
| `assets/` | Icons, brand art and README screenshots |
