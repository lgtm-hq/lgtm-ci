# SPDX-License-Identifier: MIT
"""What the result of a run is, for one job or several (#2123).

``decide`` takes facts only and returns the state, the headline and the kind of
box, by the rows of ``table.py``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from .declare import CoverageState, FlakyTests, Phase, TestsState, Verdict
from .figures import number
from .table import ROWS, STRENGTH, Box, Case, Fact, Job, Row


@dataclass(frozen=True)
class Result:
    """The result of a run."""

    state: str
    headline: str
    box: Box


ENDED = {
    Job.CANCELLED: "the job was cancelled",
    Job.TIMED_OUT: "the job ran out of time",
}
# The last word of a matrix key, and what its jobs are called.
KINDS = {
    "version": "version",
    "toolchain": "toolchain",
    "os": "system",
    "system": "system",
    "platform": "system",
    "browser": "browser",
}


@dataclass(frozen=True)
class _View:
    """One job's row, its box and what must stand beside the headline.

    A note is a pair: the words for this job alone and the words among several
    jobs, which are empty when the table of jobs says enough.
    """

    case: Case
    row: Row
    box: Box
    notes: tuple[tuple[str, str], ...]


def decide(facts: Sequence[Fact], overall: Job | None = None) -> Result:
    """Return the result of a run.

    Args:
        facts: One entry per expected job, one that did not report included.
            Shards are merged into one record first (``merge.shards``).
        overall: How all of them ended together, for a matrix whose single jobs
            are not known (``needs.<job>.result``).

    Returns:
        The state, the headline and the kind of box.

    Raises:
        ValueError: When there is no fact at all.
    """
    if not facts:
        raise ValueError("no job to report on; pass one fact per expected job")
    if len(facts) == 1 or overall in (Job.SUCCESS, Job.SKIPPED):
        # These two words are true of each job, the others of at least one.
        facts = [replace(fact, job=fact.job or overall) for fact in facts]
    views = [_view(Case(fact)) for fact in facts]
    if len(views) == 1:
        return _alone(views[0])
    box = min((view.box for view in views), key=STRENGTH.index)
    state = next(r.state for r in ROWS for v in views if v.row is r and v.box is box)
    parts = _parts(views, box)
    if overall and overall is not Job.SUCCESS and not _explained(views, overall):
        parts.append(f"GitHub shows at least one job as {_said(overall)}")
        if box in (Box.PASSED, Box.NOTE):
            failed = overall is Job.FAILURE
            state = "job-failed" if failed else _said(overall).replace(" ", "-")
            box = Box.FAILED if failed else Box.ATTENTION
    return Result(state=state, headline=" · ".join(parts), box=box)


def _view(case: Case) -> _View:
    """Return what one job comes to; it never contradicts GitHub's list of checks."""
    row = next(row for row in ROWS if row.fits(case))
    box, notes = row.box, []
    if box is Box.FAILED and case.job is Job.SUCCESS:
        box = Box.ATTENTION
        notes.append(("the job passed all the same", ""))
    if row.state == "not-finished":
        if case.step and case.step.phase is Phase.BEFORE_TESTS:
            notes.append(("no test ran", ""))
    elif box is Box.ATTENTION and case.job is Job.FAILURE:
        notes.append(("the job failed", ""))
    notes += _notes(case, row)
    return _View(case=case, row=row, box=box, notes=tuple(notes))


