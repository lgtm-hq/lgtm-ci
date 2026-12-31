# The record of a test run (`schemas/results.v2.json`, #2123)

<!-- Begin guidance -->

Every job that runs tests or measures coverage writes one record, `results.v2.json`.
It holds everything a report may say. The report on the page of the run, the pull
request comment, the outputs and the gates are all made from it, so they never
disagree. [Its commands](results-v2-commands.md) write, show and judge it. Audits
have [a smaller document](results.md) of their own.

## Where it is

<!-- markdownlint-disable MD013 -- wide reference table -->

| Workflow                            | Artifact with the record                                                                  |
| ----------------------------------- | ----------------------------------------------------------------------------------------- |
| `reusable-test-python.yml`          | `<prefix>-results-<id>-<python-version>`                                                  |
| `reusable-test-node.yml`, `-custom` | `<prefix>-results-<id>-<node-version>`                                                    |
| `reusable-rust-test.yml`            | `<prefix>-results-<id>-<rust-toolchain>`                                                  |
| `reusable-test-shell.yml`           | `<prefix>-results-<id>-tests`; with shards also `<prefix>-shard-record-<id>-<shard>`      |
| `reusable-test-e2e-playwright.yml`  | `<results-artifact-name>-<id>-tests` (the name defaults to `playwright-results-<run_id>`) |
| `reusable-test-e2e-matrix.yml`      | `<prefix>-results-<id>-<number of the job>`                                               |
| `reusable-test-e2e.yml`             | `e2e-results-<id>-tests`, or `<report-artifact-name>-results-<id>-tests`                  |
| `reusable-coverage.yml`             | `<coverage-artifact-name>-results-<id>-merged`                                            |
| `reusable-site-quality.yml`         | `site-tests-results-<id>-tests`                                                           |

<!-- markdownlint-enable MD013 -->

`<id>` is the run attempt and the number GitHub gives to one job of the call, such as
`1-4711`. Two calls in one run never replace each other's record, also with the same
prefix. Download the records of a call with `<prefix>-results-*`; after a re-run the
earlier ones are still there. [Which results count](results-v2-accepted.md) says how
they are told apart.

The artifacts are kept for seven days, and whoever can read the run can read them. A
record names the tests that failed, with the first line of the failure (of BATS its output)
and the place in the code. In the Playwright workflows `upload-report: false` turns that off: the record
then holds the counts, or what the comment shows where one is posted. The report says so.

## What it holds

This is what pytest wrote for one of the sample projects in the tests:

```json
{
  "schema": "results.v2",
  "source": { "runner": "run-pytest", "version": "<lgtm-ci sha>" },
  "tool": { "name": "pytest", "version": "9.2.0" },
  "runtime": { "name": "Python", "version": "3.13.18" },
  "package_manager": { "name": "uv" },
  "run": {
    "id": 1648,
    "attempt": 1,
    "server_url": "https://github.com",
    "repository": "o/r"
  },
  "leg": {
    "leg_id": "3.13",
    "key": "python-version",
    "group": "matrix",
    "members": ["3.12", "3.13"]
  },
  "timing": {
    "finished": "2026-12-30T08:13:15.860506Z",
    "duration_ms": 110,
    "measures": "wall-clock",
    "reported": "0.10962796211242676"
  },
  "exit_code": 1,
  "tests": {
    "state": "counted",
    "counts": {
      "passed": 2,
      "failed": 1,
      "skipped": 1,
      "expected_failures": 1
    },
    "flaky_tests": { "choice": "pass", "verdict": "met" },
    "failed": {
      "tests": [
        {
          "id": "tests/test_mixed.py::test_add_wrong",
          "file": "tests/test_mixed.py",
          "line": 25,
          "message": "assert 4 == 5"
        }
      ],
      "omitted": 0
    },
    "skipped": {
      "tests": [
        {
          "id": "tests/test_mixed.py::test_skipped",
          "file": "tests/test_mixed.py",
          "line": 28,
          "reason": "Skipped: not on this platform"
        }
      ],
      "omitted": 0
    },
    "errors": {
      "tests": [
        {
          "id": "tests/test_mixed.py::test_fixture_error",
          "file": "tests/test_mixed.py",
          "line": 10,
          "message": "RuntimeError: the fixture could not be set up"
        }
      ],
      "omitted": 0,
      "counted": 1
    }
  },
  "coverage": {
    "state": "measured",
    "tool": { "name": "coverage.py", "version": "7.18.1" },
    "format": "coverage.py",
    "metrics": {
      "lines": { "covered": 6, "total": 8, "percent": "75.0" },
      "branches": { "covered": 1, "total": 2, "percent": "50.0" },
      "lines_and_branches": { "covered": 7, "total": 10, "percent": "70.0" }
    },
    "thresholds": [
      { "metric": "lines_and_branches", "minimum": "85", "verdict": "missed" }
    ]
  }
}
```

