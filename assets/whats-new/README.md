# What’s New assets

The 0.4.0 showcase covers transcript search, saved playlist updates,
collections, choosing videos from a link and appearance. The second
recording starts in **Library → Playlists** and shows how **Find new videos**
selects additions to a saved playlist. Keep the separate **Review playlist**
recording for links in Forge and the welcome tour.

Each silent recording starts with the full desktop window,
zooms in on the controls and shows the result before returning to the opening
view. Record the actual Qt interface with fictional Library items, bundled
sample imagery and local caption or playlist data. The Appearance recording
opens **Choose image…**, selects a sample photo in the system file picker
and shows the same background in dark and light modes. Use an isolated
folder of sample photos. Keep personal folders, paths and recent files out
of the recording.

The visible demo plays automatically and loops. Navigation stays under the
reader's control. Switching apps pauses playback. Changing pages, hiding the
window or scrolling the demo out of view releases the decoder. Reduced motion
and video errors show a close-up of the key action.

The catalog and release switch live in `yt_downloader/whats_new.py`. Choose a fresh showcase ID when enabling a new set of highlights. An existing user sees it once after consent is settled and the app is idle. A new installation shows the welcome screen and can open What’s New from Help. Dismissal records only the showcase ID.

Record each workflow on both systems. Window controls, layout, file actions
and native dialogs can differ even when the steps are the same. The Mac
captures live in this folder and the Windows captures in `windows/`. Use
the same filenames in both sets. Each build includes only its own five
silent 1280 × 720 H.264 clips, opening posters, separate stills and manifest.
Keep each set under 12 MB.

Each manifest records the platform, hashes, dimensions, durations and the
frame chosen for each still. Compare both ends of each loop with its opening
poster and the still with its source frame. Check the controls and looping
in both packaged apps. Replacing a recording keeps the current showcase ID.
