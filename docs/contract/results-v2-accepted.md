# Which results count (#2123)

<!-- Begin guidance -->

The comment, the page of the run and `reusable-required-check.yml` all start from downloaded
artifacts. One function decides which of them count: `accepted` in
`scripts/ci/lib/report/accepted.py`.

## The rule

**A result is an artifact, and its name is its identity: `<name of the call>-results-<job>`.** The
caller gives the first part, with `artifact-prefix` or the input that names the results where a
workflow has no prefix. The job is the value of the matrix, or `tests`.

1. Whoever collects results starts from GitHub's list of the run's artifacts, which needs
   `actions: read`. Two artifacts with one name are red, and neither is used: two calls share the
   name, and nobody can tell whose result is whose. A list that cannot be read is red too.
2. A job that runs again replaces its own result of an earlier attempt, and never one of the same
   attempt. One that does not run again keeps it.
3. So every artifact is one result, and all of them count. Nothing is chosen, dropped or replaced
   afterwards. One without a result that can be used, or that could not be downloaded, is a problem
   with a name. Where an artifact holds several results, all are read and the worst one counts.
4. The jobs a call expects come from its records. A job without a record is red, and so are records
   that expect different jobs.
5. `results-expected-count` is the number of artifacts with a valid result. Another number is red and
   has a message of its own.
6. The records say how the tests ended, and `needs.<job>.result` how the job did. Both must be green:
   a job that ran again and stopped before it wrote leaves its old result.

GitHub takes a second upload of a name without an error, whatever the page of the upload action
says, and a download by name then takes one of the two without a word. "Re-run all jobs" removes every
artifact of the run first; "Re-run failed jobs" removes none.

Two calls with one name are only certain to be found when both leave a result in the first attempt.
When both run again at the same moment, one can replace the other's new result, because each looked
before the other wrote. And the list is read again after the download, but a result that GitHub shows
only after that is not seen. Give each call its own name, or set `results-expected-count`, which finds
all of these.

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
| two calls with one name                                   | 0     | red    |
| two calls with one name beside a good result              | 1     | red    |
| a result that could not be downloaded beside a good one   | 1     | red    |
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
| a failed audit in one artifact with a green record        | 1     | red    |
| two audits in one artifact, and both passed               | 1     | green  |
| two audits in one artifact, and the first failed          | 1     | red    |
| an audit without its counts                               | 0     | red    |
| an old results.json of a test run                         | 0     | red    |
| two jobs of a caller's own matrix (`pytest-results`)      | 2     | green  |
| all shards of one run, without coverage                   | 2     | green  |
| all shards of one run, with coverage                      | 2     | red    |
| nothing at all                                            | 0     | red    |

The records of single shards know no coverage threshold. Check the result of the whole run, the
artifact `<artifact-prefix>-results-tests`.

## Names

| Workflow or action                 | Name of the result                                                                                            |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Python, Node and Rust tests        | `<artifact-prefix>-results-<version>`                                                                         |
| Shell tests                        | `<artifact-prefix>-results-tests`                                                                             |
| One shard of the shell tests       | `<artifact-prefix>-shard-record-<shard>`                                                                      |
| `reusable-test-e2e-matrix.yml`     | `<artifact-prefix>-results-<suite>-<browser>-<shard>`                                                         |
| `reusable-test-e2e-playwright.yml` | `<results-artifact-name>-tests`, else `<report-artifact-name>-results-tests`, else `playwright-results-tests` |
| `reusable-test-e2e.yml`            | `<report-artifact-name>-results-tests`, else `e2e-results-tests`                                              |
| `reusable-coverage.yml`            | `<coverage-artifact-name>-results-tests`                                                                      |
| `reusable-site-quality.yml`        | `<artifact-prefix>-results-tests`, by default `site-tests-results-tests`                                      |
| `pytest-results`                   | Yours: you upload the record. The value of the matrix belongs into it                                         |

A matrix of your own around one of these workflows needs another name for each of its jobs, such as
`artifact-prefix: py_${{ matrix.system }}`.

A name that GitHub refuses stops the job before its tests: one with `"`, `:`, `<`, `>`, `|`, `*`, `?`,
`\\` or `/`, with more than 200 characters, or with a blank at an end or two in a row. Every other name
is compared letter by letter. In a pattern of your own `*`, `?`, `[abc]`, `{a,b}` and, at its end,
`!(a|b)` are special, as in `actions/download-artifact`. Anything else, such as `{1..3}`, is refused:
write a plain list, such as `{api,ui1,ui2}-results-*`.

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
