# Forking VODForge

Start with the desktop app. You can change the interface, export pipeline,
Library or player without setting up a website, database or signing service.

| Goal | What you need |
| --- | --- |
| Run the app | [Source setup](../README.md#run-from-source) on Windows or macOS. Use your fork's clone URL. |
| Test a change | [Development dependencies](../README.md#development) and the tests for the behavior you changed. |
| Make a local package | [Windows build](../README.md#build-the-windows-app) or [Mac build](../README.md#build-the-macos-app). Leave production telemetry disabled. |
| Distribute your own app | A distinct identity, your own destinations and an upgrade path. See the checklist below and the [release guide](release.md). |

## Try a change locally

From the repository root, activate the virtual environment created during
setup. Use `source .venv/bin/activate` on macOS or
`. .\.venv\Scripts\Activate.ps1` in PowerShell. Install the test tools and
run a small set of tests that exercise export presets, release destinations
and HTTPS certificate handling.

```sh
python -m pip install -r requirements-dev.txt -r engineering-quality/requirements.txt
python -m pytest -q tests/test_export_presets.py tests/test_fork_release_configuration.py tests/test_ytdlp_windows_trust.py
```

These tests use local fixtures, including a temporary certificate for a
loopback server. No service account or second checkout is required.
The [architecture guide](architecture.md) maps a feature to its implementation.
Follow the [contributing guide](../CONTRIBUTING.md#public-content-check)
before your first commit.

**Protect your existing Library.** Running `python qt_main.py` from source
can use the same [application data directory](../yt_downloader/history.py)
as the installed app. Use a separate OS account to experiment with a fresh
profile. Production analytics are [disabled in source runs](../yt_downloader/telemetry_policy.py).
Network features such as retrieving media and submitting a support request
can still contact their configured services.

## Give your build its own identity

Before distributing a fork, work through these boundaries. Check the first
launch, an upgrade and uninstall alongside an existing official installation.

| Boundary | Where to start | What to verify |
| --- | --- | --- |
| App and data | [Branding policy](../TRADEMARKS.md), [profile paths](../yt_downloader/history.py), [Windows installer](../installer_windows.iss), [Mac bundle](../scripts/macos_package_contents.py) and [Mac installer](../scripts/build_macos_installer.py) | Distinct name, artwork, application IDs, profile, shortcuts and install locations. Each app keeps its own settings, media history and credentials. |
| Updates and Repair | [Distribution settings](../yt_downloader/distribution.py), [updater](../yt_downloader/updates.py), [recovery guide](update-handoff.md) | Set `GITHUB_REPOSITORY`, `MACOS_TEAM_ID` and `WINDOWS_PUBLISHER`. Discovery, downloads and recovery reference your repository. Reject packages from an unexpected signer. |
| Public services | [Distribution settings](../yt_downloader/distribution.py), [support](welcome-feedback-reviews.md), [notices](../yt_downloader/app_notices.py) | Set `SITE_HOST` and a separate HTTPS `PREVIEW_ORIGIN`. Review links, offline behavior, privacy text and the support flow. Adapt or remove services you do not operate. |
| Analytics | [Desktop contract](posthog-desktop-contract.md), [event schema](telemetry-features.md), [provider configuration](../assets/posthog-public-config.json) | Disable provider capture with `"capture_enabled": false` or configure your own public key and matching `POSTHOG_PROJECT_ID`. Review first-party reporting separately. Verify refusal and withdrawal. |

Search for upstream URLs, identifiers, installer and package names in source,
tests and workflows. Preserve license notices and checks that reject inherited
destinations. With your fork configured, run the read-only destination check.

```sh
python -m scripts.release_repository
```

Expect your `owner/repository`. The check compares both fetch and push URLs of
`origin` with the packaged identity, and checks the workflow repository when
`GITHUB_REPOSITORY` is set in the environment. Refusal on a newly cloned fork
is expected until you configure its identity. Follow the
[signing and first release steps](release.md#preparing-an-independent-fork)
before publishing. Keep private keys and credentials out of the repository.

## Using a different backend

The desktop client communicates over HTTP. Its storage contract covers
authentication, consent, accepted fields, duplicate requests and observable
outcomes. The database implementation belongs to the receiver.

The integrated tests use a particular receiver implementation. If you change
it, adapt the [local test server](../engineering-quality/quality_harness/telemetry_worker.mjs),
[vocabulary and transport checks](../engineering-quality/quality_harness/telemetry_checks.py),
[preview target](../engineering-quality/quality_harness/telemetry_target.py)
and [read-only verification](../engineering-quality/quality_harness/telemetry_release.py).
The preview check pins a SHA-256 fingerprint of the exact database ID. Compute
it from the reviewed ID as ASCII without a trailing newline, independently of
the configuration being tested. Verify that a different ID stops the check
before any request. Changing only the hostname leaves the original checks in place.
Test a real request, replay it, verify one stored result and check that a
refused request stores nothing. Ensure test traffic cannot reach production.
See [receiver setup](../engineering-quality/README.md#receiver-integration-tests)
for which checks need the additional checkout.
