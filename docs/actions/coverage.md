# Coverage actions

Collecting, thresholding, badging, and publishing coverage. See
[reusable-coverage.yml](../workflows/testing.md#coverage) for the
workflow-level equivalent.

## collect-coverage

Aggregate coverage from multiple sources and formats.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/collect-coverage@<sha> # vX.Y.Z
  with:
    coverage-files: "coverage/*.json" # glob or comma-separated
    input-format: "auto" # 'auto', 'istanbul', 'coverage-py', 'lcov'
    output-format: "" # '' (same as input, default), 'json', 'lcov', 'cobertura'
    merge-strategy: "union" # 'union', 'intersection'
```

**Outputs:** `merged-coverage-file`, `coverage-percent`, `lines-coverage`,
`branches-coverage`, `functions-coverage`. Auto-detects format from file
content; merges coverage across Python and JavaScript projects.

Format integrity (#1078): a detected format is checked against the file's
content before merging, so a mislabeled file fails by name rather than
yielding an empty report. With `output-format` empty the merged file keeps
the input format (`merged-coverage.json`, `.lcov` or `.xml`); requesting a
format with no converter (such as LCOV to JSON) exits 2 with
`unsupported coverage conversion: <src> -> <dst>`. A single LCOV file passes
through untouched, so full LCOV with branch/function records does not need
the `lcov` binary; merging **two or more** full LCOV files still does (the
built-in fallback merges line records only and refuses `FN`/`BRDA` records
by name — install `lcov` in the producing job or upload one file per call;
coverage is single-runtime by design, #756). Line-only LCOV reports `branches-coverage` and
`functions-coverage` as `n/a`; a valid LCOV file with no lines found merges
to 0% with a `::warning::` annotation.

JSON layouts (#1776): a JSON report is told apart by its shape, in one place
(`coverage_json_layout` in `detect.sh`), not by the first lines of its text.

| Layout                                        | Recognised by                                                                 | `merged-format` |
| --------------------------------------------- | ----------------------------------------------------------------------------- | --------------- |
| Istanbul summary (`coverage-summary.json`)    | a `total` object with a metric (`lines`, `statements`, …) that has a `pct`    | `istanbul`      |
| Istanbul per-file map (`coverage-final.json`) | an entry with a `statementMap`, a `path` or `lines` totals, and no `total`    | `istanbul`      |
| coverage.py JSON                              | a `totals` object, or a `meta` object with a `version`; pretty-printed or not | `json`          |
| `{"coverage": n}`                             | a `coverage` key                                                              | `json`          |

An Istanbul summary, as Vitest's `json-summary` reporter writes it, gives its
four real percentages: the job summary shows lines, branches, functions and
statements, a real 0% on any row included, and an empty coverage map shows
`n/a` on every row with `lines-coverage`, `branches-coverage` and
`functions-coverage` set to `Unknown`. A summary holds percentages, not the
counts a merge adds up: one summary passes through unchanged and never reaches
`nyc merge`, and two or more (or a summary beside a per-file map) fail with
`Cannot merge N JSON coverage reports`. The same holds for coverage.py JSON
and `{"coverage": n}` under `input-format: json`.

The summary step reads the merged file as the `merged-format` the merge step
reported, after any conversion, instead of detecting the format again from a
file name the caller chose; `json` is resolved by the report's shape. A
direct call of `collect-coverage.sh` with `STEP=summary` takes the format in
`COVERAGE_FORMAT` (`json`, `istanbul`, `coverage-py`, `cobertura`, `lcov`;
empty or `auto` detects it), and the merge step reads its own output the same
way. A malformed summary, an empty file and JSON that is no coverage report
are unreadable: the merge fails as below, and the summary step shows
`⚠️ unreadable` with a `::warning::`, never 0%. A coverage.py or
`{"coverage": n}` report under `input-format: istanbul` fails with
`invalid istanbul: not an Istanbul report`.

A `total` key is the summary's aggregate, and a report that has one is a
summary or nothing. When `total` is empty or holds no percentage, the merge
fails with `"total" is not an Istanbul summary total` under `auto`, `json`
and `istanbul` alike; the per-file rows beside it are never read in its place
and never reach the per-file map merge. A per-file report without a `total`
key is read from its rows: `{"a.js": {"lines": {"total": 10, "covered": 8}}}`
is 80%.

LCOV has no statement data, so the statements row is `n/a` for LCOV input
(it used to repeat the line percentage). For coverage.py JSON, the summary
shows the branch percentage when measured and `n/a` otherwise.

Unreadable reports (#1692): every input, and the merged report, is judged
whole by the same check as the coverage comment (`coverage_report_readable`
in `extract.sh`): a report is readable only when every metric it holds
(lines, branches, functions, statements) is. LCOV is checked record by record
(`LF`/`LH` in every record, each hit total with its found total, hits not
above found, no total twice, no total in the wrong case, data lines with
their totals, every record closed, no NUL byte); Cobertura is parsed as XML
and only the `<coverage>` document root's `line-rate`/`branch-rate` are read
(a `<!DOCTYPE coverage SYSTEM '…coverage-04.dtd'>` such as kcov writes is
allowed and never fetched; any other declaration, and any undeclared entity,
is refused); a JSON percentage must be a number from 0 to 100, and an Istanbul
`coverage-summary.json` holds all four metrics, as Istanbul writes it and as
the coverage comment has always required; in a per-file Istanbul report every
statement's line is a whole number and its hit count a whole number up to
2^53 - 1 (the largest count a JavaScript counter holds exactly). An empty
coverage map, which Istanbul and Vitest write as every metric with
`"pct": "Unknown"` and a total and covered count of 0, is not measured, as
before: the merge and the badge give `coverage-percent=Unknown`, the Node
test leg passes with no coverage recorded, a threshold above 0 fails, and the
comment shows the report as unreadable. `"Unknown"` beside a non-zero total
is unreadable. Each report is read as the format the caller declared
(`input-format` for the merge and convert steps, `format` for the comment),
not as its file name suggests. When a report
in the set is unreadable, even only in its branch or function totals, the
step fails with `::error::`, sets `coverage-percent` to `invalid` and gives no
percentage, so the threshold check and the badge never see one. The
`convert` step refuses an unreadable input and an unreadable result the same
way, reading the input as its declared `input-format` (a coverage.py `.coverage`
data file is read by the coverage CLI instead) and the result as the declared
`output-format`. The test runners' results.v1 documents use the same check
(see the workflow contract). The threshold check takes a coverage and a
threshold from 0 to 100 only. The built-in Istanbul and Cobertura to LCOV converters write the
`LF`/`LH` totals every record needs.

A file named exactly `COVERAGE-SUMMARY-NOT-STAGED.txt` is skipped before
format detection (#1775). A Node test job stages it in place of a coverage
summary it may not show, and a glob over merged coverage artifacts
(`coverage-artifacts/*`) matches it. Every other file a pattern matches is
still checked, and a list that holds nothing but the marker has no coverage
and fails.

## check-coverage-threshold

Check if coverage meets its minimum thresholds: one for lines, as before, or
one per metric.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/check-coverage-threshold@<sha> # vX.Y.Z
  with:
    coverage-percent: "85.5"
    threshold: "80"
    fail-on-error: "true" # optional, default: true
```

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/check-coverage-threshold@<sha> # vX.Y.Z
  with:
    threshold-lines: "85"
    threshold-branches: "70"
    threshold-functions: "85"
    threshold-statements: "85"
    coverage-file: coverage/coverage-summary.json
    coverage-format: istanbul
```

**Outputs:** `passed`, `message`. Portable decimal comparison via awk; clear
GitHub annotation on failure.

### Coverage thresholds

The gate and the coverage comment share one decision (#1775). Both resolve
their thresholds with `coverage_thresholds_resolve` and judge the metrics with
`coverage_threshold_decision` (`scripts/ci/lib/testing/coverage/threshold.sh`),
and both read a report through `coverage_metrics_read`
(`scripts/ci/lib/testing/coverage/metrics.sh`). The comment therefore states
the thresholds the gate enforced and the verdict the gate reached. See
[generate-coverage-comment](pr-comments.md#generate-coverage-comment) for what
the comment shows.

| Input                                                                                  | Empty             | `0`                                                       | A number up to 100 |
| -------------------------------------------------------------------------------------- | ----------------- | --------------------------------------------------------- | ------------------ |
| `threshold` (the single line threshold; `coverage-threshold` on the test workflows)    | No line threshold | No line threshold: the check is skipped, as it always was | The line threshold |
| `threshold-lines`, `threshold-branches`, `threshold-functions`, `threshold-statements` | Not configured    | A configured threshold of 0%, met by any measured value   | The threshold      |

Precedence and rules:

- `threshold-lines`, when it is not empty, is the line threshold whatever
  `threshold` says. Otherwise a `threshold` above 0 is.
- A value that is not a plain number from 0 to 100 (`80%`, `eighty`, `100.5`,
  `-1`) fails the step. Blanks around any threshold, the single one included,
  are ignored. Zeros before the whole part are dropped, so `085` is 85 and is
  never read as octal.
- With no threshold configured the check is skipped and `passed` is `true`.
- With only the single line threshold, the gate compares `coverage-percent`
  with it and writes the messages it always wrote.
- With a per-metric threshold and a `coverage-file`, every metric, lines
  included, is read from the report and `coverage-percent` is not used.
  Without a `coverage-file` only `coverage-percent` is known: a branch,
  function or statement threshold is then not met. If `coverage-percent` is
  empty too, nothing is measured and a line threshold is not met either, even
  at 0. A `coverage-percent` of `0` is a measurement, and it meets a zero
  threshold. The single line threshold alone still reads an empty
  `coverage-percent` as 0, as it always has.
- A per-metric input that is not the empty string selects the per-metric
  check, blanks included: that is the test a workflow's `if:` can apply, so
  the gate and the workflow never choose differently.
- A threshold on a metric the report does not measure is **unavailable**: it
  is not met, at any value including 0, and the gate fails (or reports
  `passed=false` with `fail-on-error: false`). A missing report measures
  nothing.
- A report with a value that is not a number from 0 to 100 fails the step
  whatever `fail-on-error` says, with or without a threshold on that metric.

What each report format measures:

| Report                           | Lines                | Branches                           | Functions               | Statements           |
| -------------------------------- | -------------------- | ---------------------------------- | ----------------------- | -------------------- |
| Istanbul `coverage-summary.json` | Yes                  | Yes                                | Yes                     | Yes                  |
| Istanbul per-file report         | If an entry holds it | If an entry holds it               | If an entry holds it    | If an entry holds it |
| coverage.py JSON                 | Yes                  | With a branch percentage or counts | No                      | No                   |
| Cobertura XML                    | Yes                  | When the root has a `branch-rate`  | No                      | No                   |
| LCOV                             | Yes                  | When it has `BRF`/`BRH` totals     | When it has `FNF`/`FNH` | No                   |
| `{"coverage": n}`                | Yes                  | No                                 | No                      | No                   |

Istanbul's blank metric (`"pct": "Unknown"`, an empty coverage map) is not
measured.

### Release note for Python branch coverage (#1719)

The **Branches** cell in the coverage comment now shows the branch rate. In
the example with 14 of 20 branches covered, it changes from 87% to 70%.
Without branch data it changes from 87% to `n/a`, and pytest results omit
`coverage.branches`. The badge and combined coverage floor still use
`totals.percent_covered`.

Callers that set `coverage-threshold-branches` in the Python test workflow or
`threshold-branches` in the coverage workflow or action can now meet a
threshold previously reported as unavailable. The standalone comment also
checks its branch target (70% by default) against the branch rate, so a
previous pass can become a failure or vice versa. Without branch data it no
longer checks that target; it used to compare the overall percentage with it.
A report without branch data still fails an explicitly enforced branch
threshold.

The `branches-coverage` output of the coverage action was always `0` for
coverage.py JSON. It is now the branch rate, or `n/a` without branch data.
`results.v1` holds the branch rate too, and leaves `coverage.branches` out
when there is none.

The readers use `totals.percent_branches_covered`, then the legacy
`totals.percent_covered_branches`. If neither is present, they divide
`covered_branches` by `num_branches`. Code without any branch counts as 100%,
as in coverage.py 7.18. Unreadable percentages, counts that contradict each
other or the percentage, two branch percentages more than 0.5 apart, and
counts without a usable rate make the report unreadable. A percentage below
0.0001 counts as 0.

## generate-coverage-badge

Generate a coverage badge SVG/JSON for README display.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/generate-coverage-badge@<sha> # vX.Y.Z
  with:
    coverage-file: "coverage.json" # or use coverage-percent
    format: "svg" # 'svg', 'json', 'shields'
    thresholds: "50,80" # red,yellow boundaries
```

**Outputs:** `badge-file`, `coverage-percent`, `badge-url`, `badge-color`.
Local SVG generation (no external dependencies); shields.io-compatible JSON
endpoint. A `coverage-file` whose line coverage is unreadable fails the
step, like a missing value, with `coverage-percent=invalid` and
`badge-color=lightgrey`; a `coverage-percent` that is not a number draws an
`unknown` light grey badge, never a percentage or a threshold colour (#1692).

## publish-test-results

Publish test results and coverage to GitHub Pages via official OIDC deploy
actions.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/publish-test-results@<sha> # vX.Y.Z
  with:
    results-path: "test-results/" # optional
    coverage-path: "coverage/" # optional
    badge-path: "coverage/badge.svg" # optional
    merge-existing-site: "false" # optional Model A multi-publisher merge
```

**Outputs:** `pages-url`. Optional `merge-existing-site` preserves sibling
subtrees when multiple Model A publishers deploy to the same Pages site —
see [pages-publishing.md](../pages-publishing.md). Requires
`contents: read`, `pages: write`, `id-token: write` on the caller job.
