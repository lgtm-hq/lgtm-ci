# The record of a test run (`schemas/results.v2.json`, #2123)

<!-- Begin guidance -->

Every test job will write one record of its run: `results.v2.json`, beside
today's `results.json` ([results.v1](results.md)). It holds everything a report
may say, so that a report needs no second source. Nothing writes or reads it
yet; the readers, the renderer and the workflows follow in later steps of #2123.

How numbers, results and merging work is on
[a page of its own](results-v2-rules.md).

## What it holds

```json
{
  "schema": "results.v2",
  "source": { "runner": "run-pytest", "version": "<lgtm-ci sha>" },
  "tool": { "name": "pytest", "version": "9.0.2" },
  "runtime": { "name": "Python", "version": "3.13" },
  "package_manager": { "name": "uv" },
  "run": {
    "id": 1648,
    "attempt": 1,
    "job_url": "https://github.com/o/r/actions/runs/1648/job/2"
  },
  "leg": {
    "leg_id": "3.13",
    "key": "python-version",
    "group": "matrix",
    "members": ["3.12", "3.13"]
  },
  "timing": {
    "duration_ms": 437900,
    "measures": "wall-clock",
    "reported": "437.90"
  },
  "exit_code": 1,
  "tests": {
    "state": "counted",
    "counts": { "passed": 10368, "failed": 1, "skipped": 413 },
    "failed": {
      "tests": [
        {
          "id": "tests/test_calc.py::test_add",
          "file": "tests/test_calc.py",
          "line": 7,
          "message": "assert 4 == 5"
        }
      ],
      "omitted": 0
    }
  },
  "coverage": {
    "state": "measured",
    "format": "coverage.py",
    "metrics": {
      "lines": { "covered": 20708, "total": 21067 },
      "lines_and_branches": {
        "covered": 26825,
        "total": 27419,
        "percent": "97.83361902330501"
      }
    },
    "thresholds": [
      { "metric": "lines_and_branches", "minimum": "85", "verdict": "met" }
    ]
  }
}
```

The [schema](../../schemas/results.v2.json) describes every field. It is
generated from `scripts/ci/lib/report/model.py`:

```bash
uv run python scripts/ci/lib/report/generate.py --check
```

## Promises

- **Exact values.** Test ids, the first line of a message, counts, covered and
  total, and the tool's own percentage are kept as the tool wrote them.
  Percentages are text, because a number would lose digits. Rounding, bars and
  colours belong to the report and can be worked out from the record alone.
- **Absent means not reported.** A field without a value is left out. There is
  no `n/a`, no empty text and no invented 0.
- **A state, and a reason.** `tests.state` is `counted`, `none-found`,
  `not-a-test-job`, `partial`, `missing` or `unreadable`. `coverage.state` is
  `measured`, `not-requested`, `nothing-to-measure`, `missing` or `unreadable`.
  A state that leaves something open needs a `reason`.
- **Errors outside a test stay apart.** A broken import or a crashed set-up is
  listed under `errors` and is in none of the counts. `errors.counted` says how
  many of them the tool itself counts as tests.
- **No silent choice.** When two sources of one run differ, `disagreements` names
  the value and what each source says. A percentage that does not fit its own
  counts is refused unless it is recorded there.
- **No contradictions.** A list that does not fit its count, a verdict that does
  not fit its figure, or more covered than total is refused with the place, such
  as `$.tests.counts`.
- **Limits.** 8 MiB for a file, 50 tests in a list with the number left out in
  `omitted`, 2,000 characters for an id, path or message, 200 for a name. A text
  that was cut is named in the test's `cut`. Text comes from the tested project
  and is untrusted: a report passes it through the
  [sanitiser](../comment-sanitize.md).
- **Room to grow.** A reader ignores fields it does not know.

## From and to results.v1

`to_v1` in `scripts/ci/lib/report/v1.py` writes the same `results.json` as
today's scripts for the same run. A test feeds both and compares them. The
differences are these:

- **A flaky test** counts as passed. Today only Playwright counts it as failed,
  and pytest's JSON report leaves it in the total alone.
- **The duration** is filled in where today's script writes 0 although the tool
  reported one, as with Vitest.
- **A shell run without instrumented lines** gets 0% of lines, as today by
  default. Today's `coverage-on-empty: not-applicable` leaves the figure out.

For a green run with a flaky test, v1 says `"status": "passed"`, `tests-failed`
is 0 and `passed` is `true`. That is right for `reusable-required-check` and for
the aggregate of a matrix: both ask whether the run failed, and the tool said it
did not. A project that wants flaky tests to fail tells its tool so, for example
with Playwright's `failOnFlakyTests`. The tool then ends with an exit code other
than 0, and v1 says `failed`.

`from_v1` turns a `results.json` into the new record for callers who have nothing
else. It does not guess:

- Names of failed tests, the commit and the job are absent.
- The status `error` becomes `unreadable`; its counts are not carried over.
- With branches, pytest's "lines" in v1 is coverage.py's combined figure. It gets
  that name when the coverage file is JSON, and is left out when the file is
  unknown.
- The coverage of a merged `results.json` is left out, because it may be an
  average no job measured.
- The findings of an audit are refused: they are not tests.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-required-check`](../reference/reusable-required-check.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
