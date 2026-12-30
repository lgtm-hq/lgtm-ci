# SPDX-License-Identifier: MIT
"""Check a JUnit file's own totals against its test cases (#2123).

The test cases are the truth; the totals only show whether some are missing.
Real tools count differently, and only the differences below are accepted. Each
comes from a real file in the tests. Any other makes the file unreadable.

===================== =====================================================
``tests`` is          because
===================== =====================================================
less the reruns       pytest counts a retried test once and writes every
                      attempt, the failed ones without a result
less the pairs        older pytest counts a test that failed and then broke
                      in its tear-down once and writes it twice
more, up to the       pytest counts an ``xfail`` raised in a tear-down as one
tear-down xfails      more test (#1832)
less the skipped      Swift Testing leaves skipped tests out, and gives them
                      no time
less the outside      gotestsum, Mocha's xunit and jest-junit write a broken
                      package, set-up or file as a test case and do not
                      count it
the direct children   node:test counts a suite inside a suite as one test
more, by the skipped  mocha-junit-reporter counts skipped tests and does not
of the whole file     write them
less some that took   jest-junit writes ``test.todo`` like a passed test and
no time               does not count it
===================== =====================================================

``failures`` and ``errors`` may count cases or elements (googletest writes one
element per assertion), and one may hold both (Mocha's xunit).
"""

from __future__ import annotations

from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from importlib import import_module
from typing import Any

from .junit_tree import FAILED_AGAIN, FAILURES, PASSED_LATER, SKIPPED, Suite, TestCase
from .places import is_file, outside
from .values import Unreadable, agree, number, xml

old: Any = import_module("junit_case")
KINDS = {
    "failures": ("failure",),
    "errors": ("error",),
    "skipped": (SKIPPED,),
    "flakes": PASSED_LATER,
}


@dataclass
class Reading:
    """How the test cases of one suite are to be read."""

    #: A test case after an equal one without a result is its next attempt.
    reruns: bool = False
    #: The tear-down error of a failed test is counted as one more test.
    pairs_counted: bool = True
    #: What is outside a test is not counted as one.
    outside_uncounted: bool = False
    #: Skipped tests that look like passed ones (``test.todo``).
    todo: int = 0


@dataclass
class Checked:
    """A checked suite: how to read it, and its totals for the suite around it."""

    suite: Suite
    reading: Reading
    tests: int
    #: The checked suites in it, in the order of the file.
    inner: list[Checked] = field(default_factory=list)
    totals: dict[str, int] = field(default_factory=dict)
    #: Cases outside a test that no total of this suite counts.
    hidden: int = 0
    #: Tests that are counted and not written.
    unwritten: int = 0


def is_pair(before: TestCase, case: TestCase) -> bool:
    """Tell whether a case is the tear-down error of the failed test before it."""
    first = {result.kind for result in before.results}
    then = {result.kind for result in case.results}
    said = case.results[0].message if case.results else ""
    return (
        before.key == case.key
        and "failure" in first
        and then == {"error"}
        and said.startswith("failed on teardown")
    )


def failed(case: TestCase) -> bool:
    """Tell whether a case has a failure or an error, of any attempt but a passed."""
    return bool(case.of(*FAILURES, *FAILED_AGAIN))


def is_package(case: TestCase) -> bool:
    """Tell whether a case is a Go package that failed, as gotestsum writes it."""
    return case.name == "TestMain" and not case.classname


def names_file(case: TestCase, suite: Suite) -> bool:
    """Tell whether a case bears the name of its own file, which did not load."""
    holders = suite.attrs.get("name"), case.attrs.get("file")
    return failed(case) and is_file(case.name, *holders)


def is_outside(case: TestCase, suite: Suite) -> bool:
    """Tell whether a failed case is by its name no test."""
    named = is_package(case) or outside(case.name)
    return failed(case) and (named or names_file(case, suite))


def _aside(suite: Suite, reading: Reading, *kinds: str) -> int:
    """Count the own cases of a suite, all or of one kind, that it does not count."""
    if not reading.outside_uncounted:
        return 0
    cases = [case for case in suite.cases if is_outside(case, suite)]
    return sum(not kinds or bool(case.of(*kinds)) for case in cases)


