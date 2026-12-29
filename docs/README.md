# VODForge documentation

## Keep documentation current

For every change, check the main README, the engineering-quality README,
the documentation index and the guides affected by the change. Update them in
the same change as the behavior, interface, command, workflow or asset they
describe. Search for the old terms and paths across the repository, including
examples, screenshots and links. Fix contradictions wherever they occur.

Verify instructions against the implementation, tests and actual command help.
Distinguish released behavior from work in progress. Keep each detailed procedure
in one guide and link to it elsewhere. Remove obsolete steps and clearly label
historical material that still explains compatibility. Before merging or
publishing, check the changed links, examples and assets. If no documentation
needs to change, record what was checked in the review.

## Privacy and portability

Follow the [public content check](../CONTRIBUTING.md#public-content-check)
before every commit, push and release. Install the hooks in each checkout.

Write for someone with only this checkout. Each file should help a reader
use, understand, change, test or distribute the project. Explain the behavior,
the reason for a constraint and how to verify it. Keep personal work logs,
internal handoffs, deployment records and account details out of the project.

- Distinguish desktop prerequisites from integration and release requirements.
  Give a local example where possible. Describe the request, response and
  failure behavior of an external service. Link to the adapter a fork can
  replace. Name actual dependencies and data recipients where they matter.
- Resolve paths from the project root, configuration or the platform's home
  directory. Run tests in isolated temporary directories with fictional data.
  Never depend on a particular account, device, checkout location or live profile.
- Protect personal details, private links, identifiers, credentials and payment
  data. Use neutral placeholders and relative paths in examples and fixtures.
  Retain required license notices and attribution.
- Before committing or publishing, inspect the staged changes, generated output,
  file metadata and archive contents. Review visible text in images and recordings.
  If private information appears, remove it at the source, regenerate the affected
  files and verify the result before sharing.

## Current

| Topic | Document |
| --- | --- |
| Test the desktop app or build your own distribution | [Forking VODForge](forking.md) |
| How the app is built and who owns what | [Architecture](architecture.md) |
| Screens and navigation | [Current design](current-design.md) |
| Rules for every new UI feature | [UI components](ui-components.md) |
| Brand artwork | [Branding](branding.md) |
| MP4 export presets | [Export presets](export-presets.md) |
| Updates and Repair | [How updates install and recover](update-handoff.md) |
| Releasing a version | [Releasing VODForge](release.md) |
| Telemetry the app sends | [Telemetry features](telemetry-features.md), [desktop analytics contract](posthog-desktop-contract.md), [readiness and limits](telemetry-readiness.md) |
| Welcome, feedback and ratings | [Welcome, feedback and reviews](welcome-feedback-reviews.md) |
| Original design mockups | [Mockups](../assets/mockups/) and [usage guidance](ui-components.md#original-scene-mockups) |

The [engineering checks](../engineering-quality/README.md) describe how to
run tests and evaluate release evidence. Keep raw reports out of Git.
