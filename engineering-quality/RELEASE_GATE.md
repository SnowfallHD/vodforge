# VODForge release gate

This file defines the evidence a release must have. For the step-by-step release
process and the list of published files, see [Releasing VODForge](../docs/release.md).

Both preflight modes require a successful [public content
check](../CONTRIBUTING.md#public-content-check) on the exact source commit.
FAST requires a separate successful `public_content` command record. Review
release attachments and package contents separately before publication.

The gate binds one source commit to one immutable ZIP and never treats a rebuild as equivalent. It preserves the existing architecture and complexity findings as visible debt; only explicitly reviewed debt is nonblocking.

## Behavioral acceptance prerequisite

Apply the [harness-wide evidence and acceptance standard](HARNESS_GUIDE.md)
before private review promotion or public release. Required in-flight evidence,
independent assertions, and unresolved user failures are acceptance blockers;
settled-state passes and test totals do not waive them. NORMAL/DEEP evaluation now adds required interaction-coverage checks and defaults
unreviewed behavioral scenarios to unproven. This initial migration blocks
promotion; it does not claim domain coverage is implemented. The private-install
entry point uses the same blockers. Detailed domain evaluator enrollment remains
incomplete; record and enforce those remaining gaps explicitly.
A known-rejected installed artifact remains failed acceptance evidence.

## Every CI job is green, or its failure has a cause

All six Tests jobs (macOS, Windows and Linux, Python 3.11 and 3.13) must pass
on the release commit. A job that fails on code that passed elsewhere, or passes
on a rerun, is a defect until its cause is found and written down: rerunning
until green is not a disposition, and neither is "timing issue". Read the
error, not just the test name, and check whether the same test or the same
error appeared in earlier runs. When one known failure keeps a job red, look
at every other failure in that job too; a known failure can hide a new one.

## Required telemetry journey

Every public release additionally requires [the preview telemetry gate](TELEMETRY_RELEASE_GATE.md)
on macOS and Windows using the final signed artifacts. Telemetry-off-only E2E is
not sufficient. Use `packaged-e2e --profile telemetry --telemetry preview` for the positive journey and
retain separate denied-consent/disabled negative checks. Both platform readbacks
are mandatory inputs to the release receipt; missing evidence blocks publication.

## Profiles

### Source checks for a release

Configure the [receiver integration tests](README.md#receiver-integration-tests)
before running both source gates on the clean candidate commit. A standalone
FAST run that skipped receiver comparisons cannot supply the complete suite
for `--reuse-static`.

```sh
./engineering-quality/run fast --with-normal \
  --output-dir engineering-quality/reports/<source-id>
```

This runs the complete NORMAL suite once. The command checks the same raw
result against FAST and NORMAL independently. Both must pass. The combined
`fast-gate.json` lists blocking checks and visible debt. Keep the original
`engineering-quality/results.json` under that report folder for both source
inputs to `release-receipt`. Packaging, DEEP and signed journeys remain separate.

During the repository suite, the group logs under `cases/static/` in the
report’s retained workspace show pytest progress as it happens. See
`workspace.json` for the path. Each group stops after ten minutes without
stdout progress. The Qt component group has a two-hour total limit. Each
other pytest group has a 30-minute total limit. Individual tests keep their
own deadlines. A timeout fails the gate and preserves both output streams.

Keep each report and the workspace listed in its `workspace.json` together
until release verification is complete. On macOS the source checks use the
ignored `engineering-quality/.runs/` folder so temporary-file cleanup cannot
remove evidence during signing. Other platforms use a short system temporary
path. For a longer review, set `VODFORGE_QUALITY_WORKSPACE_ROOT` to an existing
private directory with a short absolute path before running the checks.

For a smaller pre-commit check, run FAST alone.

```sh
./engineering-quality/run fast
```

FAST runs the repository and harness self-tests, compilation, Ruff, formatting, mypy, Bandit, Vulture, dependency checks/audit, and the bounded mutation scenario. Complexity signals remain in the receipt without making an otherwise clean FAST run fail.

To run NORMAL independently, use the following command.

```sh
./engineering-quality/run normal --output-dir engineering-quality/reports/<normal-id>
```

NORMAL includes FAST evidence plus all normal headless production-pipeline correctness, reliability, concurrency, lifecycle, and security scenarios. If you ran the gates separately, supply the original `<fast-id>/engineering-quality/results.json` and `<normal-id>/results.json` in the release receipt and record both commands.

### DEEP after the signed journey

After the [packaged journey](#immutable-candidate-workflow) passes, run all the DEEP
cases with the same source checkout and tools. Use a new report directory.

```sh
./engineering-quality/run deep \
  --soak-jobs 100 \
  --reuse-static engineering-quality/reports/<source-id>/engineering-quality/results.json \
  --e2e-result engineering-quality/reports/<e2e-id>/e2e-result.json \
  --output-dir engineering-quality/reports/<deep-id>
```

DEEP requires the 100-job retained-object/lifecycle contract, deep/public/fault coverage, and a separately completed packaged E2E receipt bound to the exact candidate.

`--reuse-static` rechecks the original FAST result, the underlying command
logs and per-test records, and the frozen candidate referenced by the journey.
Missing or inconsistent source evidence stops the run before the long tests.
It links only the repository test and analysis
suite when the clean commit, source manifest, checkout path, machine
configuration, UI and recorded tool versions match. All other DEEP cases run
again, including mutation, telemetry isolation and the 100-job workloads.
Keep the source file, `fresh-results.json` and their evidence in place. The
linked `results.json` binds both originals by path and SHA-256. Missing or
changed originals invalidate it. Supply that linked file as `--deep-result`.

If the environment has changed, omit `--reuse-static` and run the full profile.
The option requires a full 100-job run and cannot be combined with
`--scenario` or `--compare`.

## Immutable candidate workflow

For a local development candidate, build without publishing:

```sh
VODFORGE_PYTHON=.venv/bin/python \
VODFORGE_UNSIGNED_REVIEW=1 \
./build_and_package_macos.sh <version>-dev
```

Freeze that exact ZIP and record the clean source commit, build argv/environment, machine, bundle tree, dependencies, signing state, and archive hash:

```sh
./engineering-quality/run candidate \
  --archive dist/release/VODForge-macOS-arm64-v<version>-dev-unsigned-review.zip \
  --version <version>-dev \
  --artifact-policy development \
  --build-command "./build_and_package_macos.sh <version>-dev" \
  --build-env VODFORGE_PYTHON=.venv/bin/python \
  --build-env VODFORGE_UNSIGNED_REVIEW=1
```

The command copies the ZIP to a private, read-only candidate directory. Packaged E2E freshly extracts that frozen copy; it does not drive `dist/VODForge.app` or the first inspection extraction:

```sh
./engineering-quality/run packaged-e2e \
  --candidate engineering-quality/candidates/<candidate-id>/candidate-artifact.json \
  --profile smoke \
  --output-dir engineering-quality/reports/<e2e-id>
```

The runner fails before UI control if another VODForge process exists or if artifact, PID, executable, version, environment, state paths, app startup attestation, native window owner/title, or candidate hashes do not agree. On macOS it only cleans the process group it launched. On Windows the launcher assigns the suspended child to a harness-owned OS job before its first instruction, then records that job’s ownership token. Cleanup queries all job members, including orphaned children, and cannot terminate another process by name. Windows portable candidates use the same frozen ZIP and fresh extraction workflow, with live Authenticode publisher/timestamp, packaged revision/version, and bundled-tool checks.

On Windows invoke the CLI using the existing Python environment: `python -m quality_harness.cli`, with `PYTHONPATH` set to the repository and its `engineering-quality` directory. The ordered telemetry journey and consent negatives are identical on both platforms.

After FAST, NORMAL, packaged E2E, and DEEP, bind the receipts:

```sh
./engineering-quality/run release-receipt \
  --candidate engineering-quality/candidates/<candidate-id>/candidate-artifact.json \
  --fast-result engineering-quality/reports/<source-id>/engineering-quality/results.json \
  --normal-result engineering-quality/reports/<source-id>/engineering-quality/results.json \
  --deep-result engineering-quality/reports/<deep-id>/results.json \
  --e2e-result engineering-quality/reports/<e2e-id>/e2e-result.json \
  --telemetry-result engineering-quality/reports/<mac-journey>/telemetry-result.json \
  --telemetry-result engineering-quality/reports/<windows-journey>/telemetry-result.json \
  --update-result <apple-silicon-install-on-quit>/update-result.json \
  --update-result <apple-silicon-repair>/update-result.json \
  --update-result <intel-install-on-quit>/update-result.json \
  --update-result <intel-repair>/update-result.json \
  --update-result <windows-install-on-quit>/update-result.json \
  --update-result <windows-repair>/update-result.json \
  --output-dir engineering-quality/reports/<receipt-id> \
  --command "./engineering-quality/run fast --with-normal ..." \
  --command "./engineering-quality/run packaged-e2e ..." \
  --command "./engineering-quality/run deep ..."
```

### Updates and Repair

People get new versions through the app's updater. When it breaks, the only way
forward is the website, so the gate needs six passing
`runners/update_journey.py` results: `--scenario install_on_quit` and
`--scenario repair` on an Apple silicon Mac, an Intel Mac and a Windows PC. Each
updates an older signed build to the candidate through the app itself. Repair
starts with a failed download and must show "Update needs attention" without
any action, install the candidate and reopen it.

On a Mac the journey makes the developer tools (Xcode, Command Line Tools)
unavailable to the app, as on most people's Macs, and proves it did. A Mac
result with developer tools available does not count. The 0.2.8 Mac updater
ran Apple's `stapler`, which exists only with Xcode installed, so every QA Mac
updated fine and other Macs couldn't. On Windows the journey holds the helper's
ready file open as soon as it appears, as an antivirus scan can (WinError 32 in
0.2.6). The feed serves the same file names as a published release, including
the universal Mac ZIP that Mac updaters download first.

Build the baseline from the candidate's source with an older version number.
Updating from the last public release also proves the existing users' path,
but it can only pass on Macs where that release's updater worked.

The JSON and Markdown receipt retain `passed`, `failed`, `skipped`, and `unproven` as distinct states. Any required non-passing state blocks publication.

## Development versus public release evidence

An ad-hoc-signed development candidate can prove current-source application behavior, but its receipt remains ineligible for public release. It does not prove Developer ID identity, Apple notarization, stapling, or Gatekeeper acceptance.

For a public macOS candidate, the byte-changing order is:

1. start from the clean source commit;
2. build the app;
3. apply the final Developer ID signature;
4. submit for notarization;
5. staple the accepted ticket to the app;
6. verify strict code signing, identity/team, stapling, and Gatekeeper;
7. create the final distribution ZIP exactly once;
8. freeze and hash that ZIP as the candidate;
9. freshly extract and run packaged E2E against that exact ZIP;
10. re-hash the frozen ZIP and publish only those same bytes.

For the universal Mac release the distribution files are the DMG (which contains the separately signed and notarized installer) and the universal app ZIP, published under its universal name and both legacy architecture names. Each published file is created once, after stapling, and the same bytes that were tested are the ones uploaded. See [universal macOS](UNIVERSAL_MACOS.md).

Signing or stapling after E2E creates a new artifact and invalidates the candidate receipt. The release process must not rebuild or re-archive after the tested hash is established.

Schemas: [candidate-artifact.schema.json](schemas/candidate-artifact.schema.json), [release-receipt.schema.json](schemas/release-receipt.schema.json), and [run-result.schema.json](schemas/run-result.schema.json).

Schema-v2 telemetry additions must satisfy the full feature/action, attempt/retry,
export-dimension and updater-outcome requirements in
[TELEMETRY_RELEASE_GATE.md](TELEMETRY_RELEASE_GATE.md). Deploy compatible schema
changes and receiver code before releasing the desktop app. On both Mac and
Windows, verify the final signed app through its UI against the preview
receiver. Serializer probes and telemetry-disabled smoke tests cover only
part of the contract.


## Recovery and presentation regression gates

The six recovery groups in [Library and interrupted-download recovery](RECOVERY_REGRESSION_CLASSES.md) are mandatory NORMAL/DEEP scenarios. Run the maintained before/after source contract and retain exact-artifact code binding separately from native/packaged GUI evidence. Source checks never waive the packaged journey gate.


## Private review installation

Use the maintained private installation entry point; do not repeat ad-hoc bundle
swaps. It evaluates NORMAL's required checks including interaction coverage,
packaged journey and exact candidate bindings, negative-control prerequisites,
and the checkout-owned acceptance/user-reported-defects.json ledger before any
extraction or installed-app mutation:

~~~sh
./engineering-quality/run private-install \
  --candidate engineering-quality/candidates/<id>/candidate-artifact.json \
  --normal-result engineering-quality/reports/<normal-id>/results.json \
  --e2e-result engineering-quality/reports/<e2e-id>/e2e-result.json \
  --negative-controls engineering-quality/reports/<id>/negative-controls.json \
  --target /absolute/path/to/VODForge.app
~~~

The installation must be closed. The command preserves a uniquely named adjacent
rollback app, does not launch the replacement, and does not touch user data.
It uses the existing immutable-candidate verifier and materializer, including
fresh tree verification. A private install confers no public release eligibility.

Current migration state: behavioral coverage is still unproven, so this entry
point blocks current candidates. The five user-reported defects remain open in
the ledger even where a focused source check improved. Closing one requires
verified full source-manifest binding and its negative-control requirement mapping.
Commit identity alone is insufficient for dirty source trees. The normal runner
captures source content before/after checks; candidate creation and materialization
propagate that identity. Private installation rejects a changed source snapshot
or a different candidate between preflight and namespace mutation.

The native_channels_v1 negative evaluator currently recomputes three narrow
invariants from ordered observations: duplicate artwork bounds, layout updates
while the drag is held, and geometry movement after release. It rejects invalid
or incomplete traces and requires a distinct known-bad source identity. It does
not certify compositor frames, physical input, scrolling, transitions, or other
domains. A supplied status or hash alone does not prove detection. Do not remove the default coverage blockers before
those evaluators and their integration tests are complete.


Source-manifest labels are checked against the canonical manifest payload in both
the candidate and NORMAL receipt. Materialization must return the same manifest
identity that passed preflight. Matching commit or hash strings alone do not
qualify changed payloads.
