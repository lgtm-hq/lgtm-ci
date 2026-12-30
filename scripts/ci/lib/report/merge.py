# SPDX-License-Identifier: MIT
"""Bring the records of several jobs together (#2123).

Matrix jobs stay separate. Shards are parts of one test run, so their counts are
added. A re-run replaces the earlier attempt of the same job, and a job that did
not report stays visible. The order in which records arrive never matters.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from datetime import timedelta
from typing import Any

from .declare import (
    LONG,
    MAX_FILES,
    MAX_LISTED,
    SHORT,
    Clock,
    CoverageState,
    Group,
    MetricName,
    TestsState,
    bounded,
    instant,
)
from .figures import judge_flaky
from .measured import Coverage, Tool
from .model import Claim, Disagreement, Leg, Record, Run, Timing
from .tested import NAMED, Counts, Entry, Errors, FlakyRule, Named, Plan, Tests

WITHOUT_FIGURES = {CoverageState.NOT_REQUESTED, CoverageState.NOTHING_TO_MEASURE}


class MergeError(ValueError):
    """Records that do not belong together."""


@dataclass(frozen=True)
class Jobs:
    """The jobs of a group in their expected order, and those without a record."""

    records: tuple[Record, ...]
    missing: tuple[str, ...]


@dataclass(frozen=True)
class Joined:
    """One test and every job in which it ended the same way."""

    test: Entry
    legs: tuple[str, ...]


def collect(records: Sequence[Record]) -> Jobs:
    """Return the latest record of each job of one group.

    Args:
        records: Records of one matrix or one set of shards, all attempts.

    Returns:
        The jobs in the order of the expected members, and the missing ones.

    Raises:
        MergeError: When they are not of one run and one group.
    """
    groups = {(_leg(d).group, _leg(d).group_name, _leg(d).members) for d in records}
    if len(groups) != 1:
        raise MergeError(f"expected records of one group, got {len(groups)}")
    for about in ("id", "server_url", "repository", "head_commit"):
        if len({getattr(d.run, about, None) for d in records}) > 1:
            raise MergeError(f"the records differ in run.{about}")
    latest: dict[str, Record] = {}
    for record in sorted(records, key=_attempt):
        latest[_leg(record).leg_id] = record
    for record in records:
        # Only the attempt that counts must be clear, so the order never matters.
        leg, attempt = _leg(record).leg_id, _attempt(record)
        if record != latest[leg] and attempt == _attempt(latest[leg]):
            raise MergeError(f"two different records for {leg!r} in attempt {attempt}")
    members = _leg(records[0]).members or tuple(sorted(latest))
    return Jobs(
        records=tuple(latest[leg] for leg in members if leg in latest),
        missing=tuple(leg for leg in members if leg not in latest),
    )


def shards(records: Sequence[Record], coverage: Coverage | None = None) -> Record:
    """Add the shards of one test run up to one record.

    Args:
        records: The records of the shards, all attempts.
        coverage: Coverage of the merged raw files, judged here by the caller's
            thresholds. Without it the figures of the shards are left out: totals
            of shards overlap and cannot be added. The thresholds stay, unmet.

    Returns:
        One record. When a shard is missing or incomplete its tests state is
        ``partial`` and the reason names the shard. What only the whole run has
        (exit code, time, plan) stays unknown while a shard is missing.

    Raises:
        MergeError: When the records are not shards of one run and one tool.
    """
    jobs = collect(records)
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
    artifacts = tuple(item for part in parts for item in part.artifacts)
    if max(len(artifacts), len(notes)) > MAX_FILES:
        raise MergeError(
            f"the shards list more than {MAX_FILES} files or disagreements"
        )
    return replace(
        first,
        **tools,
        run=_run(parts),
        leg=Leg(leg_id=leg.group_name, key=leg.key) if leg.group_name else None,
        timing=None if jobs.missing else _timing(parts),
        exit_code=None if jobs.missing else _exit_code(parts),
        failed_step=next((p.failed_step for p in parts if p.failed_step), None),
        tests=_tests(jobs),
        coverage=_coverage(parts, coverage),
        artifacts=artifacts,
        disagreements=tuple(notes),
    )


def joined(records: Sequence[Record], kind: str = "failed") -> tuple[Joined, ...]:
    """Name each test once with the jobs it belongs to.

    Two entries are one only when id and message are equal. A text that was cut
    cannot be compared, so such an entry stays on its own.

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
            same = (test.id, test.message)
            seen[same] = seen.get(same, 0) + 1
            alone = leg if {"id", "message"} & set(test.cut) else None
            key = (*same, seen[same], alone)
            legs = found[key].legs if key in found else ()
            first = found[key].test if key in found else test
            found[key] = Joined(test=first, legs=(*legs, leg))
    return tuple(found.values())


