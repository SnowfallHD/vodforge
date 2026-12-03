# Library and interrupted-download recovery

NORMAL and DEEP run six source regression groups. Their reviewed tests and expected case identities are recorded in the [Qt suite catalog](quality_harness/source_suite_catalog_qt.json). Every selected case must execute against the target source. A missing case, changed input or incomplete run invalidates that evidence.

| Scenario suffix | Behavior under test |
| --- | --- |
| `canonical_facts` | The folder browser preserves the selected output version and its identity while rebuilding its projection. |
| `selected_item` | A retry from Library downloads the selected missing item. Its saved row stays until the replacement commits. Missing identity prevents replay of the original playlist. |
| `retired_presets` | Recovery validates the saved settings before mapping a recognized retired MP4 preset to Everyday. Supported custom settings and audio choices keep their original intent. |
| `bounded_expansion` | One validated recovery item uses its saved playlist organization. Other playlist inputs still go through ordinary provider lookup and format selection. |
| `draft_coherence` | Editing or clearing the prepared source in Forge retires the recovery draft. Whitespace around the same source preserves it. A refused submission leaves it available for review. |
| `durable_roundtrip` | A newly admitted job survives serialization and cold startup with the same work. A malformed batch preserves the previous journal. When a saved source is unavailable, the app requests a new source before retrying. |

Run a single group using its full scenario ID.

~~~sh
./engineering-quality/run normal --scenario unit_static.recovery_selected_item --output-dir build/recovery-selected
~~~

Run all six groups in a fresh output directory.

~~~sh
PYTHONPATH=engineering-quality:. python -m quality_harness.recovery_contract --output build/recovery-contract
~~~

## Completed files and late updates

Qt publishes a completed Library row after its durable save. An unsuccessful history write preserves the media and leaves the batch checkpoint at the last committed item. Startup can replay pending record and activity updates written by older releases. A damaged history or pending journal blocks new work and preserves the original bytes.

Move and delete receipts protect Library history from late download events. When receipt storage approaches its limit, the next operation compacts finished entries while preserving each affected owner, run identity, destination or deletion and original replay order. Interrupted operations retain their recovery details. If the remaining guards fill the limit, admission stops before changing media.

A signed package check separately covers interruption, restart, the held run, a new download, resume and preservation of existing Library files. The [release gate](RELEASE_GATE.md) records the applicable platform and package.
