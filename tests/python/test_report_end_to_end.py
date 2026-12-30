# SPDX-License-Identifier: MIT
"""Every real run through ``write`` and ``report``, beside its truth (#2123).

The truth is ``expected.json``, written by hand from the tool's own output. The
report is read as Markdown, so nothing between a file and the comment is trusted.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import report_rules
import report_run as run
from assertpy import assert_that

CASES = [case for tool in run.ROUTES for case in run.states(tool)]
IDS = [f"{case.parent.name}/{case.name}" for case in CASES]
#: The heading of each count, without its icon.
COUNTS = {
    "passed": "Passed",
    "failed": "Failed",
    "skipped": "Skipped",
    "flaky": "Passed on a retry",
    "expected_failures": "Expected failures",
    "unexpected_passes": "Unexpected passes",
    "outside": "Errors outside a test",
}


def _wanted(case: Path) -> dict[str, int]:
    """Return the counts of a run in the terms of the report."""
    truth = run.truth(case)
    counts = dict(truth["tests"] or {})
    counts["skipped"] = counts.get("skipped", 0) + counts.pop("todo", 0)
    outside = len(truth.get("outside", [])) or counts.pop("errors", 0)
    if case.parent.name == "junit-maven" and outside:
        # Surefire's errors are exceptions in a test: failed tests everywhere here.
        counts["failed"] = counts.get("failed", 0) + outside
        outside = 0
    counts["outside"] = outside
    files = sorted(case.glob(run.ROUTES[case.parent.name].tests))
    for path in files:
        # What the tool's file does not say is listed with the reader's tests.
        name = path.relative_to(run.samples.RUNNERS).as_posix()
        if name.startswith("nextest/"):
            counts |= run.samples.DIFFERENCES.get(name, ({}, ""))[0]
    return {name: counts[name] for name in COUNTS if counts.get(name)}


def _cells(report: str, heading: str) -> list[dict[str, str]]:
    """Return the rows of the first table that has a heading."""
    for head, rows in report_rules.tables(report):
        names = [re.sub(r"^\W+ ", "", name) for name in head]
        if heading in names:
            return [dict(zip(names, row, strict=True)) for row in rows]
    return []


def _shown(cells: dict[str, str]) -> dict[str, int]:
    """Return the counts a row shows; a 0 is no news."""
    known = {name: cells.get(label, "").strip("*") for name, label in COUNTS.items()}
    return {
        name: int(text.removeprefix("at least "))
        for name, text in known.items()
        if text.strip("0")
    }


def _coverage(report: str) -> dict[str, list[int]]:
    """Return covered and total of every metric in a report."""
    return {
        row["Metric"]
        .strip("*")
        .lower()
        .replace(" ", "_"): [int(number) for number in row["Covered"].split(" / ")]
        for row in _cells(report, "Metric")
    }


def _wrong_coverage(case: Path, report: str) -> list[str]:
    """Return every metric that is not the one of the run."""
    truth, shown = run.truth(case).get("coverage", {}), _coverage(report)
    if truth and not shown:
        return [f"shown {shown}, the run {truth}"]
    return [
        f"{name}: {value}, the run {truth.get(name)}"
        for name, value in shown.items()
        if truth.get(name) != value
    ]


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_a_run_alone_is_reported_as_it_was(case: Path, tmp_path: Path) -> None:
    """Counts, names, coverage, commit and link are those of the run."""
    workflow, truth = run.Workflow(tmp_path), run.truth(case)
    record = workflow.write_case(case, JOB_CHECK_RUN_ID="99")
    # Maven ends well without tests and writes no file; then nobody knows.
    written = any(case.glob(run.ROUTES[case.parent.name].tests))
    green = written and not truth["exit_code"]
    assert_that(workflow.outputs()["passed"]).is_equal_to(str(green).lower())
    result = "success" if green else "failure"
    report = workflow.report(TOOL=case.parent.name, JOB_RESULT=result)
    assert_that(report_rules.faults(report)).is_empty()
    assert_that(report_rules.strange_numbers(report, [record], 1)).is_empty()
    rows = _cells(report, "Passed")
    assert_that(_shown(rows[0]) if rows else {}).is_equal_to(_wanted(case))
    assert_that(_wrong_coverage(case, report)).is_empty()
    for kind in ("failed", "flaky", "errors", "outside"):
        for test in truth.get(kind, []):
            title = re.split("::| ", test["id"])[-1].rpartition(".")[2]
            assert_that(report.replace("\\", "")).contains(title)
    assert_that(report).contains(f"/commit/{run.HEAD}", f"{run.RUN}/job/99")
    assert_that(report).does_not_contain(str(tmp_path))


@pytest.mark.parametrize("tool", run.ROUTES)
def test_the_runs_of_a_tool_as_a_matrix(tool: str, tmp_path: Path) -> None:
    """Each job has a row with its own numbers, and nothing is added up."""
    cases = run.states(tool)
    names = run.matrix([case.name for case in cases])
    workflow = run.Workflow(tmp_path, **names)
    for case in cases:
        workflow.write_case(case, case.name, MATRIX_VALUE=case.name)
    report = workflow.report(TOOL=tool, JOB_RESULT="failure")
    assert_that(report_rules.faults(report)).is_empty()
    rows = {row["Job"].strip("*"): row for row in _cells(report, "Result")}
    assert_that(rows).is_length(len(cases))
    for case in cases:
        columns = {COUNTS[name] for name in ("passed", "failed", "skipped")}
        wanted = {k: v for k, v in _wanted(case).items() if COUNTS[k] in columns}
        shown = {k: v for k, v in _shown(rows[case.name]).items() if k in wanted}
        assert_that(shown).described_as(case.name).is_equal_to(wanted)


@pytest.mark.parametrize("tool", run.ROUTES)
def test_the_runs_of_a_tool_as_shards(tool: str, tmp_path: Path) -> None:
    """The counts of all shards are added; a shard without results is named."""
    cases = run.states(tool)
    workflow = run.Workflow(tmp_path, SHARD_TOTAL=str(len(cases)))
    total: dict[str, int] = {}
    for index, case in enumerate(cases, 1):
        workflow.write_case(case, str(index), SHARD_INDEX=str(index), COVERAGE="false")
        for name, number in _wanted(case).items():
            total[name] = total.get(name, 0) + number
    report = workflow.report(TOOL=tool, JOB_RESULT="failure")
    assert_that(report_rules.faults(report)).is_empty()
    row = _cells(report, "Passed")[0]
    assert_that(_shown(row)).is_equal_to(total)
    lost = [i for i, case in enumerate(cases, 1) if run.truth(case)["tests"] is None]
    if lost and total.get("failed"):
        assert_that(row["Failed"].strip("*")).is_equal_to(f"at least {total['failed']}")
    for index in lost:
        assert_that(report).contains(f"{index}: There is no")


def test_the_coverage_of_shards_comes_from_their_files(tmp_path: Path) -> None:
    """Two shards that ran the same lines are not counted twice."""
    cases = [run.samples.RUNNERS / "pytest" / name for name in ("failed", "passed")]
    workflow = run.Workflow(tmp_path, SHARD_TOTAL="2", TESTS_ROOT="/work")
    for index, case in enumerate(cases, 1):
        workflow.write_case(case, str(index), SHARD_INDEX=str(index))
    more: dict[str, Any] = {
        "COVERAGE": "true",
        "COVERAGE_FILES": "files/*/coverage.json",
        "COVERAGE_THRESHOLD_LINES": "99",
    }
    report = workflow.report(TOOL="pytest", JOB_RESULT="failure", **more)
    assert_that(_coverage(report)["lines"][1]).is_equal_to(
        run.truth(cases[0])["coverage"]["lines"][1]
    )
    assert_that(report).contains("missed (99%)")


def test_bats_workflow_preserves_a_failed_title_with_todo(tmp_path: Path) -> None:
    """The same BATS format must reach the reader even without an exit code."""
    workflow = run.Workflow(tmp_path, TOOL="bats")
    (tmp_path / "results.tap").write_text("1..1\nnot ok 1 - verify # TODO\n")
    route = run.ROUTES["bats"]
    tests = workflow.write(TESTS_FORMAT=route.form, TESTS_FILES=route.tests).tests
    assert_that(workflow.outputs()["passed"]).is_equal_to("false")
    assert_that(tests.failed.tests[0].id).is_equal_to("- verify # TODO")
