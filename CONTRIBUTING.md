# Contributing to VODForge

You can help by reporting a problem you can reproduce, improving a guide, or making a focused code change.

- [Report a bug](https://github.com/SnowfallHD/vodforge/issues/new?template=bug_report.yml). Include the app version, operating system, steps, and expected and actual results. Use a sample you have permission to share. Send private questions or optional redacted diagnostics through **Settings → Support** in the app.
- [Suggest a feature](https://github.com/SnowfallHD/vodforge/issues/new?template=feature_request.yml). Describe the task you were doing, what got in the way, and what you wanted to happen.
- [Find a good first issue](https://github.com/SnowfallHD/vodforge/labels/good%20first%20issue). Comment on an issue before starting so others can coordinate with you.

## Making a change

[Keep documentation current](docs/README.md#keep-documentation-current).
Check both READMEs and the affected guides in the same pull request.

Follow the [repository privacy and portability rules](docs/README.md#privacy-and-portability)
before committing changes or sharing test results.

Follow the [source setup](README.md#run-from-source) for your operating system. The [architecture guide](docs/architecture.md) maps each behavior to its owner. For interface changes, use the [shared UI catalog](docs/ui-components.md).

Keep a pull request focused on one outcome. Describe the original behavior, your change and how you verified it. For a bug, include the steps or test that failed before the fix. Run the relevant tests, required [harness checks](engineering-quality/README.md), lint and type checks from the [development guide](README.md#development). Say which platforms and packaged builds you exercised. Documentation changes can be verified by following the instructions and checking their links.

Use fictional media and a separate test profile for screenshots. Keep cookie files, credentials, private links, personal paths and unredacted logs out of public issues and pull requests.
