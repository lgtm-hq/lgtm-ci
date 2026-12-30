# SPDX-License-Identifier: MIT
"""What the result of a run is: one table for every report (#2123).

``decide`` takes facts only and returns the state, the headline and the kind of
box. The first row of ``ROWS`` that fits a job is its result. The table in
docs/contract/results-v2-rules.md is generated from ``ROWS``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from . import figures
from .declare import CoverageState, TestsState
from .figures import Verdict, number
from .model import Counts, Document


class Job(StrEnum):
    """How a job ended, in GitHub's words."""

    SUCCESS = "success"
    FAILURE = "failure"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"
    TIMED_OUT = "timed_out"


class Box(StrEnum):
    """The kind of box around the headline, the strongest first."""

    FAILED = "failed"
    ATTENTION = "attention"
    PASSED = "passed"
    NOTE = "note"


@dataclass(frozen=True)
class Fact:
    """What is known about one job: how it ended and what it wrote, if known."""

    document: Document | None = None
    job: Job | None = None


@dataclass(frozen=True)
class Result:
    """The result of a run."""

    state: str
    headline: str
    box: Box


NOTHING = Counts(passed=0, failed=0, skipped=0)


class _Case:
    """The facts of one job in the terms of the table."""

    def __init__(self, fact: Fact) -> None:
        document = fact.document
        tests = document.tests if document else None
        coverage = document.coverage if document else None
        self.step = document.failed_step if document else None
        self.job = fact.job
        if self.job is None and document and (document.exit_code or self.step):
            self.job = Job.FAILURE
        self.tests = tests.state if tests else TestsState.MISSING
        self.counts = (tests.counts if tests else None) or NOTHING
        self.errors = tests.errors.number if tests and tests.errors else 0
        self.coverage = coverage.state if coverage else CoverageState.NOT_REQUESTED
        self.verdicts = {t.verdict for t in coverage.thresholds} if coverage else set()

    @property
    def failed(self) -> int:
        """Return how many tests failed."""
        return self.counts.failed

    @property
    def good(self) -> int:
        """Return how many tests ended well, on a retry or as declared included."""
        bad = self.counts.failed + self.counts.skipped + (self.counts.other or 0)
        return self.counts.total - bad

    @property
    def met(self) -> bool:
        """Tell whether there are thresholds and all are met."""
        return self.verdicts == {Verdict.MET}

    @property
    def bad(self) -> bool:
        """Tell whether a test failed or something broke outside the tests."""
        return bool(self.failed or self.errors)

    @property
    def below(self) -> bool:
        """Tell whether a threshold was missed or could not be judged."""
        return bool(self.verdicts - {Verdict.MET})

    def words(self) -> dict[str, str]:
        """Return the phrases the headlines are made of."""
        failures = []
        if self.failed:
            failures.append(f"{number(self.failed, 'test')} failed")
        if self.errors:
            failures.append(f"{number(self.errors, 'error')} outside a test")
        limits = []
        if Verdict.MISSED in self.verdicts:
            limits.append("coverage is below the threshold")
        if Verdict.NOT_MEASURED in self.verdicts:
            limits.append("a metric with a threshold was not measured")
        tests = ""
        if self.tests is TestsState.COUNTED:
            tests = "All tests passed, but " if self.good else "No test passed, and "
        elif self.tests is TestsState.NONE_FOUND:
            tests = "No tests were found, and "
        return {
            "failures": ", ".join(failures),
            "limits": " and ".join(limits),
            "tests": tests,
            "tally": figures.tally(self.counts),
        }

    def notes(self, row: Row) -> list[str]:
        """Return what must stand beside the headline so that nothing is hidden."""
        counts, notes = self.counts, []
        if self.bad and self.tests is TestsState.PARTIAL:
            notes.append("the results are incomplete")
        if self.bad and self.job in ENDED:
            notes.append(ENDED[self.job])
        if counts.flaky:
            notes.append(f"{number(counts.flaky, 'test')} passed on a retry")
        if counts.unexpected_passes:
            notes.append(f"{counts.unexpected_passes} passed unexpectedly")
        if counts.other and row.state != "none-passed":
            notes.append(f"{counts.other} with another outcome")
        if self.below and "{limits}" not in row.headline:
            notes.append(self.words()["limits"])
        if self.met and row.state != "threshold-met":
            notes.append("coverage threshold met")
        unreadable = self.coverage is CoverageState.UNREADABLE
        if unreadable and row.state != "coverage-unreadable":
            notes.append("the coverage report could not be read")
        if self.step:
            code = self.step.exit_code
            ending = "" if code is None else f", exit code {code}"
            notes.append(f"stopped at step “{self.step.name}”{ending}")
        return notes


