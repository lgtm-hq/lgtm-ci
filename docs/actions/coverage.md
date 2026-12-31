# Coverage actions

Collecting, thresholding, badging, and publishing coverage. See
[reusable-coverage.yml](../workflows/testing.md#coverage) for the
workflow-level equivalent.

## collect-coverage

Aggregate coverage from multiple sources and formats.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/collect-coverage@<sha> # vX.Y.Z
  with:
    coverage-files: "coverage/*.json" # globs or names, separated by commas or line breaks
    search-dir: "." # where to look when coverage-files is empty
    input-format: "auto" # 'auto', 'istanbul', 'coverage-py', 'lcov'
    output-format: "" # '' (same as input, default), 'json', 'lcov', 'cobertura'
    merge-strategy: "union" # 'union', 'intersection'
    job-summary: "true" # 'false' when the caller writes the report of the run
```

**Outputs:** `merged-coverage-file`, `coverage-percent`, `lines-coverage`,
`branches-coverage`, `functions-coverage`. Auto-detects format from file
content; merges coverage across Python and JavaScript projects. Every entry of
`coverage-files` must find a file: the others alone would be a part (#2123).

Data files of coverage.py (`.coverage`, `.coverage.*`) need the `coverage` command in the job. Only
the files you name count, and they stay as they are: the action works on copies, whatever lies
beside them and whatever `data_file` or `parallel` say in the project's configuration. Every named
file is in the result: when coverage.py cannot read one, the action fails and names it.

Separate the entries of `coverage-files` with commas or line breaks. A blank is a part of the name when
a file has that name. Otherwise the words are entries of their own, and each has to find a file. The
output file must not be one of the inputs, also not through a link.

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
`functions-coverage` as `n/a`; a valid LCOV file with no lines found has measured nothing, and
`coverage-percent` is empty.

JSON layouts (#1776): a JSON report is told apart by its shape, in one place
(`coverage_json_layout` in `detect.sh`), not by the first lines of its text.

| Layout                                        | Recognised by                                                                 | `merged-format` |
| --------------------------------------------- | ----------------------------------------------------------------------------- | --------------- |
| Istanbul summary (`coverage-summary.json`)    | a `total` object with a metric (`lines`, `statements`, …) that has a `pct`    | `istanbul`      |
| Istanbul per-file map (`coverage-final.json`) | an entry with a `statementMap`, a `path` or `lines` totals, and no `total`    | `istanbul`      |
| coverage.py JSON                              | a `totals` object, or a `meta` object with a `version`; pretty-printed or not | `json`          |
| `{"coverage": n}`                             | a `coverage` key                                                              | `json`          |

A summary holds percentages with their counts, not the lines a merge adds up: one summary passes
through unchanged and never reaches `nyc merge`, and two or more (or a summary beside a per-file map)
fail with `Cannot merge N JSON coverage reports`. The same holds for coverage.py JSON and
`{"coverage": n}` under `input-format: json`. A report with a `total` key is a summary or nothing: when
`total` holds no percentage the merge fails, and the rows beside it are never read in its place.

The percentages come from [the reader of every report and gate](../contract/results-v2-readers.md#coverage-files),
which reads the merged file by its content. A file that contradicts itself, is cut off or is no
coverage report is unreadable: the merge and the `convert` step fail and name it, and nobody gets a
percentage. Files must be as their tool wrote them. A summary shortened by hand to its percentages is
refused; `{"coverage": 85.5}` is the short form for a number of your own.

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
```

**Outputs:** `passed`, `message`.

### Coverage thresholds

One place judges a threshold (#1775, #2123): `Coverage.verdict` in `scripts/ci/lib/report/measured.py`.
The gate, the comment, the page of the run and the outputs all show its verdict. The exact figure is
judged, never the one that is shown: 83.996% is shown as 83.99% and does not meet 84.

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
- The single threshold is for the figure the tool calls its coverage: coverage.py's combined figure
  of lines and branches where its file has one, else the lines.
- With a `coverage-file` every figure comes from the file, and `coverage-percent` is not used. Without
  one only `coverage-percent` is known: a branch, function or statement threshold is then not met.
- A threshold on a metric the report does not measure is **unavailable**: it
  is not met, at any value including 0, and the gate fails (or reports
  `passed=false` with `fail-on-error: false`). A missing report measures
  nothing.
- A report that cannot be read fails the step whatever `fail-on-error` says, with or without a
  threshold.

What each report format measures:

| Report                              | Lines | Branches            | Functions        | Statements |
| ----------------------------------- | ----- | ------------------- | ---------------- | ---------- |
| Istanbul summary or per-file report | Yes   | Yes                 | Yes              | Yes        |
| coverage.py JSON                    | Yes   | When they were on   | No               | No         |
| Cobertura XML                       | Yes   | When it counts them | No               | No         |
| JaCoCo XML                          | Yes   | Yes                 | Yes              | No         |
| LCOV                                | Yes   | When it has them    | When it has them | No         |
| Go's cover profile                  | No    | No                  | No               | Yes        |
| `{"coverage": n}`                   | Yes   | No                  | No               | No         |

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
endpoint. The badge shows the figure `threshold` judges. A `coverage-file` that cannot be read
fails the step, like a missing value. A report that measured nothing draws an `unknown` light grey
badge, never a percentage or a threshold colour (#1692).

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
