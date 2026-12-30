# The commands that write a record and a report (#2123)

<!-- Begin guidance -->

Two commands stand between a test tool and its report. The Python, Node, Rust and shell workflows
call them in [a preview](report-preview.md).

```bash
python3 -I scripts/ci/actions/results_report.py write
python3 -I scripts/ci/actions/results_report.py report
```

- **`write`** runs in the test job right after the tests, with `if: always()`. It writes
  [the record](results-v2.md) and, when asked, [`results.v1` from it](results-v2-v1.md), the job
  summary and the outputs the gates read.
- **`report`** runs in the job that posts the comment. It reads the records of all jobs of the
  call and writes the comment's text. The poster stays as it is.

Both need Python 3.10 and nothing else: no package, no network, no token. They read only
environment variables, so no text of a caller reaches a shell. They exit 2 with a message when
the workflow called them wrongly, and 0 otherwise. A missing, damaged or old file is a result
with its reason.

**Whether the job is red** is decided in one place, `gate.passes`. `write` gives it as the output
`passed`, and a later step of the job acts on it.

## Variables of both

- `REPORT_CALL`, needed: the name of this call, such as `artifact-prefix`.
- `REPORT_CALL_ID`: `job.check_run_id` of a job that each call has once. It tells two calls apart.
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
- `COVERAGE_ON_EMPTY`: `fail` or `not-applicable`.
- `COVERAGE_THRESHOLD`: for the figure the tool calls its coverage. That is coverage.py's
  combined figure where its file has one, else the lines. 0 means that there is none. A
  threshold for lines takes its place, and the details of the report say so.
- `COVERAGE_THRESHOLD_LINES`, `_BRANCHES`, `_FUNCTIONS` and `_STATEMENTS`: for that metric alone.
  Here 0 is a threshold.

A shard has only a part of the coverage, so `write` refuses thresholds and `COVERAGE_ON_EMPTY` for
it. It puts the shard's coverage files into the folder `coverage` beside the record, with paths
from the workspace. Upload the whole folder: `report` merges these files and judges the whole.
When one of them did not arrive, there is no figure. A shard to which no test fell has nothing to
measure.

## Variables of `write`

- `RESULTS_V2_OUTPUT`, needed: where the record goes. The file is called `results.v2.json`.
- `RESULTS_OUTPUT`: where `results.v1` goes. Without it none is written.
- `SUMMARY_OUTPUT`: a file for the job summary, in place of the job's own.
- `RESULTS_RUNNER`, needed, and `RESULTS_SOURCE_VERSION`: the script that ran the tests and the
  revision of lgtm-ci.
- `MATRIX_VALUE` or `SHARD_INDEX`: which of the jobs this is.
- `TESTS_FORMAT` and `TESTS_FILES`: the format, and the files. A job without tests has neither.
  Use `bats-tap` for BATS and `tap` for other TAP streams. BATS leaves a leading dash and
  `# TODO` in the test title. Other TAP writers use them to mark an expected failure.
- `TESTS_ROOT`: the workspace as the tool saw it, when it ran in a container of its own.
- `JUNIT_FILE`: for pytest, the JUnit file of the same run. It has the reasons of expected
  failures, which the JSON report lacks.
- `EXIT_CODE`: the tool's exit code, empty when it never ran.
- `STARTED_AT`, needed to trust a file: when the tests began, in seconds since 1970. The command
  `start` gives it as the output `started-at`. An older file is left over from another run and is
  not read. Without the time, or when the tests did not start, no file is read, and the report
  says so. `job` stands for the time the job began; a file that came with the checkout is newer
  than that and is trusted then.
- `INTERRUPTED`: `true` when the tool was stopped before it ended. Its files hold only a part
  then, so the tests are incomplete and there is no coverage.
- `JOB_STATUS`: `job.status`.
- `STEPS`: one line for each step, `before-tests | Install dependencies | failure`. The phases are
  `before-tests`, `tests` and `after-tests`, the last part is the step's `outcome`.
- `ARTIFACTS`: one line for each upload, `coverage | its name | its artifact-url`.
- `JOB_CHECK_RUN_ID`: `job.check_run_id`, for the link to the job.
- `FLAKY_TESTS`: `pass` (default) or `fail`.
- `RUNTIME` and `INSTALLER`: the language and the package manager. `RUNTIME_VERSION`,
  `INSTALLER_VERSION` and `TOOL_VERSION` go with them.

The outputs are those of today's parse steps (`tests-passed` and the like, `status`,
`duration-ms`, `coverage-percent`, `results-json`), and `passed` and `results-v2-json`.

## Paths

No record and no report holds a folder of the runner. A file is named by its path from the
workspace, also when the workspace is reached through a link, and a file outside it by its last
part. In messages the folders the runner has are taken away: `…` stands for a temporary folder or
the tool cache and `~` for the home folder. Everything else stays as the tool wrote it. The
outputs `results-v2-json` and `comment-file` are full paths, for the next steps of the job.

Only regular files are read. `||` between names on one line means the first that has a file. A
path or pattern that finds none is named; beside others that do, it makes the result unreadable,
because the others alone would hide what is missing.

## Variables of `report`

- `RESULTS_DIR`, needed: the folder with the downloaded records, at any depth.
- `COMMENT_OUTPUT`, needed: where the text goes.
- `REPORT_PREVIEW`: `true` also writes the report into the job summary, under a line that calls
  it a preview.
- `JOB_RESULT`: `needs.<job>.result`, or an object with a word for each job of a matrix.

The expected jobs come from these variables, never from a record. The outputs are
`history-summary` for the poster and `comment-file`.

A record is not used when it is damaged, from another run, commit or call, from a later attempt,
for other jobs, or there twice with different content. The report says that its job has no usable
record and why, and the log has a warning. A later attempt of a job replaces its earlier one.

## What comes from GitHub

None of it needs a permission or a request.

- **Server, repository, run and attempt:** the runner's `GITHUB_` variables.
- **Head commit of the pull request:** the event's file, `pull_request.head.sha`.
- **Tested commit:** `GITHUB_SHA`. For a pull request that is its merge commit.
- **Link to the job:** `job.check_run_id`, which is also the job's number.
- **Links to artifacts:** the output `artifact-url` of the upload step, which must run before
  `write`.
- **Start:** the tool's own, else `STARTED_AT`.
- **End:** the tool's own, else the time its file was written.

GitHub Enterprise Server has no `job.check_run_id`. The report links the run then, and only the
name tells two calls apart.

These need `actions: read`, which the job that posts does not have, so the report leaves them out:

- how each job of a matrix ended, because `needs` has one word for all of them,
- that a job ran out of time, because `needs` does not tell it from other ends,
- that a job was run again and stopped before it wrote a record. Its earlier record stays then.

## Two calls in one run

GitHub gives every job its own number. The number of a job that each call has once, such as the
one that prepares the matrix, is the id of the call. Every record holds the name and the id, and
`report` refuses a record of another call. Where the id is part of the artifact's name too, one
call cannot replace the files of another.

Without the id only the name is left. `write` then says so in the log and names the input to set.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
