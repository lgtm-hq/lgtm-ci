# Examples

Sample caller layouts for lgtm-hq repositories. Copy and adapt into your
`.github/workflows/` directory.

## Index

<!-- markdownlint-disable MD013 -- index table; row text exceeds default line length -->

| Example                                                                        | When to use                                                                |
| ------------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| [ci-python.yml](ci-python.yml)                                                 | Python repo CI: lint + pytest coverage with PR summaries                   |
| [ci-node-vitest.yml](ci-node-vitest.yml)                                       | Node.js repo CI with Vitest tests                                          |
| [ci-node-custom.yml](ci-node-custom.yml)                                       | Node.js CI with a custom test command (Bun, monorepo subdir)               |
| [ci-rust.yml](ci-rust.yml)                                                     | Rust workspace CI: build check + coverage; explicit `allowed-endpoints`    |
| [ci-docker.yml](ci-docker.yml)                                                 | Docker image: multi-arch PR validation, push to GHCR on main               |
| [ci-quality-only.yml](ci-quality-only.yml)                                     | Lint-only pipelines (tag/release or no PR comments)                        |
| [release-version-pr.yml](release-version-pr.yml)                               | Open `chore(release)` version-bump PRs from conventional commits           |
| [release-auto-tag.yml](release-auto-tag.yml)                                   | Tag + GitHub Release when the version PR merges                            |
| [release-version-pr-changelog-only.yml](release-version-pr-changelog-only.yml) | Version PRs for repos with no package version files                        |
| [publish-python-release.yml](publish-python-release.yml)                       | Publish to PyPI on tag (trusted publishing + attestation)                  |
| [auto-rerun-on-infra-failure.yml](auto-rerun-on-infra-failure.yml)             | Re-run failed jobs up to `max-reruns` on a transient infra outage          |
| [publish-npm-set.yml](publish-npm-set.yml)                                     | Ordered npm package-set release (trusted publishing, idempotent, verified) |
| [release-recover.yml](release-recover.yml)                                     | Resume a partially published release from the original attested artifacts  |
| [Playwright for Python (pipenv)](#playwright-for-python-pipenv)                | Playwright browsers and system packages for a pipenv project's own tests   |

<!-- markdownlint-enable MD013 -->

All starters pin reusable workflow `uses:` refs to the same lgtm-ci release
commit SHA with a `# vX.Y.Z` comment (see
[docs/workflow-contract.md](../docs/workflow-contract.md), "Action pinning
policy"); Renovate bumps every example and docs pin together (#808). Releases
from v0.75.3 resolve their own tooling from the `uses:` pin (#995), so the
starters pass no `tooling-ref`. One place keeps it, and there it must equal
the `uses:` SHA: `release-recover.yml`, whose recovery deliberately pins its
tooling from the default branch. The direct `prepare-pypi-upload` action step
in `publish-python-release.yml` stages its tooling into `.lgtm-ci-tooling`
from the copy of lgtm-ci the runner downloaded for the `uses:` pin and ignores
`tooling-ref` (#1451). Every job that calls a reusable workflow carries the
exact `permissions:` block the workflow declares; CI enforces it with
`scripts/ci/docs/validate-caller-permissions.py`.

## Reusable workflows (recommended)

Examples such as `publish-python-release.yml` and
`release-version-pr-changelog-only.yml` call `lgtm-hq/lgtm-ci` **reusable
workflows** at a pinned commit SHA.

You do **not** need to vendor anything for egress hardening: reusables carry
their allowlist presets as a workflow literal and call
`step-security/harden-runner` directly. Tooling composites are loaded inside
the reusable job via a sparse checkout of `lgtm-hq/lgtm-ci` into
`.lgtm-ci-tooling`. See
[docs/reusable-workflows.md](../docs/reusable-workflows.md) and
[docs/workflow-contract.md](../docs/workflow-contract.md).

## Caller-owned composite actions

If you invoke lgtm-ci composites directly from your own workflow (instead of a
reusable), pin each action to a commit SHA, make `step-security/harden-runner`
the first step with a literal allowlist, and check out lgtm-ci tooling before
the composites. See
[.github/actions/README.md](../.github/actions/README.md#usage-example).

## Playwright for Python (pipenv)

A job for a project that runs Playwright from Python (the `playwright` PyPI
package in its `Pipfile` dev packages): install the project, let
[`install-playwright-browsers`](../docs/actions/testing.md#install-playwright-browsers)
install the browsers and their Linux system packages through the project's own
Playwright (#1800), then run the project's own test command. It lives here
rather than as a `.yml` starter because its `pipenv` steps are your project's
commands: in a copy under `.github/workflows/`, move them into a script in
your repository and call that, as this repository's
[inline shell rule](../docs/inline-shell.md) asks.

```yaml
name: E2E

"on":
  pull_request:
  push:
    branches: [main]

permissions: {}

jobs:
  e2e:
    runs-on: ubuntu-24.04
    timeout-minutes: 30
    permissions:
      contents: read
    steps:
      - uses: step-security/harden-runner@<sha> # vX.Y.Z
        with:
          egress-policy: block
          # PyPI, the Playwright browser download and the Ubuntu apt mirrors
          # (the playwright and pypi presets in scripts/ci/lib/egress/presets.sh).
          allowed-endpoints: >-
            github.com:443 api.github.com:443 pypi.org:443 files.pythonhosted.org:443
            cdn.playwright.dev:443 storage.googleapis.com:443
            archive.ubuntu.com:80 archive.ubuntu.com:443 azure.archive.ubuntu.com:80
            security.ubuntu.com:80 security.ubuntu.com:443
      - uses: actions/checkout@<sha> # vX.Y.Z
        with:
          persist-credentials: false
      # pipx ships on the GitHub-hosted Ubuntu images.
      - name: Install pipenv
        run: pipx install pipenv
      - name: Install the project and its dev packages
        run: pipenv sync -d
      - name: Install Playwright browsers
        uses: lgtm-hq/lgtm-ci/.github/actions/install-playwright-browsers@<sha> # vX.Y.Z
        timeout-minutes: 25
        with:
          launcher: pipenv run playwright
          browsers: chromium
      - name: Run the end-to-end tests
        run: pipenv run pytest tests/e2e
```
