# SPDX-License-Identifier: MIT
"""Bring the documents of several jobs together (#2123).

Matrix jobs stay separate. Shards are parts of one test run, so their counts are
added. A re-run replaces the earlier attempt of the same job, and a job that did
not report stays visible. The order in which documents arrive never matters.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta
from typing import Any

from .declare import (
    LONG,
    MAX_LISTED,
    SHORT,
    Clock,
    CoverageState,
    Group,
    TestsState,
    bounded,
)
from .measured import Coverage, Tool
from .model import (
    NAMED,
    Claim,
    Counts,
    Disagreement,
    Document,
    Errors,
    Leg,
    Named,
    Plan,
    Run,
    Test,
    Tests,
    Timing,
)


class MergeError(ValueError):
    """Documents that do not belong together."""


@dataclass(frozen=True)
class Jobs:
    """The jobs of a group in their expected order, and those without a document."""

    documents: tuple[Document, ...]
    missing: tuple[str, ...]


@dataclass(frozen=True)
class Joined:
    """One test and every job in which it ended the same way."""

    test: Test
    legs: tuple[str, ...]


def collect(documents: Sequence[Document]) -> Jobs:
    """Return the latest document of each job of one group.

    Args:
        documents: Documents of one matrix or one set of shards, all attempts.

    Returns:
        The jobs in the order of the expected members, and the missing ones.

    Raises:
        MergeError: When they are not of one run and one group.
    """
    groups = {(_leg(d).group, _leg(d).group_name, _leg(d).members) for d in documents}
    if len(groups) != 1:
        raise MergeError(f"expected documents of one group, got {len(groups)}")
    for about in ("id", "head_commit"):
        if len({getattr(d.run, about, None) for d in documents}) > 1:
            raise MergeError(f"the documents differ in run.{about}")
    latest: dict[str, Document] = {}
    for document in documents:
        known = latest.setdefault(_leg(document).leg_id, document)
        if _attempt(document) > _attempt(known):
            latest[_leg(document).leg_id] = document
        elif _attempt(document) == _attempt(known) and document != known:
            raise MergeError(
                f"two different documents for {_leg(document).leg_id!r} "
                f"in attempt {_attempt(document)}"
            )
    members = _leg(documents[0]).members or tuple(sorted(latest))
    return Jobs(
        documents=tuple(latest[leg] for leg in members if leg in latest),
        missing=tuple(leg for leg in members if leg not in latest),
    )


def shards(documents: Sequence[Document], coverage: Coverage | None = None) -> Document:
    """Add the shards of one test run up to one document.

    Args:
        documents: The documents of the shards, all attempts.
        coverage: Coverage of the merged raw files. Without it the figures of the
            shards are left out: totals of shards overlap and cannot be added.

    Returns:
        One document. When a shard is missing or incomplete its tests state is
        ``partial`` and the reason names the shard.

    Raises:
        MergeError: When the documents are not shards of one run and one tool.
    """
    jobs = collect(documents)
    parts, first = jobs.documents, jobs.documents[0]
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
    return replace(
        first,
        **tools,
        run=_run(parts),
        leg=Leg(leg_id=leg.group_name, key=leg.key) if leg.group_name else None,
        timing=_timing(parts),
        exit_code=_exit_code(parts),
        failed_step=next((p.failed_step for p in parts if p.failed_step), None),
        tests=_tests(jobs),
        coverage=coverage or _coverage(parts),
        artifacts=tuple(item for part in parts for item in part.artifacts),
        disagreements=tuple(notes),
    )


def joined(documents: Sequence[Document], kind: str = "failed") -> tuple[Joined, ...]:
    """Name each test once with the jobs it belongs to.

    Two entries are one only when id and message are equal. A text that was cut
    cannot be compared, so such an entry stays on its own.

    Args:
        documents: Documents of a matrix, from ``collect``.
        kind: A list of ``Tests``, such as failed, flaky or errors.

    Returns:
        The tests in the order of the jobs.
    """
    found: dict[tuple[object, ...], Joined] = {}
    for document in documents:
        leg = _leg(document).leg_id
        named: Named | None = getattr(document.tests, kind)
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


def _leg(document: Document) -> Leg:
    """Return the document's place, which merging needs."""
    if document.leg is None:
        raise MergeError("a document without a leg cannot be merged")
    return document.leg


