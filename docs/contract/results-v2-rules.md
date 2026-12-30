# Rules for the results of test reports (#2123)

<!-- Begin guidance -->

These rules turn [the record of a test run](results-v2.md) into the result a
report shows. They live in one place, `scripts/ci/lib/report/`, so every report
says the same. No report uses them yet.

## Results

The result of a job is the first row that fits. A report gives facts to one
function, `decide`: how each job ended and its record. It never gives a verdict.

<!-- markdownlint-disable MD013 -- generated table -->

<!-- Begin result table: scripts/ci/lib/report/generate.py -->

| State                 | When                                                                   | Box                | Headline                                                     | Among several jobs             |
| --------------------- | ---------------------------------------------------------------------- | ------------------ | ------------------------------------------------------------ | ------------------------------ |
| `failed`              | a test failed or an error happened outside a test                      | failed (red)       | {failures}                                                   | Failed                         |
| `flaky-blocks`        | a test passed only on a retry and the caller chose `flaky-tests: fail` | failed (red)       | {retried} passed only on a retry, and flaky tests block here | Flaky tests, which block here, |
| `skipped`             | the job was skipped                                                    | note (blue)        | The job was skipped                                          | Skipped                        |
| `cancelled`           | the job was cancelled                                                  | attention (yellow) | The job was cancelled before it finished                     | Cancelled                      |
| `timed-out`           | the job ran out of time (REST list of jobs only)                       | attention (yellow) | The job ran out of time                                      | Ran out of time                |
| `unreadable`          | the test report could not be read                                      | attention (yellow) | The test report could not be read                            | Unreadable test report         |
| `not-finished`        | there is no test report, and the step that stopped the job is known    | attention (yellow) | The run did not finish                                       | Did not finish                 |
| `no-report`           | there is no test report, and nothing says why                          | attention (yellow) | There is no test report                                      | No test report                 |
| `incomplete`          | only a part of the results arrived                                     | attention (yellow) | The results are incomplete                                   | Incomplete                     |
| `below-threshold`     | a threshold was missed, or its metric was not measured                 | failed (red)       | {tests}{limits}                                              | Coverage threshold not met     |
| `coverage-unreadable` | the coverage report could not be read                                  | attention (yellow) | {tests}the coverage report could not be read                 | Unreadable coverage report     |
| `job-failed`          | the job, a step or the tool failed, though no test did                 | failed (red)       | {tests}{cause}                                               | Failed without a failed test   |
| `coverage-missing`    | coverage was asked for and is missing                                  | attention (yellow) | {tests}the coverage is missing                               | Missing coverage               |
| `no-tests`            | the tool found no tests                                                | attention (yellow) | No tests were found                                          | No tests found                 |
| `none-passed`         | no test failed and none passed: all skipped or failed as expected      | attention (yellow) | No test passed: {tally}                                      | No test passed                 |
| `passed`              | tests passed and none failed                                           | passed (green)     | All tests passed                                             | All tests passed               |
| `nothing-to-measure`  | a job without tests had no code to measure                             | attention (yellow) | There was no code to measure                                 | No code to measure             |
| `threshold-met`       | a job without tests met every coverage threshold                       | passed (green)     | Coverage threshold met                                       | Coverage threshold met         |
| `coverage-only`       | a job without tests measured coverage, and no threshold is set         | note (blue)        | Coverage measured; this job runs no tests                    | Coverage measured              |

<!-- End result table -->

<!-- markdownlint-enable MD013 -->

- `{failures}` is, for example, "2 tests failed, 1 error outside a test".
  `{limits}` names each metric with its value and limit: "line coverage 84.99% is
  below the threshold of 85%". `{cause}` is the step or tool that failed, with its
  exit code when known. `{tests}` is "All tests passed, but" or what else is true
  of the tests. `{tally}` is the counts in words, `{retried}` the number of flaky
  tests.
- The headline can hold the name of a step or tool. Like all text of a run it goes
  through the [sanitiser](../comment-sanitize.md).
- Red and green come only from the tool's result or from what the caller chose to
  block. Blue means that nothing was judged.

## What stands beside the headline

A report never hides a gap behind a green box, and never contradicts GitHub's
list of checks:

- **GitHub shows the job as passed, the row is red:** the box turns yellow, and
  the line says "the job passed all the same".
- **GitHub shows the job as failed, the row is yellow:** the line says "the job
  failed". "The run did not finish" says it already.
- **Flaky tests** are always counted, with the caller's choice: "1 test passed on
  a retry; flaky tests do not block here". A tool that reports no retries cannot
  block on them, and with `flaky-tests: fail` the line says so.
- **Coverage** that is missing, unreadable or without code to measure is named,
  and so is a threshold the caller chose to skip then.
- Expected failures, unexpected passes, incomplete results and a met threshold
  are named too.

## How a job ended

`needs.<job>.result` is `success`, `failure`, `cancelled` or `skipped`. For a
matrix it is one word for all jobs. Running out of time is known only from the
`conclusion` in
[GitHub's REST list of jobs](https://docs.github.com/en/rest/actions/workflow-jobs).

When only the one word is known, success and skipped are true of each job. For
the others the report says "GitHub shows at least one job as failed", unless a
job's record already explains it.

## Several jobs

- **The strongest box wins, and each result is counted:** "Failed on 1 of 3
  versions · No test report on 1 of 3 versions". The last word of the caller's
  matrix key gives the name: version, toolchain, system (`os`, `platform`) or
  browser. Anything else is a job.
- **The same failures everywhere** are said once: "Failed on all 5 versions · the
  same 2 tests everywhere". Every job must name exactly these tests.
- **Matrix jobs stay separate.** Their counts are never added, because each job
  runs the same tests.
- **Shards are added up.** Their coverage is not: totals of shards overlap, so
  the raw files are merged and the result is handed in. The caller's thresholds
  are judged on it. Without it the coverage is missing and the thresholds are not
  met.
- **A missing shard** makes the result incomplete, and the exit code, times and
  plan of the whole run stay unknown.
- **A re-run replaces** the earlier attempt of the same `leg_id`. Jobs that did
  not run again keep their record.
- **A failure is named once** for all jobs only when its id and its message are
  equal. Otherwise each job has its own entry.
- Records of different runs, commits or groups are refused, and so are shards
  with different thresholds or choices.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
