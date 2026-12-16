# Job display names

<!-- Begin guidance -->

GitHub can render unevaluated `job.name` expressions in the checks UI when a job
is skipped by `if:`. lgtm-ci uses a **hybrid** policy (issue #168 §12):

<!-- markdownlint-disable MD013 -->

| Pattern                | When                                                      | Check name behavior                                                   |
| ---------------------- | --------------------------------------------------------- | --------------------------------------------------------------------- |
| **Split reusables**    | Consumer-facing modes (Vitest vs custom Node)             | Matching workflow only; `job-name` drives test check name.            |
| **`job-name` input**   | Always-run jobs (quality, publish, Rust test, split Node) | Caller passes the visible check label.                                |
| **Static inner names** | Internal matrix legs (Python, Docker, E2E)                | Fixed labels; GitHub appends matrix suffix. Brand via caller `name:`. |

<!-- markdownlint-enable MD013 -->

Contract enforcement: `scripts/ci/quality/validate-static-job-names.sh` (also
covered by BATS). Do not use `matrix.`, `format(`, or ternary `&& … ||`
expressions in `job.name` on jobs that have `if:`. Documented exceptions live
in that script; `reusable-test-shell.yml` `test-sharded` and `aggregate` are
excepted so coverage shards can use derived names while the fan-in job keeps
the caller `job-name` required-check context (#874). Sharded TAP/coverage
artifacts include `inputs.comment-marker` so two workflow calls in one run
cannot mix load-bearing fan-in inputs.

## Tooling sparse-checkout

When a reusable workflow job invokes a script-backed composite from
`.lgtm-ci-tooling/.github/actions/`, the job's `Checkout lgtm-ci tooling` step
must sparse-checkout `scripts/ci/` alongside `.github/actions/` (cone mode).

Contract enforcement: `scripts/ci/quality/validate-tooling-sparse-checkout.sh`
(covered by BATS).

**Node testing:** Vitest callers use `reusable-test-node.yml` with `job-name`.
Custom package scripts use `reusable-test-node-custom.yml` with required
`test-command` and `job-name`.

## Reserved tooling path

`.lgtm-ci-tooling` at the root of a repository is reserved: every reusable
workflow checks lgtm-ci's tooling out there, and that checkout empties the
directory first, through a tracked symbolic link the directory it points at.
A repository must not track anything at or under that path, neither files,
a symbolic link nor a gitlink (the single entry a job records when it stages
everything after the tooling checkout). A top-level name that differs only
in ASCII case counts too: on the case-insensitive file systems of macOS and
Windows runners it is the same directory.

Since #1830 such a commit fails, with one
`::error title=reserved tooling path::` that names every tracked path, in
two places only:

- on pull requests, in the `quality` job of `reusable-quality-lint.yml`,
  right after the caller checkout and before the tooling checkout (on a pull
  request that is the merge commit, so a pull request that adds such a file
  fails);
- at release, in `reusable-release-version-pr.yml`: in the `prepare` and
  `version-pr` jobs right after the caller checkout, in the
  `version-update-hook` job before the tooling is extracted, and for the
  resolved release base inside `checkout-release-base.sh` before the base is
  checked out (the base can differ from the triggering commit). Before #1830
  the version pull request deleted such files without a word.

A repository that does not use the shared lint workflow is told at release
time. Other reusable workflows do not check: on them the tooling checkout
replaces what is tracked there, as it always has.

No step moves, deletes or restores a file. The fix is one commit: move the
files out of the path (`git mv`; `git rm --cached .lgtm-ci-tooling` for a
gitlink), then ignore it:

```gitignore
/.lgtm-ci-tooling/
```

Ignoring the path does not untrack a file already tracked there; remove it
from the index first. The check is
`.github/actions/checkout-and-harden/refuse-reserved-tooling-path.sh`; the
workflow steps carry a generated copy, because no tooling is on disk yet
([inline-shell.md](../inline-shell.md#exception-1-generated-copies)). It prints
nothing when nothing is tracked there.

## Tooling token (#1451)

A reusable workflow checks out its own tooling into `.lgtm-ci-tooling` with the
job's `github.token`. That token can read the tooling repository when it is
public, or when it is the caller's own repository. When the tooling repository
is a private mirror, the caller's token cannot read it and the checkout fails.

The optional secret `LGTM_CI_TOOLING_TOKEN` is the credential for that
checkout, and for nothing else:

<!-- markdownlint-disable MD013 -- expression lines exceed the limit -->

```yaml
jobs:
  semantic-title:
    uses: <owner>/<mirror>/.github/workflows/reusable-semantic-pr-title.yml@<sha>
    secrets:
      LGTM_CI_TOOLING_TOKEN: ${{ secrets.LGTM_CI_TOOLING_TOKEN }}
```

<!-- markdownlint-enable MD013 -->

A caller that does not pass it sees no change: every tooling checkout uses
`token: ${{ secrets.LGTM_CI_TOOLING_TOKEN || github.token }}`.

- **Every reusable workflow accepts it.** Each reusable that checks out
  tooling declares `LGTM_CI_TOOLING_TOKEN` under `on.workflow_call.secrets`
  with `required: false`; that is all of them except
  `reusable-scorecards.yml`, which checks out no tooling. In
  `reusable-release-version-pr.yml` the `version-update-hook` job runs
  caller code, so it does not check out the tooling: it receives it as a
  digest-checked artifact from the `prepare` job and still holds no secret
  and no token. Passing a secret to a reusable that does not declare it is a
  workflow error, so pass it only where it is declared.
- **Scope of the token.** Contents read on the tooling repository only, with
  no other permission and no other repository, and the shortest expiry you
  can operate. Store it as a repository or organisation secret.
- **It does not isolate anything.** The checkout leaves the tooling in the
  workspace, and the caller's own code (tests, builds, hooks) runs later in
  the same job. That code can read the private tooling, and with effort the
  token. Treat the secret as readable by every job that receives it, and pass
  it only from trusted callers on trusted runners. The checkout never
  persists the credential (`persist-credentials: false`), which keeps it out
  of the git config and does nothing more.
- **It has to be a stored secret.** A token minted in an earlier job cannot
  be handed to a reusable workflow's secret: the runner drops a job output
  that contains a secret. So this secret cannot hold a token minted for each
  run, and has to be rotated instead. To use short-lived tokens, pass a
  GitHub App instead (next section).
- **Fork pull requests get no secret.** The checkout falls back to
  `github.token` and fails against a private mirror, as it does today.
- **Not accepted:** `secrets: inherit`. A wrapper reusable forwards the
  secret to a nested reusable by name.

- **`persist-credentials` on `checkout-and-harden` is ignored.** An external
  caller that passed `persist-credentials: true` to the composite no longer
  gets persisted credentials on the tooling checkout. The input still loads,
  and does nothing.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-quality-lint`](../reference/reusable-quality-lint.md)
- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)
- [`reusable-scorecards`](../reference/reusable-scorecards.md)
- [`reusable-semantic-pr-title`](../reference/reusable-semantic-pr-title.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-node-custom`](../reference/reusable-test-node-custom.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
