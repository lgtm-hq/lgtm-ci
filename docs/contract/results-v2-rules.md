# Rules for the results of test reports (#2123)

<!-- Begin guidance -->

These rules turn [the record of a test run](results-v2.md) into the result a
report shows. They live in one place, `scripts/ci/lib/report/`, so every report
says the same. No report uses them yet.

## The laws

A report gives facts to one function, `decide`: how each job ended and its record.
It never gives a verdict. These laws hold for every combination of facts:

1. **Every fact is said, or explained by one that is.** How GitHub shows a job
   never hides what its record holds. For several jobs the headline names what
   matters for the result, and the table of the jobs carries the rest.
2. **The box is as strong as the strongest fact:** red, then yellow, green, blue.
   Only where GitHub lets the pull request through (passed or skipped) does a red
   box turn yellow.
3. **Each fact has one sentence, and it counts all jobs it is true of.** The one
   that gives the result comes first. The order of the jobs never matters.
4. **What GitHub shows is said** when no fact says or explains it. A failure on
   GitHub that nothing explains is red, for one job and for several.
5. **What one shard does not know, the whole does not know.** What is known to be
   bad stays.

Some things explain others, so these are no failures or gaps of their own:

- A failed test, or an error outside a test, explains the exit code of the tool,
  also when the results are incomplete.
- A run that broke off never came to its reports. The step that stopped it
  explains the missing test report, the missing coverage and a threshold nobody
  could judge.
- A job that was skipped, cancelled or ran out of time and left no record needs no
  test report.
- GitHub ends a cancelled job, or one that ran out of time, by stopping its
  processes, and they leave an exit code. So the stop explains the exit code, a
  step that failed and a threshold nobody could judge. They are said, and the box
  stays yellow. What was really judged stays red: a failed test, a flaky test that
  blocks, or a threshold missed on complete results. When GitHub has only one word
  for several jobs, each job of unknown end may be the stopped one.

A generator in the tests goes through all combinations and works out what must be
said from these laws alone.

## The facts

Every row that fits a job is said, and nothing else. The first one leads and gives
the state, the others stand beside it. Among several jobs each row is counted.
Rows with the same words there are one fact.

<!-- markdownlint-disable MD013 -- generated table -->

<!-- Begin result table: scripts/ci/lib/report/generate.py -->

