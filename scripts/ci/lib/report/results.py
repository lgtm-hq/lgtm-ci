# SPDX-License-Identifier: MIT
"""What the result of a run is, for one job or several (#2123).

``decide`` takes facts only and returns the state, the headline, the kind of box and
what the gate makes of it. So the headline and the gate can never disagree: both come
from the rows of ``table.py`` that fit. These laws hold for all of it:

1. Every fact is said. How GitHub shows a job never hides what its record holds.
2. The box is as strong as the strongest fact. Only where GitHub lets the pull
   request through does a red box turn yellow.
3. A sentence about several jobs counts all jobs it is true of, and each fact has
   one sentence. The order of the jobs never matters.
4. What GitHub shows is said when no fact says or explains it. A failure on GitHub
   that nothing explains is red, for one job and for several.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from .case import GREEN, Case, Fact, Job
from .declare import TestsState
from .merge import joined
from .model import Leg, Record
from .table import GOOD, ROWS, STRENGTH, Box, Row, Status

SHOWN = {
    Job.SUCCESS: "passed",
    Job.FAILURE: "failed",
    Job.CANCELLED: "cancelled",
    Job.SKIPPED: "skipped",
    Job.TIMED_OUT: "timed out",
}
MOST_FACTS = 2  # in the row of a job
WRONG = (Box.FAILED, Box.ATTENTION)  # a failure or a gap
# Words that deny something for every job.
DENIES = re.compile(r"^no |cannot", re.IGNORECASE)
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
class Result:
    """The result of a run."""

    state: str
    headline: str
    box: Box
    status: Status

    @property
    def passed(self) -> bool:
        """Tell whether the gate lets the run through."""
        return self.status in (Status.PASSED, Status.NO_TESTS)


@dataclass(frozen=True)
class Brief:
    """A job's result in a few words; ``whole`` when they leave nothing out."""

    words: str
    whole: bool


class _View:
    """One job with every row that fits it, the leading one first."""

    def __init__(self, fact: Fact, overall: Job | None) -> None:
        self.case = Case(fact, overall)
        rows = [row for row in ROWS if row.fits(self.case)]
        # A job without a record proves nothing, whatever GitHub says of it.
        nothing = [] if fact.record else [Status.ERROR]
        self.status = _worst([*nothing, *(row.gate for row in rows if row.gate)])
        wrong = rows[0].box in WRONG
        self.rows = [row for row in rows if not (wrong and row in GOOD)]
        self.failed = any(row.box is Box.FAILED for row in self.rows)
        self.box = self.box_of(self.rows[0])

    def box_of(self, row: Row) -> Box:
        """Return the box of a fact as GitHub's list of checks allows it."""
        if row.box is Box.FAILED and self.case.job in GREEN:
            return Box.ATTENTION
        return row.box or Box.NOTE

    @property
    def unsaid(self) -> Job | None:
        """Return how GitHub shows the job when no fact says or explains it."""
        broken = self.failed or self.case.unfinished
        if self.case.job is Job.SUCCESS and broken:
            return Job.SUCCESS
        return Job.FAILURE if self.case.job is Job.FAILURE and not broken else None


def decide(
    facts: Sequence[Fact], overall: Job | None = None, miscount: str = ""
) -> Result:
    """Return the result of a run.

    Args:
        facts: One entry per expected job, one that did not report included.
            Shards are merged into one record first (``merge.shards``).
        overall: How all of them ended together, for a matrix whose single jobs
            are not known (``needs.<job>.result``).
        miscount: Why these are not as many results as the caller expects. It is no
            fact about a job, and red whatever they say.

    Returns:
        The state, the headline and the kind of box.

    Raises:
        ValueError: When there is no fact at all.
    """
    if not facts:
        raise ValueError("no job to report on; pass one fact per expected job")
    found = _decided(facts, overall)
    if not miscount:
        return found
    headline = f"{miscount} · {found.headline}"
    return Result("miscount", headline, Box.FAILED, Status.ERROR)