def _leg(record: Record) -> Leg:
    """Return the record's place, which merging needs."""
    if record.leg is None:
        raise MergeError("a record without a leg cannot be merged")
    return record.leg


def _attempt(record: Record) -> int:
    """Return the run attempt; a record without a run has none."""
    return record.run.attempt if record.run else 0


def _tests(jobs: Jobs) -> Tests:
    """Add the tests of the shards."""
    parts = [part.tests for part in jobs.records]
    states = {part.state for part in parts}
    whole = {TestsState.COUNTED, TestsState.NONE_FOUND}
    gaps = [f"{leg} did not report" for leg in jobs.missing]
    if len(states) > 1 or not states & {TestsState.NOT_A_TEST_JOB}:
        gaps += [
            f"{_leg(record).leg_id}: {record.tests.reason or record.tests.state}"
            for record in jobs.records
            if record.tests.state not in whole
        ]
    counted = [part.counts for part in parts if part.counts]
    lists = {kind: _named(parts, kind) for kind in NAMED}
    if gaps:
        members = len(jobs.records) + len(jobs.missing)
        text = f"{len(gaps)} of {members} shards gave no full result: "
        state, reason = TestsState.PARTIAL, bounded(text + "; ".join(gaps), LONG)[0]
    else:
        state = TestsState.COUNTED if counted else parts[0].state
        reason = None
    plans = [] if jobs.missing else [part.plan for part in parts if part.plan]
    counts = _add(counted) if counted else None
    choice = _one(
        "flaky-tests", {part.flaky_tests.choice for part in parts if part.flaky_tests}
    )
    return Tests(
        state=state,
        reason=reason,
        counts=counts,
        flaky_tests=(
            FlakyRule(
                choice=choice,
                verdict=judge_flaky(choice, counts.flaky if counts else None),
            )
            if choice
            else None
        ),
        errors=_errors(parts),
        plan=(
            Plan(
                planned=sum(plan.planned for plan in plans),
                reported=sum(plan.reported for plan in plans),
            )
            if plans
            else None
        ),
        **lists,
    )


def _add(counted: list[Counts]) -> Counts:
    """Add counts; an outcome no shard knows stays unknown."""
    sums: dict[str, int] = {}
    for item in fields(Counts):
        values = [getattr(counts, item.name) for counts in counted]
        known = [value for value in values if value is not None]
        if known:
            sums[item.name] = sum(known)
    return replace(Counts(passed=0, failed=0, skipped=0), **sums)


def _named(parts: list[Tests], kind: str) -> Named | None:
    """Join the lists of one kind; a shard without a list only has a number."""
    lists: list[Named] = [
        getattr(part, kind) for part in parts if getattr(part, kind) is not None
    ]
    if not lists:
        return None
    number = sum(getattr(part.counts, kind, None) or 0 for part in parts)
    tests = tuple(test for item in lists for test in item.tests)[:MAX_LISTED]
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


def _coverage(parts: Sequence[Record], merged: Coverage | None) -> Coverage:
    """Judge the merged coverage, or say why there is none; thresholds always stay."""
    found = [part.coverage for part in parts]
    on_empty = _one("coverage-on-empty", {item.on_empty for item in found})
    minimums: dict[MetricName, str] = {}
    for threshold in (t for item in found for t in item.thresholds):
        known = minimums.setdefault(threshold.metric, threshold.minimum)
        _one(f"the {threshold.metric} threshold", {known, threshold.minimum})
    states = {item.state for item in found}
    if merged is None and len(states) == 1 and states <= WITHOUT_FIGURES:
        merged = Coverage(state=states.pop())
    if merged is None:
        merged = Coverage(
            state=CoverageState.MISSING,
            reason="The coverage files of the shards were not merged",
        )
    whole = replace(merged, on_empty=on_empty, thresholds=())
    return whole.judged(minimums)


def _one(about: str, values: set[Any]) -> Any:
    """Return the one value all shards have; the caller gives them all the same."""
    known = values - {None}
    if len(known) > 1:
        raise MergeError(f"the shards differ in {about}")
    return known.pop() if known else None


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


def _run(parts: Sequence[Record]) -> Run | None:
    """Return the run with its latest attempt; the link of one shard is not its."""
    latest = max(parts, key=_attempt).run
    if latest is None or len(parts) == 1:
        return latest
    commits = {part.run.tested_commit for part in parts if part.run}
    commit = latest.tested_commit if len(commits) == 1 else None
    return replace(latest, job_url=None, tested_commit=commit)


def _exit_code(parts: Sequence[Record]) -> int | None:
    """Return the first code that is not 0; 0 only when every shard gave it."""
    codes = [part.exit_code for part in parts]
    return next((code for code in codes if code), None if None in codes else 0)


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
            duration_ms=elapsed // timedelta(milliseconds=1),
            measures=Clock.WALL_CLOCK,
        )
    return whole if whole != Timing() else None
