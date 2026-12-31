# SPDX-License-Identifier: MIT
"""Reports for callers whose tests ran in no workflow of this library (#2123)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import report_run as run
from assertpy import assert_that

RUNNERS = run.samples.RUNNERS
OWN = {"REPORT_CALL": "", "TOOL": "", "RESULTS_DIR": ""}
JUNIT = OWN | {"JUNIT_DIR": "junit", "JUNIT_ARTIFACT": "reports-*"}
MIXED = {"TESTS_PASSED": "7", "TESTS_FAILED": "1", "TESTS_TOTAL": "10"}


@pytest.fixture(name="workflow")
def _workflow(tmp_path: Path) -> run.Workflow:
    """Return the job that posts the comment."""
    return run.Workflow(tmp_path)


def _artifact(workflow: run.Workflow, name: str, case: str) -> None:
    """Lay down the JUnit file of a real pytest run as a downloaded artifact."""
    folder = workflow.root / "junit" / name
    folder.mkdir(parents=True)
    shutil.copy(RUNNERS / "pytest" / case / "junit.xml", folder / "junit.xml")


def test_records_name_their_own_call(tmp_path: Path) -> None:
    """A caller that posts for a read-only job names the artifacts and no more."""
    workflow = run.Workflow(tmp_path)
    two = run.matrix(["a", "b"])
    workflow.write_case(RUNNERS / "pytest" / "passed", "a", MATRIX_VALUE="a", **two)
    own = OWN | {"RESULTS_DIR": "records", "JOB_RESULT": "failure"}
    report = workflow.report(**own)
    assert_that(report).contains("| **a** |", "| **b** | ⚠️ No report")
    assert_that(workflow.outputs()).contains_entry({"status": "error"})
    workflow.write_case(RUNNERS / "pytest" / "failed", "b", MATRIX_VALUE="b", **two)
    assert_that(workflow.report(**own)).contains("1 failed", "| **a** | ✅ Passed")
    assert_that(workflow.outputs()).contains_entry({"status": "failed"})


def test_records_of_two_calls_are_refused(tmp_path: Path) -> None:
    """A pattern that is too wide would mix the numbers of two calls."""
    workflow = run.Workflow(tmp_path)
    for name in ("unit", "slow"):
        workflow.write_case(RUNNERS / "pytest" / "passed", name, REPORT_CALL=name)
    code = workflow.run("report", **OWN | {"RESULTS_DIR": "records"})
    assert_that(code).is_equal_to(2)


@pytest.mark.parametrize("result", ["success", "failure", "unknown"])
def test_no_record_at_all(workflow: run.Workflow, result: str) -> None:
    """The report says so, and success of the job is no pass."""
    (workflow.root / "empty").mkdir()
    own = OWN | {"RESULTS_DIR": "empty", "JOB_RESULT": result}
    assert_that(workflow.report(**own)).contains("There is no test report")
    assert_that(workflow.outputs()).contains_entry(
        {"passed": "false"}, {"status": "error"}
    )


def test_each_junit_artifact_is_a_job(workflow: run.Workflow) -> None:
    """They keep a row each, and one that did not arrive is named."""
    _artifact(workflow, "reports-a", "passed")
    single = workflow.report(**JUNIT)
    assert_that(single).contains("All tests passed").does_not_contain("| Job |")
    _artifact(workflow, "reports-b", "failed")
    both = JUNIT | {"JOB_RESULT": "failure"}
    report = workflow.report(**both)
    assert_that(report).contains("| **reports-a** | ✅", "| **reports-b** | ❌")
    assert_that(workflow.outputs()["tests-failed"]).is_not_equal_to("0")
    report = workflow.report(**both, EXPECTED_COUNT="3")
    assert_that(report).contains("| **artifact 3** | ⚠️ No report")
    assert_that(workflow.outputs()).contains_entry({"status": "error"})
    assert_that(workflow.run("report", **both, EXPECTED_COUNT="1")).is_equal_to(2)


def test_no_junit_artifact_and_no_file_in_one(workflow: run.Workflow) -> None:
    """Both are a report that says what was looked for."""
    assert_that(workflow.report(**JUNIT)).contains("No artifact is called", "reports-")
    _artifact(workflow, "reports-a", "passed")
    report = workflow.report(**JUNIT, JUNIT_PATH="other/*.xml")
    assert_that(report).contains("There is no test report", "matches no file")


def test_junit_with_a_coverage_file(workflow: run.Workflow) -> None:
    """One job has both; beside several jobs the coverage has a row of its own."""
    shutil.copy(RUNNERS / "pytest" / "passed" / "coverage.json", workflow.root)
    own = JUNIT | {"COVERAGE_FILES": "coverage.json", "COVERAGE_THRESHOLD": "99"}
    _artifact(workflow, "reports-a", "passed")
    report = workflow.report(**own)
    assert_that(report).contains("coverage", "threshold of 99%", "All tests passed")
    assert_that(workflow.outputs()).contains_entry({"passed": "false"})
    _artifact(workflow, "reports-b", "passed")
    report = workflow.report(**own)
    assert_that(report).contains("| **coverage** |", "threshold")
    assert_that(workflow.outputs()).contains_entry({"passed": "false"})


def test_numbers_without_a_file(workflow: run.Workflow) -> None:
    """The counts are shown as given; what the total has beyond them is named."""
    report = workflow.report(**OWN, **MIXED, JOB_RESULT="failure")
    assert_that(report).contains("1 test failed", "| 7 | **1** |", "| 10 |")
    assert_that(workflow.outputs()).contains_entry(
        {"tests-passed": "7"}, {"tests-total": "10"}, {"status": "failed"}
    )
    zero = dict.fromkeys(MIXED, "0")
    assert_that(workflow.report(**OWN, **zero)).contains("No tests were found")
    wrong = MIXED | {"TESTS_TOTAL": "3"}
    assert_that(workflow.run("report", **OWN, **wrong)).is_equal_to(2)
    assert_that(workflow.run("report", **OWN, TESTS_PASSED="many")).is_equal_to(2)


@pytest.mark.parametrize("result", ["success", "failure"])
def test_no_numbers_at_all(workflow: run.Workflow, result: str) -> None:
    """Nothing given is not 0 tests, and the job's own result still counts."""
    report = workflow.report(**OWN, JOB_RESULT=result)
    assert_that(report).contains("left no report to count")
    assert_that(report).does_not_contain("| 0 |")
    passed = str(result == "success").lower()
    assert_that(workflow.outputs()).contains_entry({"passed": passed})


