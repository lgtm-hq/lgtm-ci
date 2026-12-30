# SPDX-License-Identifier: MIT
"""The table of results: which facts give which state, box and headline (#2123).

The first row of ``ROWS`` that fits a job is its result. The table in
docs/contract/results-v2-rules.md is generated from ``ROWS``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import figures
from .declare import (
    CoverageState,
    FlakyTests,
    MetricName,
    Phase,
    TestsState,
    Verdict,
    Word,
)
from .figures import number
from .model import FailedStep, Record
from .tested import Counts


class Job(Word):
    """How a job ended, in GitHub's words.

    ``needs.<job>.result`` knows the first four. A job that ran out of time is
    ``timed_out`` only as ``conclusion`` in GitHub's REST list of a run's jobs.
    """

    SUCCESS = "success"
    FAILURE = "failure"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"
    TIMED_OUT = "timed_out"


class Box(Word):
    """The kind of box around the headline, the strongest first."""

    FAILED = "failed"
    ATTENTION = "attention"
    PASSED = "passed"
    NOTE = "note"


@dataclass(frozen=True)
class Fact:
    """What is known about one job: its record and how it ended, if known."""

    record: Record | None = None
    job: Job | None = None


NOTHING = Counts(passed=0, failed=0, skipped=0)
METRICS = {
    MetricName.LINES: "line coverage",
    MetricName.BRANCHES: "branch coverage",
    MetricName.FUNCTIONS: "function coverage",
    MetricName.STATEMENTS: "statement coverage",
    MetricName.REGIONS: "region coverage",
    MetricName.INSTRUCTIONS: "instruction coverage",
    MetricName.LINES_AND_BRANCHES: "line and branch coverage",
}


class Case:
    """The facts of one job in the terms of the table."""

    def __init__(self, fact: Fact) -> None:
        self.record = fact.record
        self.job = fact.job
        tests = fact.record.tests if fact.record else None
        coverage = fact.record.coverage if fact.record else None
        self.tests = tests.state if tests else TestsState.MISSING
        self.counts = (tests.counts if tests else None) or NOTHING
        self.errors = tests.errors.number if tests and tests.errors else 0
        self.coverage = coverage.state if coverage else CoverageState.NOT_REQUESTED
        self.verdicts = {t.verdict for t in coverage.thresholds} if coverage else set()

    @property
    def step(self) -> FailedStep | None:
        """Return the step that stopped the job."""
        return self.record.failed_step if self.record else None

    @property
    def exit_code(self) -> int:
        """Return the exit code of the tool; 0 when none is known."""
        return (self.record.exit_code if self.record else None) or 0

    @property
    def tool(self) -> str:
        """Return the tool's name, never changed in a sentence."""
        return self.record.tool.name if self.record else "the tool"

    @property
    def bad(self) -> bool:
        """Tell whether a test failed or something broke outside the tests."""
        return bool(self.counts.failed or self.errors)

    @property
    def broke(self) -> bool:
        """Tell whether the record itself knows of a failure outside the tests."""
        return bool(self.step or self.exit_code)

    @property
    def gap(self) -> bool:
        """Tell whether a part of the results or the coverage was lost."""
        lost = self.coverage is CoverageState.UNREADABLE
        return lost or self.tests is TestsState.PARTIAL

    @property
    def passed(self) -> bool:
        """Tell whether any test passed; one that failed as declared did not."""
        counts = self.counts
        return bool(counts.passed or counts.flaky or counts.unexpected_passes)

    @property
    def below(self) -> bool:
        """Tell whether a threshold was missed or could not be judged."""
        return bool(self.verdicts & {Verdict.MISSED, Verdict.NOT_MEASURED})

    @property
    def flaky_choice(self) -> tuple[FlakyTests | None, Verdict | None]:
        """Return the caller's choice for flaky tests and its verdict."""
        rule = self.record.tests.flaky_tests if self.record else None
        return (rule.choice, rule.verdict) if rule else (None, None)

    @property
    def flaky_blocks(self) -> bool:
        """Tell whether a flaky test fails this run by the caller's choice."""
        return self.flaky_choice[1] is Verdict.MISSED

    def failures(self) -> str:
        """Say what failed."""
        words = []
        if self.counts.failed:
            words.append(f"{number(self.counts.failed, 'test')} failed")
        if self.errors:
            words.append(f"{number(self.errors, 'error')} outside a test")
        return ", ".join(words)

    def limits(self) -> str:
        """Name every threshold that is not met, with its value and limit."""
        words = []
        coverage = self.record.coverage if self.record else None
        for threshold in coverage.thresholds if coverage else ():
            name, minimum = METRICS[threshold.metric], threshold.minimum
            if coverage and threshold.verdict is Verdict.MISSED:
                value = figures.percentage(coverage.figure(threshold.metric))
                words.append(f"{name} {value} is below the threshold of {minimum}%")
            if threshold.verdict is Verdict.NOT_MEASURED:
                words.append(f"{name} was not measured (threshold {minimum}%)")
        return " and ".join(words)

    def cause(self) -> str:
        """Say what made the job fail when no test did."""
        if self.step:
            code = self.step.exit_code
            ending = "" if code is None else f" with exit code {code}"
            return f"the step “{self.step.name}” failed{ending}"
        if self.exit_code:
            return self.ended()
        return "the job failed"

    def ended(self) -> str:
        """Say how the tool ended."""
        return f"{self.tool} ended with exit code {self.exit_code}"

    def words(self) -> dict[str, str]:
        """Return the phrases the headlines are made of."""
        tests, tally = "", figures.tally(self.counts)
        # A test that was interrupted, say, did not fail and did not pass.
        passed = "No test failed" if self.counts.other else "All tests passed"
        if self.tests is TestsState.COUNTED:
            tests = (
                f"{passed}, but " if self.passed else f"No test passed ({tally}), and "
            )
        elif self.tests is TestsState.NONE_FOUND:
            tests = "No tests were found, and "
        elif self.tests is TestsState.PARTIAL:
            tests = "The results are incomplete, and "
        return {
            "failures": self.failures(),
            "limits": self.limits(),
            "cause": self.cause(),
            "tests": tests,
            "retried": number(self.counts.flaky or 0, "test"),
            "tally": tally,
            "passed": passed,
        }


