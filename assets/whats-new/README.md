# What’s New assets

The 0.4.0 showcase covers transcript search, playlist review, collections
and appearance. Each silent recording starts with the full desktop window,
zooms in on the controls and shows the result before returning to the opening
view. Record the actual Qt interface with fictional Library items, bundled
sample imagery and local caption or playlist data. The Appearance recording
opens **Choose image…**, selects a sample photo in the macOS file picker
and shows the same background in dark and light modes. Use an isolated
folder of sample photos and hide the sidebar when recording. The file
picker follows the operating system on each platform.

The visible demo plays automatically and loops. Navigation stays under the
reader's control. Switching apps pauses playback. Changing pages, hiding the
window or scrolling the demo out of view releases the decoder. Reduced motion
and video errors show a close-up of the key action.

The catalog and release switch live in `yt_downloader/whats_new.py`. Choose a fresh showcase ID when enabling a new set of highlights. An existing user sees it once after consent is settled and the app is idle. A new installation shows the welcome screen and can open What’s New from Help. Dismissal records only the showcase ID.

Package each silent 1280 × 720 H.264 clip, its opening poster and a separate
still on Mac and Windows. The manifest records hashes, dimensions, durations
and the frame chosen for each still. Compare both ends of the loop with the
opening poster and the still with its source frame. Check the controls and
the loop in both packaged apps.
