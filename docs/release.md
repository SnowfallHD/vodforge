# Releasing VODForge

This is the step-by-step guide for shipping a public release. The evidence rules
it relies on are defined in [the release gate](../engineering-quality/RELEASE_GATE.md)
and [the telemetry release gate](../engineering-quality/TELEMETRY_RELEASE_GATE.md).

A release is one source commit on `main`, built once, signed once, tested as the
exact signed files, and published unchanged. Rebuilding or re-signing after testing
creates new files and restarts testing.

## Preparing an independent fork

An independent distribution needs its own application identity, update feed and signing credentials. The checked-in workflow and scripts target the official product. Adapt and commit the following in your fork before running its first draft.

- Give the fork its own name, icons, macOS bundle identifiers, Windows installer AppId and application data directories so it can coexist with an official installation. See the [trademark policy](../TRADEMARKS.md) and [Windows installer definition](../installer_windows.iss).
- Point the [updater](../yt_downloader/updates.py), [draft workflow](../.github/workflows/release.yml), [Mac finalizer](../finalize_macos_release.sh), release notes and release checks at your repository. Replace the expected Mac team and Windows publisher in the updater **and its embedded installation helpers**. Preserve signature, timestamp, notarization and checksum verification. Test that your updater accepts your signed package and rejects a package signed by another publisher.
- In your GitHub `release` environment, configure Azure Artifact Signing for your own publisher. Set the workflow's `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_SIGNING_ENDPOINT`, `AZURE_SIGNING_ACCOUNT` and `AZURE_CERTIFICATE_PROFILE` variables. Configure the Azure federated identity for your repository and environment and grant it permission to sign with that profile.
- On your Mac, install your Developer ID Application certificate and private key in the signing keychain, and create your own notarytool keychain profile. In your fork’s shell wrapper, add `--identity "$MAC_SIGN_IDENTITY" --profile "$MAC_NOTARY_PROFILE"` to the invocation of the [Python finalizer](../scripts/finalize_universal_macos.py). Set those two variables locally to your certificate name and keychain profile. Update publisher checks in the packaging and QA tools to match your certificate.
- Review the desktop's network destinations, including feedback, announcements, privacy requests and updates. The workflow explicitly enables production telemetry when packaging. Disable integrations you do not operate in your fork, or configure and test them against your own services. A private QA profile alone does not redirect every service.
- The workflow downloads a previous Windows installer for upgrade testing. Point that step at your own signed baseline. For a first release, create a lower-version signed test baseline with your identifiers and test the upgrade from it. Once you have a published predecessor, also test the actual public upgrade.

