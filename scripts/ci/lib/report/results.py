# SPDX-License-Identifier: MIT
"""What the result of a run is, for one job or several (#2123).

``decide`` takes facts only and returns the state, the headline and the kind of
box, by the rows of ``table.py``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from .declare import CoverageState, FlakyTests, Phase, TestsState, Verdict
from .figures import number
from .model import Record
from .table import ROWS, STRENGTH, Box, Case, Fact, Job, Row


@dataclass(frozen=True)
class Result:
    """The result of a run."""

    state: str
    headline: str
    box: Box


# Words that deny something for every job.
NOTHING = re.compile(r"^no |cannot", re.IGNORECASE)
# With these GitHub lets a pull request through, so the box is not red.
GREEN = (Job.SUCCESS, Job.SKIPPED)
SHOWN = {
    Job.SUCCESS: "passed",
    Job.FAILURE: "failed",
    Job.CANCELLED: "cancelled",
    Job.SKIPPED: "skipped",
    Job.TIMED_OUT: "timed out",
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

    ``github`` is how GitHub shows the job when the row does not say it already. A
    note is a pair: the words for this job alone and the words among several jobs,
    which are empty when the table of jobs says enough.
    """

    case: Case
    row: Row
    box: Box
    github: Job | None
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
        parts.append(f"GitHub shows at least one job as {SHOWN[overall]}")
        if box in (Box.PASSED, Box.NOTE):
            failed = overall is Job.FAILURE
            state = "job-failed" if failed else SHOWN[overall].replace(" ", "-")
            box = Box.FAILED if failed else Box.ATTENTION
    return Result(state=state, headline=" · ".join(parts), box=box)


def _view(case: Case) -> _View:
    """Return what one job comes to; it never contradicts GitHub's list of checks."""
    row = next(row for row in ROWS if row.fits(case))
    green = row.box is Box.FAILED and case.job in GREEN
    return _View(
        case=case,
        row=row,
        box=Box.ATTENTION if green else row.box,
        github=_unsaid(case.job, row),
        notes=tuple(_notes(case, row)),
    )


def _unsaid(job: Job | None, row: Row) -> Job | None:
    """Return how GitHub shows a job, unless its row says the same."""
    failed = row.box is Box.FAILED or row.state == "not-finished"
    if job is Job.SUCCESS:
        return job if failed else None
    if job is Job.FAILURE:
        return None if failed else job
    return None if job is None or row.state == SHOWN[job].replace(" ", "-") else job


def _notes(case: Case, row: Row) -> list[tuple[str, str]]:
    """Return what the headline leaves out, so that nothing is hidden.

    ``{where}`` among several jobs is their number; without it, it comes last.
    """
    counts, state = case.counts, row.state
    counted = case.tests is TestsState.COUNTED
    choice, verdict = case.flaky_choice
    flaky, among = f"{number(counts.flaky or 0, 'test')} passed on a retry", ""
    if case.flaky_blocks:
        among = ", which counts as a failure here"
    elif choice is not None:
        among = ", which does not count as a failure here"
    own = ""
    if choice is FlakyTests.ALLOW and case.exit_code and not case.bad:
        own = f", but {case.tool} itself may fail on it"
    expected = counts.expected_failures or 0
    surprising = counts.unexpected_passes or 0
    before = bool(case.step and case.step.phase is Phase.BEFORE_TESTS)
    known = (
        (state == "not-finished" and before, "no test ran", ""),
        (
            case.tests is TestsState.PARTIAL and state != "incomplete",
            "" if "{tests}" in row.headline else "the results are incomplete",
            "incomplete results",
        ),
        (
            counts.flaky and state != "flaky-blocks",
            f"{flaky}{among}{own}",
            f"tests passed on a retry {{where}}{among}",
        ),
        (
            counted and choice is FlakyTests.BLOCK and verdict is Verdict.NOT_MEASURED,
            f"{case.tool} does not report retries, "
            "so flaky tests cannot be detected here",
            "flaky tests cannot be detected",
        ),
        (
            expected and state != "none-passed",
            number(expected, "expected failure"),
            "",
        ),
        (
            surprising,
            f"{number(surprising, 'test')} expected to fail passed",
            "tests expected to fail passed",
        ),
        (
            counts.other and state != "none-passed",
            f"{counts.other} with another outcome",
            "tests with another outcome",
        ),
        (
            case.below and state != "below-threshold",
            case.limits(),
            "coverage threshold not met",
        ),
        (
            case.verdicts == {Verdict.MET} and state != "threshold-met",
            "coverage threshold met",
            "",
        ),
        (
            case.coverage is CoverageState.UNREADABLE
            and state != "coverage-unreadable",
            "the coverage report could not be read",
            "unreadable coverage report",
        ),
        (
            case.coverage is CoverageState.MISSING and state != "coverage-missing",
            "there is no coverage report",
            "no coverage report",
        ),
        (
            case.coverage is CoverageState.NOTHING_TO_MEASURE
            and state != "nothing-to-measure",
            "there was no code to measure",
            "no code to measure",
        ),
        (
            Verdict.SKIPPED in case.verdicts,
            "the coverage threshold was skipped, as configured",
            "coverage threshold skipped, as configured,",
        ),
        (case.step and state not in ("job-failed", "not-finished"), case.cause(), ""),
        (
            case.exit_code
            and not (case.bad and counted)
            and (state != "job-failed" or case.step),
            case.ended(),
            "",
        ),
    )
    return [(alone, among) for holds, alone, among in known if holds]


