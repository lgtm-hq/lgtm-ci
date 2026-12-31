# SPDX-License-Identifier: MIT
"""How the two report commands treat bad files, bad records and wrong use (#2123)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import report_build
import report_run as run
from assertpy import assert_that

PYTEST = run.samples.RUNNERS / "pytest"
TWO = run.matrix(["a", "b"])
MIXED = "tests/mixed.spec.js"
READ = {"TESTS_FORMAT": "pytest-json", "TESTS_FILES": "report.json"}


@pytest.fixture(name="workflow")
def _workflow(tmp_path: Path) -> run.Workflow:
    """Return a call of a workflow with a single job."""
    return run.Workflow(tmp_path)


@pytest.mark.parametrize("content", [b"", b"{", b"\xff\xfe", b"[]", b'{"tests": 1}'])
def test_a_bad_file_is_a_result(workflow: run.Workflow, content: bytes) -> None:
    """Both files are named with what is wrong, and the command ends well."""
    (workflow.root / "report.json").write_bytes(content)
    (workflow.root / "cov.json").write_bytes(content)
    measured = {"COVERAGE": "true", "COVERAGE_FILES": "cov.json"}
    record = workflow.write(**READ, **measured, COVERAGE_THRESHOLD="80")
    assert_that(str(record.tests.state)).is_equal_to("unreadable")
    assert_that(record.tests.reason).starts_with("report.json: ")
    assert_that(record.coverage.reason).starts_with("cov.json: ")
    assert_that(workflow.outputs()).contains_entry({"passed": "false"})


def test_a_reader_that_breaks_is_a_result(
    workflow: run.Workflow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An error nobody thought of does not stop the job."""

    def broken(*_: Any) -> None:
        raise KeyError("/private/path")

    monkeypatch.setattr(run.command.evidence, "read", broken)
    (workflow.root / "report.json").write_text("{}")
    reason = workflow.write(**READ).tests.reason
    assert_that(reason).is_equal_to("report.json: the reader stopped with KeyError")


def test_an_old_file_is_not_this_run(workflow: run.Workflow) -> None:
    """A file from before the tests began is left over and never read."""
    shutil.copy(PYTEST / "passed" / "pytest-report.json", workflow.root / "report.json")
    os.utime(workflow.root / "report.json", (1000, 1000))
    record = workflow.write(**READ, STARTED_AT="2000")
    assert_that(str(record.tests.state)).is_equal_to("missing")
    assert_that(record.tests.reason).contains("report.json is older than this run")


def test_without_the_time_of_the_start_no_file_is_trusted(
    workflow: run.Workflow,
) -> None:
    """Nobody knows then which run it is from; tests and coverage say so."""
    shutil.copy(PYTEST / "passed" / "pytest-report.json", workflow.root / "report.json")
    shutil.copy(PYTEST / "passed" / "coverage.json", workflow.root / "cov.json")
    covered = {"COVERAGE": "true", "COVERAGE_FILES": "cov.json"}
    record = workflow.write(**READ, **covered, STARTED_AT="")
    unknown = "is not read: the time the tests started is not known"
    assert_that(record.tests.reason).contains(f"report.json {unknown}")
    assert_that(record.coverage.reason).contains(f"cov.json {unknown}")
    assert_that(record.tests.counts).is_none()


def test_the_start_of_the_job_can_stand_for_the_start_of_the_tests(
    workflow: run.Workflow,
) -> None:
    """The runner makes the event's folder before any step; older files are not read."""
    report = workflow.root / "report.json"
    event = workflow.root / "_github_workflow"
    shutil.copy(PYTEST / "passed" / "pytest-report.json", report)
    os.utime(event, (2000, 2000))
    for written, state in ((3000, "counted"), (1000, "missing")):
        os.utime(report, (written, written))
        _changed(report, lambda data: data.pop("created", None))
        os.utime(report, (written, written))
        record = workflow.write(**READ, STARTED_AT="job")
        assert_that(str(record.tests.state)).is_equal_to(state)
        assert_that(record.timing.started).is_none()
    # The runner writes the file itself again before every step, this one included.
    _changed(report, lambda data: data.pop("created", None))
    os.utime(report, (3000, 3000))
    (event / "event.json").write_text(
        (event / "event.json").read_text("utf-8"), encoding="utf-8"
    )
    assert_that(event.stat().st_mtime).is_equal_to(2000)
    again = workflow.write(**READ, STARTED_AT="job")
    assert_that(str(again.tests.state)).is_equal_to("counted")
    for path in ("gone", "", "."):
        gone = workflow.write(**READ, STARTED_AT="job", GITHUB_EVENT_PATH=path)
        assert_that(gone.tests.reason).contains("started is not known")


