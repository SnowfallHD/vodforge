# What’s New assets

The 0.4.0 showcase covers transcript search, playlist review, collections
and appearance. Each silent clip shows the actual desktop controls with
fictional Library items, bundled sample imagery and local caption or playlist
data. The poster matches the outcome at both ends of the clip.

Select the picture or **Play demo** to watch once. Select it again or choose
**Stop demo** to return to the poster. Changing pages releases the decoder.
With reduced motion enabled, the dialog shows the outcome without playback.

The catalog and release switch live in `yt_downloader/whats_new.py`. Choose a fresh showcase ID when enabling a new set of highlights. An existing user sees it once after consent is settled and the app is idle. A new installation shows the welcome screen and can open What’s New from Help. Dismissal records only the showcase ID.

List each clip and poster in the Mac and Windows package inputs. The manifest records their hashes, dimensions and clip durations. Check the first and final frames against the poster and exercise the controls in both packaged apps.
