# PR comment run history (`comment-history`, #1346)

<!-- Begin guidance -->

Every PR comment publisher edits its marker comment in place. The latest result
stays on top and up to three earlier runs fold into a collapsible
**🕘 Previous runs** archive (the default since #2241). Set
`comment-history: false` to overwrite the comment on each run instead; the next
update then drops an archive that is already there. See
[post-pr-comment run history](../actions/pr-comments.md#run-history-history-1346)
for the format, ordering, size budget and race behaviour.

<!-- markdownlint-disable MD013 -- input reference table -->

| Input                   | Default | Purpose                                                                  |
| ----------------------- | ------- | ------------------------------------------------------------------------ |
| `comment-history`       | `true`  | Keep earlier runs in the archive under the latest result                 |
| `comment-history-limit` | `3`     | Earlier runs kept; `0` = unlimited within the 60,000-byte comment budget |

<!-- markdownlint-enable MD013 -->

Both inputs are accepted by:

- the test summary publisher `reusable-publish-test-summary.yml`, whose
  archived entries are labelled with the run's totals line
  (`42 passed, 1 failed · 91.2% cov`, or the coverage of a workflow without
  tests), and the facades that call it: `reusable-coverage.yml`,
  `reusable-rust-test.yml`, `reusable-site-quality.yml`,
  `reusable-test-e2e-playwright.yml`, `reusable-test-node.yml`,
  `reusable-test-node-custom.yml`, `reusable-test-python.yml` and
  `reusable-test-shell.yml`. The read-only `*-run.yml` variants publish nothing
  and do not declare them;
- `reusable-publish-quality-summary.yml` (entries labelled with lintro's total
  issue count);
- `reusable-publish-security-audit-comment.yml`,
  `reusable-publish-file-breakdown.yml`, `reusable-publish-artifact-report.yml`
  and `reusable-publish-artifact-preview.yml`, plus the facades that call the
  artifact-report publisher: `reusable-link-check.yml` and
  `reusable-validate.yml`;
- `reusable-publish-site-comment.yml`.

`reusable-semantic-pr-title.yml` takes them for its failure comment. Two suites
that post on one pull request need two markers:
with one marker they share one comment. The file breakdown is already cumulative
over the PR, so its archive adds little; turn it off where it is in the way. An
artifact preview keeps of each earlier run one line with its number, commit
and time, because its download link may no longer work. A site
comment keeps the whole text of earlier runs, and the download it names lasts
seven days.

```yaml
jobs:
  python:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-python.yml@<sha>
    permissions:
      actions: read
      contents: read
      pull-requests: write
    with:
      coverage: true
      comment-history-limit: 5 # or comment-history: false for no archive
```

## When the problem is gone

Our own reports never delete a comment and never leave one with a result that no
longer holds (#2241). They edit it, and where there is none they make none:

| Comment         | When                                 | It then says                             |
| --------------- | ------------------------------------ | ---------------------------------------- |
| Title           | The title is right                   | "The title is right"                     |
| Validation      | Its script and its whole job pass    | "The check passes now"                   |
| Preview         | There is no address                  | "No preview was published for this run"  |
| Preview         | The address is not plain `https://`  | "The preview of this run is not linked"  |
| Artifact report | The report is missing or empty       | "No report was published for this run"   |
| Artifact report | The artifact could not be downloaded | "We couldn't download this run's report" |

A notice is written only for a pull request from the repository itself, and only
while it still has the commit of the run; for a title, also only while it still has
that title. When GitHub does not answer, the comment stays as it is and the run has a
warning. The setup of the job, its security checks and a refused file still turn it red,
and so does a report that cannot be posted.

**After a pass** a validation changes only a comment whose newest heading is
`<name> Failed`, with its own name (`job-name`). A failure under an earlier name stays.
After a failure the marker alone decides which comment is replaced, so each validation
needs a `comment-marker` of its own.

It looks for its failure before any command of the caller runs, and after a pass the job
that posts does not start when there is none. **In a private repository** the first job,
which has `contents: read` alone, may not read the comments. The job that posts has the
right and looks itself. So there, with `publish-validation-report: true` (off by
default), each validation that passes costs one short extra job. In a public repository
only one that settles a failure does, or one for which GitHub did not answer the first
job. On GitHub Enterprise Server the job that posts cannot run, so it is not started
after a pass.

Somebody who uses the `post-pr-comment` action directly can still ask for a
deletion with `delete-on-empty`, or for a new comment with `mode: create`.

## PR comment fields (`comment-fields`, #1677)

Every workflow that posts a pull request comment takes `comment-fields`
(string, default empty): labelled values shown under the comment's heading,
one `Label: value` per line, for example the environment a test run targeted.
A bad line becomes a note in the comment and a warning in the job log, never a
failure. Rules, limits and messages: [comment-fields.md](../comment-fields.md).

```yaml
jobs:
  e2e:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-e2e-playwright.yml@<sha>
    permissions:
      actions: read
      contents: read
      pull-requests: write
    with:
      comment-fields: |
        Environment: staging
        Environment URL: https://staging.example.com
        Region: eu-west-1
```

The input is accepted by every workflow that takes `comment-history` (listed
above) and by `reusable-semantic-pr-title.yml`. The read-only `*-run.yml`
variants publish nothing and do not declare it.
`scripts/ci/workflows/validate_comment_fields_forwarding.py` fails when a
workflow posts a comment, or calls one that does, without declaring and
forwarding the input.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-link-check`](../reference/reusable-link-check.md)
- [`reusable-publish-artifact-preview`](../reference/reusable-publish-artifact-preview.md)
- [`reusable-publish-artifact-report`](../reference/reusable-publish-artifact-report.md)
- [`reusable-publish-file-breakdown`](../reference/reusable-publish-file-breakdown.md)
- [`reusable-publish-quality-summary`](../reference/reusable-publish-quality-summary.md)
- [`reusable-publish-security-audit-comment`](../reference/reusable-publish-security-audit-comment.md)
- [`reusable-publish-site-comment`](../reference/reusable-publish-site-comment.md)
- [`reusable-publish-test-summary`](../reference/reusable-publish-test-summary.md)
- [`reusable-rust-test`](../reference/reusable-rust-test.md)
- [`reusable-semantic-pr-title`](../reference/reusable-semantic-pr-title.md)
- [`reusable-site-quality`](../reference/reusable-site-quality.md)
- [`reusable-test-e2e-playwright`](../reference/reusable-test-e2e-playwright.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-node-custom`](../reference/reusable-test-node-custom.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)
- [`reusable-validate`](../reference/reusable-validate.md)

[Back to Reusable Workflows](../reusable-workflows.md)