def test_tests_that_did_not_start_have_no_result(workflow: run.Workflow) -> None:
    """A file from an earlier run never stands for tests a broken set-up prevented."""
    shutil.copy(PYTEST / "passed" / "pytest-report.json", workflow.root / "report.json")
    steps = "before-tests | Install | failure\ntests | Run | skipped"
    for started in ("", "1"):
        record = workflow.write(**READ, STEPS=steps, STARTED_AT=started)
        assert_that(record.tests.reason).ends_with("the tests did not start")
        assert_that(record.artifacts).is_empty()
    report = workflow.report(JOB_RESULT="failure")
    assert_that(report).contains("The run did not finish", "Install")
    assert_that(report).does_not_contain("passed")


def test_only_regular_files_are_read(workflow: run.Workflow) -> None:
    """A folder among the files changes nothing, and a pipe is never opened."""
    (workflow.root / "cov" / "html").mkdir(parents=True)
    shutil.copy(PYTEST / "passed" / "coverage.json", workflow.root / "cov" / "a.json")
    os.mkfifo(workflow.root / "report.json")
    covered = {"COVERAGE": "true", "COVERAGE_FILES": "cov/*"}
    record = workflow.write(**READ, **covered)
    assert_that(str(record.coverage.state)).is_equal_to("measured")
    assert_that(record.tests.reason).contains("report.json is not a regular file")


def test_a_pattern_that_finds_nothing_is_named(workflow: run.Workflow) -> None:
    """Alone it is a missing report; beside others it would hide what is missing."""
    shutil.copy(PYTEST / "passed" / "junit.xml", workflow.root / "a.xml")
    junit = {"TESTS_FORMAT": "junit"}
    alone = workflow.write(**junit, TESTS_FILES="b/*.xml").tests
    assert_that((str(alone.state), alone.reason)).is_equal_to(
        ("missing", "There is no junit file; b/*.xml matches no file")
    )
    beside = workflow.write(**junit, TESTS_FILES="a.xml\nb/*.xml").tests
    assert_that((str(beside.state), beside.reason)).is_equal_to(
        ("unreadable", "b/*.xml matches no file")
    )


def test_the_first_name_with_a_file_counts(workflow: run.Workflow) -> None:
    """A fallback is read only when the better file is not there."""
    given = {"TESTS_FORMAT": "tap", "TESTS_FILES": "report.tap || *.log || output.tap"}
    lost = workflow.write(**given).tests.reason
    assert_that(lost).contains(
        "report.tap does not exist and *.log matches no file and"
    )
    (workflow.root / "output.tap").write_text("1..1\nok 1 a\n")
    assert_that(workflow.write(**given).tests.counts.passed).is_equal_to(1)
    (workflow.root / "report.tap").write_text("1..2\nok 1 a\nok 2 b\n")
    assert_that(workflow.write(**given).tests.counts.passed).is_equal_to(2)


def test_a_link_to_a_file_is_no_second_file(workflow: run.Workflow) -> None:
    """kcov leaves a link beside the folder of its report."""
    (workflow.root / "bats.1").mkdir()
    shutil.copy(
        run.samples.RUNNERS / "bats/passed/cobertura.xml", workflow.root / "bats.1"
    )
    (workflow.root / "bats").symlink_to("bats.1")
    more = {"COVERAGE": "true", "COVERAGE_FILES": "*/cobertura.xml"}
    record = workflow.write(**more)
    assert_that([item.path for item in record.artifacts]).is_length(1)
    assert_that(record.coverage.metrics.lines.covered).is_equal_to(4)


def test_the_reason_of_a_mark_comes_from_the_junit_file(workflow: run.Workflow) -> None:
    """pytest's JSON file lacks it; an old or broken JUnit file changes nothing."""
    case = PYTEST / "failed"
    given = {"JUNIT_FILE": "files/job/junit.xml"}
    record = workflow.write_case(case, **given)
    assert_that(record.tests.expected_failures.tests[0].reason).is_equal_to(
        "known rounding bug"
    )
    (workflow.root / "broken.xml").write_text("<testsuite>")
    for name in ("broken.xml", "gone.xml"):
        record = workflow.write_case(case, name, JUNIT_FILE=name)
        assert_that(record.tests.expected_failures.tests[0].reason).is_none()


