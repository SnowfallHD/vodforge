# Public README screenshots

`forge-library-watch.gif` is an accelerated recording of the Qt development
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

## Earlier desktop captures

`current-design/mac/` and `current-design/windows/` retain the same seven
screens from the 0.3.0 release. Each is a window capture placed on a desktop
wallpaper with fictional media and telemetry off. The hashes, platform, app
build and dates are in `current-design/manifest.json`.

### Retaking the platform screenshots

1. Make the sample library with `scripts/seed_public_design_profile.py --home
   <new folder> --media <folder>`. On a Mac, put the media on a separate disk
   image (for example a sparse image named Media at `/Volumes/Media/VODForge`)
   so saved paths stay neutral; on Windows, map a drive letter with `subst M:`
   and use `M:\VODForge`. The script makes ten MP4s and two MP3s, a stopped run
   for Issues & Recovery, and settings that skip first-run prompts.
2. Launch the release app with `HOME` (Mac) or `LOCALAPPDATA` (Windows) set to
   that folder and `VODFORGE_DISABLE_TELEMETRY=1`.
3. Capture each screen at 1280×820:
   - **Mac:** `scripts/readme_screenshots/mac_ax.py PID size 1280 820 80 40`,
     then `press AXButton <name>` to navigate and `shot <file>.png shadow` to
     capture. For the player, `mac_hover.py PID X Y` over the video reveals its
     controls without moving the real pointer.
   - **Windows:** run `scripts/readme_screenshots/windows_capture.py` in the
     logged-in session; it clicks through every screen and saves the PNGs.
4. Frame each capture: `scripts/readme_screenshots/frame.py WALLPAPER WINDOW.png
   OUT.jpg --margin 0.07` (add `--shadow --width 1600` for Windows).
5. Check every image for personal paths, private media, clipping or stray
   prompts, then update `manifest.json`.

The wallpapers are not stored in this repository: the Catalina wallpaper is
Apple's and the Windows 10 wallpaper is Microsoft's. The website's press kit
carries the Windows one at `public/press/windows-desktop.jpg`.

`forge.png` and `library.png` in this folder are captures of the former Tk
interface (September 2026), kept only because older evidence records their
hashes.