def _decided(facts: Sequence[Fact], overall: Job | None) -> Result:
    """Return the result of a run by its jobs alone."""
    if len(facts) == 1 or overall in GREEN:
        # These two words are true of each job, the others of at least one.
        facts = [replace(fact, job=fact.job or overall) for fact in facts]
    views = [_View(fact, overall) for fact in facts]
    status = _worst([view.status for view in views])
    if overall not in (None, Job.SUCCESS):
        status = _worst([status, Status.FAILED])
    if len(views) == 1:
        return replace(_alone(views[0]), status=status)
    box = min((view.box for view in views), key=STRENGTH.index)
    lead = next(
        row
        for row in ROWS
        if any(row in view.rows and view.box_of(row) is box for view in views)
    )
    state = lead.state
    parts = _parts(views, box, lead)
    if overall and overall not in GREEN and not _told(views, overall):
        before = box
        if overall is Job.FAILURE and not _may_explain(views):
            state, box = "job-failed", Box.FAILED
        elif box in (Box.PASSED, Box.NOTE):
            state, box = SHOWN[overall].replace(" ", "-"), Box.ATTENTION
        # What decides the box comes first.
        place = len(parts) if box is before else 0
        parts.insert(place, f"GitHub shows at least one job as {SHOWN[overall]}")
    headline = " · ".join(parts)
    return Result(state=state, headline=headline, box=box, status=status)


def among(fact: Fact, overall: Job | None = None) -> Result:
    """Return the result of one of several jobs, in the words it would have alone.

    ``overall`` is GitHub's one word for all of them. A job of unknown end that
    may have been stopped is judged here as it is in the result of them all.
    """
    return _alone(_one_of(fact, overall))


def brief(fact: Fact, overall: Job | None = None) -> Brief:
    """Return one of several jobs in a few words for its row in the table.

    These are at most two facts, the strongest first. How GitHub shows the job is
    the second one where it seems to contradict the first.
    """
    view = _one_of(fact, overall)
    words, lead = view.case.words(), view.rows[0]
    said = [row for row in view.rows if row is lead or row.beside]
    facts = [
        part for row in said for part in row.among.brief.format(**words).split(" · ")
    ]
    facts = [part for part in facts if part]
    facts = [facts[0], *(part[:1].lower() + part[1:] for part in facts[1:])]
    if view.unsaid:
        facts.insert(1, f"GitHub: {SHOWN[view.unsaid]}")
    whole = len(facts) <= MOST_FACTS and all(row.among.whole(view.case) for row in said)
    return Brief(words=" · ".join(facts[:MOST_FACTS]), whole=whole)


def _worst(found: Sequence[Status]) -> Status:
    """Return the worst of what the gate makes of the facts."""
    return min(found, key=tuple(Status).index, default=Status.PASSED)


def _one_of(fact: Fact, overall: Job | None) -> _View:
    """Return one job as it is judged among all of them."""
    if overall in GREEN:
        fact = replace(fact, job=fact.job or overall)
    return _View(fact, overall)


def _told(views: list[_View], overall: Job) -> bool:
    """Tell whether the word for all is already told by a single job."""
    if any(view.case.job is overall for view in views):
        return True
    unknown = [view for view in views if view.case.job is None]
    return overall is Job.FAILURE and any(
        view.failed or view.case.unfinished for view in unknown
    )


def _may_explain(views: list[_View]) -> bool:
    """Tell whether a job of unknown end has a gap that can explain a failure."""
    unknown = [view.case for view in views if view.case.job is None]
    return any(not case.unexplained for case in unknown)


def _alone(view: _View) -> Result:
    """Return the result of a single job."""
    words, lead = view.case.words(), view.rows[0]
    headline = lead.headline.format(**words)
    if not headline.startswith(view.case.tool):
        headline = headline[:1].upper() + headline[1:]
    parts = [headline]
    if view.unsaid:
        parts.append(f"GitHub shows the job as {SHOWN[view.unsaid]}")
    # A headline that begins with the state of the tests has said it.
    told = (
        ("no-tests", "none-passed", "incomplete") if "{tests}" in lead.headline else ()
    )
    tallied = view.case.none_passed  # its sentence holds every count
    parts += [
        row.beside.format(**words)
        for row in view.rows[1:]
        if row.beside
        and row.state not in told
        and not (tallied and "{other}" in row.beside)
    ]
    headline = " · ".join(parts)
    return Result(lead.state, headline, view.box, view.status)


