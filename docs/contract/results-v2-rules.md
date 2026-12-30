# Rules for numbers and results in test reports (#2123)

<!-- Begin guidance -->

These rules turn [the record of a test run](results-v2.md) into what a report
says. They live in one place, `scripts/ci/lib/report/`, so every report says the
same. No report uses them yet.

## Numbers

- A percentage is covered divided by total, in whole numbers, cut to two decimals
  and never rounded up: 996 of 1,000 is 99.60%, and 99.996% is 99.99%.
- When a file holds only a percentage, it is shown as written, cut to two
  decimals.
- A total of 0 means that nothing was measured. There is no percentage then.
- A threshold is judged by the exact value, never by the figure that is shown. A
  missed threshold therefore never looks met.
- Durations are cut to their two largest units: `850 ms`, `5.2 s`, `7 min 17 s`,
  `1 h 2 min`.

## Results

The result of a job is the first row that fits. A report gives facts to one
function, `decide`: how each job ended and what it wrote. It never gives a
verdict.

<!-- markdownlint-disable MD013 -- generated table -->

<!-- Begin result table: scripts/ci/lib/report/generate.py -->

| State                        | When                                                                  | Box       | Headline                                     | Among several jobs                              |
| ---------------------------- | --------------------------------------------------------------------- | --------- | -------------------------------------------- | ----------------------------------------------- |
| `failed-job-passed`          | a test failed or an error happened outside a test, yet the job passed | attention | {failures}, but the job passed               | Tests failed but the job passed                 |
| `failed`                     | a test failed or an error happened outside a test                     | failed    | {failures}                                   | Failed                                          |
| `skipped`                    | the job was skipped                                                   | note      | The job was skipped                          | Skipped                                         |
| `cancelled`                  | the job was cancelled                                                 | attention | The job was cancelled before it finished     | Cancelled                                       |
| `timed-out`                  | the job ran out of time                                               | attention | The job ran out of time                      | Ran out of time                                 |
| `unreadable`                 | the test report could not be read                                     | attention | The test report could not be read            | Unreadable test report                          |
| `not-finished`               | the job failed and there is no test report                            | attention | The run did not finish                       | Did not finish                                  |
| `no-report`                  | there is no test report                                               | attention | There is no test report                      | No test report                                  |
| `incomplete`                 | only a part of the results arrived                                    | attention | The results are incomplete                   | Incomplete                                      |
| `coverage-unreadable`        | the coverage report could not be read                                 | attention | {tests}the coverage report could not be read | Unreadable coverage report                      |
| `below-threshold-job-passed` | a threshold was missed or its metric not measured, yet the job passed | attention | {tests}{limits}; the job passed              | Below the coverage threshold but the job passed |
| `below-threshold`            | a threshold was missed or its metric not measured                     | failed    | {tests}{limits}                              | Below the coverage threshold                    |
| `job-failed`                 | the job failed for another reason                                     | failed    | {tests}the job failed                        | Failed outside the tests                        |
| `no-tests`                   | the tool found no tests                                               | attention | No tests were found                          | No tests found                                  |
| `none-passed`                | no test failed and none passed, for example all were skipped          | attention | No test passed: {tally}                      | No test passed                                  |
| `passed`                     | tests ran and none failed                                             | passed    | All tests passed                             | All tests passed                                |
| `threshold-met`              | a coverage job without tests met every threshold                      | passed    | Coverage threshold met                       | Coverage threshold met                          |
| `coverage-only`              | a coverage job without tests, and no threshold is set                 | note      | Coverage measured; this job runs no tests    | Coverage measured                               |
| `no-coverage`                | a coverage job without tests measured nothing                         | attention | No coverage was measured                     | No coverage measured                            |

<!-- End result table -->

<!-- markdownlint-enable MD013 -->

- `{failures}` is, for example, "2 tests failed, 1 error outside a test".
  `{limits}` says that coverage is below the threshold, that a metric with a
  threshold was not measured, or both. `{tests}` is "All tests passed, but" or
  what else is true of the tests. `{tally}` is the counts in words.
- The box `note` is neutral: nothing was judged, so it is neither green nor red.
- Flaky tests, unexpected passes, a met threshold and the step that stopped the
  job stand beside the headline: "All tests passed · 1 test passed on a retry".
  A green run with a flaky test stays green and names it.
- Among several jobs, the strongest box wins and each result is counted: "Failed
  in 1 of 3 jobs · No test report in 1 of 3 jobs".

## Several jobs

- **Matrix jobs stay separate.** Their counts are never added, because each job
  runs the same tests.
- **Shards are added up.** Their coverage is not: totals of shards overlap, so
  the raw files are merged and the result is handed in. Without it the record
  says that coverage is missing, and why.
- **A re-run replaces** the earlier attempt of the same `leg_id`. Jobs that did
  not run again keep their record.
- **A missing job stays visible.** Every record names the members its group
  expects. A missing matrix job is listed, and a missing shard makes the result
  incomplete.
- **A failure is named once** for all jobs only when its id and its message are
  equal. Otherwise each job has its own entry.
- Records of different runs, commits or groups are refused.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
