# Packaged-app UI driver protocol

## Unattended pre-release journey

`release_journey.py` runs one packaged app through the pre-release journey
without anyone at the keyboard: hard kill mid-download, relaunch, a new
download while the interrupted run is held, Resume, and real YouTube MP4 and MP3.
It checks a controlled Original audio export against the source AAC packets.
A recovered middle HLS segment must produce the same decoded video and audio as
an uninterrupted MP4. After a normal quit and reopen, a permanently missing
segment must fail and leave the existing Library and downloads intact. The
runner opens the optional feedback form and cancels without sending anything.
It finds controls by accessible name (macOS
Accessibility, Windows UI Automation through pywinauto), dismisses prompts a
user would, and probes every saved file with the app's own ffprobe. State lives
in the output folder and telemetry is off. On Windows, run it through
`windows-release-journey.ps1` (interactive-session task; `-Installer` for the
signed installer with the PC's registration restored afterwards). This journey
replaces the per-commit native controller scripts earlier rounds wrote by hand;
the screenshot-backed recorder below remains for release receipts.

For installer and updater journeys, use a fresh job ID on an idle test
desktop. The worker saves the existing uninstall entry and verifies copies
of any shortcuts before it starts. A failed backup stops the test. An
initially absent entry or shortcut stays absent after cleanup. Check
`passed` and `registration_restored` in `receipt.json` before the next run.
If restoration fails, keep the job folder and its `registration-backup`
until you reconcile the reported problems with the original desktop state.

For a longer sample, pass `--youtube-url <url>`. Its MP4 step gives the encoder
another five minutes from the last observed growth of the temporary output,
up to 30 minutes total. Only a new, completed Library file for the requested
source and format passes. The standard sample keeps its five-minute limit.

On an Apple silicon Mac, `--arch x86_64` runs a universal app as Intel code
under Rosetta and fails unless macOS reports the process as translated
(`P_TRANSLATED`); the result records `app_arch` and, at launch, `rosetta`.

`mac-remote-journey.sh <tailscale-machine> <user> <app> <folder>` runs the
journey on a Mac you control using its machine name and login user. It pins the host key Tailscale reports, keeps everything on the
remote side in `~/VODForgeQA` (app copy, harness, a uv-managed Python 3.13 with
pyobjc, the run), stops early if SSH sessions there lack Accessibility
permission, and copies `journey-result.json` back. The remote Mac's own
VODForge install is not touched.


`deletion_journey.py` deletes saved media through the app's own Library
buttons (Details, More actions, Move media to Trash) in the same isolated
profile: one YouTube video saved as MP4, MP3 and Original audio under one
channel. It checks that deleting one item keeps the channel, that an emptied
sibling folder doesn't keep it, and that a user's own file does. Every moved
file is found in the real Trash or Recycle Bin at the path the app recorded,
compared with the original, and taken back out. Run it like the release journey;
remotely with `JOURNEY=deletion_journey.py mac-remote-journey.sh ...` or
`windows-release-journey.ps1 -Journey deletion_journey.py`.

`update_journey.py` updates an older signed build (the baseline) to the release
candidate through the app's own updater, against a local QA update feed, with
telemetry sent only to the preview service. `--scenario install_on_quit` lets the
automatic update download and verify, quits, and requires the candidate to open;
`--scenario repair` fails the first download and requires **Update needs
attention** and a working **Repair VODForge**. Both then reopen with a newer
version served to check the update window on launch. On a Mac it hides Xcode and
the Command Line Tools from the app, as on most people's Macs; on Windows it holds
the helper's ready file open, as antivirus software can. Run it on each machine
(`mac-remote-journey.sh` with `JOURNEY=update_journey.py`, or
`windows-release-journey.ps1 -Journey update_journey.py`); the release gate needs
all six results.

Each run waits for a new helper receipt for the candidate version, then checks
the installed version and reopens the app. A failed receipt stops the test and
identifies the stage. Keep the original receipt and check that the app and any
helper have exited before retrying in a fresh folder. The final offer uses the
same package under a newer label to test the dialog. The runner waits for any
helper the offer started. Rejection of that deliberately mismatched label is
expected and stays separate from the actual upgrade.

For update and repair fault checks, build a previous-version QA package from the
candidate source. The release workflow's `artifacts_only` and `qa_windows_only`
inputs build the signed Windows test package. On macOS, prepare the previous
version from the verified unsigned archive before final signing. The separate
public-upgrade check starts with the actual previous public release and verifies
its saved files after the upgrade. Job IDs for `windows-release-journey.ps1` allow letters,
digits and hyphens only, and `-Installer` needs an install folder that doesn't exist.

`VODFORGE_NATIVE_TRASH_RECEIPTS=<file.jsonl> pytest tests/test_archive_trash_hierarchy.py`
runs the deletion-hierarchy suite through the real system Trash on macOS or
Windows instead of a stand-in folder, writing one receipt per file.

## Reproducing a Windows test failure

`windows-dev-tests.ps1 -Source <checkout> -Tests <a,b,...>` runs pytest on the
Windows test PC the way CI does (offscreen, software Qt). It fails with exit 2
if the account's real VODForge folder changed during the run: tests on that PC
run as its real user, so restore the profile first if that ever happens.

## Windows test desktop probes

Use a dedicated Windows test account. The runners default to
`%LOCALAPPDATA%\VODForgeQA`. Choose a short, absolute local directory if
the test paths may reach the platform's length limit.

| Runner | Workspace setting |
| --- | --- |
| `windows-bootstrap.ps1`, `windows-installer-qa.ps1`, `windows-interactive-qa.ps1` | Pass the same `-QaRoot` for source archives, tools, installations and results. |
| `windows-release-journey.ps1` | `-QaRoot` sets the parent for runs and tools. Use `-Python` to select an interpreter outside `tools\journey-venv`. |
| `windows-dev-tests.ps1` | `-RunRoot` overrides the `runs\devtest` directory. |
| `windows-update-qa.ps1` | `-OutputDirectory` overrides the `update-journeys` directory. |

The two interactive controllers pass the chosen workspace to the worker.
Bootstrap checks the Git archive's SHA-256, builds a development executable
with analytics disabled by default and records the executable hash.
The installer runner replaces the test account's registration. Use it only
on an authorized test machine. It verifies the Inno Setup publisher before
installing the compiler.

`windows-interactive-qa.ps1 -SourceCommit <40hex> -JobId <32hex> -Suite <suite>`
creates a disposable task in the logged-in interactive session (never session
0). Use `native` for source Qt consent and popup tests, `browser` for a loopback default-browser handoff, or `app` for a packaged close and relaunch. Read `runs/<JobId>/receipt.json`, the suite-specific
receipt/log, and screenshots before concluding success. Dispatch success is
not test success. After completion, unregister only that exact task. Preserve
failed evidence and use a fresh JobId for retries. Do not stop unrelated apps.

For packaged playback, use `windows-release-journey.ps1` with a verified
portable installation or signed installer. For packaged consent, use the
telemetry journey and correlate its event IDs with the isolated receiver.
[Telemetry release gate](../TELEMETRY_RELEASE_GATE.md)

## Canonical full-app recorder

`./engineering-quality/run packaged-e2e --candidate <candidate-artifact.json>` freshly extracts the frozen candidate ZIP, then launches the real packaged VODForge application with isolated state, a loopback legal-media origin, and a versioned evidence session. It deliberately does not replace VODForge's UI or worker with test doubles.

Do not drive the app until `session.json` reports `driver_ready: true`. At that point the direct child PID, process group, executable path/hash, full bundle tree, runtime version, environment, state paths, nonce, and app-written startup attestation agree. The window title contains the launch-specific token from `current_launch`.

The current macOS driver is automation-assisted: use a visible desktop driver to perform each instruction in `session.json`, capture the resulting VODForge window, and record the event in the exact listed order:

Use the app's real-user `Command+1`, `Command+2`, and `Command+3` shortcuts to select Forge, Library, and Activity. The Library screenshot must visibly show the completed item; sending `Command+2` is navigation, not evidence by itself.

```bash
./engineering-quality/run record-e2e-event \
  --session engineering-quality/reports/<session>/session.json \
  --event app_visible \
  --screenshot /path/to/current-vodforge-window.png \
  --window-pid <current_launch.pid> \
  --window-owner-pid <CoreGraphics-owner-pid> \
  --window-id <CoreGraphics-window-id> \
  --window-title-token <current_launch.window_token>
```

The recorder independently queries CoreGraphics for that native window ID and accepts the event only when the onscreen application-layer window's owner PID and exact nonce-bearing title match the attested launch. It then copies the screenshot into the session, hashes it, timestamps the event, rejects duplicates/out-of-order events, and updates `driver-events.json`. `restart_requested` is the only non-visual control event and can request relaunch atomically; it still requires the current launch/window identity arguments:

The same event recorder supports an attested Windows driver session. Its native
witness uses Win32 to verify the live top-level HWND, owning PID, exact title and
visible bounds. Process identity retains executable hash, creation time, direct
parent, isolated environment and startup-attestation checks; POSIX process groups
are not asserted on Windows. The Windows driver owns normal process shutdown and
relaunch. It must not invoke the Mac process-group cleanup routines. The driver
must prepare the actual session from `attest_owned_launch` and never invent
verified flags. Use the declared engineering-quality dependencies and an isolated
QA temp directory. Separate Windows player and dialog captures ask the verified window to paint its own pixels with PrintWindow. The recorder rechecks the window identity after capture.

```bash
./engineering-quality/run record-e2e-event \
  --session engineering-quality/reports/<session>/session.json \
  --event restart_requested \
  --window-pid <current_launch.pid> \
  --window-owner-pid <CoreGraphics-owner-pid> \
  --window-id <CoreGraphics-window-id> \
  --window-title-token <current_launch.window_token> \
  --control-action relaunch
```

After `restart_observed`, request the final normal quit with `--control-action finish` on that visible event. A receipt is not accepted merely because event names exist: the collector validates order, timezone-aware timestamps, native window receipts, screenshots and hashes, two clean launches, immutable candidate/archive/bundle identity before and after the journey, bundled ffprobe readability, pipeline diagnostics, persistent history, stable output hashes, and cleanup.

This recorder standardizes evidence collection; it is not itself a UI automation engine, and the tier stays explicitly automation-assisted: missing UI evidence is reported as a gap, never replaced by headless success. For unattended pre-release testing, `release_journey.py`, `deletion_journey.py` and `update_journey.py` (above) drive the Qt app through the OS accessibility interface.
