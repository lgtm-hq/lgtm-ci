# SPDX-License-Identifier: MIT
"""What every reader of test results finds, and how that becomes a record (#2123).

A reader fills ``Found`` with cases, one per test, in the order of the file.
``report`` counts them and names the first ones of each kind. No reader counts,
cuts or sorts by itself, so the same run gives the same record from each file.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from ..declare import (
    LONG,
    MAX_COUNT,
    MAX_LISTED,
    SHORT,
    Clock,
    TestsState,
    Word,
    bounded,
    instant,
)
from ..measured import Tool
from ..model import Timing
from ..tested import NAMED, Counts, Entry, Errors, Named, Plan, Test, Tests, most
from .places import bats_said
from .values import first_words

NAMELESS = "(no name)"


class Outcome(Word):
    """How a test ended; the words are the fields of ``Counts``."""

    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    FLAKY = "flaky"
    EXPECTED_FAILURE = "expected_failures"
    PASSED_UNEXPECTEDLY = "unexpected_passes"
    OTHER = "other"


@dataclass(frozen=True)
class Case:
    """One test, or one attempt of it."""

    outcome: Outcome
    test: Test
    #: Its attempts, when nothing but their equal name says that they are attempts.
    repeats: tuple[Case, ...] = ()


@dataclass
class About:
    """What a file says about the run, beside its tests."""

    timing: Timing | None = None
    tool: Tool | None = None
    runtime: Tool | None = None
    exit_code: int | None = None
    plan: Plan | None = None
    #: Whether the file says when a test passed on a retry.
    retries: bool = False
    #: The tool says that it failed as a whole, and nothing in the file says why.
    unexplained: str = ""


@dataclass
class Found:
    """What one file holds."""

    cases: list[Case] = field(default_factory=list)
    #: Errors outside a test, each with whether the tool counts it as a test.
    errors: list[tuple[Entry, bool]] = field(default_factory=list)
    #: Tests the file counts and does not name, and such errors outside a test.
    unnamed: Counter[Outcome] = field(default_factory=Counter)
    unnamed_errors: int = 0
    #: Why the results are not complete, or why there are none.
    gap: str = ""
    note: str = ""  # why no tests were found, or a limit of a complete result
    about: About = field(default_factory=About)

    def add(self, outcome: Outcome, **texts: Any) -> None:
        """Add a test; see ``entry`` for the texts."""
        self.cases.append(Case(outcome=outcome, test=entry(Test, **texts)))

    def outside(self, *, counted: bool = False, **texts: Any) -> None:
        """Add an error outside a test, and whether the tool counts it as a test."""
        self.errors.append((entry(Entry, **texts), counted))

    def missing(self, why: str) -> None:
        """Say why the results are not complete; the same reason is said once."""
        gaps = self.gap.split("; ") if self.gap else []
        if why not in gaps and len(gaps) < MAX_LISTED:
            self.gap = "; ".join([*gaps, why])

    def must_show(self, why: str) -> None:
        """Hold the law: a file that says something failed never looks complete.

        Args:
            why: Where the file says so. It becomes the reason why the results
                are incomplete when no failure and no error was found.
        """
        self._hold(why, Outcome.FAILED, Outcome.FLAKY, Outcome.EXPECTED_FAILURE)

    def must_fail(self, why: str) -> None:
        """Hold the law where only a failure at the end explains what is said."""
        self._hold(why, Outcome.FAILED)

    def _hold(self, why: str, *kinds: Outcome) -> None:
        """Say why the results are not complete, unless one of the kinds is there."""
        found = any(case.outcome in kinds for case in self.cases)
        if not found and not self.errors and not self.unnamed_errors:
            self.missing(why)

    def no_test(self, test: Test, *, counted: bool) -> None:
        """Add what a file writes like a test and is an error outside one."""
        error = Entry(
            id=test.id,
            file=test.file,
            line=test.line,
            message=test.message,
            cut=tuple(name for name in test.cut if name in ("id", "file", "message")),
        )
        self.errors.append((error, counted))


@dataclass(frozen=True, kw_only=True)
class Report:
    """The tests part of a record, and what else the files say about the run."""

    tests: Tests
    timing: Timing | None = None
    tool: Tool | None = None
    runtime: Tool | None = None
    exit_code: int | None = None
    #: An empty pytest invocation explains code 5 beside files with tests.
    empty_pytest: bool = False


def entry(kind: type[Any], **texts: Any) -> Any:
    """Return a named test or error whose texts a record can hold.

    An empty text was not reported. ``message`` becomes its first line, or all that
    BATS says below the place. A line or a number of attempts that cannot be true is
    left out.
    """
    values: dict[str, Any] = {}
    cut = []
    for name, value in texts.items():
        if name in ("line", "attempts"):
            known = isinstance(value, int) and 1 <= value <= MAX_COUNT
            values[name] = value if known else None
            continue
        text = value or ""
        if name == "message":
            said = bats_said(text)
            text = first_words(text) if said is None else said
        kept, changed = bounded(text, SHORT if name == "variant" else LONG)
        if changed:
            cut.append(name)
        values[name] = kept or None
    values["id"] = values.get("id") or NAMELESS
    return kind(cut=tuple(cut), **values)


def tool(name: str, version: str | None) -> Tool:
    """Return a program with the version a file gives it."""
    return Tool(name=name, version=bounded(version or "", SHORT)[0] or None)


def settle(attempts: Sequence[Case]) -> Case:
    """Return one test for all its attempts, in the order they ran.

    A test that failed and then passed is flaky: it is named with its first
    failure. Any other failure stays one, whatever followed it.
    """
    last = attempts[-1]
    if len(attempts) == 1:
        return last
    failed = [case for case in attempts if case.outcome is Outcome.FAILED]
    number = len(attempts)
    if not failed:
        return Case(last.outcome, replace(last.test, attempts=number))
    if last.outcome is Outcome.PASSED:
        return Case(Outcome.FLAKY, replace(failed[0].test, attempts=number))
    return Case(Outcome.FAILED, replace(failed[-1].test, attempts=number))


def report(found: Sequence[Found], exit_code: int | None = None) -> Report:
    """Count and name what the files of one run hold.

    Args:
        found: What each file holds.
        exit_code: The exit code of the tool, when the caller knows it.

    Returns:
        The tests of the run.
    """
    tally: Counter[Outcome] = Counter()
    named: dict[Outcome, list[Test]] = {}
    for item in found:
        tally.update(item.unnamed)
    for case in _cases(found, exit_code):
        tally[case.outcome] += 1
        listed = named.setdefault(case.outcome, [])
        if len(listed) < most(str(case.outcome)):
            listed.append(case.test)
    retries = any(item.about.retries for item in found) or tally[Outcome.FLAKY]
    counts = Counts(
        passed=tally[Outcome.PASSED],
        failed=tally[Outcome.FAILED],
        skipped=tally[Outcome.SKIPPED],
        flaky=tally[Outcome.FLAKY] if retries else None,
        expected_failures=tally[Outcome.EXPECTED_FAILURE] or None,
        unexpected_passes=tally[Outcome.PASSED_UNEXPECTEDLY] or None,
        other=tally[Outcome.OTHER] or None,
    )
    errors = [error for item in found for error, _ in item.errors]
    counted = sum(counted for item in found for _, counted in item.errors)
    unnamed = sum(item.unnamed_errors for item in found)
    state, reason = _state(found, exit_code, some=bool(counts.total or counted))
    lists: dict[str, Any] = {
        kind: Named(
            tests=tuple(named.get(Outcome(kind), ())),
            omitted=tally[Outcome(kind)] - len(named.get(Outcome(kind), ())),
        )
        for kind in NAMED
        if tally[Outcome(kind)]
    }
    return Report(
        tests=Tests(
            state=state,
            reason=reason,
            counts=None if state is TestsState.NONE_FOUND else counts,
            plan=found[0].about.plan if len(found) == 1 else None,
            errors=(
                Errors(
                    tests=tuple(errors[:MAX_LISTED]),
                    omitted=max(0, len(errors) - MAX_LISTED) + unnamed,
                    counted=counted,
                )
                if errors or unnamed
                else None
            ),
            **lists,
        ),
        timing=_timing(found),
        tool=_same([item.about.tool for item in found]),
        runtime=_same([item.about.runtime for item in found]),
        exit_code=_exit_code(found),
        empty_pytest=state is TestsState.COUNTED and _empty_pytest(found),
    )


def _cases(found: Sequence[Found], exit_code: int | None) -> list[Case]:
    """Return the tests, and take equal names for a retry only when the run fits.

    The rule is in docs/contract/results-v2-readers.md. Read as retries, the
    results must explain the exit code. Else each test case is a test of its own,
    so that a retry nobody confirmed never hides a failure.
    """
    cases = [case for item in found for case in item.cases]
    code = _exit_code(found) if exit_code is None else exit_code
    failed = any(case.outcome is Outcome.FAILED for case in cases)
    if code == 0 or (
        code is not None
        and (failed or any(i.errors or i.unnamed_errors for i in found))
    ):
        return cases
    return [part for case in cases for part in case.repeats or (case,)]


def _empty(item: Found) -> bool:
    """Tell whether a file has neither tests nor errors."""
    return not (
        item.cases or item.unnamed.total() or item.errors or item.unnamed_errors
    )


def _empty_pytest(found: Sequence[Found]) -> bool:
    """Did an empty invocation explain pytest's no-collection exit?"""
    return any(item.about.exit_code == 5 and _empty(item) for item in found)


