# Tests

<!-- Begin guidance -->

See [test summaries](test-summary.md), [matrix aggregation](matrix-aggregation.md),
[Playwright](playwright.md), [Node coverage](node-coverage.md) and [Rust](rust.md).

```yaml
jobs:
  node:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-node.yml@<sha>
    permissions:
      # actions: read — the aggregate job's artifact-availability wait (#803)
      actions: read
      contents: read
      pull-requests: write
    with:
      node-versions: "20,22"
      pre-test-command: bun run build
      upload-build-artifact: true

  python:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-python.yml@<sha>
    permissions:
      # actions: read — the aggregate job's artifact-availability wait (#803)
      actions: read
      contents: read
      pull-requests: write
    with:
      coverage: true
      upload-coverage: true

  shell:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-shell.yml@<sha>
    permissions:
      # actions: read — the aggregate job's artifact-availability wait (#803)
      actions: read
      contents: read
      pull-requests: write
    with:
      test-path: tests/bats

  e2e:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-e2e.yml@<sha>
    permissions:
      contents: read
    with:
      browsers: chromium

  e2e-playwright:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-e2e-playwright.yml@<sha>
    permissions:
      actions: read
      contents: read
      pull-requests: write
    with:
      job-name: "🎭 E2E Tests"
      browsers: chromium
      grep: "@smoke"

  e2e-matrix:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-e2e-matrix.yml@<sha>
    permissions:
      # Just read since #770: the Pages deploy moved to
      # reusable-publish-test-results-pages.yml, which the caller invokes in its
      # own job when it publishes.
      actions: read
      contents: read
    with:
      test-suites: smoke,visual
      browsers: chromium,firefox
```

`reusable-test-shell.yml` and `reusable-test-shell-run.yml` take two inputs for
kcov coverage (#1373):

- `coverage-include-path` (default `scripts/ci/lib`): comma-separated
  repo-relative files and folders whose Bash scripts are measured, and nothing
  else in them. See [which files count](#which-files-shell-coverage-measures).
  The default is lgtm-ci's own library location; callers set it to their own
  shell library path (for example `scripts/lib,scripts/ci/lib`). The run fails
  with an `::error::` naming the
  paths when none of them exists in the checkout; missing entries next to an
  existing one only warn. Migration: before this input existed the run always
  pointed kcov at `scripts/ci/lib` and reported 0% when that directory was
  absent; a caller without `scripts/ci/lib` must now set
  `coverage-include-path` to its library path (or `coverage-on-empty:
not-applicable` when it has no library) instead of relying on a 0% result.
- `coverage-on-empty` (`fail` default, or `not-applicable`): what to do when
  there is nothing to measure. With `fail` the run stops when the paths hold no
  Bash script, and scripts without a single line keep the 0% result, so a
  `coverage-threshold` above 0 fails. `not-applicable` reports
  `coverage-percent` as `n/a`, skips the threshold check with a `::notice::`,
  and the PR summary shows `n/a` with no percent sign or threshold verdict.
  A kcov report without line totals is unreadable, not empty: with a
  `coverage-threshold` above 0 the job fails, whatever this input says.

In a sharded run, one shard report that fails a check stops the merge, and the
error names the file (#1720). The checks:

- well-formed UTF-8 XML with one `<coverage>` root, no entity declaration and no
  DOCTYPE except the Cobertura one kcov writes;
- `line-rate`, `branch-rate`, `lines-valid` and `lines-covered` on the root, each
  rate from 0 to 1 and in line with its counts (branch counts only when present);
- a `filename` on every `<class>`, and a whole `number` and `hits` on every
  `<line>`, which must be inside a class;
- lines that add up to the root's `lines-valid` and `lines-covered`, each line of
  a file counted once;
- no namespace prefix on any element or attribute.

`reusable-publish-test-summary.yml` posts the one comment of a test or coverage workflow.
Artifact-based comments use `reusable-publish-artifact-report.yml`.

The comment is made from [the test records](../contract/results-v2.md) that
`results-artifact-pattern` names. A caller with tests that ran elsewhere gives JUnit XML with
`junit-artifact` ([junit-artifact.md](../junit-artifact.md)), or the numbers `tests-passed`,
`tests-failed` and so on. What it says, and what it says when results are missing:
[What the comment says](../contract/test-summaries.md#what-the-comment-says) and
[Test summary without results](test-summary.md).

- The total is the sum of all outcomes, skipped tests included. A total that is larger than the other
  numbers of a caller shows the rest as another outcome; a smaller one fails the job.
- An expected failure and an unexpected pass have a column of their own and are neither passed nor
  failed. A strict unexpected pass is a failure, as pytest reports it.
- A test that passed on a retry has passed, and the report names it. `flaky-tests: fail` makes the run
  red for it.
- Every text of the tested project passes through the [sanitiser](../comment-sanitize.md), so no test
  name can link, mention anyone or add markup.

Quality lint-only checks use `reusable-quality-lint.yml`; PR lint summaries use
`reusable-publish-quality-summary.yml` (called directly by the caller workflow).

## Which files shell coverage measures

lgtm-ci chooses the files and gives kcov the exact list (#2178), the same for every
process and shard. A file is a Bash script when one of these says so, in this order:

1. its first line, such as `#!/usr/bin/env bash` or `#!/usr/bin/env -S bash -e`;
2. a comment at its start: `# shellcheck shell=bash`;
3. its ending: `.sh` or `.bash`.

Text, YAML, JSON and scripts for other programs never count, whatever letters they hold.
Templates (`.sh.in`), links, and paths with `/tests/`, `/tmp/` or `/bats-` in them are left
out on purpose.

**A library without an ending and without a first line** looks like any other text. Add
`.sh`, `.bash` or the line `# shellcheck shell=bash`, and it is measured.

Some shell files have no true figure. The report names them with the reason, beside the
percentage, and they do not fail a threshold:

| File                                                               | Why                                                                                                                                                        | What helps                                |
| ------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------- |
| A `.bash` file without `sh` in its first 80 bytes that no test ran | kcov 44 finds unused scripts by those letters                                                                                                              | `#!/usr/bin/env bash` as its first line   |
| A script for `zsh`, `ksh` or another shell                         | kcov follows only Bash                                                                                                                                     | Nothing. It is not part of the percentage |
| A script for `sh` of which no line ran in Bash                     | kcov follows it only when Bash sources it or a test runs `bash <file>`, not `sh <file>` or `./<file>`, even where `sh` is Bash. Its lines count as not run | Source it, or run it with `bash`          |

Two things stop the run before the tests, each with its own message: a script with a comma
in its name, because kcov splits the list there, and a list longer than the 128 KiB Linux
allows for one argument. The list is never cut short.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-publish-artifact-report`](../reference/reusable-publish-artifact-report.md)
- [`reusable-publish-quality-summary`](../reference/reusable-publish-quality-summary.md)
- [`reusable-publish-test-results-pages`](../reference/reusable-publish-test-results-pages.md)
- [`reusable-publish-test-summary`](../reference/reusable-publish-test-summary.md)
- [`reusable-quality-lint`](../reference/reusable-quality-lint.md)
- [`reusable-test-e2e`](../reference/reusable-test-e2e.md)
- [`reusable-test-e2e-matrix`](../reference/reusable-test-e2e-matrix.md)
- [`reusable-test-e2e-playwright`](../reference/reusable-test-e2e-playwright.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)
- [`reusable-test-shell-run`](../reference/reusable-test-shell-run.md)

[Back to Reusable Workflows](../reusable-workflows.md)