def test_the_step_that_stopped_the_job_is_named(workflow: run.Workflow) -> None:
    """The first failed step counts, and the report names it."""
    steps = "before-tests | Set up | success\nbefore-tests | Install | failure\n"
    steps += "tests | Run | skipped"
    workflow.write(**READ, STEPS=steps, JOB_STATUS="failure")
    report = workflow.report(JOB_RESULT="failure")
    assert_that(report).contains("The run did not finish", "no test ran", "Install")


@pytest.mark.parametrize(("name", "said"), [("failed", False), ("passed", True)])
def test_a_failed_step_of_the_tests_without_an_exit_code(
    workflow: run.Workflow, name: str, said: bool
) -> None:
    """Failed tests explain it; when none failed, it is what failed."""
    case = run.samples.RUNNERS / "nextest" / name
    workflow.write_case(case, EXIT_CODE="", STEPS="tests | Run nextest | failure")
    assert_that(workflow.outputs()["passed"]).is_equal_to("false")
    report = workflow.report(JOB_RESULT="failure")
    assert_that("the step “Run nextest” failed" in report).is_equal_to(said)


def test_a_command_that_ended_without_a_file_has_no_report(
    workflow: run.Workflow,
) -> None:
    """It did finish; the reader learns which file was looked for."""
    looked = {"TESTS_FORMAT": "junit", "TESTS_FILES": "out/junit.xml", "EXIT_CODE": ""}
    for step, says, silent in (
        ("tests | Run the tests", "There is no test report", "did not finish"),
        ("before-tests | Install", "The run did not finish", "There is no test"),
    ):
        steps = f"{step} | failure"
        record = workflow.write(**looked, STEPS=steps, JOB_STATUS="failure")
        report = workflow.report(JOB_RESULT="failure")
        assert_that(report).contains(says, step.partition(" | ")[2])
        assert_that(report).does_not_contain(silent)
    workflow.write(**looked, STEPS="tests | Run | failure", JOB_STATUS="failure")
    report = workflow.report(JOB_RESULT="failure")
    assert_that(report).contains("out/junit.xml does not exist")
    assert_that(report).does_not_contain("before the tests ended")
    assert_that(str(record.tests.state)).is_equal_to("missing")


def test_a_report_made_under_another_root_keeps_its_folders(
    workflow: run.Workflow,
) -> None:
    """The tests ran in a container; each file names the root it was made under."""
    for tool, name, form, file in (
        ("pytest", "pytest-report.json", "pytest-json", "tests/test_mixed.py"),
        ("playwright", "playwright-report.json", "playwright-json", MIXED),
    ):
        case = run.samples.RUNNERS / tool / "failed" / name
        shutil.copy(case, workflow.root / name)
        record = workflow.write(TESTS_FORMAT=form, TESTS_FILES=name)
        assert_that([test.file for test in record.tests.failed.tests]).contains(file)


def test_flaky_tests_block_only_by_choice(workflow: run.Workflow) -> None:
    """The gate and the record say the same."""
    for choice, passed in (("pass", "true"), ("fail", "false"), ("", "true")):
        workflow.write_case(PYTEST / "flaky", f"job{choice}", FLAKY_TESTS=choice)
        assert_that(workflow.outputs()["passed"]).is_equal_to(passed)


@pytest.mark.parametrize(
    ("limits", "judged"),
    [
        ({"COVERAGE_THRESHOLD": "70"}, {"lines_and_branches": "met"}),
        ({"COVERAGE_THRESHOLD": "70.01"}, {"lines_and_branches": "missed"}),
        ({"COVERAGE_THRESHOLD_LINES": "75"}, {"lines": "met"}),
        ({"COVERAGE_THRESHOLD": "0"}, {}),
        (
            {"COVERAGE_THRESHOLD": "99", "COVERAGE_THRESHOLD_LINES": "70"},
            {"lines": "met"},
        ),
        (
            {"COVERAGE_THRESHOLD": "70", "COVERAGE_THRESHOLD_BRANCHES": "51"},
            {"branches": "missed", "lines_and_branches": "met"},
        ),
        ({"COVERAGE_THRESHOLD_BRANCHES": "0"}, {"branches": "met"}),
        ({"COVERAGE_THRESHOLD_FUNCTIONS": "1"}, {"functions": "not-measured"}),
    ],
)
def test_thresholds(
    workflow: run.Workflow, limits: dict[str, str], judged: dict[str, str]
) -> None:
    """Lines are lines; the single threshold is for the tool's own figure."""
    record = workflow.write_case(PYTEST / "failed", **limits)
    found = {str(one.metric): str(one.verdict) for one in record.coverage.thresholds}
    assert_that(found).is_equal_to(judged)


