# Universal macOS app and DMG

The public Mac download is a DMG that installs one universal2 `VODForge.app`
with native arm64 and x86_64 binaries. The legacy Apple silicon and
Intel ZIP names keep carrying that same universal app so VODForge 0.2.5 and earlier
can still update. The release-facing plan is in [Releasing VODForge](../docs/release.md).

Both architectures need macOS 15 or newer. Until 0.2.9 the Apple silicon minimum
was macOS 26, which no code required, and macOS refused to open the app and its
installer on Apple silicon Macs that had not upgraded. The release workflow now
opens both through LaunchServices on a macOS 15 Apple silicon runner, and
`scripts/check_macos_minimum.py` fails when a stated minimum differs from what the
files need.

The Mac build uses PySide6 6.11.3. The 6.12.0 and 6.12.1 wheels have macOS 14
tags, but their Python bindings declare macOS 26 on both architectures. Check
the load commands of the bindings and Shiboken as well as the Qt frameworks
before unifying the pins. Existing updaters choose one universal ZIP for all
Macs, so a higher minimum also needs a compatible updater rollout.

The draft workflow builds the unsigned universal app. The Mac finalizer signs and notarizes the app, installer and DMG. Verify each release on Apple silicon and Intel using the [release guide](../docs/release.md).

## How the release builds it

The macOS 15 job checks the build inputs, runs the complete source suite and
collects the Apple silicon helpers in one checkout. The only app bundle built
for the draft is the universal app. A separate single-architecture app is
available in the artifacts-only QA workflow.

| Step | Where | What it does |
| --- | --- | --- |
| 1. Helpers per architecture | `scripts/collect_macos_helpers.py` on the Apple silicon runner; `scripts/extract_intel_helpers.py` for Intel | Copies FFmpeg, ffprobe and Deno plus every non-system library they load into a flat folder, stored under the names the loader asks for. The Intel FFmpeg and ffprobe come from a published VODForge release and the Intel Deno from Deno's official release, because Homebrew no longer provides ready-made Intel packages. Both are pinned by SHA-256 and change only when a pin changes. |
| 2. Universal Python | `scripts/create_universal_python_env.py` | Installs the pinned python.org universal2 Python (SHA-256 and Apple signature checked), creates a virtual environment, downloads each dependency for both architectures at the same version, and fuses packages that only publish separate arm64 and x86_64 wheels into universal2 wheels. Refuses any package whose architectures differ in more than compiled code. Checks that both architectures import the app's dependencies. |
| 3. Universal helpers | `scripts/assemble_universal_helpers.py` | Combines the two helper folders with `lipo` and rebases each library reference. It keeps the distinct ARM x265 ABI 217 and Intel ABI 216. It never merges finished apps. |
| 4. App | `scripts/build_universal_macos.py --build` | Read-only input check (universal executables and extensions, per-architecture deployment floors, no wrong or unused thin libraries), then PyInstaller `--target-arch universal2` from clean source, with the same contents as the regular build (`scripts/macos_package_contents.py`). The finished app's dependency closure is audited. |
| 5. Sign the app | `scripts/sign_universal_macos.py` | Developer ID signature with no entitlements on the app and only the two executable-memory entitlements on the bundled Deno, a script run with that signed Deno on both architectures, notarization using the keychain profile selected by `MAC_NOTARY_PROFILE`, stapling and Gatekeeper check. |
| 6. Installer and DMG | `scripts/finalize_universal_macos.py` (calls `build_macos_installer.py` and `build_macos_dmg.py`) | Builds the single-icon **Install VODForge** app around the signed app and signs, notarizes and staples it without re-signing the app inside. Then builds the branded DMG and signs, notarizes and staples it. Also writes the universal update ZIP and its two legacy-name copies. |

Steps 1–4 run in CI; steps 5–6 run on the signing Mac.

The universal environment uses Python 3.13.17, the last 3.13 release with a
python.org macOS installer. [Python 3.13.18](https://www.python.org/downloads/release/python-31318/)
is a source-only release. The installer step requires a universal package signed
by the Python Software Foundation. For a new binary release, update
`PYTHON_VERSION` and `PYTHON_PKG_SHA256` together in
`scripts/create_universal_python_env.py`. Verify both native imports before packaging.

**Intel and entitlements:** the per-architecture Intel app used to be signed with
`com.apple.security.cs.allow-unsigned-executable-memory` because PyObjC and ctypes
callbacks allocated libffi closures at startup. Those paths were replaced with a
compiled native bridge (Oct 19, 2026), and the universal app runs on Intel with no
entitlements. Don't add that entitlement back to the app; if a new Intel startup hang appears,
look for a new libffi closure first.

**Deno and executable memory:** Deno's JavaScript engine reserves executable memory,
which the hardened runtime refuses without an entitlement. Apple silicon needs
`com.apple.security.cs.allow-jit`. On Intel that is not enough, on real hardware or
under Rosetta: it needs `com.apple.security.cs.allow-unsigned-executable-memory`.
Deno 2.9.5 and 2.9.10 behave the same. Without them Deno crashes on every script,
YouTube's player check goes unsolved, formats go missing and some transfers are
refused (HTTP 403). `deno --version` still works, so a version check proves nothing.
Signing and the packaged runtime smoke therefore run a script. CI does the same
before signing with `scripts/check_deno_entitlements.py`. The entitlements belong to
Deno alone, never to the app.

## Update behavior

- The current updater (`release_asset_for_platform` in `yt_downloader/updates.py`)
  asks for `VODForge-macOS-universal2-v<version>.zip` first and falls back to the
  architecture names for releases that predate it.
- VODForge 0.2.5 and earlier know only the architecture names. Publishing the
  universal app under those names moves them onto it in one update. Their updater
  verifies identity, team, signature, notarization and Gatekeeper but not the
  architecture, and accepts files up to 4 GB.

## Invariant

An architecture label or a dual-architecture launcher doesn't prove a compatible
native dependency closure. Every native file must be checked per architecture.
Thin-package test passes never covered this class of failure.
