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

| State                 | When                                                                   | Box                | Headline                                                         | Among several jobs         |
| --------------------- | ---------------------------------------------------------------------- | ------------------ | ---------------------------------------------------------------- | -------------------------- |
| `failed`              | a test failed or an error happened outside a test                      | failed (red)       | {failures}                                                       | Failed                     |
| `flaky-blocks`        | a test passed only on a retry and the caller chose `flaky-tests: fail` | failed (red)       | {retried} passed only on a retry, which counts as a failure here | Blocked by flaky tests     |
| `skipped`             | the job was skipped                                                    | note (blue)        | The job was skipped                                              | Skipped                    |
| `cancelled`           | the job was cancelled                                                  | attention (yellow) | The job was cancelled before it finished                         | Cancelled                  |
| `timed-out`           | the job ran out of time (REST list of jobs only)                       | attention (yellow) | The job ran out of time                                          | Ran out of time            |
| `unreadable`          | the test report could not be read                                      | attention (yellow) | The test report could not be read                                | Unreadable test report     |
| `not-finished`        | there is no test report, and the step that stopped the job is known    | attention (yellow) | The run did not finish                                           | Did not finish             |
| `no-report`           | there is no test report, and nothing says why                          | attention (yellow) | There is no test report                                          | No test report             |
| `below-threshold`     | a threshold was missed, or its metric was not measured                 | failed (red)       | {tests}{limits}                                                  | Coverage threshold not met |
| `job-failed`          | the job, a step or the tool failed, though no test did                 | failed (red)       | {tests}{cause}                                                   | Failed outside the tests   |
| `incomplete`          | only a part of the results arrived                                     | attention (yellow) | The results are incomplete                                       | Incomplete                 |
| `coverage-unreadable` | the coverage report could not be read                                  | attention (yellow) | {tests}the coverage report could not be read                     | Unreadable coverage report |
| `coverage-missing`    | coverage was asked for and is missing                                  | attention (yellow) | {tests}there is no coverage report                               | No coverage report         |
| `no-tests`            | the tool found no tests                                                | attention (yellow) | No tests were found                                              | No tests found             |
| `none-passed`         | no test failed and none passed: all skipped or failed as expected      | attention (yellow) | No test passed: {tally}                                          | No test passed             |
| `passed`              | tests passed and none failed                                           | passed (green)     | {passed}                                                         | Tests passed               |
| `nothing-to-measure`  | a job without tests had no code to measure                             | attention (yellow) | There was no code to measure                                     | No code to measure         |
| `threshold-met`       | a job without tests met every coverage threshold                       | passed (green)     | Coverage threshold met                                           | Coverage threshold met     |
| `coverage-only`       | a job without tests measured coverage, and no threshold is set         | note (blue)        | Coverage measured; this job runs no tests                        | Coverage measured          |

<!-- End result table -->

<!-- markdownlint-enable MD013 -->

- `{failures}` is, for example, "2 tests failed, 1 error outside a test".
  `{limits}` names each metric with its value and limit: "line coverage 84.99% is
  below the threshold of 85%". `{cause}` is the step or tool that failed, with its
  exit code when known. `{tests}` is "All tests passed, but" or what else is true
  of the tests. `{tally}` is the counts in words, `{retried}` the number of flaky
  tests.
- `{passed}` is "All tests passed", or "No test failed" when a test has another
  outcome, such as interrupted.
- The headline can hold the name of a step or tool. Like all text of a run it goes
  through the [sanitiser](../comment-sanitize.md).
- Red and green come only from the tool's result or from what the caller chose to
  block. Blue means that nothing was judged.
- A failure the record knows of (a test, an exit code, a step, a rule of the
  caller) comes before incomplete results and unreadable coverage, so these never
  turn a red run yellow.

## What stands beside the headline

A report never hides a gap behind a green box, and never contradicts GitHub's
list of checks:

- **How GitHub shows the job** is said whenever the row does not say it already:
  "5 tests failed · GitHub shows the job as cancelled". Where GitHub lets the pull
  request through (passed or skipped), a red box turns yellow.
- **Flaky tests** are always counted, with the caller's choice: "7 tests passed on
  a retry, which does not count as a failure here". When the tool ends with an exit
  code all the same, the line says that the tool itself may fail on them. For a
  tool that reports no retries, `flaky-tests: fail` cannot work, and the line says
  so.
- **Coverage** without a report, unreadable or without code to measure is named,
  and so is a threshold that was skipped as configured.
- A step that failed after the tests, an exit code no failed test explains,
  expected failures, tests expected to fail that passed, incomplete results and a
  met threshold are named too.
- When the run did not finish, the headline stays short. The report's first table
  names the step that stopped the job, with its exit code.

## How a job ended

`needs.<job>.result` is `success`, `failure`, `cancelled` or `skipped`. For a
matrix it is one word for all jobs. Running out of time is known only from the
`conclusion` in
[GitHub's REST list of jobs](https://docs.github.com/en/rest/actions/workflow-jobs).

When only the one word is known, success and skipped are true of each job. For
the others the report says "GitHub shows at least one job as failed", unless a
job's record already explains it.

## Several jobs

- **The strongest box wins, and each result is counted:** "Tests failed on 1 of 3
  versions, although GitHub shows that job as passed · No test report on 1 of 3
  versions". The last word of the caller's matrix key gives the name: version,
  toolchain, system (`os`, `platform`) or browser. Anything else is a job.
- **The same failures everywhere** are said once: "Failed on all 5 versions · the
  same 2 tests everywhere". Every job must name exactly these tests.
- **Matrix jobs stay separate.** Their counts are never added, because each job
  runs the same tests.
- **A test is named once** for all jobs only when its id, message and reason are
  equal. Otherwise each job has its own entry.
- **A re-run replaces** the earlier attempt of the same `leg_id`. Jobs that did
  not run again keep their record.
- Records of different runs, commits or groups are refused.

## Shards

Shards are parts of one run, so they are added up to one record. One rule holds
for all of it: **joining never makes a run better.**

- The worst wins: the first exit code that is not 0, an unreadable report, a flaky
  test that blocks.
- A 0, "met" or "measured" needs the word of every shard. While one is missing or
  does not know, it stays unknown. "No flaky tests" is an example, and so are exit
  code 0, the time and the TAP plan of the whole run.
- Coverage is never added, because totals of shards overlap. The raw files are
  merged and the result is handed in. It counts only when every shard gave its
  part. Else the coverage is missing or unreadable, the reason names the shard,
  and the thresholds are not met.
- The caller gives every shard the same thresholds and choices. Shards that differ
  in them are refused. The merging job may be the only one that has them.
- A sum over a limit of the record is refused.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
