# Release channel check (`reusable-release-channel-check.yml`)

<!-- Begin guidance -->

A publish job can succeed while its channel stays on the old version: a job that
only dispatches to a Homebrew tap is green whether or not the tap's own job
then fails. This reusable reads each channel and compares versions. It only
reads, and holds `actions: read` and `contents: read`.

| `mode`         | When                   | Asks                                 | Excuses lag |
| -------------- | ---------------------- | ------------------------------------ | ----------- |
| `release-gate` | After the publish jobs | Until all agree or the time runs out | Never       |
| `audit`        | On a schedule          | Once                                 | See below   |

## End a release red when a channel is behind

Run it after every publish job and add it to the
[release failure notifier](notifications.md#release-failure-notifier-tag-publishes):

```yaml
channel-check:
  needs: [pypi-upload, github-release]
  # yamllint disable-line rule:line-length
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-release-channel-check.yml@<sha> # vX.Y.Z
  permissions:
    actions: read
    contents: read
  with:
    mode: release-gate
    expected-version: ${{ github.ref_name }}
    pypi-packages: example example-catalog
    npm-packages: "@example/cli"
    release-assets: example-{version}.tar.gz SHA256SUMS
    homebrew-formulas: example
    tap-repository: example/homebrew-tap
    ghcr-images: ghcr.io/example/example
    ghcr-check-latest: true

release-failure-notifier:
  needs: [pypi-upload, github-release, channel-check]
  if: always()
  # yamllint disable-line rule:line-length
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-release-failure-notifier.yml@<sha> # vX.Y.Z
  permissions:
    actions: read
    contents: read
    issues: write
  with:
    workflow-key: publish
    tag: ${{ github.ref_name }}
    channels: ${{ toJson(needs) }}
```

A channel that has shown the version is not asked again. The last round starts
30 seconds before `poll-timeout-minutes` ends, and no request starts after it.
`expected-version` is required here: without it, a release that reached no
channel at all would pass, because every channel still agrees on the previous
version. Keep `timeout-minutes` at least 5 above `poll-timeout-minutes`, so the
table is written before the job is stopped.

## Audit on a schedule

```yaml
name: Release channel audit
on:
  schedule:
    - cron: "15 5 * * *"
permissions: {}
jobs:
  audit:
    # yamllint disable-line rule:line-length
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-release-channel-check.yml@<sha> # vX.Y.Z
    permissions:
      actions: read
      contents: read
    with:
      mode: audit
      pypi-packages: example
      npm-packages: "@example/cli"
      npm-dist-tag: next
      release-workflow: publish.yml
  notify-failure:
    needs: [audit]
    if: failure() && github.ref == 'refs/heads/main'
    # yamllint disable-line rule:line-length
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-main-failure-notifier.yml@<sha> # vX.Y.Z
    permissions:
      actions: read
      contents: read
      issues: write
    with:
      workflow-key: release-channel-audit
```

Without `expected-version` the newest version any channel shows wins. Lag stays
green in two cases:

- **Settle window:** the version is younger than `settle-minutes`.
- **Release in flight:** a run of `release-workflow` for that version's tag is
  unfinished, for example waiting for an approval. A run for another version
  excuses nothing. With `npm-job-prefix`, an npm publish job still unfinished
  after the settle window fails the audit and links the run to approve. The
  newest 1,000 runs are searched.

## Results

The verdict and a table with every channel go to the step summary and to the
`summary` output.

| `exit-code` | `status`                            | Meaning                                                                                              |
| ----------- | ----------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `0`         | `passed`, `settling` or `in-flight` | All agree, or lag is excused                                                                         |
| `1`         | `skew`                              | A channel is behind, ahead or missing the version                                                    |
| `2`         | `degraded`, `invalid` or `failed`   | No verdict: a channel gave no usable answer, an input is invalid, or the job failed around the check |

`exit-code` and `status` are empty when the job was skipped or ended before the
check ran. Treat an empty value as no verdict.

If one channel is wrong and another cannot be read, the result is `2`, and the
message names both.

## What each channel is compared with

- **PyPI:** the project's current version; for a prerelease, the list of
  published versions.
- **npm:** the version `npm-dist-tag` points at. Other dist-tags are ignored; a
  package without this one counts as missing the version.
- **GitHub release:** the published release `v<version>` of the calling
  repository holds every name in `release-assets`.
- **Homebrew:** every version `Formula/<name>.rb` installs on the tap's default
  branch. If its platforms (`on_arm`, `on_intel` and so on) differ, the formula
  is wrong. `resource`, `head`, `livecheck` and `patch` blocks do not count. A
  url that shows no version takes it from a `version` line in its own block or
  an enclosing one, never from a sibling platform's; without one there is no
  verdict. A formula that installs a PyPI sdist needs that project in
  `pypi-packages`.
- **GHCR:** the image has a tag equal to the version and, with
  `ghcr-check-latest`, `latest` has the same digest. Images are read without
  credentials, so a private image gives no verdict.

A version must be SemVer or PEP 440; `1.2.3oops` is invalid input, or no verdict
when a channel shows it. Spellings of one version are equal: `1.2.3rc1` on PyPI
matches `1.2.3-rc.1` on npm. `1.2.3-1` is a prerelease, as in SemVer. For a
prerelease, only the channels in `prerelease-channels` are compared (by default
PyPI, the GitHub release and GHCR); the table shows the others as skipped. Add
`npm` when prereleases move the dist-tag in `npm-dist-tag`.

**Egress.** On top of the `github-minimal` preset, `pypi.org`,
`registry.npmjs.org` and `ghcr.io` are allowed only when the matching input is
set. Releases and taps are read through `api.github.com`. A caller on
GitHub Enterprise Cloud adds its tenant hosts with `allowed-endpoints` and
`allowed-endpoints-mode: append`, which keeps those registry hosts; a
non-empty list in the default `replace` mode is used alone, so it must name
the registries too.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-main-failure-notifier`](../reference/reusable-main-failure-notifier.md)
- [`reusable-release-channel-check`](../reference/reusable-release-channel-check.md)
- [`reusable-release-failure-notifier`](../reference/reusable-release-failure-notifier.md)

[Back to Reusable Workflows](../reusable-workflows.md)
