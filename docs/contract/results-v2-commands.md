# The commands that write a record and a report (#2123)

<!-- Begin guidance -->

These commands stand between a test tool, its report and its gate.

```bash
python3 -I scripts/ci/actions/results_report.py start
python3 -I scripts/ci/actions/results_report.py write
python3 -I scripts/ci/actions/results_report.py report
python3 -I scripts/ci/actions/results_report.py gate
```

- **`start`** runs right before the tests and gives the output `started-at`. With `RESULT_NAME` it fails
  when GitHub would refuse that name.
- **`write`** runs in the test job right after the tests, with `if: always()`. It writes
  [the record](results-v2.md), the report of this job on the page of the run, and the outputs.
- **`report`** reads the records of all jobs of a call and writes one report: the comment's text
  where `COMMENT_OUTPUT` names a file, else on the page of the run. It is the same text for both.
  It is left out of a page only when a digest beside an accepted record (`page.sha256`), or in
  `PAGE_PROOF`, proves that this attempt has it on another one. It gives the same outputs, for
  all jobs together.
- **`gate`** fails the job when the run is red. It reads the outputs of `write` or `report`.

Three more serve the actions and the workflows that check results:

- **`coverage`** judges a coverage file, or a percentage, without tests and without a report. With
  `FAIL_ON_ERROR` set to `false` a missed threshold does not fail the step.
- **`require`** fails unless every result in a folder is green. `reusable-required-check.yml` uses it.
  [Which results count](results-v2-accepted.md) is the same for it, for `report` and for `page`.
- **`page`** writes a web page of a run for GitHub Pages into the folder `OUTPUT_DIR`, with `TITLE`:
  counts and names of jobs. The records are not put beside it, because they name tests, files and
  messages.

They need Python 3.10 and nothing else: no package, no network, no token. They read only
environment variables, so no text of a caller reaches a shell. They exit 2 with a message when
the workflow called them wrongly. `gate`, `coverage` and `require` exit 1 for a red result, the
others 0 whatever the tests did. A missing, damaged or old file is a result with its reason.

## Name the inputs of a step

GitHub hands the variables of a job to each step in it. A job with `STRICT` or `TESTS_ROOT` for its
own use would change what the report says. So name the inputs that your step sets:

```yaml
- name: Judge the coverage
  env:
    COVERAGE_FILES: coverage.xml
    COVERAGE_THRESHOLD: "80"
  run: >-
    python3 -I scripts/ci/actions/results_report.py coverage
    --inputs "COVERAGE_FILES COVERAGE_THRESHOLD"
```

- **List every input that you mean to give.** With `TESTS_PASSED` and `TESTS_FAILED` in `env` and only
  the first one on the list, the report says that all tests passed. The log then has a line that
  `TESTS_FAILED` is set and not used, without its value.
- **Set every input that you list.** A name that nobody sets is an error. But when the step forgets
  it and the job has a variable of that name, the one of the job counts. An empty value is a value.
- A step without inputs has an empty list: `--inputs ""`.
- What the runner itself says, such as `GITHUB_OUTPUT`, always counts. So do two variables of the
  system that a job can set, `HOME` and `TMPDIR`: they only hide these folders in texts.
- **Without `--inputs`** every variable counts, also one of the job. With `TESTS_ROOT` in the job, a
  missed threshold can be met.

Every step of our workflows and actions has its list.

## Whether a run is red

One place decides it, for the gate and for the report: the
[table of facts](results-v2-rules.md) says of each fact what the gate makes of it, and
`lib/report/results.py` takes the worst. So the log, the list of checks and the comment say the
same. A run is red when

- a test failed, or an error happened outside a test,
- the tool ended with an exit code, or a step of the job failed,
- a threshold is not met, by the exact figure, or its metric was not measured,
- a flaky test passed on a retry and the caller chose `flaky-tests: fail`,
- the results are missing, unreadable or not whole, or a job left no record,
- GitHub shows one of the jobs as anything but a success.

`gate` needs `PASSED` and takes `RESULT` for its message, the outputs `passed` and `result`. When
`PASSED` is empty, no record was written, and that is red too. With `JOB_STATUS` it also adds a
line to the page when a step after the record failed, because the report there is still green.