def _parts(views: list[_View], box: Box, lead: Row) -> list[str]:
    """Return one sentence for each fact over all jobs, the strongest first.

    The one that gives the state comes before all others.
    """
    kind = kind_of([view.case.record for view in views if view.case.record])
    parts: dict[str, str] = {}
    boxes: dict[str, int] = {}
    for row in ROWS:
        own = [v for v in views if any(r.among.box == row.among.box for r in v.rows)]
        better = row in GOOD and box in WRONG
        if not own or not row.among.box or row.among.box in parts or better:
            continue
        words = _among(row, own, len(views))
        if "{where}" not in words:
            words += " {where}"
        where = _where(len(own), len(views), kind, DENIES.search(words) is not None)
        parts[row.among.box] = words.replace("{where}", where) + _github(row, own)
        boxes[row.among.box] = min(
            STRENGTH.index(view.box_of(fact)) if fact.box else len(STRENGTH)
            for view in own
            for fact in view.rows
            if fact.among.box == row.among.box
        )
        same = _same_failures(views) if row.state == "failed" else 0
        if same:
            tests = "test" if same == 1 else f"{same} tests"
            parts[row.among.box] += f" · the same {tests} everywhere"
    order = sorted(parts, key=lambda among: (among != lead.among.box, boxes[among]))
    return [parts[among] for among in order]


def _where(count: int, total: int, kind: str, denies: bool) -> str:
    """Say in how many jobs; "nothing in all jobs" would be ambiguous."""
    place = "in" if kind == "job" else "on"
    if count < total:
        return f"{place} {count} of {total} {kind}s"
    if denies:
        return f"{place} " + (
            f"either {kind}" if count == 2 else f"any of the {count} {kind}s"
        )
    return f"{place} {'both' if count == 2 else f'all {count}'} {kind}s"


def _among(row: Row, own: list[_View], total: int) -> str:
    """Return the words of a row among several jobs, as exact as the facts."""
    tests = all(view.case.counts.failed for view in own)
    if row.state == "failed" and tests and len(own) < total:
        return "Tests failed"
    if row.state == "passed" and any(view.case.counts.other for view in own):
        return "No test failed"
    return row.among.box


GAPS = (
    "unreadable",
    "no-report",
    "incomplete",
    "coverage-unreadable",
    "no-coverage",
    "coverage-missing",
)


def _github(row: Row, own: list[_View]) -> str:
    """Say how GitHub shows the jobs of a sentence that it seems to contradict."""
    text = ""
    failure = row.box is Box.FAILED or row.state == "not-finished"
    gap = row.state in GAPS
    for job, link, holds in (
        (Job.SUCCESS, "although", failure),
        (Job.FAILURE, "and", gap),
    ):
        if holds and any(view.unsaid is job for view in own):
            count = sum(view.case.job is job for view in own)
            who = "them" if count == len(own) else f"{count} of them"
            who = "that job" if len(own) == 1 else who
            text += f", {link} GitHub shows {who} as {SHOWN[job]}"
    return text


def kind_of(records: Sequence[Record]) -> str:
    """Return what the jobs of a matrix are called, from the caller's matrix key."""
    keys = {record.leg.key or "" for record in records if record.leg}
    if len(keys) != 1:
        return "job"
    last = keys.pop().lower().replace("_", "-").rpartition("-")[2]
    return KINDS.get(last, "job")


def _same_failures(views: list[_View]) -> int:
    """Return how many tests failed when every job names the same ones, else 0.

    Incomplete results may leave a failure out, so they are never the same.
    """
    records = [view.case.record for view in views if view.case.record]
    for record in records:
        failed, whole = record.tests.failed, record.tests.state is TestsState.COUNTED
        if record.tests.errors or failed is None or failed.omitted or not whole:
            return 0
    if len(records) < len(views):
        return 0
    # Only the tests are compared, so any name does for the jobs.
    placed = [replace(one, leg=Leg(leg_id=str(n))) for n, one in enumerate(records)]
    found = joined(placed)
    return len(found) if all(len(one.legs) == len(views) for one in found) else 0
