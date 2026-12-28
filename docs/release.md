# Releasing VODForge

This is the step-by-step guide for shipping a public release. The evidence rules
it relies on are defined in [the release gate](../engineering-quality/RELEASE_GATE.md)
and [the telemetry release gate](../engineering-quality/TELEMETRY_RELEASE_GATE.md).

A release is one source commit on `main`, built once, signed once, tested as the
exact signed files, and published unchanged. Rebuilding or re-signing after testing
creates new files and restarts testing.

Apply the [public content check](../CONTRIBUTING.md#public-content-check)
before every commit. Before tagging or publishing, review the candidate tree,
commit range, release notes, assets, package contents and metadata. Keep raw
receipts and internal review material out of public attachments.

## Preparing an independent fork

Apply the [privacy and portability rules](README.md#privacy-and-portability)
to the fork and its release downloads. Inspect the contents of packaged files
and the text visible in screenshots before publishing.

An independent distribution needs its own application identity, update feed and signing credentials. The checked-in workflow and scripts target the official product. Adapt and commit the following in your fork before running its first draft.

- Give the fork its own name, icons, macOS bundle identifiers, Windows installer AppId and application data directories so it can coexist with an official installation. See the [trademark policy](../TRADEMARKS.md) and [Windows installer definition](../installer_windows.iss).
- Edit [distribution.py](../yt_downloader/distribution.py) in the fork. Set the GitHub repository, production site hostname, isolated HTTPS preview origin, Apple team ID and Windows certificate publisher. These values are packaged with the app and used by its updater and recovery helper. Run `python -m scripts.release_repository` from the checkout. The release tools check the fetch and push destinations of `origin` against the packaged repository. Hosted builds also check the repository running the workflow.
- For Windows signing, configure Azure Artifact Signing with a federated identity scoped to the fork’s GitHub `release` environment. Set the repository or environment variables `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_SIGNING_ENDPOINT`, `AZURE_SIGNING_ACCOUNT` and `AZURE_CERTIFICATE_PROFILE`. For local packaging with `-Sign`, export the last three settings and authenticate with your own Azure CLI account.
- On the Mac, install your Developer ID Application certificate and private key in the signing keychain. Create a notarytool keychain profile, then set `MAC_SIGN_IDENTITY` to the full name of your certificate and `MAC_NOTARY_PROFILE` to the local profile name. The finalizer requires both.
- Review the services your fork will operate. In `assets/posthog-public-config.json`, disable capture or supply your own provider project and its matching packaged project ID. The real-service QA harness separately pins its repository, readback database name and ID, and Worker in `engineering-quality/quality_harness/telemetry_target.py`. Configure these for your isolated test infrastructure before running hosted telemetry checks. Keep authentication, consent and signature validation in place.
- For a first stable release, attach a lower-version signed Windows baseline installer to a prerelease in your own fork. Set the GitHub variables `BOOTSTRAP_WINDOWS_BASELINE_TAG` and `BOOTSTRAP_WINDOWS_BASELINE_SHA256` to its tag and installer digest. The workflow runs the upgrade tests with that installer. Clear both variables after the first stable release so subsequent runs test upgrades from the latest published installer.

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

The universal app supports macOS 15 and newer on Apple silicon and Intel.
Check both slices of the [native dependencies](../engineering-quality/UNIVERSAL_MACOS.md)
when updating Python, Qt or the bundled helpers. A wheel's filename can advertise
an older OS than its binaries support. Open the finished app and installer on
the oldest supported system. Before raising the minimum, verify that existing
clients on older systems can keep their last working version.

## Why the Apple silicon and Intel ZIPs still exist

Releases up to 0.2.5 shipped a separate app per architecture, and their built-in
updater only looks for `VODForge-macOS-arm64-v<version>.zip` or
`VODForge-macOS-x64-v<version>.zip`. They can't open a DMG. Many users don't update
often, so those installs will keep asking for these names for a long time.

The legacy ZIPs therefore contain **the same universal app** as
`VODForge-macOS-universal2-v<version>.zip`, under the old names. The 0.2.5 updater
accepts files up to 4 GB and checks the app identity, Developer ID team,
notarization and Gatekeeper acceptance. It can install the universal app because
it does not require a particular architecture. Its notarization check runs
`xcrun stapler`. If that tool is missing, the old updater stops before replacement.
Users can [install the DMG](update-handoff.md#if-installation-fails) instead.
After the upgrade, the app asks for the universal ZIP directly.

Maintain compatibility names while you support installed clients that request them. Verify the oldest supported updater can select, authenticate and install the replacement before retiring an asset.

## Before a release

Run these on the exact commit being released. A failure blocks the release; don't
waive it by rerunning until it passes.

1. **Connected services.** If your distribution ships a receiver, qualify its version registration, schema compatibility, consent refusal and retry behavior in your own test environment before rollout.
2. **CI.** The **Tests** workflow must pass all 33 checks. Each of six platform
   and Python combinations runs [the full suite](../engineering-quality/README.md#commands)
   and has one required summary. The Apple silicon suite uses one job and
   each other combination uses five. The release checker reads the workflow
   for the candidate commit, so versions 0.4.0 through 0.4.2 still require
   their original 37 checks. The **fast-static** job runs
   `python scripts/fast_static_checks.py` for FAST's blocking public content,
   style, type, security and dependency checks. **Build Release Draft** runs it again
   before packaging.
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
3. **Engineering-quality harness.** Run both source gates on the build Mac
   before starting the draft. The combined command runs the shared tests once
   and requires both FAST and NORMAL to pass.

   ```sh
   ./engineering-quality/run fast --with-normal \
     --output-dir engineering-quality/reports/<source-id>
   ```

   After signing, freeze the signed archive as a candidate and run the packaged
   journey against it. Use its result for the 100-job DEEP run. Follow
   [the release gate](../engineering-quality/RELEASE_GATE.md#source-checks-for-a-release)
   to bind all the evidence with `release-receipt`. Every required check must pass.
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
   Use a controlled source to refuse the original captions, both with
   translation off and with a translation selected. Confirm one playable
   MP4, **Completed**, **No captions found** in File details, and no new issue.
   Next accept the original and return HTTP 429 for the translation. The
   MP4 must keep the original. Confirm one media transfer followed by one
   request per attempted track. Serve both tracks and decode samples of each.
   Reopen the app, change the language preference and verify the saved facts
   in Forge and Library. Repeat the same save and check the reused file.
   A media refusal or cancellation must never publish a successful download.
   Check older failed runs still offer the appropriate caption retry choices.
   Review the failure invitation and cancel the form. The runner never presses Send.
   - **Apple silicon Mac:** install from the DMG, then
     `python engineering-quality/runners/release_journey.py --app /Applications/VODForge.app --output <folder>`
     (the terminal needs Accessibility permission; Screen Recording too for window
     images).
   - **Intel Mac:** install the same DMG and run the same journey on Intel hardware. For supplementary coverage, use `--arch x86_64` on Apple silicon and record that the test used Rosetta.
   - **Windows:** use the [Windows runner](../engineering-quality/runners/README.md) on a dedicated test desktop. Run once with the extracted portable application and once with the signed installer. Verify that the installer and updater receipts confirm restoration of the original uninstall entry and shortcuts before continuing.

   Then run `engineering-quality/runners/deletion_journey.py` the same way on each
   machine (Library deletion through the app's buttons, checked against the real
   Trash), and the full deletion-hierarchy suite against the real Trash.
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
   Also update from the current public release on each machine and confirm
   saved history and media are untouched. If checking 0.2.5 on a Mac, verify
   it requests the right legacy ZIP and leaves the old app intact if `stapler`
   is unavailable. Use a separate run with the tool to test legacy installation.
   No version should open a browser page on first launch. This
   version has no such step, and the website no longer answers the request
   0.2.9 and earlier made for it. If one opens, stop and find out why.
7. **Known defects.** `engineering-quality/acceptance/user-reported-defects.json` has
   no open item that this release claims to fix without packaged evidence.
8. **Release notes.** `.github/scripts/render_release_notes.py <version>` renders
   them; check the text describes this release.

## Performing the release

1. **Draft.** With clean, pushed `main`, run the **Build Release Draft** workflow in
   GitHub Actions with the version (for example `0.2.6`).
   - The workflow verifies the push, tests the release harness and runs FAST's
     static checks. A failure stops packaging.
   - The macOS 15 builder runs `./build_macos.sh --source-checks`, collects
     the Apple silicon tools on that machine and assembles the
     [universal app](../engineering-quality/UNIVERSAL_MACOS.md) with the pinned
     Intel tools. It tests both architectures and Deno's signing requirements
     before packaging `VODForge-macOS-universal2-v<version>-unsigned-review.zip`.
   - If a runner never started, inspect the annotations and rerun the affected
     job and its dependents on the same commit. A test failure needs diagnosis.
   - After the universal job succeeds, verify the commit and approve the
     `release` environment. The workflow builds and signs the Windows installer
     and portable ZIP with Azure Artifact Signing, tests the upgrade and creates
     the unpublished draft. Confirm the approval still appears on the successful
     run before signing the Mac files.

   For private packages only, select `artifacts_only`. The Windows-only path
   can run independently. Standalone Mac builds are available for QA in this
   mode. Use `qa_macos_only` with `qa_intel_only` to isolate the Intel build.

2. **Mac signing.** On the signing Mac, from clean `main` with the development
   environment installed (`./install_macos_dependencies.sh`):

   ```sh
   ./finalize_macos_release.sh <version> <approved-run-id>
   ```

   Use the numeric ID from the approved **Build Release Draft** run URL. Configure a required reviewer on the GitHub `release` environment before dispatch. For a personal repository, its owner must approve. The Mac checks that GitHub recorded that approval on a successful release workflow for the local commit on main. It hashes the downloaded unsigned ZIP and checks its name and SHA-256 against the checksum saved separately by the universal build in that run. Missing or expired evidence stops signing.

   GitHub drops the recorded approval when any job in the run is rerun. Approve
   the Windows job only after both Mac jobs have finished. If a Mac job is
   cancelled before that, cancel the run and start a new one.

   After verification it runs
   `scripts/finalize_universal_macos.py`, which:
   - signs the app with Developer ID (no entitlements on either architecture) and
     the bundled Deno with the two executable-memory entitlements it needs
     (see [Universal Mac app](../engineering-quality/UNIVERSAL_MACOS.md)), then runs
     a script with the signed Deno on both architectures (`deno --version` passes
     even when its JavaScript engine cannot start),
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
