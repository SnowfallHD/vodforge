# Contributing to VODForge

You can help by reporting a problem you can reproduce, improving a guide, or making a focused code change.

- [Report a bug](https://github.com/SnowfallHD/vodforge/issues/new?template=bug_report.yml). Include the app version, operating system, steps, and expected and actual results. Use a sample you have permission to share. Send private questions or optional redacted diagnostics through **Settings → Support** in the app.
- [Suggest a feature](https://github.com/SnowfallHD/vodforge/issues/new?template=feature_request.yml). Describe the task you were doing, what got in the way, and what you wanted to happen.
- [Find a good first issue](https://github.com/SnowfallHD/vodforge/labels/good%20first%20issue). Comment on an issue before starting so others can coordinate with you.

## Making a change

[Keep documentation current](docs/README.md#keep-documentation-current).
Check both READMEs and the affected guides in the same pull request.

Follow the [repository privacy and portability rules](docs/README.md#privacy-and-portability)
and the [public content check](#public-content-check) before committing changes
or sharing test results.

Follow the [source setup](README.md#run-from-source) for your operating system. The [architecture guide](docs/architecture.md) maps each behavior to its owner. For interface changes, use the [shared UI catalog](docs/ui-components.md).

Keep a pull request focused on one outcome. Describe the original behavior, your change and how you verified it. For a bug, include the steps or test that failed before the fix. Run the relevant tests, required [harness checks](engineering-quality/README.md), lint and type checks from the [development guide](README.md#development). Say which platforms and packaged builds you exercised. Documentation changes can be verified by following the instructions and checking their links.

Use shareable media and a separate test profile for screenshots. Keep cookie files, credentials, private links, sensitive paths and unredacted logs out of public issues and pull requests.

## Public content check

Ask two questions before sharing a change, including a documentation-only fix.

1. **Can someone use this from a public checkout?** Explain the change in
   terms of what a reader can do or verify. Use portable examples and identify
   any extra tools or services. Keep planning notes, incident timelines and
   deployment instructions specific to one installation out of the project.
   See [Forking VODForge](docs/forking.md) for the integration points.
2. **Is everything safe to publish?** Review each file, the commit itself
   and the public description. Include generated files, binary contents and
   metadata. Use synthetic examples. Generate temporary test keys at runtime.
   Keep secrets, payment data and private records out of Git.

Install the local Git hooks once per checkout with Python 3.11 or newer.
Review the checker first. Repeat after a reviewed change to the checker or
when replacing the Python environment.

```sh
python scripts/check_public_content.py --install-hooks
```

The installer leaves custom hook directories and unrelated hooks alone.
If you already manage hooks, chain the commands in the script's `HOOKS` table
into them. Preserve Git's arguments, standard input and failure status.

Before **every commit**, review exactly what will become public.

```sh
git diff --cached --stat
git diff --cached --no-ext-diff --no-textconv
python scripts/check_public_content.py --staged
```

- Check the permission to redistribute every addition. Read new files,
  fixtures, comments, the commit message, author and committer details.
  Use a public-safe Git address if you wish to keep your personal email private.
- Inspect images and recordings, including every frame, audio, file properties
  and metadata. A demo can show a download destination. Check whether it
  reveals anything private, including someone else's information.
  For each reviewed binary asset in
  `assets/`, record the staged blob ID from `git rev-parse :assets/path/to/file.png`,
  two spaces and its exact path in [reviewed-media.txt](engineering-quality/reviewed-media.txt).
  Keep entries sorted by path. Remove retired entries. Stage this list with the
  asset. A matching ID records the review and cannot determine what is visible.
- The hooks check the active index and proposed message, then the outgoing
  snapshot and intervening commits before push. The checker looks for private
  paths, contact details, credentials, possible payment card numbers, internal
  notes, logs, local files and unreviewed binaries. It checks stored Git
  bytes, including forced additions and renames. It checks local file targets
  in inline Markdown links against the staged tree, even in unchanged guides.
  Verify section links, rendered examples and external links separately.
- To include private vocabulary, set the local Git option
  `vodforge.privateTermsFile` to an absolute path **outside** the checkout.
  Use one literal name or phrase per line. Prefix a phrase with `guide:`
  to check guides and commit or tag messages while allowing the term in
  code, for example a local service name needed in an adapter. Matching ignores case and respects word boundaries. Blank lines
  and lines starting with `#` are ignored.
  Keep the list free of credentials. An unreadable or empty configured list
  stops the check.

Before pushing, inspect the branch name, the entire commit range and any
public review text. For a branch based on `origin/main`, run
`python scripts/check_public_content.py --commit HEAD --since origin/main`.
To check just the current snapshot and its message, omit `--since`.
Resolve findings at their source and repeat the review. Removing a file in a
later commit leaves it in history. If a credential has been exposed, revoke
or rotate it promptly and notify maintainers privately.

Hooks are local and can be skipped. Hosted checks run after upload and cannot
prevent initial disclosure. They do not have your private vocabulary.
Always perform the same review before sharing patches, logs, releases or
attachments and before making changes through a web interface.