@pytest.mark.parametrize("tool", ["pytest", "vitest", "node-test", "bats"])
def test_a_threshold_for_lines_takes_the_place_of_the_general_one(
    tmp_path: Path, tool: str
) -> None:
    """In every language one threshold counts for lines, and the report says which."""
    case = run.samples.RUNNERS / tool / "passed"
    both = {"COVERAGE_THRESHOLD": "99", "COVERAGE_THRESHOLD_LINES": "50"}
    for name, given, passed in (
        ("both", both, "true"),
        ("old", {**both, "COVERAGE_THRESHOLD_LINES": ""}, "false"),
    ):
        (tmp_path / name).mkdir()
        workflow = run.Workflow(tmp_path / name)
        workflow.write_case(case, **given)
        assert_that(workflow.outputs()["passed"]).is_equal_to(passed)
        words = "the one for lines, in place of the general one of 99%"
        assert_that(words in workflow.report()).is_equal_to(name == "both")


def test_the_page_of_the_run_has_the_report(workflow: run.Workflow) -> None:
    """Of one job where it ran, and of all where no comment is asked for."""
    page = workflow.root / "summary.md"
    names = {"GITHUB_STEP_SUMMARY": str(page)}
    workflow.write_case(PYTEST / "passed", MATRIX_VALUE="b", **TWO, **names)
    assert_that(page.read_text("utf-8")).starts_with("## 🧪 Tests (b)")
    assert_that(workflow.outputs()["results-json"]).ends_with("/results.v2.json")
    page.unlink()
    ended = {"COMMENT_OUTPUT": "", "JOB_RESULT": "success"}
    assert_that(workflow.run("report", **TWO, **ended, **names)).is_equal_to(0)
    assert_that(page.read_text("utf-8")).contains("No report", "**b**")
    assert_that(workflow.outputs()).contains_entry(
        {"passed": "false"}, {"status": "error"}, {"tests-passed": "2"}
    )


