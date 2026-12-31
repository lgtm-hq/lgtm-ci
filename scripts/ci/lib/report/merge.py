# SPDX-License-Identifier: MIT
"""Bring the records of several jobs together (#2123).

Matrix jobs stay separate. Shards are parts of one test run, so their counts are
added. A job that did not report stays visible. The order never matters.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

from .codec import RecordError, build, plain
from .declare import (
    MAX_LISTED,
    SHORT,
    Clock,
    CoverageState,
    Group,
    TestsState,
    Word,
    bounded,
    instant,
)
from .figures import judge_flaky
from .measured import Coverage, Tool
from .model import Claim, Disagreement, Leg, Record, Run, Timing
from .readers.messages import compared
from .tested import NAMED, Counts, Entry, Errors, FlakyRule, Named, Plan, Tests, most

COMPARED = ("id", "message", "reason")


class MergeError(ValueError):
    """Records that do not belong together."""


@dataclass(frozen=True)
class Jobs:
    """The jobs of a group in their expected order, and those without a record."""

    records: tuple[Record, ...]
    missing: tuple[str, ...]


@dataclass(frozen=True)
class Joined:
    """One test, the jobs in which it ended the same way, and how each has it."""

    test: Entry
    legs: tuple[str, ...]
    each: tuple[Entry, ...] = ()


def collect(records: Sequence[Record], *, expected: Run | None = None) -> Jobs:
    """Check group and run, then return the record of each expected job."""
    groups = {(_leg(d).group, _leg(d).group_name, _leg(d).members) for d in records}
    if len(groups) != 1:
        raise MergeError(f"expected records of one group, got {len(groups)}")
    for about in ("id", "server_url", "repository", "head_commit"):
        if len({getattr(d.run, about, None) for d in records}) > 1:
            raise MergeError(f"the records differ in run.{about}")
    by_job: dict[str, Record] = {}
    for record in records:
        if by_job.setdefault(_leg(record).leg_id, record) != record:
            raise MergeError(f"two different records for {_leg(record).leg_id!r}")
    commits = {d.run.tested_commit for d in records if d.run}
    if _leg(records[0]).group is Group.SHARDS:
        if expected and commits != {expected.tested_commit}:
            raise MergeError("it is from another run or commit (run.tested_commit)")
        if len(commits - {None}) > 1:
            raise MergeError("the shards differ in run.tested_commit")
    members = _leg(records[0]).members or tuple(sorted(by_job))
    return Jobs(
        records=tuple(by_job[leg] for leg in members if leg in by_job),
        missing=tuple(leg for leg in members if leg not in by_job),
    )


def shards(records: Sequence[Record], coverage: Coverage | None = None) -> Record:
    """Combine the records of shards; MergeError when they do not fit together.

    Missing shards stay visible. A threshold needs the merged raw coverage,
    because adding shard totals could count the same source twice.
    """
    return combine(collect(records), coverage)


def combine(jobs: Jobs, coverage: Coverage | None) -> Record:
    """Combine records that ``collect`` has checked."""
    parts, first = jobs.records, jobs.records[0]
    leg = _leg(first)
    if leg.group is not Group.SHARDS:
        raise MergeError("only shards are added up; matrix jobs stay separate")
    if len({part.tool.name for part in parts}) > 1:
        raise MergeError("the shards ran different tools")
    notes = [
        replace(note, about=bounded(f"{_leg(part).leg_id}: {note.about}", SHORT)[0])
        for part in parts
        for note in part.disagreements
    ]
    tools: dict[str, Any] = {
        name: _same_tool(name, parts, notes)
        for name in ("tool", "runtime", "package_manager")
    }
    tests = _tests(jobs)
    whole = replace(
        first,
        **tools,
        run=_run(jobs),
        leg=Leg(leg_id=leg.group_name, key=leg.key) if leg.group_name else None,
        timing=(
            _timing(parts)
            if tests.state
            in (TestsState.COUNTED, TestsState.NONE_FOUND, TestsState.NOT_A_TEST_JOB)
            else None
        ),
        exit_code=_exit_code(jobs),
        failed_step=next((p.failed_step for p in parts if p.failed_step), None),
        tests=tests,
        coverage=_coverage(jobs, coverage),
        artifacts=tuple(item for part in parts for item in part.artifacts),
        disagreements=tuple(notes),
    )
    try:
        return build(plain(whole))
    except RecordError as error:
        raise MergeError(f"the shards add up to no valid record: {error}") from error


def joined(records: Sequence[Record], kind: str = "failed") -> tuple[Joined, ...]:
    """Name each test once with the jobs it belongs to.

    Two entries are one only when id, message and reason are equal. In the message
    numbers of threads and processes, addresses and temporary paths do not count; the
    text of the first job is shown, marked as cut when that of any job was. An id or a
    reason that was cut cannot be compared, so such an entry stays on its own. Of a cut
    message the first 2,000 characters are compared: they are all that is shown.

    Args:
        records: Records of a matrix, from ``collect``.
        kind: A list of ``Tests``, such as failed, flaky or errors.

    Returns:
        The tests in the order of the jobs.
    """
    found: dict[tuple[object, ...], Joined] = {}
    for record in records:
        leg = _leg(record).leg_id
        named: Named | Errors | None = getattr(record.tests, kind)
        seen: dict[tuple[object, ...], int] = {}
        for test in named.tests if named else ():
            texts = {name: getattr(test, name, None) for name in COMPARED}
            same = tuple((texts | {"message": compared(test.message)}).values())
            seen[same] = seen.get(same, 0) + 1
            alone = leg if {"id", "reason"} & set(test.cut) else None
            key = (*same, seen[same], alone)
            known = found.get(key, Joined(test=test, legs=()))
            cut = dict.fromkeys((*known.test.cut, *test.cut))
            shown = replace(known.test, cut=tuple(cut))
            found[key] = Joined(shown, (*known.legs, leg), (*known.each, test))
    return tuple(found.values())


def _leg(record: Record) -> Leg:
    """Return the record's place, which merging needs."""
    if record.leg is None:
        raise MergeError("a record without a leg cannot be merged")
    return record.leg


