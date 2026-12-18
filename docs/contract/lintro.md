# Lintro version and source

<!-- Begin guidance -->

`reusable-quality-lint.yml`, the `run-quality` action, `reusable-security-audit.yml`
and `reusable-ai-review.yml` expose `lintro-version` and `lintro-source`. The
install or pull step records both in the job summary and outputs before the
check starts. A later failure or timeout leaves them intact. Skipped or
rejected requests and failed pulls leave both outputs empty. PR comments
omit this information.

Quality and security default to the `ghcr.io/lgtm-hq/py-lintro` digest pinned
in `lintro-image`. An explicit identical pin also reports `workflow default`.
A different image reports `caller override`. Blank image references fail
before the pull. The summary includes the validated digest. If the image
reference or release cannot be verified, `lintro-version` is `unknown` and
the step warns without changing the check result.

AI review reports the installed PyPI release. An empty `lintro-version` input
uses `DEFAULT_LINTRO_VERSION` and reports `workflow default`. A supplied
version reports `caller override` and the summary includes the default.
An older supported release triggers a notice.

## Keeping lintro current

Every default above is read at the lgtm-ci commit your `uses:` line pins
(`job.workflow_sha`): `DEFAULT_LINTRO_VERSION` from `scripts/ci/versions.env` for
AI review, the `lintro-image` digest for quality and security. Moving that pin
to a newer lgtm-ci release is the only step needed to get a newer lintro. Leave
`lintro-version` and `lintro-image` unset: a value there freezes lintro until
you edit it again (#1943).

Each lintro release reaches lgtm-ci main without manual work. Renovate bumps the
default in its own `fix(deps)` pull request and automerges it when green, and
that commit opens or updates a version PR. A version PR that releases only such
tool-pin bumps merges itself once the canary and every required check pass
([Tool-pin releases merge themselves](external-verification.md#tool-pin-releases-merge-themselves-1946));
any other release is merged by hand. A
major lintro release is typed `feat(deps)!` and waits for review. The py-lintro
image used by
`reusable-quality-lint.yml` and `reusable-security-audit.yml` follows in a
separate update, because a new image can need formatting fixes in lgtm-ci itself.
`scripts/ci/maintenance/check-lintro-pins.py` fails CI if a lintro pin appears that
Renovate does not update.

For an adopter's Renovate to bump its lgtm-ci pins:

- **Keep the built-in `github-actions` manager on.** `config:recommended` and
  `config:best-practices` include it. It updates
  `uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-*.yml@<sha> # vX.Y.Z`, reusable
  workflows included. If you set `enabledManagers`, list `github-actions`. Do not
  list `lgtm-hq/lgtm-ci` in `ignoreDeps`.
- **Keep the `# vX.Y.Z` comment on the pin line.** Renovate reads it to know which
  release the SHA is. Without it, a bare SHA is tracked as a digest of the default
  branch, not of releases.
- **Merge or automerge the PRs.** Renovate does not automerge by default. A lintro
  bump often ships inside a **minor** lgtm-ci release (any pending `feat` makes the
  release minor), so automerging only patches still leaves most lintro updates
  waiting for you. To follow lintro without work, automerge lgtm-ci minor and
  patch updates, gated by your own required checks:

  ```json
  {
    "extends": ["config:best-practices"],
    "packageRules": [
      {
        "matchManagers": ["github-actions"],
        "matchPackageNames": ["lgtm-hq/lgtm-ci"],
        "groupName": "lgtm-ci",
        "matchUpdateTypes": ["minor", "patch"],
        "automerge": true
      }
    ]
  }
  ```

  The trade-off: lgtm-ci is `0.x`, and its breaking changes are released as
  minors (titled with `!` and described in `docs/migration/`). With minor
  automerge, your CI is the only thing that catches one. If you prefer to read
  those first, automerge `patch` only and merge minors yourself; a lintro bump in a
  minor release then waits for that merge.

- **Minimum release age.** `config:best-practices` sets one only for npm, so lgtm-ci
  PRs open as soon as a release is tagged. A `minimumReleaseAge` you set for every
  package also delays lgtm-ci (and so lintro) by that age. Exempt
  `lgtm-hq/lgtm-ci` if that matters to you.
- **Extra SHA pins.** The built-in manager does not see a `tooling-ref:` input
  or an `actions/checkout` `ref:` pin of lgtm-ci, even with a version comment.
  A `tooling-ref` left behind after a `uses:` bump fails the job by default
  (it must equal `job.workflow_sha`), so sort this out before you turn on
  automerge: drop `tooling-ref` (it is deprecated and defaults to the workflow
  pin, #995), or copy the four `lgtm-ci` regex managers from the
  `lgtm-hq/.github` `renovate-config.json` preset so both pins move in one PR.
- **Renovate on GitHub Enterprise Server** needs a github.com token
  (`GITHUB_COM_TOKEN` or a `hostRules` entry) to read lgtm-ci's tags.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-ai-review`](../reference/reusable-ai-review.md)
- [`reusable-quality-lint`](../reference/reusable-quality-lint.md)
- [`reusable-security-audit`](../reference/reusable-security-audit.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