Search the fork for upstream repository URLs, product domains, app identifiers and certificate identities before signing. Build and launch the unsigned packages first using the [Windows](../README.md#build-the-windows-app) and [macOS](../README.md#build-the-macos-app) build instructions. Then follow the draft and signing steps below with the adapted scripts.

## What a release publishes

| File | Who uses it |
| --- | --- |
| `VODForge-macOS-universal2-v<version>.dmg` | **The Mac download on the website and in the release notes.** Opens the single-icon installer window and installs one universal app that runs natively on Apple silicon and Intel Macs. |
| `VODForge-macOS-universal2-v<version>.zip` | In-app updates for VODForge 0.2.6 and later, whose updater asks for this file first. |
| `VODForge-macOS-arm64-v<version>.zip` | In-app updates for VODForge 0.2.5 and earlier on Apple silicon. Contains the universal app: see below. |
| `VODForge-macOS-x64-v<version>.zip` | In-app updates for VODForge 0.2.5 and earlier on Intel. Contains the universal app: see below. |
| `VODForge-Windows-Setup-v<version>.exe` | The Windows download, and Windows in-app updates. |
| `VODForge-Windows-Portable-v<version>.zip` | Windows portable download. |
| `SHA256SUMS.txt` | Checksums for every file above; in-app updates refuse files that don't match. |

The website and the GitHub release notes offer one Mac download, the DMG. The ZIP
files are attached to the release for in-app updates only; the notes mention them
but don't link them.

The universal app needs macOS 15 or newer on both Apple silicon and Intel
for the current official release. Don't lower that claim
without testing on the older OS, and never declare a minimum above what the files
inside need: until 0.2.9 the Apple silicon minimum was 26 for no technical reason,
and macOS refused to open the app or its installer on older Apple silicon Macs.

## Why the Apple silicon and Intel ZIPs still exist

Releases up to 0.2.5 shipped a separate app per architecture, and their built-in
updater only looks for `VODForge-macOS-arm64-v<version>.zip` or
`VODForge-macOS-x64-v<version>.zip`. They can't open a DMG. Many users don't update
often, so those installs will keep asking for these names for a long time.

The legacy ZIPs therefore contain **the same universal app** as
`VODForge-macOS-universal2-v<version>.zip`, under the old names. That works because
the 0.2.5 updater checks only that the app is VODForge, signed by our Developer ID
team, notarized and accepted by Gatekeeper. It doesn't check the architecture, and
it accepts files up to 4 GB. After one such update the user is on the universal
app, and its updater asks for the universal file from then on.

Maintain compatibility names while you support installed clients that request them. Verify the oldest supported updater can select, authenticate and install the replacement before retiring an asset.

## Before a release

Run these on the exact commit being released. A failure blocks the release; don't
waive it by rerunning until it passes.

1. **Connected services.** If your distribution ships a receiver, qualify its version registration, schema compatibility, consent refusal and retry behavior in your own test environment before rollout.
2. **CI.** The **Tests** workflow passes on all six test jobs (macOS, Windows and
   Linux, Python 3.11 and 3.13) and its **fast-static** job. That job runs
   `python scripts/fast_static_checks.py`: FAST's blocking style, type, security
   and dependency checks, with the same commands. The **Build Release Draft**
   workflow runs it again and builds nothing if it fails.
   Run `./engineering-quality/run release-preflight` on the candidate commit.
   It reads the push to `main`, identifies the workflow attempt and lists the
   result of each job. A missing, pending or failed job keeps the push check open.
   The draft workflow runs this check before packaging. If the push jobs are
   still running, wait for the result and rerun the failed draft job.
   The final release receipt reads GitHub again for the signed commit.
   Before signing, the preflight also collects the desktop tests selected for
   each release check and lists missing or newly added cases by name. Compare
   each difference with the behavior the tests exercise. Update the expected
   cases when the change is intentional and restore coverage if a regression
   test disappeared. The preflight also checks that each deliberate fault in
   the Library mutation tests matches exactly one place in the source.
   Run the same check locally before pushing with
   `./engineering-quality/run release-preflight --source-only`.
3. **Engineering-quality harness.** Run FAST before starting the draft, not after:
   it takes about 30 minutes, and a failure found once the files are signed means
   rebuilding, re-signing and testing again (0.3.0's FAST failed only after
   signing, on formatting and a scanner warning). On your build Mac:

   ```sh
   ./engineering-quality/run fast
   ./engineering-quality/run normal --output-dir engineering-quality/reports/<normal-id>
   ./engineering-quality/run deep --soak-jobs 100 \
     --e2e-result engineering-quality/reports/<e2e-id>/e2e-result.json \
     --output-dir engineering-quality/reports/<deep-id>
   ```

   Then freeze the final signed archive as a candidate, run the packaged journey
   against it, and bind everything with `release-receipt`. The exact commands are in
   [the release gate](../engineering-quality/RELEASE_GATE.md). The receipt must report
   every required check as passed.
4. **Telemetry journeys.** Run the isolated telemetry journey on the final signed
   Mac and Windows builds, plus the consent-denied and telemetry-off checks
   ([telemetry release gate](../engineering-quality/TELEMETRY_RELEASE_GATE.md)).
   FAST writes `telemetry-source-review.json` before it starts the test suite.
   Pushes and pull requests also list these event names in the CI job
   summary. A literal can appear in unrelated code. Trace each flagged name and
   any changed user control to its current action or computed
   producer. For a retired control, identify the older clients that can still send
   the event and record how to exercise the replacement in the signed app. Keep
   the original failed observation and rerun the affected check against the same
   package when the correction changes only the test.
5. **Hands-on testing on three machines**, using the final signed files. Start each
   with the unattended journey, `engineering-quality/runners/release_journey.py`. It
   drives the real app through the OS accessibility interface: a download killed
   mid-transfer, relaunch, a new download while the killed one is held, Resume,
   real YouTube MP4 and MP3, and a quit and reopen that must show no stale Paused
   item or leftover staging. It also compares Original audio with the source’s compressed
   packets and the recovered MP4’s decoded audio and video with an uninterrupted export.
   A separate run must exhaust a permanently missing segment, record the failure and
   leave the Library and saved files intact. The real retry backoff takes several minutes.
   For a direct YouTube recording, change or omit the version validator on a later
   range while keeping its size and timestamps plausible. Compare every Original
   audio packet to the uninterrupted source and verify the Library after relaunch.
   With translations off, rate-limit advertised original captions, then choose
   **Retry without captions** in Issues & Recovery. Verify the new MP4 contains
   video and audio, and the retry made zero subtitle requests.
   Review the failure invitation and cancel the form. The runner never presses Send.
   - **Apple silicon Mac:** install from the DMG, then
     `python engineering-quality/runners/release_journey.py --app /Applications/VODForge.app --output <folder>`
     (the terminal needs Accessibility permission; Screen Recording too for window
     images).
   - **Intel Mac:** install the same DMG and run the same journey on Intel hardware. For supplementary coverage, use `--arch x86_64` on Apple silicon and record that the test used Rosetta.
   - **Windows:** use the [Windows runner](../engineering-quality/runners/README.md) on a dedicated test desktop. Run once with the extracted portable application and once with the signed installer. The installer test temporarily changes uninstall registration and shortcuts.

   Then run `engineering-quality/runners/deletion_journey.py` the same way on each
   machine (Library deletion through the app's buttons, checked against the real
   Trash), and the 56 deletion-hierarchy cases against the real Trash:
   `VODFORGE_NATIVE_TRASH_RECEIPTS=<file> pytest tests/test_archive_trash_hierarchy.py`.

   On the signed Mac and Windows builds, repeat the failure invitation in the isolated
   preview profiles with usage analytics explicitly on and off. Use a single identified
   YouTube test video for the source-link checkbox. On a genuine terminal failure,
   verify that Report opens with diagnostics and the link unchecked, then cancel.
   In a fresh session dismiss the invitation and check that a later failure does not
   open it again. Actual feedback submissions belong in the local test receiver. The
   support endpoint is independent of the analytics preview setting.

   Then check by hand what the journey can't: Library, Watch playback, My Files and
   Issues & Recovery look right, full screen and the menu-bar reveal on the Macs, and
   window resizing.
6. **Updates and Repair (required by the release gate).** Most people get new
   versions only through the updater; if it breaks, they have to come back to the
   website, and most won't. On each of the three machines run
   `engineering-quality/runners/update_journey.py` twice against the final signed
   candidate, `--scenario install_on_quit` and `--scenario repair`, and pass all six
   results to `release-receipt` with `--update-result`. The baseline is an older
   signed build in an isolated folder; build it from the candidate's source with an
   older version number (for example `VODFORGE_BUILD_VERSION=<previous version>`) so
   it tests the updater being shipped. On the Macs the journey makes Xcode and the
   Command Line Tools unavailable to the app, as on most people's Macs; don't pass
   `--with-developer-tools` for gate evidence. Nothing is published for this test.
   Also update from the current public release on each machine, which proves the
   path existing installs take (on the Macs, that a 0.2.5 install accepts the
   universal app under its legacy name), and confirm saved history and media are
   untouched. No version should open a browser page on first launch: this
   version has no such step, and the website no longer answers the request
   0.2.9 and earlier made for it. If one opens, stop and find out why.
7. **Known defects.** `engineering-quality/acceptance/user-reported-defects.json` has
   no open item that this release claims to fix without packaged evidence.
8. **Release notes.** `.github/scripts/render_release_notes.py <version>` renders
   them; check the text describes this release.

## Performing the release

1. **Draft.** With clean, pushed `main`, run the **Build Release Draft** workflow in
   GitHub Actions with the version (for example `0.2.6`). It:
   - runs FAST's static checks (`scripts/fast_static_checks.py`) and stops if
     any fails;
   - builds and signs the Windows installer and portable ZIP with Azure Artifact
     Signing;
   - builds and tests an Apple silicon app and an Intel app on matching runners,
     and collects each one's FFmpeg, ffprobe and Deno with their libraries
     (`scripts/collect_macos_helpers.py`). These per-architecture apps stay
     workflow artifacts for QA and are not published;
   - builds the universal app from those helpers and a universal Python
     environment, smoke-tests it natively and under Rosetta, and attaches it as
     `VODForge-macOS-universal2-v<version>-unsigned-review.zip`;
   - creates a **draft** release. Nothing is public yet.
2. **Mac signing.** On the signing Mac, from clean `main` with the development
   environment installed (`./install_macos_dependencies.sh`):

   ```sh
   ./finalize_macos_release.sh <version>
   ```

   It downloads the unsigned universal app and runs
   `scripts/finalize_universal_macos.py`, which:
   - signs the app with Developer ID (no entitlements on either architecture),
     notarizes and staples it, and smoke-tests it natively and under Rosetta;
   - archives it as the universal update ZIP and copies that archive, byte for
     byte, to the two legacy names;
   - builds the **Install VODForge** app around the signed app, then signs,
     notarizes and staples it;
   - builds the DMG around the installer, then signs, notarizes and staples the
     DMG and checks that Gatekeeper accepts it.

   The script then uploads the DMG and the three update ZIPs, regenerates
   `SHA256SUMS.txt`, removes the unsigned review file and refreshes the release
   notes. Apple's notarization results are saved in
   `build/macos-release-receipt-v<version>.json`.
3. **Test the draft's files.** Run everything in "Before a release" against the files
   attached to the draft, not local rebuilds.
4. **Publish.** Publish the draft in GitHub. It becomes the latest release, and
   installed apps see the update within six hours or on **Check for updates**.
5. **Public readback.** Follow each published download, verify the checksums against the tested files and confirm your updater discovers the intended version. Update your distribution page and changelog. Review privacy disclosures for any changes to data handling.