def _attempt(record: Record) -> int:
    """Return the run attempt; a record without a run has none."""
    return record.run.attempt if record.run else 0


def _gaps(
    jobs: Jobs, parts: Mapping[str, Tests | Coverage], fine: Collection[Word]
) -> str | None:
    """Name the shards that did not give their part, or return None."""
    gaps = [f"{leg} did not report" for leg in jobs.missing]
    gaps += [
        f"{leg}: {part.reason or part.state}"
        for leg, part in parts.items()
        if part.state not in fine
    ]
    if not gaps:
        return None
    members = len(jobs.records) + len(jobs.missing)
    text = f"{len(gaps)} of {members} shards gave no full result: {'; '.join(gaps)}"
    return bounded(text)[0]


def _tests(jobs: Jobs) -> Tests:
    """Add the tests of the shards."""
    parts = {_leg(record).leg_id: record.tests for record in jobs.records}
    tests = list(parts.values())
    states = {part.state for part in tests}
    fine = {TestsState.COUNTED, TestsState.NONE_FOUND}
    if states == {TestsState.NOT_A_TEST_JOB}:
        fine = states
    reason = _gaps(jobs, parts, fine)
    unknown = {name for part in tests for name in part.unknown} - {"flaky"}
    counts = _counts(tests, unknown, whole=reason is None)
    state = TestsState.COUNTED if counts else tests[0].state
    if reason:
        state = TestsState.PARTIAL
        if states <= {TestsState.MISSING, TestsState.UNREADABLE}:
            state = max(states, key=[TestsState.MISSING, TestsState.UNREADABLE].index)
    plans = [part.plan for part in tests if part.plan]
    choice = _one(
        "flaky-tests",
        {part.flaky_tests.choice if part.flaky_tests else None for part in tests},
    )
    rule = None
    if choice:
        verdict = judge_flaky(choice, counts.flaky if counts else None)
        rule = FlakyRule(choice=choice, verdict=verdict)
    plan = None
    if len(plans) == len(tests) and reason is None:
        plan = Plan(
            planned=sum(item.planned for item in plans),
            reported=sum(item.reported for item in plans),
        )
    return Tests(
        state=state,
        reason=Tests.notes(tests) if state is TestsState.COUNTED else reason,
        counts=counts,
        flaky_tests=rule,
        errors=_errors(tests),
        plan=plan,
        unreported=Tests.gaps(tests),
        **{kind: _named(tests, kind) for kind in NAMED if kind not in unknown},
    )


def _counts(
    parts: list[Tests], unknown: Collection[str], *, whole: bool
) -> Counts | None:
    """Add the counts of the shards that have some."""
    counted = [part.counts for part in parts if part.counts]
    return Counts.added(counted, whole=whole, unknown=unknown) if counted else None


def _named(parts: list[Tests], kind: str) -> Named | None:
    """Join the lists of one kind; a shard without a list only has a number."""
    lists: list[Named] = [
        getattr(part, kind) for part in parts if getattr(part, kind) is not None
    ]
    if not lists:
        return None
    number = sum(getattr(part.counts, kind, None) or 0 for part in parts)
    tests = tuple(test for item in lists for test in item.tests)[: most(kind)]
    return Named(tests=tests, omitted=number - len(tests))


def _errors(parts: list[Tests]) -> Errors | None:
    """Join the errors outside a test."""
    lists = [part.errors for part in parts if part.errors]
    if not lists:
        return None
    tests = tuple(test for item in lists for test in item.tests)[:MAX_LISTED]
    return Errors(
        tests=tests,
        omitted=sum(item.number for item in lists) - len(tests),
        counted=sum(item.counted for item in lists),
    )


def _coverage(jobs: Jobs, merged: Coverage | None) -> Coverage:
    """Judge the merged coverage; it counts only when every shard gave its part."""
    parts = {_leg(record).leg_id: record.coverage for record in jobs.records}
    choices = list(parts.values())
    if merged and (merged.thresholds or merged.on_empty):
        # The merging job may be the only one that knows the caller's choices.
        silent = not any(item.thresholds or item.on_empty for item in choices)
        choices = [merged] if silent else [*choices, merged]
    on_empty = _one("coverage-on-empty", {item.on_empty for item in choices})
    minimums = _one(
        "the coverage thresholds",
        {frozenset((t.metric, t.minimum) for t in item.thresholds) for item in choices},
    )
    found = replace(_figures(jobs, parts, merged), on_empty=on_empty, thresholds=())
    return found.judged(dict(minimums))