ENDED = {
    Job.CANCELLED: "the job was cancelled",
    Job.TIMED_OUT: "the job ran out of time",
}


@dataclass(frozen=True)
class Row:
    """One row of the table; ``among`` is its headline among several jobs."""

    state: str
    when: str
    box: Box
    headline: str
    among: str
    fits: Callable[[_Case], bool]


ROWS = (
    Row(
        "failed-job-passed",
        "a test failed or an error happened outside a test, yet the job passed",
        Box.ATTENTION,
        "{failures}, but the job passed",
        "Tests failed but the job passed",
        lambda c: c.bad and c.job is Job.SUCCESS,
    ),
    Row(
        "failed",
        "a test failed or an error happened outside a test",
        Box.FAILED,
        "{failures}",
        "Failed",
        lambda c: c.bad,
    ),
    Row(
        "skipped",
        "the job was skipped",
        Box.NOTE,
        "The job was skipped",
        "Skipped",
        lambda c: c.job is Job.SKIPPED,
    ),
    Row(
        "cancelled",
        "the job was cancelled",
        Box.ATTENTION,
        "The job was cancelled before it finished",
        "Cancelled",
        lambda c: c.job is Job.CANCELLED,
    ),
    Row(
        "timed-out",
        "the job ran out of time",
        Box.ATTENTION,
        "The job ran out of time",
        "Ran out of time",
        lambda c: c.job is Job.TIMED_OUT,
    ),
    Row(
        "unreadable",
        "the test report could not be read",
        Box.ATTENTION,
        "The test report could not be read",
        "Unreadable test report",
        lambda c: c.tests is TestsState.UNREADABLE,
    ),
    Row(
        "not-finished",
        "the job failed and there is no test report",
        Box.ATTENTION,
        "The run did not finish",
        "Did not finish",
        lambda c: c.tests is TestsState.MISSING and c.job is Job.FAILURE,
    ),
    Row(
        "no-report",
        "there is no test report",
        Box.ATTENTION,
        "There is no test report",
        "No test report",
        lambda c: c.tests is TestsState.MISSING,
    ),
    Row(
        "incomplete",
        "only a part of the results arrived",
        Box.ATTENTION,
        "The results are incomplete",
        "Incomplete",
        lambda c: c.tests is TestsState.PARTIAL,
    ),
    Row(
        "coverage-unreadable",
        "the coverage report could not be read",
        Box.ATTENTION,
        "{tests}the coverage report could not be read",
        "Unreadable coverage report",
        lambda c: c.coverage is CoverageState.UNREADABLE,
    ),
    Row(
        "below-threshold-job-passed",
        "a threshold was missed or its metric not measured, yet the job passed",
        Box.ATTENTION,
        "{tests}{limits}; the job passed",
        "Below the coverage threshold but the job passed",
        lambda c: c.below and c.job is Job.SUCCESS,
    ),
    Row(
        "below-threshold",
        "a threshold was missed or its metric not measured",
        Box.FAILED,
        "{tests}{limits}",
        "Below the coverage threshold",
        lambda c: c.below,
    ),
    Row(
        "job-failed",
        "the job failed for another reason",
        Box.FAILED,
        "{tests}the job failed",
        "Failed outside the tests",
        lambda c: c.job is Job.FAILURE,
    ),
    Row(
        "no-tests",
        "the tool found no tests",
        Box.ATTENTION,
        "No tests were found",
        "No tests found",
        lambda c: c.tests is TestsState.NONE_FOUND,
    ),
    Row(
        "none-passed",
        "no test failed and none passed, for example all were skipped",
        Box.ATTENTION,
        "No test passed: {tally}",
        "No test passed",
        lambda c: c.tests is TestsState.COUNTED and not c.good,
    ),
    Row(
        "passed",
        "tests ran and none failed",
        Box.PASSED,
        "All tests passed",
        "All tests passed",
        lambda c: c.tests is TestsState.COUNTED,
    ),
    Row(
        "threshold-met",
        "a coverage job without tests met every threshold",
        Box.PASSED,
        "Coverage threshold met",
        "Coverage threshold met",
        lambda c: c.met,
    ),
    Row(
        "coverage-only",
        "a coverage job without tests, and no threshold is set",
        Box.NOTE,
        "Coverage measured; this job runs no tests",
        "Coverage measured",
        lambda c: c.coverage is CoverageState.MEASURED,
    ),
    Row(
        "no-coverage",
        "a coverage job without tests measured nothing",
        Box.ATTENTION,
        "No coverage was measured",
        "No coverage measured",
        lambda c: c.tests is TestsState.NOT_A_TEST_JOB,
    ),
)
STRENGTH = tuple(Box)