def _notes(case: Case, row: Row) -> list[tuple[str, str]]:
    """Return what the headline leaves out, so that nothing is hidden."""
    counts = case.counts
    choice, verdict = case.flaky_choice
    flaky = f"{number(counts.flaky or 0, 'test')} passed on a retry"
    if choice is not None:
        flaky += f"; flaky tests {'' if case.flaky_blocks else 'do not '}block here"
    counted = case.tests is TestsState.COUNTED
    ended = ENDED.get(case.job) if case.job else None
    unreadable = case.coverage is CoverageState.UNREADABLE
    missing = case.coverage is CoverageState.MISSING
    empty = case.coverage is CoverageState.NOTHING_TO_MEASURE
    caused = row.state in ("job-failed", "not-finished")
    partial = case.tests is TestsState.PARTIAL
    known = (
        (
            partial and row.state != "incomplete",
            "the results are incomplete",
            "incomplete results",
        ),
        (ended and row.box is Box.FAILED, ended or "", ""),
        (
            counts.flaky and row.state != "flaky-blocks",
            flaky,
            "tests passed on a retry",
        ),
        (
            counted and choice is FlakyTests.BLOCK and verdict is Verdict.NOT_MEASURED,
            "the tool reports no retries, so a flaky test cannot block",
            "no retries reported, so flaky tests cannot block",
        ),
        (
            counts.expected_failures and row.state != "none-passed",
            f"{counts.expected_failures} failed as expected",
            "",
        ),
        (
            counts.unexpected_passes,
            f"{counts.unexpected_passes} passed unexpectedly",
            "tests passed unexpectedly",
        ),
        (
            counts.other and row.state != "none-passed",
            f"{counts.other} with another outcome",
            "tests with another outcome",
        ),
        (
            case.below and row.state != "below-threshold",
            case.limits(),
            "coverage threshold not met",
        ),
        (
            case.verdicts == {Verdict.MET} and row.state != "threshold-met",
            "coverage threshold met",
            "",
        ),
        (
            unreadable and row.state != "coverage-unreadable",
            "the coverage report could not be read",
            "unreadable coverage report",
        ),
        (
            missing and row.state != "coverage-missing",
            "the coverage is missing",
            "missing coverage",
        ),
        (
            empty and row.state != "nothing-to-measure",
            "there was no code to measure",
            "no code to measure",
        ),
        (
            Verdict.SKIPPED in case.verdicts,
            "the coverage threshold is skipped by choice",
            "coverage threshold skipped by choice",
        ),
        (
            (case.step or (case.exit_code and not counted)) and not caused,
            case.cause(),
            "",
        ),
    )
    return [(alone, among) for holds, alone, among in known if holds]


def _alone(view: _View) -> Result:
    """Return the result of a single job."""
    headline = view.row.headline.format(**view.case.words())
    headline = headline[:1].upper() + headline[1:]
    text = " · ".join([headline, *(alone for alone, _ in view.notes)])
    return Result(state=view.row.state, headline=text, box=view.box)


def _parts(views: list[_View], box: Box) -> list[str]:
    """Return the headline of several jobs: how many had which result."""
    kind = _kind(views)

    def where(count: int) -> str:
        """Say in how many jobs."""
        place = "in" if kind == "job" else "on"
        if count == len(views):
            return f"{place} all {count} {kind}s"
        return f"{place} {count} of {len(views)} {kind}s"

    rows = [view.row for view in views]
    order = sorted(set(rows), key=lambda r: (STRENGTH.index(r.box), ROWS.index(r)))
    parts = [
        f"{row.among} {where(rows.count(row))}"
        for row in order
        if row.box is not Box.PASSED or box is Box.PASSED
    ]
    same = _same_failures(views)
    if same:
        tests = "test" if same == 1 else f"{same} tests"
        parts.append(f"the same {tests} everywhere")
    for job, boxed in ((Job.SUCCESS, Box.FAILED), (Job.FAILURE, Box.ATTENTION)):
        count = sum(v.case.job is job and v.row.box is boxed for v in views)
        if count:
            parts.append(f"GitHub shows {count} of them as {_said(job)}")
    notes = [among for view in views for _, among in view.notes if among]
    parts += [f"{note} {where(notes.count(note))}" for note in dict.fromkeys(notes)]
    return parts


def _kind(views: list[_View]) -> str:
    """Return what the jobs of a matrix are called, from the caller's matrix key."""
    legs = [view.case.record.leg for view in views if view.case.record]
    keys = {leg.key or "" for leg in legs if leg}
    if len(keys) != 1:
        return "job"
    last = keys.pop().lower().replace("_", "-").rpartition("-")[2]
    return KINDS.get(last, "job")


def _same_failures(views: list[_View]) -> int:
    """Return how many tests failed when every job names the same ones, else 0."""
    found = set()
    for view in views:
        failed = view.case.record.tests.failed if view.case.record else None
        if view.row.state != "failed" or view.case.errors or failed is None:
            return 0
        if failed.omitted or any("id" in test.cut for test in failed.tests):
            return 0
        found.add(tuple(sorted(test.id for test in failed.tests)))
    return len(found.pop()) if len(found) == 1 else 0


def _said(job: Job) -> str:
    """Return a job's end as GitHub's list of checks says it."""
    words = {Job.SUCCESS: "passed", Job.FAILURE: "failed", Job.TIMED_OUT: "timed out"}
    return words.get(job, job.value)


def _explained(views: list[_View], overall: Job) -> bool:
    """Tell whether a single job already shows why all together ended so."""
    if overall is Job.FAILURE:
        return any(v.box is Box.FAILED or v.case.job is overall for v in views)
    return any(view.case.job is overall for view in views)