def check(root: Suite) -> Checked:
    """Check a whole file.

    Args:
        root: The root suite.

    Returns:
        How to read each suite, and how many skipped tests the file leaves out.

    Raises:
        Unreadable: When a total differs in no known way.
    """
    checked = _part(root)
    _comments(root)
    missing = checked.unwritten
    if missing:
        written = sum(bool(c.of(SKIPPED)) for s in root.walk() for c in s.cases)
        if root.count("skipped") != written + missing:
            raise Unreadable(f"{missing} test(s) are counted and not in the report")
    return checked


def _comments(root: Suite) -> None:
    """Check the totals that node:test writes as comments.

    Its XML turns a test with tests in it into a suite, so such a test is in the
    totals and not in the file.
    """
    said = {}
    for name, value in root.comments.items():
        if name != "duration_ms":
            if not value.isdigit() or len(value) > 9:
                raise Unreadable(f"{name} is not a whole number of nine digits")
            said[name] = int(value)
    cases = [case for suite in root.walk() for case in suite.cases]
    todo = [c for c in cases if any(r.attrs.get("type") == "todo" for r in c.results)]
    held = {
        ("tests",): len(cases),
        ("fail", "cancelled"): sum(map(failed, cases)) - sum(map(failed, todo)),
        ("skipped", "todo"): sum(bool(case.of(SKIPPED)) for case in cases),
        ("pass",): sum(not case.results for case in cases),
    }
    inner = sum(1 for _ in root.walk()) - 1
    parents = inner - said.get("suites", 0)
    if parents < 0:
        agree("suites", said["suites"], inner)
    for names, least in held.items():
        # node:test writes them all, so one that is gone counts as 0 and is missed.
        whole = sum(said.get(name, 0) for name in names)
        if said.keys() & set(names) and not least <= whole <= least + parents:
            agree(" and ".join(n for n in names if n in said), whole, least)
    if "suites" in said and "tests" in said:
        agree("tests", said["tests"], len(cases) + parents)


def _part(suite: Suite) -> Checked:
    """Check a suite and all suites in it."""
    inner = [_part(item) for item in suite.suites]
    unwritten = sum(item.unwritten for item in inner)
    held = len(suite.cases) + sum(item.tests for item in inner)
    declared = suite.count("tests")
    reading, extra = Reading(), 0
    if declared is not None and declared != held:
        reading, extra = _explain(suite, declared - held, inner)
    checked = Checked(
        suite=suite,
        reading=reading,
        inner=inner,
        tests=held if declared is None else declared,
        hidden=_aside(suite, reading) + sum(item.hidden for item in inner),
        unwritten=unwritten + extra,
    )
    _results(checked)
    return checked


def _explain(suite: Suite, gap: int, inner: list[Checked]) -> tuple[Reading, int]:
    """Return the known reason why ``tests`` is ``gap`` above the cases held."""
    for gaps, reading in _known_gaps(suite, inner):
        if gap != 0 and gap in gaps:
            return reading, 0
    if gap > 0 and "skipped" not in suite.attrs:
        return Reading(), gap  # Mocha's reporter; the root says how many
    idle = sum(not case.results and no_time(case) for case in suite.cases)
    skipped = sum(bool(case.of(SKIPPED)) for case in suite.cases)
    if 0 < -gap <= idle and suite.count("skipped") == skipped:
        return Reading(todo=-gap), 0
    declared = suite.count("tests") or 0
    known = [_known(case) for case in suite.cases]
    raise Unreadable(
        f"tests={declared} but the report holds {declared - gap} test(s)",
        old.teardown_skip_cause(known, gap, xml.safe_name),
    )