When the renderer itself fails, the reader gets the headline and the log a warning. The verdict
does not depend on it.

## Variables of `write` and `report`

- `REPORT_CALL`, needed: the name of this call, such as `artifact-prefix`.
- `RESULT_NAME`: the name of the artifact the record is uploaded as. The record keeps it, and it is
  given on as the output `result-name`.
- `MATRIX_KEY` and `MATRIX_JSON`: the matrix, as `include`, as the key with its values, or as the
  values alone.
  Several keys have commas between them, and `MATRIX_VALUE` their values in the same order. Only
  keys with more than one value are part of a job's name, as in `chromium / shard 2`.
- `SHARDS`: `true` when the jobs of the matrix are shards of one run. Without a matrix,
  `SHARD_TOTAL` gives their number; they are called 1, 2 and so on.
- `TOOL`, needed: the test tool, such as `pytest`.
- `COMMENT_TITLE`, `COMMENT_FIELDS`, `COMMENT_EXTRAS`, `MAX_FAILED_TESTS`, `REPORT_URL` and
  `COMMENT_FOOTER`: what the caller chose to show.
- `COVERAGE`: `true` when coverage was asked for. `COVERAGE_FILES`: its files, as paths or globs,
  one on each line. `COVERAGE_FORMAT` and `COVERAGE_TOOL`, such as `kcov`, only where the content
  does not tell.
- `FILES_FROM`: the folder in which the relative names in `TESTS_FILES`, `COVERAGE_FILES` and
  `JUNIT_FILE` start, such as the caller's working directory. Without it that is the workspace.
  An absolute path stays as it is.
- `COVERAGE_NOT_MEASURED`: for shell coverage, the `not-measured.json` that `bats_coverage.py`
  leaves beside kcov's report. When it is named and is lost, old or cannot be read, a measured
  coverage is unreadable, because the percentage would stand alone.
- `COVERAGE_AFTER_SUCCESS`: `true` for a tool that writes its coverage only when every test passed,
  as cargo-llvm-cov does. Missing coverage then says that failed tests are the reason.
- Every line of `TESTS_FILES` and `COVERAGE_FILES` needs a file that was written since
  `STARTED_AT`. When one line has none and another has, the result is unreadable and red, because
  the rest would be a part. `||` stands between names of which the first with such a file counts.
  An old file under an unused alternative only warns. If a selected glob or separate lines
  mix old and current files, the report names both and stops. Clean the folder before the run.
- `COVERAGE_NAME`, for `write`: the file name of a coverage report whose folder the tool chooses.
  It is looked for below `COVERAGE_FROM`, first in `coverage/`. `COVERAGE_PAGE` names the report
  beside it that the output `coverage-file` gives.
- `COVERAGE_ON_EMPTY`: `fail` or `not-applicable`.
- `COVERAGE_THRESHOLD`: for the figure the tool calls its coverage. That is coverage.py's
  combined figure where its file has one, else the lines. 0 means that there is none. A
  threshold for lines takes its place, and the details of the report say so.
- `COVERAGE_THRESHOLD_LINES`, `_BRANCHES`, `_FUNCTIONS` and `_STATEMENTS`: for that metric alone.
  Here 0 is a threshold.

A shard has only a part of the coverage, so `write` refuses thresholds and `COVERAGE_ON_EMPTY` for
it. It puts the shard's coverage files into the folder `coverage` beside the record, with paths
from the workspace. Upload the whole folder: `report` merges these files and judges the whole.
The record names each file with its checksum (`coverage.raw_files`). When one of them is missing,
changed or not in that list, the coverage is unreadable and the run is red. A shard to which no test
fell has nothing to measure.

## Variables of `write`

- `RESULTS_V2_OUTPUT`, needed: where the record goes. The file is called `results.v2.json`.
- `RESULTS_RUNNER`, needed, and `RESULTS_SOURCE_VERSION`: the script that ran the tests and the
  revision of lgtm-ci.
- `MATRIX_VALUE` or `SHARD_INDEX`: which of the jobs this is.
- `TESTS_FORMAT` and `TESTS_FILES`: the format, and the files. A job without tests has neither.
  Use `tap` for all TAP streams. With `TOOL: bats`, a leading dash and `# TODO` belong to the
  title. Timing distinguishes a literal `# skip` from a skip. Where untimed TAP leaves both
  possible, the report explains the ambiguity and counts the test under “Another outcome”.
