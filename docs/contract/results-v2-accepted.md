# Which results count (#2123)

<!-- Begin guidance -->

The comment, the page of the run and `reusable-required-check.yml` all start from downloaded
artifacts. One function decides which of them count: `accepted` in
`scripts/ci/lib/report/accepted.py`.

## The rule

**A result is an artifact, and its name is its identity: `<name of the call>-results-<job>`.** The
caller gives the first part, with `artifact-prefix` or the input that names the results where a
workflow has no prefix. The job is the value of the matrix, or `tests`.

1. In the first attempt of a run a name can be used once. When two calls want the same one, the
   second fails and says so, and leaves a mark, `<name>-name-taken`, that keeps the run red.
2. A job that runs again replaces its own result. One that does not run again keeps it.
3. So every downloaded artifact is one result, and all of them count. Nothing is chosen, dropped or
   replaced afterwards. An artifact without a result that can be used is a problem with a name.
4. The jobs a call expects come from its records. A job without a record is red, and so are records
   that expect different jobs.
5. `results-expected-count` is the number of artifacts with a valid result.
6. The records say how the tests ended, and `needs.<job>.result` how the job did. Both must be green:
   a job that ran again and stopped before it wrote leaves its old result.

Two calls with one name are only certain to be found when both leave a result in the first attempt.
Give each call its own name, or set `results-expected-count`.

## The cases

The test `test_report_accepted.py` reads this table and tries each case, with the names in every
order.

| Case                                                      | Count | Result |
| --------------------------------------------------------- | ----- | ------ |
| one job                                                   | 1     | green  |
| two calls, each with a name of its own                    | 2     | green  |
| a job ran again and passes now                            | 1     | green  |
| a job ran again and fails now                             | 1     | red    |
| only the failed job of a matrix ran again                 | 2     | green  |
| a re-run was cancelled before it wrote, after a green one | 1     | red    |
| two calls with one name                                   | 1     | red    |
| the same, and the failed one ran again and passes         | 1     | red    |
| an expected job left no result                            | 1     | red    |
| records of one call that expect different jobs            | 2     | red    |
| two results for one job of a call                         | 2     | red    |
| the same result in two artifacts                          | 1     | red    |
| an artifact without a result beside a good one            | 1     | red    |
| a damaged record beside a good one                        | 1     | red    |
| a record of another run beside a good one                 | 1     | red    |
| a record that was written for another name                | 1     | red    |
| a passed audit                                            | 1     | green  |
| a failed audit                                            | 1     | red    |
| a failed audit in one artifact with a green record        | 2     | red    |
| an audit without its counts                               | 0     | red    |
| an old results.json of a test run                         | 0     | red    |
| two jobs of a caller's own matrix (`pytest-results`)      | 2     | green  |
| all shards of one run, without coverage                   | 2     | green  |
| all shards of one run, with coverage                      | 2     | red    |
| nothing at all                                            | 0     | red    |

The records of single shards know no coverage threshold. Check the result of the whole run, the
artifact `<artifact-prefix>-results-tests`.

## Names

| Workflow or action                 | Name of the result                                                    |
| ---------------------------------- | --------------------------------------------------------------------- |
| Python, Node and Rust tests        | `<artifact-prefix>-results-<version>`                                 |
| Shell tests                        | `<artifact-prefix>-results-tests`                                     |
| One shard of the shell tests       | `<artifact-prefix>-shard-record-<shard>`                              |
| `reusable-test-e2e-matrix.yml`     | `<artifact-prefix>-results-<suite>-<browser>-<shard>`                 |
| `reusable-test-e2e-playwright.yml` | `<results-artifact-name>-tests`, else `playwright-results-tests`      |
| `reusable-test-e2e.yml`            | `<report-artifact-name>-results-tests`, else `e2e-results-tests`      |
| `reusable-coverage.yml`            | `<coverage-artifact-name>-results-tests`                              |
| `reusable-site-quality.yml`        | `<comment-marker>-results-tests`                                      |
| `pytest-results`                   | Yours: you upload the record. The value of the matrix belongs into it |

A matrix of your own around one of these workflows needs another name for each of its jobs, such as
`artifact-prefix: py_${{ matrix.system }}`.

Ask for a result with a pattern, such as `python-results-*`. An exact name does not find the mark, and
the result of the other call then looks like a whole run.

## The results document of an audit

`results.json` (`results.v1`) counts when an audit wrote it and it fits its schema. The scripts that
still do are listed once, as `WRITERS` in `scripts/ci/lib/report/audit.py`.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-required-check`](../reference/reusable-required-check.md)
- [`reusable-site-quality`](../reference/reusable-site-quality.md)
- [`reusable-test-e2e`](../reference/reusable-test-e2e.md)
- [`reusable-test-e2e-matrix`](../reference/reusable-test-e2e-matrix.md)
- [`reusable-test-e2e-playwright`](../reference/reusable-test-e2e-playwright.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
