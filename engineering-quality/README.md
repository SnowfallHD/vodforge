# VODForge engineering checks

The harness tests the desktop app at three levels. Source tests exercise owners
and Qt controls. Headless pipeline tests run the production download worker
against real media, HTTP, FFmpeg and ffprobe. Packaged journeys exercise the
signed application through its visible controls and verify the resulting files,
processes and saved Library on the target platform.

## Setup

Install the [public content hooks](../CONTRIBUTING.md#public-content-check)
and review each commit, including any saved test observations. Use synthetic
inputs and keep fixtures small. When a test must match another project’s exact
file or test list, store the expected digest and count. Keep raw run reports
out of the checkout.

Preflight checks the entire candidate tree. On pull requests and pushes to
main, hosted checks also examine the intervening commits. FAST records the
snapshot check.

From the repository root, install the development and harness requirements in
a virtual environment. Install both FFmpeg and ffprobe on the test machine.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt -r engineering-quality/requirements.txt
./engineering-quality/run doctor
```

On Windows use the virtual environment's `Scripts\python.exe`. To invoke the
same CLI in PowerShell, set `$env:PYTHONPATH = ".;engineering-quality"` and run
`.venv\Scripts\python.exe -m quality_harness.cli` with the desired arguments.

## Receiver integration tests

For a [desktop-only setup](../docs/forking.md#try-a-change-locally), leave
`VODFORGE_SITE_REPO` unset. The desktop tests, FAST and individual local media
scenarios run without a receiver. Three comparisons with the server vocabulary
are skipped when no checkout is selected. A standalone FAST run with those
skips cannot supply the complete test evidence required for release reuse.

Full NORMAL, DEEP and `fast --with-normal` require a separate, trusted receiver
checkout. The same applies when selecting the backend suite, local contract
or presentation contract individually. These checks run code from the selected
checkout. Inspect its revision first, install its Node dependencies according
to its own setup instructions and set an absolute path for this shell.

```sh
export VODFORGE_SITE_REPO=/path/to/receiver
```

In PowerShell use `$env:VODFORGE_SITE_REPO = 'C:\src\receiver'`.
Run `python -m pytest -q engineering-quality/tests/test_vocabulary_parity.py`
with the virtual environment active. All three comparisons should pass.
A path with a missing validator fails the check. The supplied adapter expects a
TypeScript validator, a local HTTP handler, schema migrations and an npm test
suite. See [using a different backend](../docs/forking.md#using-a-different-backend)
and the separate [signed preview checks](TELEMETRY_RELEASE_GATE.md).

## Commands

| Command | What it verifies |
| --- | --- |
| `./engineering-quality/run fast` | Source, workflow and static release contracts. |
| `./engineering-quality/run fast --with-normal` | [Run both source gates once](RELEASE_GATE.md#source-checks-for-a-release) before a draft. |
| `./engineering-quality/run normal` | Source suites, local ingestion and the production pipeline, including recovery and media inspection. |
| `./engineering-quality/run normal --scenario concurrency.parallel_media_transfers` | Parallel and serial transfers against controlled local origins, including content verification. |
| `./engineering-quality/run deep --soak-jobs 100 --e2e-result PATH` | The release workload for direct transfers, fragmented streams and repeated worker lifecycles, plus the named package's independently recorded journey. |
| `./engineering-quality/run candidate --help` | Freeze and identify a built archive before operating it. |
| `./engineering-quality/run packaged-e2e --help` | Launch an isolated installation and record a smoke, deep or consent journey. |
| `./engineering-quality/run telemetry-verify --help` | Match scoped preview observations to the packaged journey and consent boundaries. |
| `./engineering-quality/run release-receipt --help` | Combine the candidate, platform and test evidence into the release decision. |

Run a single NORMAL or DEEP scenario by passing its exact ID with
`--scenario`. Generated fixtures run on loopback. The corpus manifest records
which public sources can be used with `--include-public`. Keep public network
measurements separate from controlled transfer comparisons. The original-audio
probe compares compressed packets before and after export and independently
decodes the result. [Corpus policy](corpus/manifest.json) ·
[Original-audio probe](../scripts/verify_original_audio.py)

Each OS and Python combination runs the same seven selections in separate
processes. These cover core tests, four Qt component groups, the Qt scene
and updater faults. Linux, Windows and Intel Mac use five jobs per combination.
One runs core, scene and updater tests. Each Qt group has its own job.
Python 3.11 on macOS 15 runs on Intel and checks the pinned media archive's
SHA-256 on every use, including cache hits.

On Apple silicon, Python 3.13 runs all seven selections in one job to avoid
waiting for five separate machines. The static checks have their own runner.
Use **Re-run failed jobs** in GitHub Actions. A failure in the combined job
repeats all seven selections on Apple silicon. Successful jobs on other
platforms keep their results. Affected platform summaries run again.

Use `python engineering-quality/runners/ci_tests.py qt --shard qt-1` to run
one group locally. Omit `--shard` for every Qt component test or add
`--collect-only` to inspect the selection. To run the same suite on one
machine, use `python engineering-quality/runners/ci_tests.py all`. The
Apple silicon test job and the universal Mac build use this command. It
runs up to three independent processes at once, gives each a separate
temporary directory and reports every group before returning a failure.

The runner assigns whole modules to the least loaded group, longest first.
[Module timings](runners/qt_module_seconds.json) are rounded mean seconds
from [Ubuntu 3.11, macOS 3.11 and Windows 3.13](https://github.com/SnowfallHD/vodforge/actions/runs/50707560341).
They estimate elapsed time between consecutive verbose pytest results,
including setup between tests. Refresh them from successful jobs if the groups
drift apart. Discovery determines membership even without timing data.
[CI test grouping](runners/ci_tests.py)

## Reading a result

Each run writes its observations and decision to the report directory. Keep
the command, source revision, runtime, raw measurements and artifact hashes
together. A completed transfer needs verified bytes or decoded media. An
update needs a verified relaunch. A telemetry case needs the expected stored
events and evidence that private contents stayed out. Inspect skips and
warnings before assigning coverage to a platform.

Freeze the exact Windows or Mac archive before testing a package. Exercise a
real previous-version installation for upgrade coverage. Bind an installed
journey to that binary and its original saved files. Use the isolated analytics
preview for opt-in, refusal and withdrawal. Reuse observations only where the
release checker verifies the same inputs and scope. Keep failed attempts when
recording a corrected run. [Release gate](RELEASE_GATE.md) ·
[Packaged drivers](runners/README.md) · [Telemetry release gate](TELEMETRY_RELEASE_GATE.md)

## When and how to strengthen the harness

Follow the [documentation maintenance](../docs/README.md#keep-documentation-current)
and [privacy rules](../docs/README.md#privacy-and-portability). When a command,
test group, release gate or evidence format changes, update this README, the
main README and affected guides together. Verify examples against the CLI and
workflow definitions.

Reproduce the observable failure through its real entry point. Make the test
fail for the original behavior and pass for the repair. Cover the effects that
matter to the person using the app, including files retained or removed,
playback, visible status, retries and consent. Keep older persisted formats
covered for as long as released clients or installations depend on them.
[Harness guide](HARNESS_GUIDE.md) · [Workflow coverage](workflow-coverage.md) ·
[Reported defects](acceptance/user-reported-defects.json)

| Area | Maintained references |
| --- | --- |
| Transfers and recovery | [Transfer refresh](TRANSFER_REFRESH.md), [recovery scenarios](RECOVERY_REGRESSION_CLASSES.md), [completed media locks](COMPLETED_MEDIA_LOCKS.md) |
| Native UI | [Scene regressions](SCENE_REGRESSION_CLASSES.md), [output picker](OUTPUT_PICKER_RELIABILITY.md), [pointer scrolling](POINTER_OWNED_VERTICAL_SCROLL.md) |
| Packaging and consent | [Universal macOS](UNIVERSAL_MACOS.md), [analytics coverage](acceptance/TELEMETRY_COVERAGE.md) |

## Failure paths need the shipped configuration

These defects passed every check because the check could not tell them apart from
correct behavior, or never met the conditions real computers have:

- A transfer ignored its 15 configured retries and always stopped after two. Its test
  set the retry count to one, where both behaviors look the same, and cut responses
  short instead of timing out. Build failure tests from the production options, use a
  count that separates the policy from a constant, and include timeouts, resets and
  server errors. See `tests/test_transfer_retries.py`.
- The signed Mac app's Deno could not run any script. The smoke check asked only for
  its version. A capability check must use the capability, on the signed file, on
  each architecture.
- The final file check refused good downloads when a sync, backup or tagging program
  changed the file's times, and when a caption ended within a second after the video.
  Test a check against harmless outside activity as well as real damage, and prove
  that bytes are unchanged by comparing them. See `tests/test_output_check_tolerance.py`.
- A Library list damaged by a power cut blocked every download with no way forward,
  and unreadable saved data also held up the update that could fix it. A test that
  proves the app stops safely must also show what the person can do next. See
  `tests/test_history_repair.py` and `tests/test_qt_unreadable_data_update.py`.
