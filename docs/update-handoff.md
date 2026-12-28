# How updates install and recover

VODForge verifies an update while the app is open. A separate helper waits
for that exact app process to exit before replacing its files. Passing the
verified update to this helper is called the **handoff**. Starting the helper
does not establish that installation succeeded.

## Choose when to install

| Action | What happens |
| --- | --- |
| Leave **Update automatically** on | VODForge downloads the update in the background. A normal quit installs a ready update and leaves the app closed. |
| Choose **Install now** | VODForge uses the same download, waits for media work to finish and restarts after installation. |
| Turn automatic updates off | New versions are still announced. Automatic installation stops. Explicit requests to install or repair remain available. |
| Cancel quitting or force the app to stop | Automatic installation cannot start. The next launch can recheck a cached download against the official release. |

A downloaded update can be offered again at startup. Hiding the offer leaves
the automatic update setting unchanged.

## What the app verifies

The [updater](../yt_downloader/updates.py) selects the platform package and
checks its size, SHA-256 and platform signature. Partial downloads cannot be
installed. Cached files must pass validation again before use.

The [Qt session](../yt_downloader/qt_quick/update_session.py) coordinates
downloads and the helper. The [application](../yt_downloader/qt_quick/main.py)
authorizes automatic installation only during normal quit, after saving state.
Active or queued work, an unresolved recovery, a failed settings read or an
unsafe destination prevents automatic replacement. A lock protects each
installation against concurrent replacement.

- **Windows** checks the publisher and installer, targets the running copy's
  folder and checks the installed version. The hidden helper records the
  result. Older updaters use the installer's compatibility path to close only
  the matching copy. A failed installation does not guarantee a full rollback.
- **macOS** verifies the signed bundle and replaces the installed copy. If a
  requested relaunch fails at the launch command, the helper can restore the
  previous bundle.

## If installation fails

**Updating from 0.2.5 on a Mac**

If you see **Update needs attention**, quit VODForge and download the universal
Mac DMG from [GitHub Releases](https://github.com/SnowfallHD/vodforge/releases/latest).
Open the DMG and double-click **Install VODForge**. Choose **Replace** to update
the existing app in Applications. The 0.2.5 updater relies on Apple's `stapler`
tool to check the ZIP. The current installer works without developer tools.

Use **Technical details** to inspect the failed step locally. Choose **Repair
VODForge** where offered to fetch and verify the latest stable package. Repair
backs up saved app data and checks it before relaunch. It leaves media in place.
A failed preservation check stops automatic recovery and retains the backup.

If the update check fails, choose **Download page** to open the latest
GitHub release. Windows recovery calls this **Open download page**. Install
into the same folder without uninstalling first. Follow the
[privacy rules](README.md#privacy-and-portability) before sharing diagnostics.

## Verifying a change

- [Automatic update tests](../tests/test_automatic_updates.py) cover normal
  quit, cancellation and the no-relaunch behavior. [Qt session tests](../engineering-quality/tests/test_qt_update_session.py)
  cover active work, helper failures and repair.
- [Helper tests](../engineering-quality/tests/test_update_handoff_runtime.py)
  exercise failures using controlled substitutes for system tools.
- The [Windows upgrade check](../engineering-quality/runners/windows-update-qa.ps1)
  runs signed installers in a disposable interactive account. It changes that
  account's shortcuts and uninstall registration.
- Follow the [release guide](release.md) for signed upgrade and repair checks.
  Verify the installed version, executable identity, saved data and expected
  restart behavior. Keep the installation and relaunch outcomes separate.
