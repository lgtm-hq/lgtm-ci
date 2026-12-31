# Which results count (#2123)

<!-- Begin guidance -->

The comment, the page of the run and `reusable-required-check.yml` all start from downloaded
artifacts. One function decides which of their records count: `accepted` in
`scripts/ci/lib/report/accepted.py`. The order of files and folders never matters.

## The rules

1. Every artifact is looked at on its own. One that matches the pattern and holds no record that
   can be used is a problem with a name, and the result is red.
2. A call keeps its identity when its jobs run again. A later attempt of a job replaces the
   earlier one, and a call that began in a later attempt replaces the one it repeats.
3. Two calls with one name stay two when their inputs say that they run other tests, or when
   they began in the same attempt.
4. The jobs a call expects come from all its records together. A job without a record is red, and
   so are records that expect different jobs.
5. `results-expected-count` is the number of different results that count, after all this. It
   counts jobs, not files.
6. Where nobody can tell, the result is red and says what to do.

## The cases

The test `test_report_accepted.py` reads this table and tries each case, in every order.

| Case                                                      | Count | Result |
| --------------------------------------------------------- | ----- | ------ |
| one job                                                   | 1     | green  |
| only the failed job of a matrix ran again                 | 2     | green  |
| the failed set-up job ran again                           | 1     | green  |
| all jobs ran again and pass now                           | 1     | green  |
| all jobs ran again and fail now                           | 1     | red    |
| a variable, such as the runner, changed between attempts  | 1     | green  |
| one of two calls with one name and other tests ran again  | 2     | green  |
| the same, and the call that did not run again is red      | 2     | red    |
| a re-run stopped before it wrote, after a red attempt     | 1     | red    |
| a re-run was cancelled before it wrote, after a green one | 1     | red    |
| two calls with one name and the same inputs               | 2     | green  |
| the same, and only one of them ran again                  | 3     | red    |
| the same, and both ran again                              | 2     | green  |
| the same record twice                                     | 1     | green  |
| two different records of one job in one attempt           | 0     | red    |
| records of one call that expect different jobs            | 2     | red    |
| an expected job left no record                            | 1     | red    |
| an artifact without a record beside a good one            | 1     | red    |
| a damaged record beside a good one                        | 1     | red    |
| a record of another run beside a good one                 | 1     | red    |
| a passed audit                                            | 1     | green  |
| a failed audit                                            | 1     | red    |
| an old results.json of a test run                         | 0     | red    |
| two jobs of a caller's own matrix (`pytest-results`)      | 2     | green  |
| the same, and the failed one ran again                    | 2     | green  |
| all shards of one run, without coverage                   | 2     | green  |
| all shards of one run, with coverage                      | 2     | red    |
| nothing at all                                            | 0     | red    |

A re-run that stopped before it wrote leaves the record of the earlier attempt. No file can tell
that, but the job's own end does: pass `needs.<job>.result` as `upstream-result` or `job-result`.

The records of single shards know no coverage threshold. Check the record of the whole run, the
artifact `<artifact-prefix>-results-*`.

## What makes two calls one

- **The name:** `artifact-prefix`, or the fixed name of a workflow without that input.
- **The inputs that say which tests these are**, such as the test path, the filter, the versions
  and the job name. A digest of them is in the record (`leg.call_key`). Inputs that say where or
  how a call runs are left out: a runner, a time limit or a network rule can change between two
  attempts. `scripts/ci/lib/report/identity.py` has both lists.
- **The attempt in which it began.** The id of a call is `<github.run_attempt>-<job.check_run_id>`
  of a job that it has once.

One case stays open. Two calls have the same name and the very same inputs, one of them left no
record in the first attempt, and only that one ran again: it then looks like the successor of the
other. Give each call a name of its own, or set `results-expected-count`, which finds it.

## The old results document

`results.json` (`results.v1`) counts only when an audit wrote it. The scripts that still do are
listed once, as `AUDITS` in `accepted.py`.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-required-check`](../reference/reusable-required-check.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