@pytest.mark.parametrize(("threshold", "passed"), [("85", "true"), ("90", "false")])
def test_a_percentage_without_a_file(
    workflow: run.Workflow, threshold: str, passed: str
) -> None:
    """It is judged as a figure of a file is, with and without counts."""
    covered = {"COVERAGE_PERCENT": "85.5", "COVERAGE_THRESHOLD": threshold}
    for more in ({}, {"TESTS_PASSED": "3"}):
        report = workflow.report(**OWN, **covered, **more, JOB_RESULT="success")
        assert_that(report).contains("85.5%", f"({threshold}%)")
        assert_that(workflow.outputs()).contains_entry(
            {"passed": passed}, {"coverage-percent": "85.5"}
        )


def test_the_record_of_all_shards_is_the_record_of_one_job(tmp_path: Path) -> None:
    """Whoever posts or checks the run reads that one alone."""
    workflow = run.Workflow(tmp_path)
    shards = {"SHARD_TOTAL": "2", "REPORT_CALL": "shell"}
    for index, case in enumerate(("passed", "failed"), 1):
        workflow.write_case(
            RUNNERS / "bats" / case,
            str(index),
            **shards,
            SHARD_INDEX=str(index),
        )
    whole = {"RESULTS_V2_OUTPUT": "whole/x/results.v2.json", "JOB_RESULT": "failure"}
    first = workflow.report(**shards, **whole, COVERAGE="true")
    outputs = workflow.outputs()
    assert_that(outputs["results-json"]).is_equal_to("whole/x/results.v2.json")
    record = json.loads((tmp_path / "whole/x/results.v2.json").read_text("utf-8"))
    assert_that(record["leg"]["group_name"]).is_equal_to("shell")
    for call in ({"REPORT_CALL": "shell"}, OWN):
        own = call | {"RESULTS_DIR": "whole", "JOB_RESULT": "failure"}
        assert_that(workflow.report(**own)).is_equal_to(first)
        assert_that(workflow.outputs()["tests-total"]).is_equal_to(
            outputs["tests-total"]
        )