def _alone(view: _View) -> Result:
    """Return the result of a single job."""
    words = view.case.words()
    headline = view.row.headline.format(**words)
    if not headline.startswith(view.case.tool):
        headline = headline[:1].upper() + headline[1:]
    parts = [headline, *(alone for alone, _ in view.notes if alone)]
    if view.github:
        parts.insert(1, f"GitHub shows the job as {SHOWN[view.github]}")
    return Result(state=view.row.state, headline=" · ".join(parts), box=view.box)


def _parts(views: list[_View], box: Box) -> list[str]:
    """Return the headline of several jobs: how many had which result."""
    kind = kind_of([view.case.record for view in views if view.case.record])

    def where(count: int, words: str) -> str:
        """Say in how many jobs; "nothing in all jobs" would be ambiguous."""
        place = "in" if kind == "job" else "on"
        if count == len(views) and NOTHING.search(words):
            return f"{place} " + (
                f"either {kind}" if count == 2 else f"any of the {count} {kind}s"
            )
        if count == len(views):
            return f"{place} {'both' if count == 2 else f'all {count}'} {kind}s"
        return f"{place} {count} of {len(views)} {kind}s"

    rows = {view.row for view in views}
    order = sorted(rows, key=lambda r: (STRENGTH.index(r.box), ROWS.index(r)))
    parts = []
    for row in order:
        own = [view for view in views if view.row is row]
        if row.box is not Box.PASSED or box is Box.PASSED:
            words = _among(row, own, len(views))
            parts.append(f"{words} {where(len(own), words)}{_github(own)}")
    same = _same_failures(views)
    if same:
        tests = "test" if same == 1 else f"{same} tests"
        parts.append(f"the same {tests} everywhere")
    notes = [among for view in views for _, among in view.notes if among]
    for note in dict.fromkeys(notes):
        words = note if "{where}" in note else f"{note} {{where}}"
        parts.append(words.replace("{where}", where(notes.count(note), note)))
    return parts


def _among(row: Row, own: list[_View], total: int) -> str:
    """Return the words of a row among several jobs, as exact as the facts."""
    tests = all(view.case.counts.failed for view in own)
    if row.state == "failed" and tests and len(own) < total:
        return "Tests failed"
    if row.state == "passed" and any(view.case.counts.other for view in own):
        return "No test failed"
    return row.among


def _github(own: list[_View]) -> str:
    """Say how GitHub shows the jobs of one row, where the row does not."""
    text = ""
    for job, word in SHOWN.items():
        count = sum(view.github is job for view in own)
        if count:
            who = "them" if count == len(own) else f"{count} of them"
            who = "that job" if len(own) == 1 else who
            link = "although" if job in GREEN else "and"
            text += f", {link} GitHub shows {who} as {word}"
    return text


def kind_of(records: Sequence[Record]) -> str:
    """Return what the jobs of a matrix are called, from the caller's matrix key."""
    keys = {record.leg.key or "" for record in records if record.leg}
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


def _explained(views: list[_View], overall: Job) -> bool:
    """Tell whether a single job already shows why all together ended so."""
    if any(view.case.job is overall for view in views):
        return True
    unknown = [view for view in views if view.case.job is None]
    return overall is Job.FAILURE and any(v.box is Box.FAILED for v in unknown)
