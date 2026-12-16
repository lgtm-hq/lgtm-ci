# Expected-failure reasons from pytest

<!-- Begin guidance -->

pytest-json-report (1.5.0) does not keep pytest's `report.wasxfail`, the
reason of an expected failure, so the pytest parser (`pytest_results_v1` in
`scripts/ci/lib/testing/parse/pytest.sh`, the parse step of `run-pytest.sh`)
reads each listed test's reason from the first of these sources that has one:

1. **The JUnit report of the same run** (`JUNIT_FILE`, the third argument of
   `pytest_results_v1`): the `message` of the test's
   `<skipped type="pytest.xfail">`, found by pytest's JUnit `classname` and
   `name` for the JSON test id (#1686). It is used when the report is
   readable and has a non-empty reason for the test: a bare
   `@pytest.mark.xfail` or `reason=""` keeps the JSON reason (the exception
   raised). A report that exists but cannot be read is ignored as a whole,
   and the parse step says so in one log line.
2. **A stage `wasxfail` string** in the JSON report, which pytest-json-report
   writes only when the project's conftest hook below adds it.
3. **The xfailed stage's `crash.message`**: for `pytest.xfail("...")` and
   `xfail(run=False)` that is the xfail reason (the `_pytest.outcomes.XFailed:`
   prefix removed); for a marked test that raised, it is the exception it
   raised, because the marker's `reason=` text is not in the report.
4. Otherwise the reason is empty.

The ids, the counts and the order of the list always come from the JSON
report.

**`run-pytest` and `reusable-test-python.yml`** produce the JUnit report
themselves (#1833), so the caller's repository needs no change. The run step
puts `--junitxml=<file> -o junit_family=xunit1` first on the command line,
before the caller's arguments, so nothing the caller writes (a `--`, for
example, after which pytest reads every word as a path) changes how they
parse. The step creates a directory under `RUNNER_TEMP` (falling back to
`TMPDIR`, then `/tmp`) and writes the file path as its `junit-file` output,
and the parse step reads it as `JUNIT_FILE`. The file is not uploaded. It
logs one line when it does: `run-pytest: added --junitxml=<path> to show
expected-failure reasons (set junit-reasons: false to turn this off)`. The
`junit-reasons` input (action and reusable, default on) turns the added
report off: no `--junitxml` and no `junit_family` of the run's own, and the
reasons come from the JSON report. A caller's own plain `--junitxml` is read
either way.

The added report uses the `xunit1` family because, under pytest's default
`xunit2`, `record_property` and `record_xml_attribute` emit a warning as soon
as any JUnit report is on: the JSON report would gain that warning, and a run
under `-W error` would fail where it passed before. In `xunit1` they do not
warn. The reader and the reason lookup read `xunit1` as they read `xunit2`,
teardown expected failures included.

pytest keeps only the last `--junitxml`, so a second option would replace a
caller's report. Whether the run may add one is decided from text alone by
`scripts/ci/lib/testing/pytest_junit_plan.py`, which runs none of the
caller's code. It looks for `junitxml`, `junit-xml` and `junit_family` in:

- the pytest arguments (`extra-args`, `test-path`, `markers`);
- `PYTEST_ADDOPTS`;
- every `@argfile` named in the arguments or in a configuration file's
  `addopts`, including nested files (one argument per line, relative to
  the working directory);
- the file given with `-c` or `--config-file`, including forms such as
  `-qc custom.ini` and `-qccustom.ini`;
- every `pytest.toml`, `.pytest.toml`, `pytest.ini`, `.pytest.ini`,
  `pyproject.toml`, `tox.ini` and `setup.cfg` in the working directory, in
  the directory of each path argument, and in all their parents.

Then:

- **No mention anywhere:** the run adds its report as above.
- **Only plain `--junitxml`/`--junit-xml` options** in the arguments,
  `PYTEST_ADDOPTS` or their argfiles, before any `--`: the run adds nothing and
  the parse step reads the caller's file, at the path of the last such
  option (resolved as pytest resolves it: `~` and `$VAR` expanded, relative
  to the working directory). It is read when it did not exist before the run,
  or when the run made it newer than its own earlier timestamp. For a
  symbolic link, the comparison uses the target file's timestamp.
- **Anything else**, including a mention in a configuration file or its
  argfiles, a `junit_family` choice, `-p no:junitxml`, `-o addopts=...` or
  an unreadable file. The run adds nothing, logs one line saying why, and
  takes reasons from the JSON report. This also applies when the check
  runs on Python 3.10 and finds possible argfiles in TOML, because that
  version lacks the standard library TOML parser.

**Set `junit-reasons: false` if a plugin adds `--junitxml` during pytest
startup** (`pytest_load_initial_conftests`). The text check cannot see this
option. With the default setting, pytest keeps the last `--junitxml`.

- If the plugin **appends** its option, pytest writes the project's report
  with the run's `junit_family=xunit1` setting. The step logs that its own
  report is missing. A project using the default `xunit2` now gets `file`
  and `line` attributes on `<testcase>`. The `record_property` warning
  disappears from the JSON report. Under `-W error` this can change the
  exit code from 1 to 0 and the reported result from failure to success.
- If the plugin **prepends** its option, pytest writes only the run's
  report. It leaves the project's file unwritten.

Turning the input off leaves both the plugin's path and the project's
JUnit family alone. Moving the run's options to the front of
`PYTEST_ADDOPTS` gives the same ordering in both cases (pytest 7.4 to 9.0).

pytest finds its configuration from the arguments. Setting `--rootdir`
alone does not make pytest read an ini file in that directory.

**Projects that run pytest themselves** and call the parser directly can pass
their own JUnit report as `JUNIT_FILE`, or add this hook to the root
`conftest.py` so the JSON report keeps the reason (source 2 above):

```python
import pytest


@pytest.hookimpl(wrapper=True, optionalhook=True)
def pytest_json_runtest_stage(report):
    stage = yield
    reason = getattr(report, "wasxfail", None)
    if isinstance(stage, dict) and isinstance(reason, str):
        if reason.startswith("reason: "):
            reason = reason[len("reason: "):]
        stage["wasxfail"] = reason
    return stage
```

`pytest_json_runtest_stage` is a first-result hook: pytest-json-report's own
implementation builds the stage dictionary, and a plain implementation that
returns a dictionary replaces it, losing the stage `outcome` the parser needs.
The wrapper adds one field to the dictionary that implementation built.
`optionalhook=True` keeps pytest from stopping with "unknown hook
'pytest_json_runtest_stage'" in a run where pytest-json-report is not loaded.
The prefix `reason:` and the space after it, which pytest 8.0 puts on some
reasons, are removed as pytest's JUnit writer removes them, so both sources
give the same text. Both forms here were checked with pytest-json-report
1.5.0 on pytest 7.4, 8.0 and 9.0, with the plugin loaded (the reasons reach
the results) and without it (the run is unaffected). When both sources are
present the JUnit report wins (source 1). `wrapper=True` needs pluggy 1.2 or
newer; with an older pluggy, use the old-style wrapper:

```python
import pytest


@pytest.hookimpl(hookwrapper=True, optionalhook=True)
def pytest_json_runtest_stage(report):
    outcome = yield
    stage = outcome.get_result()
    reason = getattr(report, "wasxfail", None)
    if isinstance(stage, dict) and isinstance(reason, str):
        if reason.startswith("reason: "):
            reason = reason[len("reason: "):]
        stage["wasxfail"] = reason
```

## Who reads what

- **Aggregate jobs** (`python` / `rust` / `node`): always download this call's
  documents, by exact name for a single version
  (`<prefix>-results-<version>`, so two single-version siblings on different
  versions stay invisible to each other) or by `<prefix>-results-*` with the
  by-name matrix check for a multi-version call (#803). The workflow-level
  `tests-passed` / `tests-failed` / `tests-total` / `tests-xfailed` /
  `tests-xpassed` (#1702) / `coverage-percent` / `passed` outputs are the
  aggregate's, for a single version and a matrix
  alike. The shell reusable's two paths (single job, sharded aggregate) each
  write and upload the document themselves.
- **`reusable-publish-test-summary.yml`**: new inputs
  `results-artifact-pattern` and `results-expected-count`. When the pattern
  is set the job downloads the documents and renders the totals comment from
  them; a missing, miscounted or malformed document fails the job rather than
  posting an empty comment. Without the pattern the `tests-*` /
  `coverage-percent` inputs render as before (direct callers are unaffected).
  The rich coverage path (`rich-coverage-comment`) is unchanged.
- **`reusable-required-check.yml`**: optional `results-artifact-pattern` /
  `results-expected-count`. When set, the gate downloads the documents and
  fails unless every one validates and reports `status: passed`, on top of
  the `upstream-result` / `passed-output` checks.
- **`reusable-coverage.yml`**: `coverage-percent` output and the fallback
  totals comment come from the document the coverage job writes.

## Conformance

`tests/bats/unit/lib/testing/test_results_contract.bats` runs every parser
fixture under `tests/fixtures/{pytest,vitest,playwright,junit,rust,security}`
through its wrapper and the schema, plus negative fixtures under
`tests/fixtures/results/`. The validator is a small jq interpreter of the
schema file itself (`type`, `properties`, `required`, `additionalProperties`,
`enum`, `minimum` / `maximum`, `minLength` / `maxLength` (characters),
`pattern`, `items`, `maxItems`, local `$ref` without siblings); the whole
schema file is preflighted before every validation, so any other keyword
anywhere in it is a hard error and the schema cannot grow a construct that
silently validates nothing. This was chosen over pinning a JSON Schema CLI
under the `versions.env` digest pattern (#1113): the contract
is one flat object, jq is already on every runner and in every tooling
checkout, and a pinned validator would have added a download plus two digests
to every test job for a check that takes ten lines of jq. Should v2 need
`oneOf` or formats, pin a validator then.

A consumer can validate its own run with the same library:

```bash
source .lgtm-ci-tooling/scripts/ci/lib/testing/results.sh
results_v1_validate results-download/python-results-3.12/results.json
```

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-publish-test-summary`](../reference/reusable-publish-test-summary.md)
- [`reusable-required-check`](../reference/reusable-required-check.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
