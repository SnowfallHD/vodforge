# Public README screenshots

`latest/forge-library-watch.gif` is an accelerated recording of the Qt development
app at 1120 × 744 logical pixels, captured offscreen at 1.5× and reduced to
784 × 520. The arrow and click rings follow the actual pointer events. The
sample profile uses four fictional videos based on the repository’s nature art.

The listing, source formats, capacity reading and interruption are fixtures.
The app transfers media over loopback and uses its real encoding, history,
restart, verification and browsing paths. Recording pauses during shutdown
and relaunch. The first two selected files keep their checksums. Only the last
video is fetched on Resume. This demonstrates local behavior. It cannot
measure service availability or live transfer speed.

The images in `../onboarding/` show the same interface with an existing sample
library. When replacing them, check for account names, private paths, URLs,
notes, real media and overlays before publication.

## Signed 0.4.0 screenshots

[macOS dark](latest/mac) · [macOS light](latest/light/mac) ·
[Windows dark](latest/windows) · [Windows light](latest/light/windows)

The [manifest](latest/manifest.json) pairs each framed image with its
original window hash in the [press kits](https://getvodforge.com/press/).
The fictional library includes a simulated interruption.

### Standalone backgrounds

Apple's macOS Catalina [day](latest/wallpapers/catalina-Day.jpg) and
[night](latest/wallpapers/catalina-Night.jpg) images come from the
[512 Pixels archive](https://512pixels.net/projects/default-mac-wallpapers-in-5k/).
Both Windows themes use Microsoft's [Windows 10 desktop](latest/wallpapers/windows-desktop.jpg).
These backgrounds belong to their respective owners and are excluded from
the software license.

### Earlier interfaces

Keep active assets in `latest/`. When replacing one, archive it under
the last release that used it. [0.3.1](0.3.1) includes the screenshots first
used in 0.3.0 and the earlier recording. [0.2.2](0.2.2) retains the Tk
screens referenced by historical evidence.

### Retaking the platform screenshots

1. Make the sample library with `scripts/seed_public_design_profile.py --home
   <new folder> --media <folder>`. On a Mac, put the media on a separate disk
   image (for example a sparse image named Media at `/Volumes/Media/VODForge`)
   so saved paths stay neutral; on Windows, map a drive letter with `subst M:`
   and use `M:\VODForge`. The script makes ten MP4s and two MP3s, a stopped run
   for Issues & Recovery, and settings that skip first-run prompts.
2. On macOS, launch the release app with `HOME` set to
   that folder and `VODFORGE_DISABLE_TELEMETRY=1`.
3. Capture each screen in both light and dark mode at 1280×820:
   - **Mac:** `scripts/readme_screenshots/mac_ax.py PID size 1280 820 80 40`,
     then `press AXButton <name>` to navigate and `shot <file>.png shadow` to
     capture. For the player, `mac_hover.py PID X Y` over the video reveals its
     controls without moving the real pointer.
   - **Windows:** run the following in the logged-in session, replacing
     the three paths with the executable, seeded home and screenshot folder.
     The script launches the app with isolated local data and telemetry off.

     ```powershell
     python scripts/readme_screenshots/windows_capture.py .\VODForge.exe .\sample-home .\shots
     ```
4. Frame each capture: `scripts/readme_screenshots/frame.py WALLPAPER WINDOW.png
   OUT.jpg --margin 0.07` (add `--shadow --width 1600` for Windows).
5. Check every image for personal paths, private media, clipping or stray
   prompts, then update `manifest.json`.