- `TESTS_ROOT`: the workspace as the tool saw it, when it ran in a container of its own.
- `JUNIT_FILE`: for pytest, the JUnit file of the same run. It has the reasons of expected
  failures, which the JSON report lacks.
- `EXIT_CODE`: the tool's exit code, empty when it never ran.
- `STARTED_AT`, needed to trust a file: when the tests began, in seconds since 1970. The command
  `start` gives it as the output `started-at`, in nanoseconds, and waits for the clock of the file
  system first: every file from before is older. A start in whole seconds, such as from `date +%s`,
  leaves one second in which nobody can tell; a file from that second is not used. Without the
  time, or when the tests did not start, no file is read and the report says so. `job` stands for
  the time the job began.
  For a checkout file the reader uses the creation time in pytest JSON or a JUnit timestamp
  when available, since a checkout can make old results look new.
- `INTERRUPTED`: `true` when the tool was stopped before it ended. Its files hold only a part
  then, so the tests are incomplete and there is no coverage.
- `JOB_STATUS`: `job.status`.
- `STEPS`: one line for each step, `before-tests | Install dependencies | failure`. The phases are
  `before-tests`, `tests` and `after-tests`, the last part is the step's `outcome`.
- `ARTIFACTS`: one line for each upload, `coverage | its name | its artifact-url`. `report` takes
  it too, for a file merged from those of all shards: the report then links that one alone.
- `JOB_CHECK_RUN_ID`: `job.check_run_id`, for the link to the job.
- `FLAKY_TESTS`: `pass` (default) or `fail`.
- `RUNTIME` and `INSTALLER`: the language and the package manager. `RUNTIME_VERSION`,
  `INSTALLER_VERSION` and `TOOL_VERSION` go with them.