@dataclass(frozen=True)
class Row:
    """One row of the table; ``among`` is its headline among several jobs."""

    state: str
    when: str
    box: Box
    headline: str
    among: str
    fits: Callable[[Case], bool]


ROWS = (
    Row(
        "failed",
        "a test failed or an error happened outside a test",
        Box.FAILED,
        "{failures}",
        "Failed",
        lambda c: c.bad,
    ),
    Row(
        "flaky-blocks",
        "a test passed only on a retry and the caller chose `flaky-tests: fail`",
        Box.FAILED,
        "{retried} passed only on a retry, which counts as a failure here",
        "Blocked by flaky tests",
        lambda c: c.flaky_blocks,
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
        "the job ran out of time (REST list of jobs only)",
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
        "there is no test report, and the step that stopped the job is known",
        Box.ATTENTION,
        "The run did not finish",
        "Did not finish",
        lambda c: c.tests is TestsState.MISSING
        and c.step is not None
        and c.step.phase is not Phase.AFTER_TESTS,
    ),
    Row(
        "no-report",
        "there is no test report, and nothing says why",
        Box.ATTENTION,
        "There is no test report",
        "No test report",
        lambda c: c.tests is TestsState.MISSING,
    ),
    Row(
        "below-threshold",
        "a threshold was missed, or its metric was not measured",
        Box.FAILED,
        "{tests}{limits}",
        "Coverage threshold not met",
        lambda c: c.below,
    ),
    Row(
        "job-failed",
        "the job, a step or the tool failed, though no test did",
        Box.FAILED,
        "{tests}{cause}",
        "Failed outside the tests",
        lambda c: c.broke or (c.job is Job.FAILURE and not c.gap),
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
        "coverage-missing",
        "coverage was asked for and is missing",
        Box.ATTENTION,
        "{tests}there is no coverage report",
        "No coverage report",
        lambda c: c.coverage is CoverageState.MISSING,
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
        "no test failed and none passed: all skipped or failed as expected",
        Box.ATTENTION,
        "No test passed: {tally}",
        "No test passed",
        lambda c: c.tests is TestsState.COUNTED and not c.passed,
    ),
    Row(
        "passed",
        "tests passed and none failed",
        Box.PASSED,
        "{passed}",
        "Tests passed",
        lambda c: c.tests is TestsState.COUNTED,
    ),
    Row(
        "nothing-to-measure",
        "a job without tests had no code to measure",
        Box.ATTENTION,
        "There was no code to measure",
        "No code to measure",
        lambda c: c.coverage is CoverageState.NOTHING_TO_MEASURE,
    ),
    Row(
        "threshold-met",
        "a job without tests met every coverage threshold",
        Box.PASSED,
        "Coverage threshold met",
        "Coverage threshold met",
        lambda c: c.verdicts == {Verdict.MET},
    ),
    Row(
        "coverage-only",
        "a job without tests measured coverage, and no threshold is set",
        Box.NOTE,
        "Coverage measured; this job runs no tests",
        "Coverage measured",
        lambda c: c.coverage is CoverageState.MEASURED,
    ),
)
STRENGTH = tuple(Box)
