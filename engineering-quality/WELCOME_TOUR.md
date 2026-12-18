# Welcome tour verification

## Interaction checks

- Start with a new profile and let the consent choice settle. Verify that
  **Get started** focuses the Forge input with a click or Return. Launch
  again with the same profile to check that the welcome stays dismissed.
- With a separate new profile, choose **Take the tour**. Check that only one
  modal is open. Navigate by keyboard, buttons and page dots, including
  several rapid reversals. **Done** should focus the Forge input.
- Replay from **Settings → Help → Welcome tour** on another tab. Verify
  that it opens at the first lesson and returns to the same tab. Replaying
  the tour must preserve existing preferences and pending announcements.
- Try both color modes, the smallest app window and larger text. Check
  that navigation stays visible when content scrolls. Pause playback by
  switching to another app. Close with Escape and verify that the media
  player is released. Check the stills under reduced motion.

## Recording and packaging

Record the real Qt window separately on Windows and macOS. Use an isolated
profile, fictional titles and local sample files. Keep the entire window in
the opening view. Zoom in on the relevant control, show the outcome and
return to the opening view. Check every pass for visible file paths,
usernames, hover hints and unrelated windows.

The four welcome recordings in [assets/onboarding](../assets/onboarding)
cover the first download, MP3 options, YouTube access and the mini player.
The playlist and collection lessons share their footage with
[What's new](../assets/whats-new/README.md). Keep those files in the build
when curating a new release. The three PNG screenshots in the onboarding
folder illustrate the README.

Each platform ships its own silent H.264 clips at 1280 × 720 and 30 fps,
opening JPEGs, reduced-motion JPEGs and manifest. The Windows variants
live in each folder's `windows/` subdirectory. List the files explicitly
in `scripts/macos_package_contents.py` and `build_windows.ps1`. Keep the
catalog filenames and manifest digests in sync.

Run the focused checks from the repository root with the QA dependencies
and FFmpeg installed.

```sh
python -m pytest tests/test_engagement.py tests/test_whats_new.py \
    tests/test_qt_whats_new.py tests/test_qt_recorded_feature_preview.py
```

Check first launch, replay, loop boundaries and the platform-specific
controls in each packaged application before release.
