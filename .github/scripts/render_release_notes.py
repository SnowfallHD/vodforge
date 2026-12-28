#!/usr/bin/env python3
"""Render the VODForge GitHub Release notes for one version."""

from __future__ import annotations

import argparse
import re

# Invoked by path from CI and the Mac finalizer.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from yt_downloader.distribution import GITHUB_REPOSITORY as REPOSITORY

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$")

# Highlights per public version. Add an entry before rendering a new release so
# published notes never fall back to another version's text.
HIGHLIGHTS = {
    "0.4.2": """- If YouTube asks you to sign in or repeatedly refuses a download, VODForge now explains when **YouTube access** can help and takes you straight to the setting.
- A playlist or list of links stops after three consecutive bot checks or refusals. If YouTube repeatedly returns no video formats with the same player warning, VODForge suggests checking for an update or trying later.
- To finish a partially saved list, select it in Forge and choose **Retry → Retry remaining**. VODForge uses your current YouTube access choice, keeps the original output settings and skips files it can verify.
- You can open the whole list in **Issues & Recovery** even after some videos have been saved. You can also retry one failed video first, then finish the rest of the playlist.""",
    "0.4.1": """- On Mac, fixed the main cause of refused YouTube downloads and missing formats. The part of VODForge that solves YouTube’s player check could not start in the signed app.
- When your connection drops, VODForge now waits and tries again, and keeps the parts it already has. Before, it gave up on a video after three dropped connections.
- If the connection stays down, a playlist or list of links now stops with a clear message instead of failing every remaining video.
- A finished download is no longer rejected when another program, such as a backup or sync tool, touches the file while VODForge checks it.
- Videos whose last caption ends just after the picture no longer fail their final check.
- If a power cut damages your Library list, VODForge restores the items it can still read, keeps the damaged file and carries on. Before, it refused every new download. The list is now also saved in a way that survives a power cut.
- If saved data can’t be read, you can still install an update.
- Videos with an odd width or height can now be converted.
- Updated bundled components, including the YouTube solver’s runtime on Intel Macs (Deno 2.9.10).
""",
    "0.4.0": """- Search what was said in a saved video. Open **Transcript** in the player, search the saved captions and pick a line to jump to that moment.
- Catch up on a saved playlist. In **Library → Playlists**, open a playlist and choose **Find new videos** to pick what to download. A channel page can also list that channel’s videos and playlists.
- Each channel appears once in Library and Watch, with its saved playlists above its videos.
- Organize saved media into collections, and check a playlist against the files you already have. **Check files** finds missing or changed copies, and you can export a playlist as an M3U8 list or a report.
- Light and dark mode for every theme, with a switch in **Settings → Appearance**. You can also use your own picture as the background.
- Watch has a focused player with a mini player that stays with you while you browse. Settings are grouped by task.
- A welcome tour for new installs, and a **What’s new** tour with short recordings. Both are available again from **Settings → Help**.
- **Ignore playlists** is on by default for a link that has both a video and a playlist. Turn it off, or choose **Review playlist**, to pick videos from the list.
- A video now saves as **Completed** when YouTube can’t supply its captions. File details show which caption languages were saved, and you can retry captions for one download.
- **Source copy** saves the selected video and audio in MP4 without re-encoding, when the source allows it.
- If a saved file is missing, **Redownload** replaces that copy and keeps its notes and collections.
- Updated the YouTube download component (yt-dlp 2026.12.12).
- Many layout fixes: Forge fills wide windows, dialogs stay sharp at 100% scaling on Windows, and the Mac toolbar keeps search visible when the window narrows.
""",
    "0.3.1": """- Choose which videos to save from a playlist. VODForge remembers your selection and the original playlist positions when you resume or retry.
- Supported downloads can fetch up to four parts at once. When you resume a supported HLS download, VODForge can reuse the completed parts after verifying that the source still matches.
- Activity opens at the latest entries in long logs, and Library draws fewer offscreen cards. Scrolling follows the same mouse-wheel setting across tabs and preserves precise trackpad movement.
- On Windows, VODForge schedules redraws independently of the display driver's refresh notifications so the window can keep updating after a driver restart.
- Removing a retry from the queue preserves the paused download’s progress. If the server cannot supply a required part after retries, VODForge marks the download as failed and keeps the incomplete export out of your Library.
- When a translated subtitle causes a download to fail, open **Retry → Change settings** to choose another language or turn translation off for that download.
- A failed download can now offer **Report…** or **Dismiss**. You choose whether to attach diagnostics or the video link. With usage analytics enabled, failure reports can distinguish an empty list of formats from a list without a usable match. Usage analytics never include the video link.
- Long video titles wrap above the player and suggestions in Watch. On Windows, the running app uses the VODForge window icon.
""",
    "0.3.0": """- Updated the YouTube download component (yt-dlp 2026.11.23). It fixes downloads that failed with “no downloadable video” after a change on YouTube. When a failure does come from YouTube’s player check, VODForge now says so and suggests checking for updates, instead of pointing to browser access.
- When YouTube refuses a transfer partway through, VODForge gets a fresh link once and continues. When YouTube is limiting requests, it says so and asks you to wait.
- A video that failed inside a playlist now shows why in Issues & Recovery and can be retried on its own.
- Quitting while downloads are running or waiting now asks first and says they will be paused. The Run Deck offers **Resume all** when you come back.
- Removing a run that saved no files now works while downloads are running, and the remove window says exactly what will happen: files go to the Trash or Recycle Bin, an unfinished download is deleted, or nothing changes.
- On Windows, Edge, Chrome, Brave, Opera, Vivaldi and Chromium are no longer offered under **YouTube access**, because Windows locks their saved sign-ins while they run. Use Firefox or a cookies.txt file instead.
- Apple silicon Macs on macOS 15 can now open VODForge. Before, macOS asked for macOS 26 without a reason.
- Switching between Library, Watch and Forge is faster, menus open faster and line up with the button that opened them, and right-click menus open at the pointer. Tooltips now appear where your pointer is.
- With **Original audio**, Options now shows what is saved (the source audio, unchanged) instead of settings that don’t apply to it.
- Turning **Share usage analytics** off, or answering **No thanks**, now stops every analytics request, including anonymous counts. VODForge no longer opens a browser page on first launch.
""",
    "0.2.9": """- On Macs without Apple’s developer tools (Xcode), which is most Macs, in-app updates and **Repair VODForge** now finish. Before, they failed after downloading. If your Mac is on 0.2.8 or earlier and its updates fail, install this version once from [getvodforge.com](https://getvodforge.com); later updates install by themselves.
- When an automatic update fails in the background, VODForge now opens the update window with **Repair VODForge** instead of retrying silently.
- On Windows, an update no longer reports a failure when antivirus software briefly opens the updater’s files, so it installs on the first try.
""",
    "0.2.8": """- When YouTube asks VODForge to confirm you’re not a bot, a window now explains what happened and how to fix it, with a button that opens **YouTube access** in Settings. A playlist stops after three videos in a row are blocked instead of trying every remaining video.
- After a crash, a paused download can now be resumed or removed. Before, **Remove** failed and the paused item could stay after **Resume**.
- VODForge can now show short notices from getvodforge.com, such as news about updates. Each one appears once, and only when nothing is downloading.
""",
    "0.2.7": """- When a new version is available, VODForge now shows it in a window as soon as you open the app. With automatic updates on, the update still installs when you quit.
- A downloaded update is now kept until you quit. Before, a later update check could discard it, so quitting installed nothing.
- On Windows, opening VODForge while it’s already running now works.
- On Windows, saving settings and the Library no longer fails when another program, such as antivirus software, briefly holds the file open.
- Pressing **Preview metadata** with an empty link box now closes Settings and shows why, instead of seeming to do nothing.
- A local conversion that finishes just as you quit is now saved to the Library.
- When analytics is on, failure reports name the cause more often (for example age-restricted, members-only, region-blocked or a browser cookie problem), and a slow connection at launch no longer loses analytics or asks for your choice again.
""",
    "0.2.6": """- One Mac download: a single installer for every Mac. It installs a universal app that runs natively on Apple silicon and Intel.
- The Mac toolbar is now drawn by macOS, so in full screen it keeps its size and slides with the menu bar.
- Interrupted single downloads and URL batches return as Paused, with Resume in Forge and Run Deck. Resume keeps the run’s saved settings and destination; batches continue with the remaining URLs and retain earlier results and issues.
- URL batches show the current video’s title and thumbnail and progress across the whole list. Paused batches retain their last thumbnail, with a VODForge placeholder when none was fetched.
- Watch’s Recently Added rail and See All now share newest-first ordering. See All sits beside the rail heading as a text link.
- Retry opens a choice of the same settings or the selected item’s expanded recovery settings. Recovery uses the shared folder control and keeps the inspector within its column.
- Custom Options keeps selections open, hides the unused CRF or CBR field, and scrolls expanded selectors into view. All runs remains open when hovering over its action controls.
- On Windows, downloads now work when antivirus software or a company network checks secure connections.
- On Windows, fixed a rare case where every download was refused after a restart.
- Updated the YouTube download component (yt-dlp 2026.10.26), with browser impersonation support, and the bundled certificate list, which includes a security fix.
- Usage analytics are optional and can be turned off in Settings with **Share usage analytics**. In the European Economic Area, the UK and wherever the region can’t be determined, VODForge asks first and analytics stay off unless you agree. Analytics never include links, video titles, file names or paths. See [Privacy](https://getvodforge.com/privacy/) for details.
- When analytics is on, failure reports say more about why a video couldn’t be downloaded (for example age-restricted, private, members-only, region-blocked or not yet live), so these problems can be fixed faster.
""",
}


