# Test summary without results (#1787)

<!-- Begin guidance -->

The test reusables pass the publisher the exact results artifact name (or
the prefix glob of a matrix and its expected count) and their producer's
own result. The publisher downloads that name from the same workflow run
only, so the documents it reads come from the run and commit its error
messages name. When no artifact matches:

- `failure`, `cancelled` or `skipped`: the comment keeps that status, says the
  results are unavailable, and shows no counts and no coverage percentage.
- `success`: the publisher fails and names the artifact, the run and the
  commit.

A test job that fails before any test runs, for example while installing
dependencies, may still upload a document (the Python facade's parser always
writes one). That document has status `error` and no counts, so the comment
says `FAILED` and `Test counts unavailable`, or `NO COUNTS` for a job that did
not fail, and never shows a pass. A job that uploads nothing falls under the
rules above. A document that breaks the schema, or a download with fewer or
more documents than expected, fails the publisher whatever the result.

**With a rich coverage table.** The results are downloaded and checked
whether or not the table is shown, so a usable coverage report never stands in
for them: missing results after `success`, or a malformed or miscounted
download, fail the job. The table is the whole comment only when `job-result`
is `success` and the counts are readable and passing: at least one test passed
and none failed, whether they come from results.v1 documents, JUnit reports or
the `tests-*` inputs. Otherwise the comment is the test summary, with its
status, counts or diagnostic, and the full table below it under **Coverage
status**, threshold verdicts included. That covers a `job-result` other than
`success`, missing results, a document without counts, no counts at all,
unreadable counts, no test run (only skipped or Other tests included), and
failed tests behind a job that succeeded. A results.v1 document that says
`failed` while no test failed, for example after a nonzero tool exit, shows
status `RUN FAILED` and says so beside its counts, whatever `job-result`
says.

**Downloads.** The results documents and the JUnit reports are each
downloaded into a new, empty directory under the runner's temporary directory,
never into the caller's checkout, so a `results.json` or a `junit-download/`
report committed there never stands in for a missing upload or completes a
partial one.

**Without any counts.** The `tests-*` count inputs default to empty. A
caller that leaves all six empty, with no results or JUnit source, gave no
counts. So does one that sets `test-counts-unavailable: true`. A given count
on its own, `tests-skipped: "5"` for example, is measured: a total left empty
is then the sum of the given counts. The comment keeps `job-result` and says the
counts are unavailable, with no totals and a `results unavailable` history
entry, instead of rendering zero tests. Counts given as `0` are measured
zeroes and render as `No tests ran`.

Which producer states reach the comment job, and the `job-result` each
facade passes:

| Facade                                                      | The comment job runs when                                         | `job-result`                                                                                                                                                                                                |
| ----------------------------------------------------------- | ----------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `reusable-test-python.yml`, `reusable-rust-test.yml`        | the test job succeeded or failed (not on `pipeline-skip`, Python) | `success` when the aggregate passed, otherwise `failure`                                                                                                                                                    |
| `reusable-test-node.yml`, `reusable-test-node-custom.yml`   | the aggregate job ran or was cancelled, whatever the test job did | `failure` or `cancelled` from `prepare`; then `failure` from the test job; then `cancelled` or `skipped` from the test job; then `success` when the aggregate passed, `cancelled` if it was, else `failure` |
| `reusable-test-shell.yml`                                   | always                                                            | without shards (`shard-setup` skipped): the test job's result. With shards: `failure` or `cancelled` from `shard-setup`; then `failure`, `cancelled` or `skipped` from the shards; then the aggregate's     |
| `reusable-test-e2e-playwright.yml`, `reusable-coverage.yml` | always                                                            | `success` when the job passed, `cancelled` or `skipped` as the job ended, otherwise `failure`                                                                                                               |
| `reusable-site-quality.yml`                                 | always, with `vitest-json-path` set                               | the test job's result                                                                                                                                                                                       |

The comment job lists every job these expressions read in its `needs:`, so
the Node and shell results come from the test jobs themselves, not through
an aggregate's outputs. A real test failure is reported as `failure` even
when the aggregate was then cancelled or skipped; a cancelled or never-started
test job is reported as such, not as the aggregate failure its missing
results cause.

The counts behind each comment:

- Python, Rust, Node, shell, E2E Playwright and coverage: their results.v1
  artifacts.
- `reusable-test-node-custom.yml`: none, since a custom command reports no
  counts, so it sets `test-counts-unavailable`.
- `reusable-site-quality.yml`: the counts its Vitest parse step measured; with
  none, or a report the parser could not read, it sets
  `test-counts-unavailable`.
- `reusable-coverage.yml`: the rich table only when its job produced a merged
  report. A job that failed or was cancelled before collecting coverage gets
  the totals summary from its results artifact and `job-result`.

All of them also need a pull request from the same repository,
`publish-test-summary: true`, and, with `draft-pr-skip`, a ready PR. So the
Python and Rust facades post no comment when the test job was cancelled or
never started (a failed `prepare` job).

Cancelling the whole workflow run limits this further. On a cancel, GitHub
evaluates each job's `if:` again and cancels the jobs whose condition no
longer holds. The facades' comment jobs start with `always()`, so they can
still run; a caller's own comment job guarded by `!cancelled()` or by the
default `success()` does not. A force cancel stops every job. A comment after
a cancelled run is therefore never guaranteed: the run may post a `CANCELLED`
comment without results, or no comment at all.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-rust-test`](../reference/reusable-rust-test.md)
- [`reusable-site-quality`](../reference/reusable-site-quality.md)
- [`reusable-test-e2e-playwright`](../reference/reusable-test-e2e-playwright.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-node-custom`](../reference/reusable-test-node-custom.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)

[Back to Reusable Workflows](../reusable-workflows.md)