`leg` is the job's place in its matrix or among its shards, and `leg_id` names
it. The links to the run and to a commit are made from `server_url` and
`repository`, so a record of merged shards has them too.

The [schema](../../schemas/results.v2.json) describes every field. It is
generated from the classes in `scripts/ci/lib/report/`:

```bash
uv run python scripts/ci/lib/report/generate.py --check
```

## Promises

- **Exact values.** Test ids, messages, reasons, counts,
  covered and total are kept as the tool wrote them, and so are the digits of its
  own percentage. Percentages are text, because a number would lose digits.
  Bars and colours belong to the report and can be worked out from the record.
- **Absent means not reported.** A field without a value is left out. There is
  no `n/a`, no empty text and no invented 0.
- **A state, and a reason.** `tests.state` is `counted`, `none-found`,
  `not-a-test-job`, `untold`, `partial`, `missing` or `unreadable`. Untold means
  that tests ran and the workflow names no report of theirs. `coverage.state` is
  `measured`, `not-requested`, `nothing-to-measure`, `missing` or `unreadable`.
  Partial, missing and unreadable need a `reason`.
- **A metric can be left out of a measured coverage.** `coverage.left_out` names each
  metric that the files hold and that several files could not join, such as `branches`.
  It has no figure, `reason` says why, and a threshold on it is not measured and blocks.
- **The caller's choices are part of it.** `flaky_tests` holds the input
  `flaky-tests` (`pass` or `fail`), and `on_empty` holds `coverage-on-empty`. Each
  has its verdict, so a report can say which choice applied. The caller's own
  lines for the report (`comment-fields`) are not in the record.
- **Errors outside a test stay apart.** A broken import or a crashed set-up is
  listed under `errors` and is in none of the counts. `errors.counted` says how
  many of them the tool itself counts as tests.
- **What nobody knows is not 0.** When the tool's file does not tell skipped tests, `skipped` is
  left out, a report has no column for it, and its sum is called "Counted" and not "Total". A
  record with a 0 for something `unreported` names is refused.
- **What the tool's file cannot say is said.** `tests.unreported` names it, such as
  `skipped` for XCTest, from [one table](results-v2-readers.md#what-a-file-does-not-say).
- **No silent choice.** When two sources of one run differ, `disagreements` names
  the value and what each source says. A percentage that does not fit its own
  counts is refused unless it is recorded there.
- **No contradictions.** A list that does not fit its count, a verdict that does
  not fit its figure, or more covered than total is refused with the place, such
  as `$.tests`.
- **Limits.** 8 MiB for a file, 1,000 skipped tests and 50 in every other list, with
  the number left out in `omitted`, 2,000 characters for an id, path, message or
  reason, 200 for a name. A text that was cut, or held half a character no file can
  keep, is named in the test's `cut`.
  A text a folder of the runner was taken out of is named in `hidden`, and the report says so.
  Text comes from the tested project and is untrusted: a report
  passes it through the [sanitiser](../comment-sanitize.md).
- **Room to grow.** A reader ignores fields it does not know.

## For those who write a record

- Times are UTC and end in `Z`, with at most six decimals. Convert a local time
  and cut finer decimals, as Go and nextest write them.
- `duration_ms` is rounded to the nearest millisecond, and `reported` keeps the
  tool's own digits. An end before the start is refused: keep one of the two and
  record the disagreement.
- Percentages and thresholds are plain digits from 0 to 100: `5`, not `05`, and
  no exponent.
- `message` is the first line of a failure. BATS puts what a command did and printed
  below that line, so of BATS it is all lines, up to the same limit. `reason` is why a
  test was skipped or was expected to fail, as a whole.
- `Coverage.judged` gives the verdicts on the thresholds. No other code judges.

## Numbers in a report

- A percentage is covered divided by total, in whole numbers, cut to two decimals
  and never rounded up: 996 of 1,000 is 99.60%, and 99.996% is 99.99%.
- When a file holds only a percentage, it is shown with the tool's own digits,
  cut to two decimals.
- A total of 0 means that the code has none, such as no branch. There is no percentage then. A
  threshold on it is met, because nothing was missed, and the report says "no branches in this
  code". Without any line there was nothing to measure, and `coverage-on-empty` decides.
- A threshold is judged by the exact value, never by the figure that is shown. A
  missed threshold therefore never looks met.
- Durations are cut, never rounded, to their two largest units: `850 ms`,
  `5.2 s`, `7 min 17 s`, `1 h 2 min`.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-rust-test`](../reference/reusable-rust-test.md)
- [`reusable-site-quality`](../reference/reusable-site-quality.md)
- [`reusable-test-e2e`](../reference/reusable-test-e2e.md)
- [`reusable-test-e2e-matrix`](../reference/reusable-test-e2e-matrix.md)
- [`reusable-test-e2e-playwright`](../reference/reusable-test-e2e-playwright.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