@pytest.mark.parametrize("path", ["../*.xml", "/etc/*.xml", "a//b.xml", "./*.xml"])
def test_a_path_that_leads_out_of_the_artifact(
    workflow: run.Workflow, path: str
) -> None:
    """It is refused before any file is read."""
    _artifact(workflow, "reports-a", "passed")
    assert_that(workflow.run("report", **JUNIT, JUNIT_PATH=path)).is_equal_to(2)


def test_a_link_in_an_artifact_shows_no_file_of_the_runner(
    workflow: run.Workflow,
) -> None:
    """Only files that lie in the artifact are read."""
    _artifact(workflow, "reports-a", "failed")
    folder = workflow.root / "junit" / "reports-b"
    folder.mkdir()
    (folder / "junit.xml").symlink_to(RUNNERS / "pytest" / "passed" / "junit.xml")
    report = workflow.report(**JUNIT)
    assert_that(report).contains("| **reports-b** | ⚠️ No report")


def _require(workflow: run.Workflow, **env: str) -> int:
    """Judge every record in the folder as the required check does."""
    code: int = workflow.run("require", RESULTS_DIR="records", **env)
    return code


def test_the_required_check_judges_every_call(tmp_path: Path) -> None:
    """Records of several calls are fine; one red or lost job of any is not."""
    workflow = run.Workflow(tmp_path)
    assert_that(_require(workflow)).is_equal_to(1)
    passed, two = RUNNERS / "pytest" / "passed", run.matrix(["a", "b"])
    workflow.write_case(passed, "unit", REPORT_CALL="unit")
    workflow.write_case(RUNNERS / "go" / "no-tests", "slow", REPORT_CALL="slow")
    assert_that(_require(workflow)).is_equal_to(0)
    matrix = {"REPORT_CALL": "matrix", **two}
    workflow.write_case(passed, "a", MATRIX_VALUE="a", **matrix)
    assert_that(_require(workflow)).is_equal_to(1)  # the job b left no record
    workflow.write_case(passed, "b", MATRIX_VALUE="b", **matrix)
    assert_that(_require(workflow)).is_equal_to(0)
    workflow.write_case(RUNNERS / "pytest" / "failed", "red", REPORT_CALL="red")
    assert_that(_require(workflow)).is_equal_to(1)


def test_the_required_check_refuses_a_damaged_record(workflow: run.Workflow) -> None:
    """A file nobody can read is never a pass, also beside good ones."""
    workflow.write_case(RUNNERS / "pytest" / "passed")
    (workflow.root / "records" / "x").mkdir()
    (workflow.root / "records" / "x" / "results.v2.json").write_text("{}")
    assert_that(_require(workflow)).is_equal_to(1)


def test_a_web_page_of_a_run(workflow: run.Workflow) -> None:
    """It has the headline, a row for each job and no text of a test."""
    two = run.matrix(["a", "b"])
    for name, case in (("a", "passed"), ("b", "failed")):
        workflow.write_case(RUNNERS / "pytest" / case, name, MATRIX_VALUE=name, **two)
    given = {"OUTPUT_DIR": "site", "TITLE": "<Unit>", "JOB_RESULT": "failure"}
    code = workflow.run("page", **OWN | given | {"RESULTS_DIR": "records"})
    assert_that(code).is_equal_to(0)
    html = (workflow.root / "site" / "index.html").read_text("utf-8")
    assert_that(html).contains("&lt;Unit&gt;", "<td>a</td>", "Tests failed in 1 of 2")
    assert_that(html).does_not_contain("test_add_wrong")
    # The folder can be published, and a record names tests, files and messages.
    files = [file.name for file in (workflow.root / "site").iterdir()]
    assert_that(files).is_equal_to(["index.html"])