def decide(facts: Sequence[Fact], overall: Job | None = None) -> Result:
    """Return the result of a run.

    Args:
        facts: One entry per expected job, one that did not report included.
            Shards are merged into one document first (``merge.shards``).
        overall: How all of them ended together, for a matrix whose single jobs
            are not known (``needs.<job>.result``).

    Returns:
        The state, the headline and the kind of box.

    Raises:
        ValueError: When there is no fact at all.
    """
    if not facts:
        raise ValueError("no job to report on; pass one fact per expected job")
    if len(facts) == 1:
        return _alone(replace(facts[0], job=facts[0].job or overall))
    cases = [_Case(fact) for fact in facts]
    rows = [_row(case) for case in cases]
    box = min((row.box for row in rows), key=STRENGTH.index)
    state = next(row.state for row in ROWS if row in rows and row.box is box)
    parts = _parts(rows, cases, box)
    if overall not in (None, Job.SUCCESS) and box in (Box.PASSED, Box.NOTE):
        # No single job explains it, so the headline says it and is not green.
        ended = _row(_Case(Fact(job=overall)))
        if overall is Job.FAILURE:
            ended = next(row for row in ROWS if row.state == "job-failed")
        state, box = ended.state, ended.box
        parts.append(f"{ended.among}: at least one job")
    return Result(state=state, headline=" · ".join(parts), box=box)


def _parts(rows: list[Row], cases: list[_Case], box: Box) -> list[str]:
    """Return the headline of several jobs: how many had which result."""
    parts = []
    for row in sorted(set(rows), key=lambda r: (STRENGTH.index(r.box), ROWS.index(r))):
        count = rows.count(row)
        if count == len(rows):
            parts.append(f"{row.among} in all {count} jobs")
        elif row.box is not Box.PASSED or box is Box.PASSED:
            parts.append(f"{row.among} in {count} of {len(rows)} jobs")
    flaky = sum(bool(case.counts.flaky) for case in cases)
    unexpected = sum(bool(case.counts.unexpected_passes) for case in cases)
    if flaky:
        parts.append(f"tests passed on a retry in {number(flaky, 'job')}")
    if unexpected:
        parts.append(f"tests passed unexpectedly in {number(unexpected, 'job')}")
    return parts


def _row(case: _Case) -> Row:
    """Return the first row that fits."""
    return next(row for row in ROWS if row.fits(case))


def _alone(fact: Fact) -> Result:
    """Return the result of a single job."""
    case = _Case(fact)
    row = _row(case)
    headline = row.headline.format(**case.words())
    headline = headline[:1].upper() + headline[1:]
    text = " · ".join([headline, *case.notes(row)])
    return Result(state=row.state, headline=text, box=row.box)
