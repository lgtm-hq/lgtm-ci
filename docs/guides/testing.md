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
      contents: read
    with:
      test-suites: smoke,visual
      browsers: chromium,firefox
```

`reusable-test-shell.yml` and `reusable-test-shell-run.yml` take two inputs for
kcov coverage (#1373):

- `coverage-include-path` (default `scripts/ci/lib`): comma-separated
  repo-relative paths kcov instruments, one `--include-path` and one
  `--bash-parse-files-in-dir` per entry. The default is lgtm-ci's own library
  location; callers set it to their own shell library path (for example
  `scripts/lib,scripts/ci/lib`). The run fails with an `::error::` naming the
  paths when none of them exists in the checkout; missing entries next to an
  existing one only warn. Migration: before this input existed the run always
  pointed kcov at `scripts/ci/lib` and reported 0% when that directory was
  absent; a caller without `scripts/ci/lib` must now set
  `coverage-include-path` to its library path (or `coverage-on-empty:
not-applicable` when it has no library) instead of relying on a 0% result.
- `coverage-on-empty` (`fail` default, or `not-applicable`): what to do when
  kcov instruments zero lines. `fail` keeps the 0% result, so a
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

`reusable-publish-test-summary.yml` is the shared internal workflow used by
language test reusables to publish test summaries (rich coverage table when
coverage was collected, otherwise test pass/fail totals). Artifact-based comments
use `reusable-publish-artifact-report.yml`.

The totals table comes from the `results.v1` documents named by
`results-artifact-pattern`, from the JUnit XML reports named by
`junit-artifact` (#1686: the workflow counts every test case itself, see
[junit-artifact.md](../junit-artifact.md); setting both inputs fails the job),
or, for a direct caller without either, from the count inputs `tests-passed`, `tests-failed`, `tests-total`,
`tests-skipped`, `tests-xfailed` and `tests-xpassed` (the last three strings,
default empty, read as 0).

The layout is verdict first (#1831; every caller's comment changed with it,
there is no switch back). The results heading states the verdict over the
tests that ran, `passed + failed`: `85 of 85 run passed (100%)` (the
percentage rounded down), `3 of 88 run failed`, or `No tests ran` when that
is 0. Without counts it says why instead: `Test results unavailable`,
`Test counts unreadable`, `Test results incomplete` or
`Test counts unavailable`, and no table follows.

The table lists the outcomes first, without emoji, and ends with **Total**,
the sum of the rows above it (#1684, #1685, #1831):

- **Passed**, **Failed** and **Skipped** always show: `tests-passed`,
  `tests-failed` and `tests-skipped`, or the document's counts.
- **Expected failures** appears when `tests-xfailed` (or `counts.xfailed`)
  is above 0: tests marked to fail that failed.
- **Unexpected passes** follows when `tests-xpassed` (or `counts.xpassed`) is
  above 0, with one ⚠️ line under the table: `If it passes consistently,
remove its marker` (`If one passes consistently, ...` for several). When
  the document names them (`unexpected_passes`, written by the pytest
  parser from v0.124.0, #1831), the test ids follow as a list, sanitised,
  at most 50 and at most 10,000 bytes, the rest as `- and N more`. A test
  that passed on several matrix legs is listed once, and a leg whose report
  only counts them names none; a line under the list gives how many are
  counted but not listed.
  Without the list (simple inputs, JUnit, other parsers) the line gives the
  count only. A strict unexpected pass is reported by pytest as failed and
  stays under Failed.
- **Other** appears next only when the total is larger than
  `passed + failed + skipped + xfailed + xpassed`, and shows the difference:
  tests the report counts in its total in none of those rows, for example
  skipped tests of a direct caller that passes no `tests-skipped`, or
  pytest's expected failures from a document written before #1685. There is
  no row when the difference is 0 or negative. pytest errors are not in it:
  the pytest parser counts them as failed, as the JUnit parser does for
  `<error>`.
- **Total** is the caller's total (`tests-total` or `counts.total`) when the
  rows fit in it, which they do for every parser. A total smaller than the
  rows, such as `passed + failed` with `tests-total-excludes-skipped: true`,
  is not shown: Total is then the sum of the rows, skipped included.

The status line and the verdict do not change with expected failures or
unexpected passes: a run with `failed = 0` stays ✅ PASSED.

When the document has an `expected_failures` list (pytest and JUnit fill
it), a collapsed block follows the table. Its summary line gives the totals,
for example `Expected failures: 38 tests, 3 reasons` (`in the 50 listed`
when the document left some out). The tests are grouped by exact reason,
the largest group first (ties in report order) with its size, `- **known
bug** (12)`, or `*No reason given*`; under each reason, one line per file
(the id up to its first `::`, in report order) lists the test names. The
directory prefix every file shares is dropped (`tests/unit/`), and so is a
parametrize id (`[py3.12]`) that two or more listed tests all end with. An
id without `::` is listed under its reason as is. File, test name and reason
all go through the comment sanitiser
([comment-sanitize.md](../comment-sanitize.md)), names as code and reasons as
text, so a reason cannot mention anyone, link, or inject markup. The comment
shows at most 50 tests and at most 200 characters of each file, name and
reason (the document keeps 500). Sanitising expands text (`<` becomes
`&lt;`), and the comment must stay well within GitHub's limit (262,144
bytes; an oversized comment is replaced by a notice and fails the step), so
tests stop once the block would pass 20,000 bytes, measured after
sanitising (#1702). A last line says `and N more` for every entry not shown.
The table, status and footer are never cut: with the largest list and a
2,000-character suite name the whole comment stays near 40,000 bytes. A
matrix aggregate lists the same test (same id and reason) from several legs
once; when that leaves fewer entries than the Expected failures count, a line
says so. The direct-caller inputs carry counts only, no list; a
`RESULTS_EXPECTED_FAILURES_FILE` in the environment is ignored on that path.

The run-history totals line follows the table, for example
`229 passed, 0 failed, 13 skipped, 13 expected failures`; unexpected passes
add `, N unexpected passes` and anything left `, N other`.

`tests-skipped`, `tests-xfailed` and `tests-xpassed` accept digits only. Any
other value (a sign, decimal point, space, exponent or hex prefix) is ignored
with a warning that names the input but not the value, and the tests it would
have covered show under Other. When `tests-xfailed` and `tests-xpassed` add up
to more than `tests-total` leaves after passed, failed and skipped, both are
ignored with one warning naming the two inputs (#1702): rows that cannot add
up to the total are not shown, and the rest of the total shows as Other.
Leading zeros in any count are dropped (`08` reads as 8). The other counts
must be plain whole numbers of at most nine digits; anything else is
unreadable (#1676): the comment names the field, shows no totals, and its
status is `NO COUNTS`, never a pass.

Quality lint-only checks use `reusable-quality-lint.yml`; PR lint summaries use
`reusable-publish-quality-summary.yml` (called directly by the caller workflow).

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