def test_a_mistake_in_the_renderer_leaves_the_result(
    workflow: run.Workflow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The outputs are there, and the reader gets the headline."""

    def broken(*_: Any, **__: Any) -> None:
        raise KeyError("/private/path")

    monkeypatch.setattr(run.command.renderer, "render", broken)
    page = workflow.root / "summary.md"
    workflow.write_case(PYTEST / "failed", GITHUB_STEP_SUMMARY=str(page))
    report = workflow.report(JOB_RESULT="failure")
    for text in (page.read_text("utf-8"), report):
        assert_that(text).contains("1 test failed", "KeyError in the renderer")
        assert_that(text).does_not_contain("private")
    assert_that(workflow.outputs()).contains_entry({"passed": "false"})


WRONG: dict[str, tuple[dict[str, str], str]] = {
    "no call": ({"REPORT_CALL": ""}, "the name of this call"),
    "no job": (TWO, "MATRIX_VALUE is missing"),
    "strange job": (TWO | {"MATRIX_VALUE": "c"}, "the jobs are a, b"),
    "same job": (run.matrix(["a", "a"]) | {"MATRIX_VALUE": "a"}, "tells them apart"),
    "matrix": (TWO | {"MATRIX_JSON": "{"}, "MATRIX_JSON is not JSON"),
    "format": ({"TESTS_FORMAT": "xml"}, "TESTS_FORMAT must be one of"),
    "nothing": ({"TESTS_FORMAT": ""}, "set TESTS_FORMAT, COVERAGE: true, or both"),
    "threshold": ({"COVERAGE_THRESHOLD": "101", "COVERAGE": "true"}, "from 0 to 100"),
    "hair": (
        {"COVERAGE_THRESHOLD": "100.00000000000000001", "COVERAGE": "true"},
        "from 0 to 100",
    ),
    "choice": ({"FLAKY_TESTS": "maybe"}, "FLAKY_TESTS must be one of pass, fail"),
    "steps": ({"STEPS": "Install failed"}, "STEPS: each line must be"),
    "shard limit": (
        {"SHARD_TOTAL": "2", "SHARD_INDEX": "1", "COVERAGE_THRESHOLD": "80"},
        "to the job that reports all shards",
    ),
    "shard empty": (
        {"SHARD_TOTAL": "2", "SHARD_INDEX": "1", "COVERAGE_ON_EMPTY": "fail"},
        "to the job that reports all shards",
    ),
    "shards of nothing": ({"SHARDS": "true"}, "needs MATRIX_KEY and MATRIX_JSON"),
    "outside GitHub": ({"GITHUB_RUN_ID": ""}, "run this in GitHub Actions"),
}


@pytest.mark.parametrize("name", WRONG)
def test_wrong_use_is_explained(
    workflow: run.Workflow, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """The message says what to write; no record is left behind."""
    given, said = WRONG[name]
    code = workflow.run("write", **(READ | {"RESULTS_V2_OUTPUT": "r.json"} | given))
    assert_that(code).is_equal_to(2)
    assert_that(capsys.readouterr().out).starts_with("::error ").contains(said)
    assert_that((workflow.root / "r.json").exists()).is_false()


def _changed(path: Path, change: Callable[[dict[str, Any]], object]) -> None:
    """Change a record on the way."""
    value = json.loads(path.read_text("utf-8"))
    change(value)
    path.write_text(json.dumps(value))


FOREIGN: dict[str, tuple[Callable[[dict[str, Any]], object], str]] = {
    "run": (lambda r: r["run"].update(id=41), "it is from another run"),
    "server": (
        lambda r: r["run"].update(server_url="https://evil.example"),
        "it is from another run",
    ),
    "attempt": (lambda r: r["run"].update(attempt=2), "from a later attempt"),
    "call": (lambda r: r["leg"].update(group_name="other"), "from another call"),
    "damaged": (lambda r: r.pop("tests"), "tests is missing"),
}


@pytest.mark.parametrize("name", FOREIGN)
def test_a_record_that_is_not_ours_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """Its job has no report, and comment and log say why."""
    workflow = run.Workflow(tmp_path, **TWO)
    for job in ("a", "b"):
        workflow.write_case(PYTEST / "passed", job, MATRIX_VALUE=job)
    change, said = FOREIGN[name]
    _changed(tmp_path / "records" / "b" / "results.v2.json", change)
    report = workflow.report(JOB_RESULT="success")
    assert_that(report).contains("No test report in 1 of 2", said)
    assert_that(report).does_not_contain("evil")
    assert_that(capsys.readouterr().out).contains(said).matches(r"(?s).*::b[:/].*")


def test_two_calls_with_one_name(tmp_path: Path) -> None:
    """What the job of one of them expects and the record says do not fit: red."""
    first = run.Workflow(tmp_path)
    first.write_case(PYTEST / "passed", MATRIX_VALUE="a", **run.matrix(["a"]))
    report = first.report(JOB_RESULT="success")
    assert_that(report).contains("do not expect the same jobs", "start a new run")
    assert_that(first.outputs()["passed"]).is_equal_to("false")


def test_a_single_job_refuses_the_record_of_another(tmp_path: Path) -> None:
    """The job that was expected has no report, and the other one is named."""
    workflow = run.Workflow(tmp_path)
    workflow.write_case(PYTEST / "passed")
    path = tmp_path / "records" / "job" / "results.v2.json"
    _changed(path, lambda value: value["leg"].update(leg_id="lint"))
    report = workflow.report(JOB_RESULT="success")
    assert_that(report).contains("| **lint** |", "| **sample** | ⚠️ No report")
    assert_that(workflow.outputs()["passed"]).is_equal_to("false")


def test_shards_that_do_not_fit_stand_for_nothing(tmp_path: Path) -> None:
    """Neither the link nor the exit code of one shard is that of all."""
    workflow = run.Workflow(tmp_path, SHARD_TOTAL="2")
    for index, tool in ((1, "pytest"), (2, "vitest")):
        case, more = run.samples.RUNNERS / tool / "passed", {"COVERAGE": "false"}
        more |= {"SHARD_INDEX": str(index), "JOB_CHECK_RUN_ID": str(90 + index)}
        workflow.write_case(case, str(index), **more)
    report = workflow.report(TOOL="pytest", JOB_RESULT="success")
    assert_that(report).contains("The shards do not fit together", "different tools")
    assert_that(report).does_not_contain("/job/9")


BATS = run.samples.RUNNERS / "bats"


def _shards(root: Path, *cases: str) -> run.Workflow:
    """Write the records of shell shards, each with its coverage file."""
    workflow = run.Workflow(root, SHARD_TOTAL=str(len(cases)), TOOL="bats")
    for index, case in enumerate(cases, 1):
        job, more = str(index), {"SHARD_INDEX": str(index), "TESTS_ROOT": "/work"}
        if case == "empty":
            (root / "empty.tap").write_text("1..0\n")
            more |= {"TESTS_FORMAT": "tap", "TESTS_FILES": "empty.tap"}
            more |= {"COVERAGE": "true", "COVERAGE_FILES": "none/cov.xml"}
            workflow.write(job, EXIT_CODE="0", COVERAGE_TOOL="kcov", **more)
        else:
            workflow.write_case(BATS / case, job, **more)
    return workflow


def test_the_files_that_come_with_the_records_are_merged(tmp_path: Path) -> None:
    """Two shards that ran the same lines cover them once; an empty one is no gap."""
    workflow = _shards(tmp_path, "passed", "passed", "empty")
    kept = sorted(tmp_path.glob("records/*/coverage/*"))
    assert_that([path.name for path in kept]).is_equal_to(["1-cobertura.xml"] * 2)
    for path in kept:
        assert_that(path.read_text("utf-8")).does_not_contain("/work")
    more = {"COVERAGE": "true", "COVERAGE_THRESHOLD": "57.15"}
    report = workflow.report(JOB_RESULT="failure", **more)
    assert_that(report).contains("**57.14%**", "4 / 7", "missed (57.15%)", "kcov")
    assert_that(report).does_not_contain("incomplete")


def test_a_run_that_was_stopped_is_not_complete(tmp_path: Path) -> None:
    """Neither its counts nor its coverage are taken for the whole."""
    workflow = run.Workflow(tmp_path)
    limits = {"COVERAGE_THRESHOLD": "50", "INTERRUPTED": "true"}
    record = workflow.write_case(BATS / "passed", **limits)
    assert_that(str(record.tests.state)).is_equal_to("partial")
    assert_that(str(record.coverage.state)).is_equal_to("missing")
    assert_that(workflow.outputs()["passed"]).is_equal_to("false")
    report = workflow.report(JOB_RESULT="failure")
    assert_that(report).contains(
        "results are incomplete", "was stopped before it ended"
    )
    assert_that(report).does_not_contain("57.14%")


def test_a_matrix_over_several_keys(tmp_path: Path) -> None:
    """Only the keys that differ are in a name; a record says its place by values."""
    matrix = json.dumps(
        {"suite": ["smoke"], "browser": ["a", "b"], "shard": ["1", "2"]}
    )
    names = {"MATRIX_KEY": "suite, browser, shard", "MATRIX_JSON": matrix}
    workflow = run.Workflow(tmp_path, **names)
    record = workflow.write_case(PYTEST / "passed", MATRIX_VALUE="smoke, b, 2")
    assert_that(record.leg.leg_id).is_equal_to("b / shard 2")
    assert_that(record.leg.members).is_length(4)
    assert_that(workflow.report()).contains("No test report in 3 of 4 jobs")
    given = {"MATRIX_VALUE": "smoke, c, 2", "RESULTS_V2_OUTPUT": "r.json"}
    assert_that(workflow.run("write", **READ, **given)).is_equal_to(2)


def test_shards_have_the_names_of_the_matrix(tmp_path: Path) -> None:
    """Some tools count from 0, others from 1."""
    names = {
        "MATRIX_KEY": "shard",
        "MATRIX_JSON": '{"shard": [0, 1]}',
        "SHARDS": "true",
    }
    workflow = run.Workflow(tmp_path, **names)
    workflow.write_case(BATS / "failed", "zero", MATRIX_VALUE="0")
    report = workflow.report(JOB_RESULT="failure")
    assert_that(report).contains("1 did not report", "1 test failed")


def test_a_coverage_file_that_did_not_arrive_is_named(tmp_path: Path) -> None:
    """The other shards alone would give a wrong figure, so there is none."""
    workflow = _shards(tmp_path, "passed", "passed")
    shutil.rmtree(tmp_path / "records" / "2" / "coverage")
    report = workflow.report(COVERAGE="true", COVERAGE_THRESHOLD="50")
    assert_that(report).contains("shard 2: 1-cobertura.xml did not arrive")
    assert_that(report).contains("line coverage was not measured (threshold 50%)")
    assert_that(report).does_not_contain("57.14%")


def test_only_empty_shards_have_nothing_to_measure(tmp_path: Path) -> None:
    """The caller's choice for that counts for all of them together."""
    workflow = _shards(tmp_path, "empty", "empty")
    more = {"COVERAGE_ON_EMPTY": "not-applicable", "COVERAGE_THRESHOLD": "80"}
    report = workflow.report(JOB_RESULT="success", COVERAGE="true", **more)
    assert_that(report).contains("No tests were found", "was skipped, as configured")


def test_outputs_name_files_outside_the_workspace_in_full(tmp_path: Path) -> None:
    """A later step finds them, and folders that are missing are made."""
    (tmp_path / "work").mkdir()
    workflow = run.Workflow(tmp_path / "work")
    record, summary = tmp_path / "temp" / "r.json", tmp_path / "new" / "summary.md"
    more = {"RESULTS_V2_OUTPUT": str(record), "GITHUB_STEP_SUMMARY": str(summary)}
    version = {"TOOL_VERSION": "1" * 999, "RUNTIME": "x", "RUNTIME_VERSION": "2" * 999}
    assert_that(workflow.run("write", **READ, **more, **version)).is_equal_to(0)
    assert_that(workflow.outputs()["results-json"]).is_equal_to(str(record))
    assert_that(summary.is_file() and record.is_file()).is_true()
    comment = str(tmp_path / "temp" / "comment.md")
    workflow.report(COMMENT_OUTPUT=comment)
    assert_that(workflow.outputs()["comment-file"]).is_equal_to(comment)


def test_two_results_for_one_job(tmp_path: Path) -> None:
    """Neither is chosen, and the report names both artifacts."""
    workflow = run.Workflow(tmp_path)
    workflow.write_case(PYTEST / "failed", "one")
    workflow.write_case(PYTEST / "passed", "two")
    said = "two results for the job 'sample', in one and two"
    assert_that(workflow.report()).contains(said)


@pytest.mark.parametrize("result", ["skipped", "cancelled"])
def test_a_job_that_never_ran(workflow: run.Workflow, result: str) -> None:
    """Without a record GitHub's word is the result."""
    assert_that(workflow.report(JOB_RESULT=result)).contains(f"The job was {result}")


def test_each_job_can_have_its_own_result(tmp_path: Path) -> None:
    """Where the workflow knows how each job ended, the row says it."""
    workflow = run.Workflow(tmp_path, **TWO)
    workflow.write_case(PYTEST / "passed", MATRIX_VALUE="a")
    ended = json.dumps({"a": "success", "b": "cancelled"})
    assert_that(workflow.report(JOB_RESULT=ended)).contains("⚠️ Cancelled")
    unknown = workflow.run("report", JOB_RESULT='{"c": "success"}')
    assert_that(unknown).is_equal_to(2)


@pytest.mark.parametrize("python", report_build.pythons())
def test_the_tooling_alone_is_enough(tmp_path: Path, python: str) -> None:
    """A copy of scripts/ci under another name runs isolated, from any folder."""
    ignored = shutil.ignore_patterns("__pycache__")
    shutil.copytree(run.ACTIONS.parent, tmp_path / "vendored/ci", ignore=ignored)
    workflow = run.Workflow(tmp_path)
    shutil.copy(PYTEST / "passed" / "pytest-report.json", tmp_path / "report.json")
    script = tmp_path / "vendored/ci/actions/results_report.py"
    env = workflow.env | READ | {"RESULTS_V2_OUTPUT": "records/x/results.v2.json"}
    for name in ("write", "report"):
        done = subprocess.run(
            [python, "-I", str(script), name],
            env=env,
            cwd="/",
            capture_output=True,
            text=True,
            check=False,
        )
        assert_that((done.returncode, done.stderr)).is_equal_to((0, ""))
        assert_that(done.stdout).does_not_contain(str(tmp_path))
    assert_that((tmp_path / "comment.md").read_text("utf-8")).contains(
        "All tests passed"
    )