- `ONLY_MEASURED`: `true` for a job that gets a threshold for every metric and whose tool has
  only some. A threshold on a metric that the format never holds is dropped then. One whose
  figure was left out, because several files could not join it, stays and blocks, and so does
  every threshold when no file was read. The table of
  [what a threshold gives](results-v2-readers.md#what-is-shown-and-what-a-threshold-gives) has
  every case.
- `DETAILS`: `none` keeps the names, messages and paths of the tests out of the record, `comment`
  only those that a comment does not show. The page of the job has them all.
- `EACH_FILE`: a folder. Every test file in it is then a row of its own, as for the reports that
  the action `merge-playwright-reports` puts together.
- `STRICT`: `true` for the action `pytest-results`, which refuses a report that contradicts
  itself or its exit code.
- `ACTION_KEY` and `ACTION_VALUE`: for a matrix of the caller that this library does not know, the
  key and the value of this job.

`TESTS_FORMAT` is `none` when tests ran and nobody names their report. The report has no counts
then and says so; the exit code still decides.

## Outputs of `write` and `report`

- `tests-passed`, `tests-failed`, `tests-skipped`, `tests-xfailed`, `tests-xpassed` and
  `tests-total`: the counts, added over all jobs. A test that passed on a retry counts as passed.
  A number the tool does not tell is 0 here, because callers compare these outputs as numbers; the
  report says that it is not known.
- `coverage-percent`: the figure `coverage-threshold` judges, cut to two decimals, without a sign.
  Several jobs give the lowest of them, and nothing when one of them has none.
- `passed`: `true` or `false`. `status`: `passed`, `failed`, `no-tests`, or `error` when the
  results are not whole. `result`: the headline of the report.
- `duration-ms`: how long the tests took, added over all jobs.
- `results-json`, from `write` alone: the path of the record, as the workflow gave it.
- `reason`, from `write` alone: why the tests or the coverage have no usable result, or empty.
- `history-summary` and `comment-file`, from `report` alone: for the poster.

## Paths

No record and no report holds a folder of the runner. A file is named by its path from the
workspace, also when the workspace is reached through a link, and a file outside it by its last
part. In messages the folders the runner has are taken away: `…` stands for a temporary folder or
the tool cache and `~` for the home folder. Everything else stays as the tool wrote it. The
output `comment-file` is a full path, for the next steps of the job.

Only regular files are read. `||` between names on one line means the first that has a file. A
path or pattern that finds none is named; beside others that do, it makes the result unreadable,
because the others alone would hide what is missing.

## Variables of `report`

- `RESULTS_DIR`, needed: the folder with the downloaded records. Each artifact has a folder with its
  name in it, also when there is only one.
- `RESULTS_LIST`: the list of the run's artifacts, which `wait-for-artifacts.sh` writes. It says which
  name is there twice and what could not be downloaded, for `require` and `page` too. Every workflow
  sets it. Without it the folder is taken as you filled it.
- `COMMENT_OUTPUT`: where the text goes. Without it the report goes on the page of the run.
- `JOB_RESULT`: `needs.<job>.result`, or an object with a word for each job of a matrix.
- `STOPPED_JOB`: a job that failed before any test, as `its name | its check run id`. A report without
  any record names it and links its log.

- `PAGE_PROOF`: that digest from the job that collects a matrix, its output `page`.
- `PAGE`: `false` writes nothing on the page of the run, and `true` writes the text there too when
  `COMMENT_OUTPUT` names a file. `BODY_OUTPUT`: `true` gives the text as
  the output `comment-body` too.
- `SHARD_KEY`: which key of the matrix counts the shards of one run. Their rows are added up, as
  for the shards of a browser.

The expected jobs come from these variables, never from a record.

### Results of a caller's own

`reusable-publish-test-summary.yml` also takes results that no workflow of this library made.
Without `REPORT_CALL` the report is made of one of these, the first that is given:

- `RESULTS_DIR`: the records of one call, which name all jobs of that call. Records of several
  calls are refused with their names. `EXPECTED_COUNT` is the number of artifacts with one.
- `JUNIT_DIR`, `JUNIT_PATH`, `EXPECTED_COUNT` and `JUNIT_SENTINEL`:
  [JUnit reports](../junit-artifact.md), one job for each artifact. `JUNIT_ARTIFACT` is the name
  that the message has when there is none.
- `TESTS_PASSED`, `TESTS_FAILED`, `TESTS_SKIPPED`, `TESTS_XFAILED`, `TESTS_XPASSED` and
  `TESTS_TOTAL`: numbers alone.
- `COVERAGE_FILES` or `COVERAGE_PERCENT`: the coverage beside the JUnit reports or the numbers,
  or alone.

A record is not used when it is damaged, from another run, commit or call, from a later attempt,
or for other jobs. Of two records for one job none is used. The report says that the job has no usable
record and why. Where every expected job has one, the damaged artifact gets a row of its own, and
the run is red.

## What comes from GitHub

None of it needs a permission or a request. Only the list of the artifacts does, `actions: read`.

- **Server, repository, run and attempt:** the runner's `GITHUB_` variables.
- **Head commit of the pull request:** the event's file, `pull_request.head.sha`.
- **Tested commit:** `GITHUB_SHA`. For a pull request that is its merge commit.
- **Link to the job:** `job.check_run_id`, which is also the job's number.
- **Links to artifacts:** the output `artifact-url` of the upload step, which must run before
  `write`.
- **Start:** the tool's own, else `STARTED_AT`.
- **End:** the tool's own, else the time its file was written.

GitHub Enterprise Server has no `job.check_run_id`. The report links the run then.

These need more requests, one for each job, so the report leaves them out:

- how each job of a matrix ended, because `needs` has one word for all of them,
- that a job ran out of time, because `needs` does not tell it from other ends,
- that a job was run again and stopped before it wrote a record. Its earlier record stays then.

## Two calls in one run

Each needs a name of its own ([the rule](results-v2-accepted.md#the-rule)). The action
`upload-test-record` uploads a record. In a later attempt it first looks at what has the name, and
replaces only a result of an earlier attempt; what is of this attempt is another call's. The report
and the required check find both in the list of the run. The command **`again`** serves it: it gives
`RESULT_NAME` as a `pattern` in which nothing is special, and with `BEFORE`, the folder with what has
the name, it says whether to `overwrite`.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-publish-test-summary`](../reference/reusable-publish-test-summary.md)
- [`reusable-required-check`](../reference/reusable-required-check.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