| State                 | When                                                                                                                                               | Box                | Gate     | Leading                                                          | Beside another                                                           | Among several jobs                                                | In a job's row                 |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------ | -------- | ---------------------------------------------------------------- | ------------------------------------------------------------------------ | ----------------------------------------------------------------- | ------------------------------ |
| `failed`              | a test failed or an error happened outside a test                                                                                                  | failed (red)       | failed   | {failures}                                                       | not said                                                                 | Failed                                                            | {broken}                       |
| `flaky-blocks`        | a test passed only on a retry and the caller chose `flaky-tests: fail`                                                                             | failed (red)       | failed   | {retried} passed only on a retry, which counts as a failure here | {retried} passed on a retry, which counts as a failure here              | Blocked by flaky tests                                            | Flaky tests block              |
| `below-threshold`     | a threshold was missed, or its metric was not measured in a finished run; in a stopped job only one missed on complete results                     | failed (red)       | failed   | {tests}{limits}                                                  | {limits}                                                                 | Coverage threshold not met                                        | {low}                          |
| `job-failed`          | a step or the tool failed in a job that was not stopped, and no failed test explains it; or GitHub shows the job as failed and nothing explains it | failed (red)       | failed   | {tests}{cause}                                                   | {cause}                                                                  | Failed outside the tests                                          | Failed outside the tests       |
| `cancelled`           | the job was cancelled                                                                                                                              | attention (yellow) | failed   | The job was cancelled before it finished                         | GitHub shows the job as cancelled                                        | Cancelled                                                         | Cancelled                      |
| `timed-out`           | the job ran out of time (REST list of jobs only)                                                                                                   | attention (yellow) | failed   | The job ran out of time                                          | GitHub shows the job as timed out                                        | Ran out of time                                                   | Timed out                      |
| `unreadable`          | the test report could not be read                                                                                                                  | attention (yellow) | error    | The test report could not be read                                | the test report could not be read                                        | Unreadable test report                                            | Report unreadable              |
| `not-finished`        | there is no test report, because a step before the tests failed                                                                                    | attention (yellow) | error    | The run did not finish                                           | the run did not finish                                                   | Did not finish                                                    | Did not finish                 |
| `no-report`           | there is no test report, and no step before the tests failed                                                                                       | attention (yellow) | error    | There is no test report                                          | there is no test report                                                  | No test report                                                    | No report                      |
| `incomplete`          | only a part of the results arrived                                                                                                                 | attention (yellow) | error    | The results are incomplete                                       | the results are incomplete                                               | Incomplete results                                                | Results incomplete             |
| `coverage-unreadable` | the coverage report could not be read                                                                                                              | attention (yellow) | error    | {tests}the coverage report could not be read                     | the coverage report could not be read                                    | Unreadable coverage report                                        | Coverage unreadable            |
| `no-coverage`         | a job without tests has no coverage                                                                                                                | attention (yellow) | error    | There is no coverage report                                      | there is no coverage report                                              | No coverage report                                                | No coverage report             |
| `coverage-missing`    | a finished run of tests was asked for coverage and has none                                                                                        | attention (yellow) | error    | {tests}there is no coverage report                               | there is no coverage report                                              | No coverage report                                                | No coverage report             |
| `no-tests`            | the tool found no tests                                                                                                                            | attention (yellow) | no-tests | No tests were found                                              | no tests were found                                                      | No tests found                                                    | No tests found                 |
| `none-passed`         | no test failed and none passed: all skipped or failed as expected                                                                                  | attention (yellow) | no say   | No test passed: {tally}                                          | no test passed: {tally}                                                  | No test passed                                                    | No test passed                 |
| `nothing-to-measure`  | a job without tests had no code to measure                                                                                                         | attention (yellow) | no say   | There was no code to measure                                     | there was no code to measure                                             | No code to measure                                                | No code to measure             |
| `untold`              | the tests ran, and the workflow names no report of theirs                                                                                          | note (blue)        | no say   | {untold}                                                         | the tests left no report to count                                        | No report of single tests                                         | No single results              |
| `skipped`             | the job was skipped                                                                                                                                | note (blue)        | failed   | The job was skipped                                              | GitHub shows the job as skipped                                          | Skipped                                                           | Skipped                        |
| `passed`              | tests passed and none failed                                                                                                                       | passed (green)     | no say   | {passed}                                                         | {well}                                                                   | Tests passed                                                      | {done}                         |
| `threshold-met`       | a job without tests met every coverage threshold                                                                                                   | passed (green)     | no say   | Coverage threshold met                                           | coverage threshold met                                                   | Coverage threshold met                                            | Coverage threshold met         |
| `coverage-only`       | a job without tests measured coverage, and no threshold is set                                                                                     | note (blue)        | no say   | Coverage measured; this job runs no tests                        | coverage measured; this job runs no tests                                | Coverage measured                                                 | Coverage measured              |
| never leads           | a threshold is not met in a stopped job without complete results                                                                                   | unchanged          | failed   | not said                                                         | {limits}                                                                 | Coverage threshold not met                                        | {low}                          |
| never leads           | the run broke off before the tests                                                                                                                 | unchanged          | no say   | not said                                                         | no test ran                                                              | not said                                                          | not said                       |
| never leads           | a step or the tool failed, and the job was stopped or has no readable report                                                                       | unchanged          | failed   | not said                                                         | {cause}                                                                  | not said                                                          | not said                       |
| never leads           | a test passed on a retry, and the caller chose nothing                                                                                             | unchanged          | no say   | not said                                                         | {retried} passed on a retry                                              | tests passed on a retry                                           | {again} on a retry             |
| never leads           | a test passed on a retry and the caller chose `flaky-tests: pass`                                                                                  | unchanged          | no say   | not said                                                         | {retried} passed on a retry, which does not count as a failure here{own} | tests passed on a retry …, which does not count as a failure here | {again} on a retry             |
| never leads           | the caller chose `flaky-tests: fail` and the tool reports no retries                                                                               | unchanged          | no say   | not said                                                         | {tool} does not report retries, so flaky tests cannot be detected here   | flaky tests cannot be detected                                    | not said                       |
| never leads           | the tool's file is known to leave out skipped tests, retries or errors                                                                             | unchanged          | no say   | not said                                                         | {tool} does not say {unsaid}                                             | the tool leaves out some results                                  | not said                       |
| never leads           | tests failed as expected beside others                                                                                                             | unchanged          | no say   | not said                                                         | {expected}                                                               | not said                                                          | {expected}                     |
| never leads           | a test expected to fail passed                                                                                                                     | unchanged          | no say   | not said                                                         | {surprising} expected to fail passed                                     | tests expected to fail passed                                     | {surprise} passed unexpectedly |
| never leads           | a test has another outcome, such as interrupted                                                                                                    | unchanged          | no say   | not said                                                         | {other} with another outcome                                             | tests with another outcome                                        | {other} with another outcome   |
| never leads           | every coverage threshold of a job with tests is met                                                                                                | unchanged          | no say   | not said                                                         | coverage threshold met                                                   | not said                                                          | not said                       |
| never leads           | a job with tests had no code to measure                                                                                                            | unchanged          | no say   | not said                                                         | there was no code to measure                                             | No code to measure                                                | No code to measure             |
| never leads           | nothing was measured and the caller chose to skip the threshold then                                                                               | unchanged          | no say   | not said                                                         | the coverage threshold was skipped, as configured                        | coverage threshold skipped, as configured,                        | not said                       |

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
- A gap that can explain a failure on GitHub is an unreadable, missing or
  incomplete test report or an unreadable or missing coverage report. The box stays yellow
  then, and the line says how GitHub shows the job. For several jobs it counts all
  jobs of the sentence that GitHub shows so.