def asset_url(version: str, filename: str) -> str:
    return f"https://github.com/{REPOSITORY}/releases/download/v{version}/{filename}"


def render_release_notes(version: str, *, draft: bool = False) -> str:
    if not VERSION_RE.fullmatch(version):
        raise ValueError("Version must use semantic versioning, for example 1.2.3.")
    highlights = HIGHLIGHTS.get(version)
    if highlights is None and not draft:
        raise ValueError(
            f"Add the {version} highlights to HIGHLIGHTS before rendering final notes."
        )

    mac_dmg = f"VODForge-macOS-universal2-v{version}.dmg"
    windows_installer = f"VODForge-Windows-Setup-v{version}.exe"
    windows_portable = f"VODForge-Windows-Portable-v{version}.zip"
    draft_notice = ""
    if draft:
        draft_notice = (
            "> **Release-team draft:** Do not publish until the Mac DMG and update "
            "files have been Developer ID signed, notarized, stapled and verified, "
            "the checksums regenerated, and these notes finalized.\n\n"
        )
    whats_new = f"\n## What’s new in {version}\n\n{highlights}" if highlights else ""

    return f"""{draft_notice}## Download VODForge

### Mac

[Download VODForge for Mac]({asset_url(version, mac_dmg)})

One download for every Mac. Open it and double-click **Install VODForge**; it sets up a version that runs natively on Apple silicon and Intel Macs with macOS 15 or newer.

### Windows

**Recommended:** [Download the Windows installer]({asset_url(version, windows_installer)})

[Download the portable Windows version]({asset_url(version, windows_portable)}) only if you specifically do not want an installed app.

Already using VODForge? It updates itself: choose **Check for updates**, or wait for the update prompt.
{whats_new}
Checksums for every download are available in `SHA256SUMS.txt` below. The Mac ZIP files are in-app update files: `VODForge-macOS-universal2` for VODForge 0.2.6 and later, and `VODForge-macOS-arm64` and `VODForge-macOS-x64` (the same app under the names older versions look for) for 0.2.5 and earlier. New installs should use the Mac download above.
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("--draft", action="store_true")
    args = parser.parse_args()
    print(render_release_notes(args.version, draft=args.draft), end="")


if __name__ == "__main__":
    main()
