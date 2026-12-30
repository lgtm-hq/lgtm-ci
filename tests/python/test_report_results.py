# SPDX-License-Identifier: MIT
"""The result of a run: every combination of facts has one true sentence (#2123)."""

from __future__ import annotations

from dataclasses import replace
from itertools import product
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import declare, measured, model, results
from report.results import Box, Fact, Job

HALF: dict[str, Any] = {"lines": measured.Metric(covered=1, total=2)}
EMPTY: dict[str, Any] = {
    "lines": measured.Metric(covered=0, total=0),
    "branches": HALF["lines"],
}
ERROR = model.Errors(tests=(model.Test(id="a.py"),), omitted=0, counted=0)
TESTS: dict[str, Any] = {
    "passed": sample.counted(3, 0, 1),
    "flaky": sample.counted(2, flaky=1),
    "mixed": sample.counted(2, other=1, unexpected_passes=1),
    "failed": sample.counted(3, 2),
    "error": replace(sample.without_counts("none-found", None), errors=ERROR),
    "all-skipped": sample.counted(skipped=3),
    "other-only": sample.counted(other=1),
    "none-found": sample.without_counts("none-found", None),
    "not-a-test-job": sample.without_counts("not-a-test-job", None),
    "partial": sample.without_counts("partial"),
    "partial-failed": replace(
        sample.counted(3, 2), state=declare.TestsState.PARTIAL, reason="why"
    ),
    "missing": sample.without_counts("missing"),
    "unreadable": sample.without_counts("unreadable"),
}
COVERAGE: dict[str, Any] = {
    "off": sample.NO_COVERAGE,
    "measured": sample.coverage(**HALF),
    "met": sample.coverage("50", **HALF),
    "missed": sample.coverage("50.001", **HALF),
    "unjudged": sample.coverage("50", **EMPTY),
    "unreadable": measured.Coverage(
        state=declare.CoverageState.UNREADABLE, reason="no number"
    ),
    "nothing": measured.Coverage(state=declare.CoverageState.NOTHING_TO_MEASURE),
}
JOBS = (None, *Job)


def decided(tests: str, coverage: str = "off", job: Job | None = None) -> Any:
    """Return the result of one job."""
    document = sample.document(TESTS[tests], coverage=COVERAGE[coverage])
    return results.decide([Fact(document=document, job=job)])


@pytest.mark.parametrize("tests", TESTS)
def test_every_combination_has_a_true_sentence(tests: str) -> None:
    """No state is without words, and green needs a reason to be green."""
    for coverage, job in product(COVERAGE, JOBS):
        result = decided(tests, coverage, job)
        case = f"{tests}, {coverage}, {job}: {result}"
        assert_that(result.headline).described_as(case).is_not_empty()
        for wrong in ("{", "None", "n/a", "  ", "· ·"):
            assert_that(result.headline).described_as(case).does_not_contain(wrong)
        failed = tests in ("failed", "error", "partial-failed")
        if failed:
            assert_that(result.box).described_as(case).is_in(Box.FAILED, Box.ATTENTION)
            words = "1 error outside a test" if tests == "error" else "2 tests failed"
            assert_that(result.headline).described_as(case).contains(words)
        if result.box is Box.PASSED:
            assert_that(job in (None, Job.SUCCESS)).described_as(case).is_true()
            assert_that(coverage).described_as(case).is_not_in("missed", "unjudged")
            assert_that(coverage).described_as(case).is_not_equal_to("unreadable")
            green = tests in ("passed", "flaky", "mixed") or coverage == "met"
            assert_that(green).described_as(case).is_true()
        if job is Job.SUCCESS:
            assert_that(result.box).described_as(case).is_not_equal_to(Box.FAILED)
        if job is Job.FAILURE:
            red = result.box in (Box.FAILED, Box.ATTENTION)
            assert_that(red).described_as(case).is_true()
        if tests == "flaky":
            assert_that(result.headline).contains("1 test passed on a retry")
        if coverage == "missed":
            assert_that(result.headline).contains("overage is below the threshold")


def test_every_row_of_the_table_is_reached() -> None:
    """No row is hidden behind an earlier one."""
    reached = {
        decided(tests, coverage, job).state
        for tests, coverage, job in product(TESTS, COVERAGE, JOBS)
    }
    assert_that(reached).is_equal_to({row.state for row in results.ROWS})