def _figures(
    jobs: Jobs, parts: Mapping[str, Coverage], merged: Coverage | None
) -> Coverage:
    """Return the figures of the whole run, or the worst reason for having none."""
    states = {part.state for part in parts.values()}
    given = merged.state if merged else CoverageState.NOT_REQUESTED
    fine = {CoverageState.MEASURED, CoverageState.NOTHING_TO_MEASURE}
    if states == {CoverageState.NOT_REQUESTED}:
        if given in states:
            return Coverage(state=given)
        fine = states  # only the merging job was asked for coverage
    reasons = [_gaps(jobs, parts, fine)]
    if merged and given in (CoverageState.MISSING, CoverageState.UNREADABLE):
        reasons.append(f"the merged files: {merged.reason}")
    reason = "; ".join(filter(None, reasons))
    if reason:
        unreadable = CoverageState.UNREADABLE in {*states, given}
        state = CoverageState.UNREADABLE if unreadable else CoverageState.MISSING
        return Coverage(state=state, reason=bounded(reason)[0])
    if merged and (given is CoverageState.MEASURED or fine is states):
        return merged
    if states == {CoverageState.NOTHING_TO_MEASURE}:
        return Coverage(state=CoverageState.NOTHING_TO_MEASURE)
    reason = "The coverage files of the shards were not merged"
    return Coverage(state=CoverageState.MISSING, reason=reason)


def _one(about: str, values: set[Any]) -> Any:
    """Return the one value all shards have; the caller gives them all the same."""
    if len(values) > 1:
        raise MergeError(f"the shards differ in {about}")
    return values.pop()


def _same_tool(name: str, parts: Sequence[Record], notes: list[Any]) -> Tool | None:
    """Return the tool all shards name; record it when they name different ones."""
    legs: dict[Tool, list[str]] = {}
    for part in parts:
        tool: Tool | None = getattr(part, name)
        if tool:
            legs.setdefault(tool, []).append(_leg(part).leg_id)
    if len(legs) < 2:
        return next(iter(legs), None)
    claims = tuple(
        Claim(
            source=bounded(", ".join(names))[0],
            value=" ".join(filter(None, (tool.name, tool.version))),
        )
        for tool, names in legs.items()
    )
    notes.insert(0, Disagreement(about=name, claims=claims))
    names = {tool.name for tool in legs}
    return Tool(name=names.pop()) if len(names) == 1 else None


def _run(jobs: Jobs) -> Run | None:
    """Return the run with its latest attempt; the link of one shard is not its."""
    latest = max(jobs.records, key=_attempt).run
    if latest is None or len(jobs.records) + len(jobs.missing) == 1:
        return latest
    commits = {part.run.tested_commit for part in jobs.records if part.run}
    commit = latest.tested_commit if len(commits) == 1 else None
    return replace(latest, job_url=None, tested_commit=commit)


def _exit_code(jobs: Jobs) -> int | None:
    """Return the first code that is not 0; 0 only when every shard gave it."""
    some = any(part.tests.counts for part in jobs.records)
    codes = [
        part.exit_code
        for part in jobs.records
        if not (
            some
            and part.tool.name.casefold() == "pytest"
            and part.tests.state is TestsState.NONE_FOUND
            and not part.tests.errors
            and part.exit_code == 5
        )
    ]
    known = not jobs.missing and None not in codes
    return next((code for code in codes if code), 0 if known else None)


def _timing(parts: Sequence[Record]) -> Timing | None:
    """Return the time from the first start to the last end, or the added times."""
    known = [part.timing for part in parts if part.timing]
    if len(known) < len(parts):
        return None
    starts = [timing.started for timing in known if timing.started]
    ends = [timing.finished for timing in known if timing.finished]
    whole = Timing(
        started=min(starts, key=instant) if len(starts) == len(known) else None,
        finished=max(ends, key=instant) if len(ends) == len(known) else None,
    )
    clocks = {timing.measures for timing in known}
    if clocks == {Clock.SUM_OF_TESTS}:
        total = sum(timing.duration_ms or 0 for timing in known)
        return replace(whole, duration_ms=total, measures=Clock.SUM_OF_TESTS)
    # Hours may lie between two attempts; that is no time the tests took.
    together = len({_attempt(part) for part in parts}) == 1
    if clocks == {Clock.WALL_CLOCK} and whole.started and together:
        elapsed = max(
            instant(timing.started or "")
            + timedelta(milliseconds=timing.duration_ms or 0)
            for timing in known
        ) - instant(whole.started)
        whole = replace(
            whole,
            duration_ms=round(elapsed / timedelta(milliseconds=1)),
            measures=Clock.WALL_CLOCK,
        )
    return whole if whole != Timing() else None