def _known_gaps(
    suite: Suite, inner: list[Checked]
) -> Iterator[tuple[Collection[int], Reading]]:
    """Give each known difference of a suite and how to read the suite then."""
    cases = suite.cases
    reruns, pairs = _repeats(cases)
    if reruns:
        yield [-reruns], Reading(reruns=True)
        yield [-reruns - pairs], Reading(reruns=True, pairs_counted=False)
    yield [-pairs], Reading(pairs_counted=False)
    known = [_known(case) for case in cases]
    certain = sum(case.teardown_xfail for case in known)
    possible = sum(case.last_xfail for case in known)
    if possible and _by_element(suite):
        yield range(certain, possible + 1), Reading()
        if reruns:
            yield range(certain - reruns, possible - reruns + 1), Reading(reruns=True)
    left_out = [case for case in cases if case.of(SKIPPED)]
    if not any("time" in case.attrs for case in left_out):
        yield [-len(left_out)], Reading()
    broken = sum(is_outside(case, suite) for case in cases)
    yield [-broken], Reading(outside_uncounted=True)
    # node:test: each suite in this one is one test.
    yield [len(inner) - sum(item.tests for item in inner)], Reading()


def _results(checked: Checked) -> None:
    """Check the totals of failures, errors and skipped tests."""
    suite = checked.suite
    allowed = {name: _allowed(checked, name) for name in KINDS}
    for name in KINDS:
        declared = suite.count(name)
        checked.totals[name] = _sum(checked, name) if declared is None else declared
    failures, errors = suite.count("failures"), suite.count("errors")
    swapped = False
    if failures is not None and errors is not None and not (failures and errors):
        both = {a + b for a in allowed["failures"] for b in allowed["errors"]}
        swapped = failures + errors in both
    for name, values in allowed.items():
        declared = suite.count(name)
        fits = declared is None or declared in values
        if not fits and (name in ("skipped", "flakes") or not swapped):
            raise Unreadable(
                f"{name}={declared} but the report holds {_sum(checked, name)} test"
                f" case(s) with <{KINDS[name][0]}>"
            )


def _sum(checked: Checked, name: str) -> int:
    """Return how many cases of one kind a suite and the suites in it hold."""
    own = sum(bool(case.of(*KINDS[name])) for case in checked.suite.cases)
    loose = sum(result.kind in KINDS[name] for result in checked.suite.loose)
    return own + loose + sum(item.totals[name] for item in checked.inner)


def _allowed(checked: Checked, name: str) -> set[int]:
    """Return the totals of one kind that real tools write for a suite."""
    found = _sum(checked, name)
    nested = sum(item.totals[name] for item in checked.inner)
    elements = sum(len(case.of(*KINDS[name])) for case in checked.suite.cases)
    # node:test counts a suite inside this one as one failure.
    suites = sum(bool(item.totals[name]) for item in checked.inner)
    allowed = {found, nested + elements, found - nested + suites}
    if name == "skipped":
        # Mocha's xunit works its skipped tests out from its other totals.
        aside = _aside(checked.suite, checked.reading)
        return allowed | {found + checked.unwritten, found - aside}
    if name == "flakes":
        return {found}
    if name == "failures":
        aside = _aside(checked.suite, checked.reading, *KINDS[name])
        inner = sum(item.hidden for item in checked.inner)
        return allowed | {found - aside, found + inner}
    # gotestsum: a package that does not build is an error of the root.
    return allowed | set(range(found, found + checked.hidden + 1))


def _repeats(cases: list[TestCase]) -> tuple[int, int]:
    """Count cases that repeat one without a result, and tear-down errors."""
    reruns = pairs = 0
    last: dict[tuple[str | None, ...], TestCase] = {}
    for case in cases:
        before = last.get(case.key)
        if before is not None:
            pairs += is_pair(before, case)
            reruns += not before.results
        last[case.key] = case
    return reruns, pairs


def _known(case: TestCase) -> Any:
    """Return the case as today's reader knows it, for pytest's tear-downs."""
    kinds = [r for r in case.results if r.kind in (*FAILURES, SKIPPED)]
    last = kinds[-1] if kinds else None
    skip = last.attrs.get("type", "") if last and last.kind == SKIPPED else ""
    return old.Case(case.name, last_type=skip, elements=len(kinds))


def _by_element(suite: Suite) -> bool:
    """Tell whether every total is there and counts elements, as pytest's do."""
    return all(
        suite.count(name) == sum(len(case.of(*KINDS[name])) for case in suite.cases)
        for name in ("failures", "errors", "skipped")
    )


def no_time(case: TestCase) -> bool:
    """Tell whether a case took no time at all."""
    return number(case.attrs.get("time", "")) == 0
