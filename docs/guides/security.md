# PR Automation And Security

<!-- Begin guidance -->

## Semantic PR title

`amannn/action-semantic-pull-request` expects **newline-delimited** `types` and
`scopes`. The reusable workflow normalizes legacy comma-separated overrides and
ships a correct default when `types` is omitted.

The page of the run always has the result, also in forks. By default the
workflow also posts it as a PR comment on failure and clears that when the title
is fixed. Set `post-failure-comment: false` for check-only adopters. The message
says what is wrong with this title and shows a right one when it can make one that
keeps all your rules; else it shows the rules. When the check itself fails, for
example because GitHub does not answer, it says so and does not blame the title.

The verdict is about the title the pull request has now, also when an old run is
started again. A title that changes during the run gets no verdict: the job fails,
an earlier comment stays, and the run for the new title says the rest. For that the
caller needs the `edited` type of the `pull_request` event.

For that the job asks the API of your server for the title, without `gh`. When it
gets no answer, the result of the check counts as it did before, and the message
says that the current title could not be read. With a `max-length` above 0 and no
title at all from GitHub, the job fails closed: the length cannot be checked, so
the run is red, no comment is posted or cleared, and running the job again asks
once more. Without a limit, a right format still passes.

| Input                  | Notes                              |
| ---------------------- | ---------------------------------- |
| `post-failure-comment` | Opt out for check-only workflows   |
| `comment-marker`       | Upsert marker for failure comments |
| `max-length`           | Optional title length cap          |
| `require-scope`        | Passed through to amannn           |
| `types` / `scopes`     | Override only when needed          |

Callers must grant `pull-requests: write` when `post-failure-comment` is enabled
(the default). With `post-failure-comment: false`, `pull-requests: read` is
sufficient. Workflow root `permissions: {}` otherwise strips PR access from the
reusable job.

Avoid a per-PR `concurrency` group on the caller. A bot that pushes and then
edits the PR body fires `synchronize` and `edited` back to back. With
`cancel-in-progress: true` the second run cancels the first, which leaves a
cancelled check on the head commit; `cancel-in-progress: false` still cancels a
superseded pending run. Without a group, runs can overlap. The semantic check
reads the current title from the API, so a run that starts after a title fix
passes. A run that already failed on the older title can still finish last.
Its failed check run stays on that head commit, because later runs add check
runs rather than replace them; only a new head commit starts a clean set. The
next successful run edits the failure comment, which then says that the title is
right. Format and `max-length` are checked on the same title, the one the
pull request has when the run starts its check, and not on the title of the event.

## Security audit (lintro + osv-scanner)

`reusable-security-audit.yml` runs osv-scanner via the pinned py-lintro Docker
image and uploads a comment artifact on pull requests. The audit step uses
`continue-on-error` with an explicit fail step so comment generation still runs
when vulnerabilities are found.

Post the marker-based PR comment from a separate caller job using
`reusable-publish-security-audit-comment.yml` (same split pattern as quality
lint + publish-quality-summary). The audit reusable requires only
`contents: read` and `packages: read`.

Add `merge_group:` to the caller workflow when using merge queue (audit runs;
artifact upload and PR comment publish remain `pull_request`-only).

| Input                     | Notes                                     |
| ------------------------- | ----------------------------------------- |
| `lintro-image`            | Override when adopting a newer lintro pin |
| `audit-script`            | Rarely needed — override for custom scans |
| `upload-comment-artifact` | Set `false` for push/schedule check-only  |
| `comment-marker`          | Used by publish reusable                  |

The bundled audit script exposes `lintro-version` and `lintro-source` after
the pull. The version is the release inside the image or `unknown` if inspection
fails. The pinned digest and an explicitly identical pin both report
`workflow default`. A different image reports `caller override`. Both outputs
stay empty if the pull fails. See the
[Lintro contract](../contract/lintro.md#lintro-version-and-source).

The comment formatter's error output can quote the audited `.osv-scanner.toml`
and the scan results, so the audit script prints it between
`::stop-commands::` and a random resume token, whether the formatter fails or
succeeds with warnings. When the formatter cannot read the suppression file
(including an `IgnoredVulns` that is not an array), the comment says so and
never says "No suppressions configured."

```yaml
"on":
  pull_request:
  merge_group:
    types: [checks_requested]
  push:
    branches: [main]
  schedule:
    - cron: "30 5 * * 1"

jobs:
  security-audit:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-security-audit.yml@<sha>
    permissions:
      contents: read
      packages: read
    with:
      job-name: "🔐 Security Audit"
      lintro-image: ghcr.io/lgtm-hq/py-lintro@sha256:...
      upload-comment-artifact: ${{ github.event_name == 'pull_request' }}

  publish-security-audit-comment:
    needs: security-audit
    if: >-
      !cancelled()
      && github.event_name == 'pull_request'
      && github.event.pull_request.head.repo.fork == false
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-security-audit-comment.yml@<sha>
    permissions:
      contents: read
      pull-requests: write
```

For push/schedule workflows, omit the publish job and pass
`upload-comment-artifact: false`.

`reusable-publish-security-audit-comment.yml` also accepts `comment-history`
and `comment-history-limit` (see
[PR comment run history](comment-history.md#pr-comment-run-history-comment-history-1346)).

## PR file breakdown comment

`reusable-publish-file-breakdown.yml` fetches the PR changed-files payload via
`gh api --paginate`, renders a grouped breakdown (files/additions/deletions per
top-level directory) with a capped collapsible per-file table, and upserts it as
a marker-based PR comment. All steps skip when no PR number can be detected;
fork PRs skip the comment post.

| Input                   | Notes                                   |
| ----------------------- | --------------------------------------- |
| `comment-marker`        | Upsert marker for the PR comment        |
| `max-rows`              | Per-file rows shown (capped at 500)     |
| `job-name`              | Display name                            |
| `egress-preset`         | GitHub API + tooling checkout           |
| `comment-history`       | Keep earlier runs in an archive (#1346) |
| `comment-history-limit` | Earlier runs kept (`0` = unlimited)     |

```yaml
jobs:
  file-breakdown:
    if: >-
      github.event_name == 'pull_request'
      && github.event.pull_request.head.repo.fork == false
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-file-breakdown.yml@<sha>
    permissions:
      contents: read
      pull-requests: write
```

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-publish-file-breakdown`](../reference/reusable-publish-file-breakdown.md)
- [`reusable-publish-security-audit-comment`](../reference/reusable-publish-security-audit-comment.md)
- [`reusable-security-audit`](../reference/reusable-security-audit.md)

[Back to Reusable Workflows](../reusable-workflows.md)