- When all is well, only the good result is said: "Tests passed in both jobs".
  Beside a failure or a gap it is left out. Beside a skipped job it is said, and
  the box stays blue: "The job was skipped · all tests passed". Expected failures, met
  thresholds, steps and exit codes are left out of the headline for several jobs. The
  tables of the report show them.
- **In a job's row** of the table of several jobs stand at most two facts in a few
  words, the strongest first. How GitHub shows the job is the second one where it
  contradicts the first: "2 failed · GitHub: passed". `{broken}` is "2 failed" or
  "1 error outside a test", `{low}` is "Coverage too low" or "Coverage not
  measured", `{done}` is "Passed" or "No test failed", and `{again}` and
  `{surprise}` are numbers. When the row leaves something out, the details have the
  full sentence.
- **The box for several jobs** has at most four facts, the strongest first. The
  details have the others.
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

- **Every result is counted:** "Tests failed on 1 of 3 versions, although GitHub
  shows that job as passed · No test report on 1 of 3 versions". The last word of
  the caller's matrix key gives the name: version, toolchain, system (`os`,
  `platform`) or browser. Anything else is a job.
- **The same failures everywhere** are said once: "Failed on all 5 versions · the
  same 2 tests everywhere". Every job must have complete
  results and name exactly these tests.
- **Matrix jobs stay separate.** Their counts are never added, because each job
  runs the same tests.
- **A test is named once** for all jobs only when its id, message and reason are
  equal. Otherwise each job has its own entry.
- **A re-run replaces** the earlier attempt of the same `leg_id`. Jobs that did
  not run again keep their record.
- Records of different runs, commits or groups are refused.

## Shards

Shards are parts of one run, so they are added up to one record, by the fifth law:

- A 0, "met", "measured", a time or a TAP plan needs the word of every shard. While
  one is missing, incomplete or silent about it, it is unknown.
- The first exit code that is not 0, an unreadable report and a flaky test that
  blocks stay, whatever the other shards say. The report names known failures and
  retries and says "at least" when more may be missing. It labels the sum "Counted".
- Coverage is never added, because totals of shards overlap. The raw files are
  merged and the result is handed in. It counts only when every shard gave its
  part and the merged files could be read. Else the coverage is missing or
  unreadable, the reason says where, and the thresholds are not met.
- The caller gives every shard the same thresholds and choices. Shards that differ
  in them are refused. The merging job may be the only one that has them.
- A sum over a limit of the record is refused.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