def _attempt(document: Document) -> int:
    """Return the run attempt; a document without a run has none."""
    return document.run.attempt if document.run else 0


def _tests(jobs: Jobs) -> Tests:
    """Add the tests of the shards."""
    parts = [part.tests for part in jobs.documents]
    states = {part.state for part in parts}
    whole = {TestsState.COUNTED, TestsState.NONE_FOUND}
    gaps = [f"{leg} did not report" for leg in jobs.missing]
    if len(states) > 1 or not states & {TestsState.NOT_A_TEST_JOB}:
        gaps += [
            f"{_leg(document).leg_id}: {document.tests.reason or document.tests.state}"
            for document in jobs.documents
            if document.tests.state not in whole
        ]
    counted = [part.counts for part in parts if part.counts]
    lists = {kind: _named(parts, kind) for kind in NAMED}
    if gaps:
        members = len(jobs.documents) + len(jobs.missing)
        text = f"{len(gaps)} of {members} shards gave no full result: "
        state, reason = TestsState.PARTIAL, bounded(text + "; ".join(gaps), LONG)[0]
    else:
        state = TestsState.COUNTED if counted else parts[0].state
        reason = None
    plans = [part.plan for part in parts if part.plan]
    return Tests(
        state=state,
        reason=reason,
        counts=_add(counted) if counted else None,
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


def _coverage(parts: Sequence[Document]) -> Coverage:
    """Say why there is no coverage when the raw files were not merged."""
    states = {part.coverage.state for part in parts}
    if states == {CoverageState.NOT_REQUESTED}:
        return Coverage(state=CoverageState.NOT_REQUESTED)
    return Coverage(
        state=CoverageState.MISSING,
        reason="The coverage files of the shards were not merged",
    )


def _same_tool(name: str, parts: Sequence[Document], notes: list[Any]) -> Tool | None:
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


def _run(parts: Sequence[Document]) -> Run | None:
    """Return the run with its latest attempt; the link of one shard is not its."""
    latest = max(parts, key=_attempt).run
    if latest is None or len(parts) == 1:
        return latest
    commits = {part.run.tested_commit for part in parts if part.run}
    commit = latest.tested_commit if len(commits) == 1 else None
    return replace(latest, job_url=None, tested_commit=commit)


def _exit_code(parts: Sequence[Document]) -> int | None:
    """Return the first code that is not 0; 0 only when every shard gave it."""
    codes = [part.exit_code for part in parts]
    return next((code for code in codes if code), None if None in codes else 0)


def _timing(parts: Sequence[Document]) -> Timing | None:
    """Return the time from the first start to the last end, or the added times."""
    known = [part.timing for part in parts if part.timing]
    if len(known) < len(parts):
        return None
    clocks = {timing.measures for timing in known}
    starts = [timing.started for timing in known if timing.started]
    whole = len(starts) == len(known)
    started = min(starts, key=datetime.fromisoformat) if whole else None
    if clocks == {Clock.SUM_OF_TESTS}:
        total = sum(timing.duration_ms or 0 for timing in known)
        return Timing(started=started, duration_ms=total, measures=Clock.SUM_OF_TESTS)
    # Hours may lie between two attempts; that is no time the tests took.
    together = len({_attempt(part) for part in parts}) == 1
    if clocks != {Clock.WALL_CLOCK} or started is None or not together:
        return Timing(started=started) if started else None
    ends = [
        datetime.fromisoformat(timing.started or started)
        + timedelta(milliseconds=timing.duration_ms or 0)
        for timing in known
    ]
    elapsed = max(ends) - datetime.fromisoformat(started)
    return Timing(
        started=started,
        duration_ms=elapsed // timedelta(milliseconds=1),
        measures=Clock.WALL_CLOCK,
    )
