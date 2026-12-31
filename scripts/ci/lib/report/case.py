# SPDX-License-Identifier: MIT
"""What is known about one job, in the terms of the table of facts (#2123)."""

from __future__ import annotations

from dataclasses import dataclass

from . import figures, limits
from .declare import (
    CoverageState,
    FlakyTests,
    MetricName,
    Phase,
    TestsState,
    Unreported,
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


# With these GitHub lets a pull request through, so a box is not red.
GREEN = (Job.SUCCESS, Job.SKIPPED)
# GitHub ends these by stopping their processes.
STOPPED = (Job.CANCELLED, Job.TIMED_OUT)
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


@dataclass(frozen=True)
class Fact:
    """What is known about one job: its record and how it ended, if known."""

    record: Record | None = None
    job: Job | None = None


class Case:
    """The facts of one job in the terms of the table.

    ``overall`` is GitHub's one word for several jobs. When it says that a job was
    stopped, each job of unknown end may be that one.
    """

    def __init__(self, fact: Fact, overall: Job | None = None) -> None:
        self.record = fact.record
        self.job = fact.job
        self.stopped = (fact.job or overall) in STOPPED
        tests = fact.record.tests if fact.record else None
        coverage = fact.record.coverage if fact.record else None
        self.tests = tests.state if tests else TestsState.MISSING
        self.counts = (tests.counts if tests else None) or NOTHING
        self.coverage = coverage.state if coverage else CoverageState.NOT_REQUESTED
        self.verdicts = {t.verdict for t in coverage.thresholds} if coverage else set()

    @property
    def errors(self) -> int:
        """Return how many errors happened outside a test."""
        errors = self.record.tests.errors if self.record else None
        return errors.number if errors else 0

    @property
    def tool(self) -> str:
        """Return the tool's name, never changed in a sentence."""
        return self.record.tool.name if self.record else "the tool"

    @property
    def step(self) -> FailedStep | None:
        """Return the step that stopped the job."""
        return self.record.failed_step if self.record else None

    @property
    def bad(self) -> bool:
        """Tell whether a test failed or something broke outside the tests."""
        return bool(self.counts.failed or self.errors)

    @property
    def passed(self) -> bool:
        """Tell whether any test passed; one that failed as declared did not."""
        counts = self.counts
        return bool(counts.passed or counts.flaky or counts.unexpected_passes)

    @property
    def none_passed(self) -> bool:
        """Tell whether tests were counted of which none failed and none passed."""
        counted = self.tests is TestsState.COUNTED
        return counted and not self.bad and not self.passed

    @property
    def unfinished(self) -> bool:
        """Tell whether the job broke off before the tests.

        A failed step of the tests proves nothing: a command that ran to its end and
        left no file fails in the same way.
        """
        before = self.step is not None and self.step.phase is Phase.BEFORE_TESTS
        return self.tests is TestsState.MISSING and before

    @property
    def dark(self) -> bool:
        """Tell whether nothing is known about the tests."""
        return self.tests in (TestsState.MISSING, TestsState.UNREADABLE)

    @property
    def unmet(self) -> bool:
        """Tell whether a threshold was missed or could not be judged.

        A run that broke off never came to its coverage; that is no second failure.
        """
        unjudged = Verdict.NOT_MEASURED in self.verdicts and not self.unfinished
        return Verdict.MISSED in self.verdicts or unjudged

    @property
    def below(self) -> bool:
        """Tell whether that is a failure: in a stopped job only what was judged."""
        whole = not self.dark and self.tests is not TestsState.PARTIAL
        judged = Verdict.MISSED in self.verdicts and whole
        return self.unmet and (judged or not self.stopped)

    @property
    def exit_code(self) -> int:
        """Return the exit code no failed test or error explains, else 0."""
        if self.record is None or self.bad:
            return 0
        return self.record.exit_code or 0

    @property
    def choice(self) -> FlakyTests | None:
        """Return the caller's choice for flaky tests."""
        rule = self.record.tests.flaky_tests if self.record else None
        return rule.choice if rule else None

    @property
    def blocked(self) -> bool:
        """Tell whether a flaky test fails this run by the caller's choice."""
        rule = self.record.tests.flaky_tests if self.record else None
        return rule is not None and rule.verdict is Verdict.MISSED

    @property
    def undetected(self) -> bool:
        """Tell whether flaky tests should block and the tool cannot name them."""
        counted = self.tests is TestsState.COUNTED
        blocks = self.choice is FlakyTests.BLOCK
        return counted and blocks and self.counts.flaky is None

    @property
    def unsaid(self) -> list[Unreported]:
        """Return what the tool's file leaves out, no other fact says, and matters."""
        if self.record is None:
            return []
        told = {Unreported.FLAKY} if self.undetected else set()
        gaps = limits.beside(self.record.tests.unreported, self.record.exit_code)
        return [kind for kind in gaps if kind not in told]

    @property
    def broke(self) -> bool:
        """Tell whether a step failed or the tool left an exit code."""
        return bool(self.exit_code or (self.step and not self.unfinished))

    @property
    def outside(self) -> bool:
        """Tell whether the run failed outside the tests, as far as is known.

        When GitHub stopped the job, that explains its exit code and its step.
        """
        return self.broke and not self.dark and not self.stopped

    @property
    def unexplained(self) -> bool:
        """Tell whether nothing in the record says why GitHub shows a failure."""
        lost = self.coverage in (CoverageState.UNREADABLE, CoverageState.MISSING)
        gap = self.dark or lost or self.tests is TestsState.PARTIAL
        return not (gap or self.bad or self.blocked or self.below or self.outside)

    def words(self) -> dict[str, str]:
        """Return the phrases the sentences are made of."""
        counts, tally = self.counts, figures.tally(self.counts)
        flaky, surprising = counts.flaky or 0, counts.unexpected_passes or 0
        # A test that was interrupted, say, did not fail and did not pass.
        passed = "No test failed" if counts.other else "All tests passed"
        none = f"No test passed ({tally})" if tally else "No test passed"
        start = {
            TestsState.COUNTED: f"{passed}, but " if self.passed else f"{none}, and ",
            TestsState.NONE_FOUND: "No tests were found, and ",
            TestsState.PARTIAL: "The results are incomplete, and ",
        }
        itself = (
            f", but {self.tool} itself may fail on {'it' if flaky == 1 else 'them'}"
        )
        own = self.outside and self.exit_code and self.choice is FlakyTests.ALLOW
        least = (
            "at least "
            if self.record and self.record.tests.lower_bound("flaky")
            else ""
        )
        return {
            "failures": self._failures(),
            "limits": self._limits(),
            "cause": self._cause(),
            "tests": start.get(self.tests, ""),
            "retried": least + number(flaky, "test"),
            "own": itself if own else "",
            "tally": tally,
            "untold": f"{self._ran()} left no report to count",
            "passed": passed,
            "well": passed[:1].lower() + passed[1:],
            "tool": self.tool,
            "expected": number(counts.expected_failures or 0, "expected failure"),
            "surprising": number(surprising, "test"),
            "other": str(counts.other),
            "broken": self._failures(short=True),
            "low": (
                "Coverage too low"
                if Verdict.MISSED in self.verdicts
                else "Coverage not measured"
            ),
            "done": "No test failed" if counts.other else "Passed",
            "again": least + str(flaky),
            "surprise": str(surprising),
            "unsaid": limits.said(self.unsaid, retries=bool(flaky)),
        }

    def _ran(self) -> str:
        """Say as much of the tests as is known without a report."""
        ended = self.record is not None and self.record.exit_code == 0
        if ended or self.job is Job.SUCCESS:
            return "The test command passed and"
        return "The tests"

    def _failures(self, *, short: bool = False) -> str:
        """Say what failed."""
        words = []
        if self.counts.failed:
            failed = self.counts.failed
            words.append(f"{failed if short else number(failed, 'test')} failed")
        if self.errors:
            words.append(f"{number(self.errors, 'error')} outside a test")
        least = "at least " if self.tests is TestsState.PARTIAL else ""
        return (" · " if short else ", ").join(least + word for word in words)

    def _limits(self) -> str:
        """Name every threshold that is not met, with its value and limit."""
        words = []
        coverage = self.record.coverage if self.record else None
        for threshold in coverage.thresholds if coverage else ():
            name, minimum = METRICS[threshold.metric], figures.limit(threshold.minimum)
            if coverage and threshold.verdict is Verdict.MISSED:
                value = figures.percentage(coverage.figure(threshold.metric))
                missing = coverage.scope.said if coverage.scope else ""
                beside = f" ({missing})" if missing else ""
                words.append(
                    f"{name} {value}{beside} is below the threshold of {minimum}"
                )
            if threshold.verdict is Verdict.NOT_MEASURED:
                words.append(f"{name} was not measured (threshold {minimum})")
        return " and ".join(words)

    def _cause(self) -> str:
        """Say what is known to have failed outside the tests."""
        causes = []
        # The first table of the report names the step of an unfinished run.
        if self.step and not self.unfinished:
            code = self.step.exit_code
            ending = "" if code is None else f" with exit code {code}"
            causes.append(f"the step “{self.step.name}” failed{ending}")
        if self.exit_code:
            causes.append(f"{self.tool} ended with exit code {self.exit_code}")
        return " · ".join(causes) or "the job failed"