@pytest.mark.parametrize(
    ("facts", "state", "box", "headline"),
    [
        (("passed",), "passed", "passed", "All tests passed"),
        (
            ("flaky", "met", Job.SUCCESS),
            "passed",
            "passed",
            "All tests passed · 1 test passed on a retry · coverage threshold met",
        ),
        (
            ("failed", "met", Job.FAILURE),
            "failed",
            "failed",
            "2 tests failed · coverage threshold met",
        ),
        (
            ("failed", "off", Job.SUCCESS),
            "failed-job-passed",
            "attention",
            "2 tests failed, but the job passed",
        ),
        (
            ("passed", "missed", Job.FAILURE),
            "below-threshold",
            "failed",
            "All tests passed, but coverage is below the threshold",
        ),
        (
            ("not-a-test-job", "unjudged"),
            "below-threshold",
            "failed",
            "A metric with a threshold was not measured",
        ),
        (
            ("not-a-test-job", "measured"),
            "coverage-only",
            "note",
            "Coverage measured; this job runs no tests",
        ),
        (
            ("mixed",),
            "passed",
            "passed",
            "All tests passed · 1 passed unexpectedly · 1 with another outcome",
        ),
        (
            ("all-skipped",),
            "none-passed",
            "attention",
            "No test passed: 3 skipped",
        ),
        (
            ("partial-failed", "off", Job.TIMED_OUT),
            "failed",
            "failed",
            "2 tests failed · the results are incomplete · the job ran out of time",
        ),
        (
            ("passed", "off", Job.FAILURE),
            "job-failed",
            "failed",
            "All tests passed, but the job failed",
        ),
    ],
)
def test_the_words_of_common_results(
    facts: tuple[Any, ...], state: str, box: str, headline: str
) -> None:
    """The sentences readers see most."""
    result = decided(*facts)
    assert_that((result.state, result.box, result.headline)).is_equal_to(
        (state, box, headline)
    )


def test_a_job_without_a_document_still_has_a_result() -> None:
    """A crash, a missing report and a skip are three different things."""
    states = {job: results.decide([Fact()], overall=job).state for job in (None, *Job)}
    assert_that(states).is_equal_to(
        {
            None: "no-report",
            Job.SUCCESS: "no-report",
            Job.FAILURE: "not-finished",
            Job.CANCELLED: "cancelled",
            Job.SKIPPED: "skipped",
            Job.TIMED_OUT: "timed-out",
        }
    )


def test_the_step_that_stopped_the_job_is_named() -> None:
    """The reader learns where to look."""
    document = sample.document(
        sample.without_counts("missing"),
        failed_step=model.FailedStep(name="Install", exit_code=1),
    )
    result = results.decide([Fact(document=document)])
    assert_that(result.headline).is_equal_to(
        "The run did not finish · stopped at step “Install”, exit code 1"
    )


def test_an_exit_code_alone_makes_a_run_red() -> None:
    """Inside the job its result is not known yet, but the tool's is."""
    document = sample.document(sample.counted(3), exit_code=1)
    result = results.decide([Fact(document=document)])
    assert_that(result.state).is_equal_to("job-failed")


def several(*names: str, overall: Job | None = None) -> Any:
    """Return the result of several jobs; "-" is one that did not report."""
    facts = [
        Fact(document=None if name == "-" else sample.document(TESTS[name]))
        for name in names
    ]
    return results.decide(facts, overall=overall)


@pytest.mark.parametrize(
    ("names", "overall", "box", "headline"),
    [
        (("passed", "passed"), None, "passed", "All tests passed in all 2 jobs"),
        (("failed", "failed"), None, "failed", "Failed in all 2 jobs"),
        (
            ("passed", "failed", "-"),
            Job.FAILURE,
            "failed",
            "Failed in 1 of 3 jobs · No test report in 1 of 3 jobs",
        ),
        (("passed", "-"), None, "attention", "No test report in 1 of 2 jobs"),
        (
            ("passed", "flaky"),
            Job.SUCCESS,
            "passed",
            "All tests passed in all 2 jobs · tests passed on a retry in 1 job",
        ),
        (
            ("passed", "passed"),
            Job.FAILURE,
            "failed",
            "All tests passed in all 2 jobs"
            " · Failed outside the tests: at least one job",
        ),
        (
            ("mixed", "passed"),
            None,
            "passed",
            "All tests passed in all 2 jobs · tests passed unexpectedly in 1 job",
        ),
        (
            ("passed", "passed"),
            Job.CANCELLED,
            "attention",
            "All tests passed in all 2 jobs · Cancelled: at least one job",
        ),
    ],
)
def test_the_words_of_several_jobs(
    names: tuple[str, ...], overall: Job | None, box: str, headline: str
) -> None:
    """The strongest box wins and no result is left out."""
    result = several(*names, overall=overall)
    assert_that((result.box, result.headline)).is_equal_to((box, headline))


def test_several_jobs_are_green_only_when_each_one_may_be() -> None:
    """One job that is not green keeps the whole run from being green."""
    for names in product(TESTS, repeat=2):
        boxes = {several(name).box for name in names}
        green = several(*names).box is Box.PASSED
        assert_that(green).described_as(str(names)).is_equal_to(
            Box.PASSED in boxes and boxes <= {Box.PASSED, Box.NOTE}
        )


def test_no_facts_are_an_error() -> None:
    """Nothing to report is a mistake of the caller, not a green run."""
    with pytest.raises(ValueError, match="one fact per expected job"):
        results.decide([])