def _state(
    found: Sequence[Found], exit_code: int | None, *, some: bool
) -> tuple[TestsState, str | None]:
    """Return what is known about the tests, and why it is not everything.

    A tool can fail although every test passed, as with a missed coverage threshold.
    An exit code that is not 0 says so in the record; without one this is a gap.
    """
    gaps = [item.gap for item in found if item.gap]
    code = _exit_code(found) if exit_code is None else exit_code
    if not code or (code == 5 and some and _empty_pytest(found)):
        gaps += [item.about.unexplained for item in found if item.about.unexplained]
    if gaps:
        return TestsState.PARTIAL, bounded("; ".join(gaps))[0]
    if some:
        empty = sum(map(_empty, found))
        noun = "file" if empty == 1 else "files"
        notes = list(
            dict.fromkeys(item.note for item in found if item.note and not _empty(item))
        )
        if empty:
            notes.append(f"{empty} {noun} held no tests")
        return TestsState.COUNTED, bounded("; ".join(notes))[0] or None
    nothing = next((item.note for item in found if item.note), "")
    return TestsState.NONE_FOUND, bounded(nothing)[0] or None


def _same(tools: list[Tool | None]) -> Tool | None:
    """Return the tool when every file names the same one."""
    return tools[0] if len(set(tools)) == 1 else None


def _exit_code(found: Sequence[Found]) -> int | None:
    """Return the exit code of the tool, when its one file has a possible one."""
    code = found[0].about.exit_code if len(found) == 1 else None
    return code if code is not None and 0 <= code < 2**32 else None


def _timing(found: Sequence[Found]) -> Timing | None:
    """Return the time of one file, or the added times of several.

    Files of one run can overlap in time, so their sum is no wall clock. When
    one of them has no time, the time of the run is not known.
    """
    known = [item.about.timing for item in found if item.about.timing]
    if len(found) == 1 or len(known) < len(found):
        return known[0] if known and len(found) == 1 else None
    starts = [timing.started for timing in known if timing.started]
    times = [t.duration_ms for t in known if t.duration_ms is not None]
    if len(times) < len(known) or sum(times) > MAX_COUNT:
        return None
    return Timing(
        started=min(starts, key=instant) if len(starts) == len(known) else None,
        duration_ms=sum(times),
        measures=Clock.SUM_OF_TESTS,
    )
