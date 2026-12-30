# SPDX-License-Identifier: MIT
"""The table of facts: what can be true of a job, how strong it is, its words (#2123).

Every row that fits a job is said, and nothing else. The first one leads, the
others stand beside it. Among several jobs each row is counted over all of them.
So no row needs to know another one, and a new row is all a new fact needs. The
table in docs/contract/results-v2-rules.md is generated from ``ROWS``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .case import Case, Fact, Job
from .declare import CoverageState, FlakyTests, TestsState, Verdict, Word

__all__ = ["GOOD", "ROWS", "STRENGTH", "Among", "Box", "Case", "Fact", "Job", "Row"]


class Box(Word):
    """The kind of box around the headline, the strongest first."""

    FAILED = "failed"
    ATTENTION = "attention"
    PASSED = "passed"
    NOTE = "note"


STRENGTH = tuple(Box)


@dataclass(frozen=True)
class Among:
    """The words of a fact in a report about several jobs.

    ``box`` stands in the box with the number of jobs, ``brief`` in the row of a job.
    ``whole`` tells whether the row and the other tables say all of the fact; if not,
    the details have the full sentence.
    """

    box: str
    brief: str = ""
    whole: Callable[[Case], bool] = lambda _: True


@dataclass(frozen=True)
class Row:
    """One fact.

    ``headline`` are its words when it leads, ``beside`` when another one does, and
    ``among`` those for several jobs, where ``{where}`` is their number. A row
    without a state never leads and changes no box; one without words for a place
    is not said there. Rows with the same words for several jobs are one fact.
    """

    state: str
    when: str
    box: Box | None
    headline: str
    beside: str
    among: Among
    fits: Callable[[Case], bool]


def _part(_case: Case) -> bool:
    """Tell that the short words leave something out."""
    return False


FAILURES = (
    Row(
        "failed",
        "a test failed or an error happened outside a test",
        Box.FAILED,
        "{failures}",
        "",
        Among("Failed", "{broken}"),
        lambda c: c.bad,
    ),
    Row(
        "flaky-blocks",
        "a test passed only on a retry and the caller chose `flaky-tests: fail`",
        Box.FAILED,
        "{retried} passed only on a retry, which counts as a failure here",
        "{retried} passed on a retry, which counts as a failure here",
        Among("Blocked by flaky tests", "Flaky tests block", _part),
        lambda c: c.blocked,
    ),
    Row(
        "below-threshold",
        "a threshold was missed, or its metric was not measured in a finished run; "
        "in a stopped job only one missed on complete results",
        Box.FAILED,
        "{tests}{limits}",
        "{limits}",
        Among(
            "Coverage threshold not met",
            "{low}",
            lambda c: Verdict.NOT_MEASURED not in c.verdicts,
        ),
        lambda c: c.below,
    ),
    Row(
        "job-failed",
        "a step or the tool failed in a job that was not stopped, and no failed test "
        "explains it; or GitHub shows the job as failed and nothing explains it",
        Box.FAILED,
        "{tests}{cause}",
        "{cause}",
        Among("Failed outside the tests", "Failed outside the tests", _part),
        lambda c: c.outside or (c.job is Job.FAILURE and c.unexplained),
    ),
)
GAPS = (
    Row(
        "cancelled",
        "the job was cancelled",
        Box.ATTENTION,
        "The job was cancelled before it finished",
        "GitHub shows the job as cancelled",
        Among("Cancelled", "Cancelled"),
        lambda c: c.job is Job.CANCELLED,
    ),
    Row(
        "timed-out",
        "the job ran out of time (REST list of jobs only)",
        Box.ATTENTION,
        "The job ran out of time",
        "GitHub shows the job as timed out",
        Among("Ran out of time", "Timed out"),
        lambda c: c.job is Job.TIMED_OUT,
    ),
    Row(
        "unreadable",
        "the test report could not be read",
        Box.ATTENTION,
        "The test report could not be read",
        "the test report could not be read",
        Among("Unreadable test report", "Report unreadable"),
        lambda c: c.tests is TestsState.UNREADABLE,
    ),
    Row(
        "not-finished",
        "there is no test report, because a step before the tests failed",
        Box.ATTENTION,
        "The run did not finish",
        "the run did not finish",
        Among("Did not finish", "Did not finish"),
        lambda c: c.unfinished,
    ),
    Row(
        "no-report",
        "there is no test report, and no step before the tests failed",
        Box.ATTENTION,
        "There is no test report",
        "there is no test report",
        Among("No test report", "No report"),
        lambda c: c.tests is TestsState.MISSING
        and not c.unfinished
        and (c.record is not None or c.job in (None, Job.SUCCESS, Job.FAILURE)),
    ),
    Row(
        "incomplete",
        "only a part of the results arrived",
        Box.ATTENTION,
        "The results are incomplete",
        "the results are incomplete",
        Among("Incomplete results", "Results incomplete"),
        lambda c: c.tests is TestsState.PARTIAL,
    ),
    Row(
        "coverage-unreadable",
        "the coverage report could not be read",
        Box.ATTENTION,
        "{tests}the coverage report could not be read",
        "the coverage report could not be read",
        Among("Unreadable coverage report", "Coverage unreadable"),
        lambda c: c.coverage is CoverageState.UNREADABLE,
    ),
    Row(
        "coverage-missing",
        "a finished run was asked for coverage and has none",
        Box.ATTENTION,
        "{tests}there is no coverage report",
        "there is no coverage report",
        Among("No coverage report", "No coverage report"),
        lambda c: c.coverage is CoverageState.MISSING and not c.unfinished,
    ),
    Row(
        "no-tests",
        "the tool found no tests",
        Box.ATTENTION,
        "No tests were found",
        "no tests were found",
        Among("No tests found", "No tests found"),
        lambda c: c.tests is TestsState.NONE_FOUND and not c.bad,
    ),
    Row(
        "none-passed",
        "no test failed and none passed: all skipped or failed as expected",
        Box.ATTENTION,
        "No test passed: {tally}",
        "no test passed: {tally}",
        Among("No test passed", "No test passed", _part),
        lambda c: c.none_passed,
    ),
    Row(
        "nothing-to-measure",
        "a job without tests had no code to measure",
        Box.ATTENTION,
        "There was no code to measure",
        "there was no code to measure",
        Among("No code to measure", "No code to measure"),
        lambda c: c.coverage is CoverageState.NOTHING_TO_MEASURE
        and c.tests is TestsState.NOT_A_TEST_JOB,
    ),
)
# Without a failure and without a gap, one of these leads.
FINE = (
    Row(
        "untold",
        "the tests ran, and the workflow names no report of theirs",
        Box.NOTE,
        "{untold}",
        "the tests left no report to count",
        Among("No report of single tests", "No single results"),
        lambda c: c.tests is TestsState.UNTOLD,
    ),
    Row(
        "skipped",
        "the job was skipped",
        Box.NOTE,
        "The job was skipped",
        "GitHub shows the job as skipped",
        Among("Skipped", "Skipped"),
        lambda c: c.job is Job.SKIPPED,
    ),
    Row(
        "passed",
        "tests passed and none failed",
        Box.PASSED,
        "{passed}",
        "{well}",
        Among("Tests passed", "{done}"),
        lambda c: c.tests is TestsState.COUNTED and c.passed and not c.bad,
    ),
    Row(
        "threshold-met",
        "a job without tests met every coverage threshold",
        Box.PASSED,
        "Coverage threshold met",
        "coverage threshold met",
        Among("Coverage threshold met", "Coverage threshold met"),
        lambda c: c.tests is TestsState.NOT_A_TEST_JOB and c.verdicts == {Verdict.MET},
    ),
    Row(
        "coverage-only",
        "a job without tests measured coverage, and no threshold is set",
        Box.NOTE,
        "Coverage measured; this job runs no tests",
        "coverage measured; this job runs no tests",
        Among("Coverage measured", "Coverage measured"),
        lambda c: c.tests is TestsState.NOT_A_TEST_JOB
        and c.coverage is CoverageState.MEASURED
        and not c.verdicts,
    ),
)

# These say that all is well, so beside a failure or a gap they are left out.
GOOD = FINE[2:]


def _note(when: str, beside: str, among: Among, fits: Callable[[Case], bool]) -> Row:
    """Return a fact that never leads and changes no box."""
    return Row("", when, None, "", beside, among, fits)


NOTES = (
    _note(
        "a threshold is not met in a stopped job without complete results",
        "{limits}",
        Among(
            "Coverage threshold not met",
            "{low}",
            lambda c: Verdict.NOT_MEASURED not in c.verdicts,
        ),
        lambda c: c.unmet and not c.below,
    ),
    _note(
        "the run broke off before the tests",
        "no test ran",
        Among("", "", _part),
        lambda c: c.unfinished,
    ),
    _note(
        "a step or the tool failed, and the job was stopped or has no readable report",
        "{cause}",
        Among("", "", _part),
        lambda c: c.broke and not c.outside,
    ),
    _note(
        "a test passed on a retry, and the caller chose nothing",
        "{retried} passed on a retry",
        Among("tests passed on a retry", "{again} on a retry"),
        lambda c: bool(c.counts.flaky) and c.choice is None,
    ),
    _note(
        "a test passed on a retry and the caller chose `flaky-tests: pass`",
        "{retried} passed on a retry, which does not count as a failure here{own}",
        Among(
            "tests passed on a retry {where}, which does not count as a failure here",
            "{again} on a retry",
        ),
        lambda c: bool(c.counts.flaky) and c.choice is FlakyTests.ALLOW,
    ),
    _note(
        "the caller chose `flaky-tests: fail` and the tool reports no retries",
        "{tool} does not report retries, so flaky tests cannot be detected here",
        Among("flaky tests cannot be detected", "", _part),
        lambda c: c.undetected,
    ),
    _note(
        "the tool's file is known to leave out skipped tests, retries or errors",
        "{tool} does not say {unsaid}",
        Among("the tool leaves out some results", "", _part),
        lambda c: bool(c.unsaid),
    ),
    _note(
        "tests failed as expected beside others",
        "{expected}",
        Among("", "{expected}"),
        lambda c: bool(c.counts.expected_failures) and not c.none_passed,
    ),
    _note(
        "a test expected to fail passed",
        "{surprising} expected to fail passed",
        Among("tests expected to fail passed", "{surprise} passed unexpectedly"),
        lambda c: bool(c.counts.unexpected_passes),
    ),
    _note(
        "a test has another outcome, such as interrupted",
        "{other} with another outcome",
        Among("tests with another outcome", "{other} with another outcome"),
        lambda c: bool(c.counts.other),
    ),
    _note(
        "every coverage threshold of a job with tests is met",
        "coverage threshold met",
        Among(""),
        lambda c: c.verdicts == {Verdict.MET}
        and c.tests is not TestsState.NOT_A_TEST_JOB,
    ),
    _note(
        "a job with tests had no code to measure",
        "there was no code to measure",
        Among("No code to measure", "No code to measure"),
        lambda c: c.coverage is CoverageState.NOTHING_TO_MEASURE
        and c.tests is not TestsState.NOT_A_TEST_JOB,
    ),
    _note(
        "nothing was measured and the caller chose to skip the threshold then",
        "the coverage threshold was skipped, as configured",
        Among("coverage threshold skipped, as configured,", "", _part),
        lambda c: Verdict.SKIPPED in c.verdicts,
    ),
)
ROWS = (*FAILURES, *GAPS, *FINE, *NOTES)
