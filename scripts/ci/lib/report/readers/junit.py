# SPDX-License-Identifier: MIT
"""Read JUnit XML as real tools write it (#2123).

The file is read by its structure; no count and no name depends on which tool
wrote it. Only the stack in a message does (``junit_tool.py``). ``junit_totals.py``
lists where tools count differently.

Test cases with the same class, name, file and line in one suite:

- after a failure, the next one may be the next attempt. This is how gotestsum
  and Gradle write a retry, and also what two tests with one name look like. The
  exit code of the run decides (docs/contract/results-v2-readers.md);
- after a passed one it is another test with the same name, unless the suite
  counts the two as one, as pytest does for a retry;
- a tear-down error of pytest after the test's own failure is an error beside it;
- what is no test is never an attempt. Each broken set-up is an error, and a file
  that did not load is one, although jest-junit writes it twice.

``<error>`` is a failed test, as ``<failure>`` is: most tools use it for an
exception in the test. It is an error outside a test when the file says so: by
pytest's own words, a name that tools give to a broken set-up, or a test that
bears the name of its file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any

from ..declare import LONG
from ..model import Timing
from ..tested import Test
from .forms import GO, PLAYWRIGHT, PYTHON, Forms, without_stack
from .gather import About, Case, Found, Outcome, entry, settle, tool
from .junit_tool import forms_of, forms_of_file, forms_of_suite, untitled
from .junit_totals import (
    Checked,
    check,
    failed,
    is_outside,
    is_package,
    is_pair,
    names_file,
    no_time,
)
from .junit_tree import (
    FAILED_AGAIN,
    FAILURES,
    PASSED_LATER,
    SKIPPED,
    Result,
    Suite,
    TestCase,
    parse,
)
from .messages import fuller, pytest_said, together, unshortened
from .places import (
    go_broken,
    go_log,
    go_said,
    spot,
    where,
)
from .values import installed, number, timing, utc

XFAILED = ("pytest.xfail", "XFAIL")
#: Marks whose message is the author's reason; unittest writes the failure there.
REASONED = ("pytest.xfail", "todo")
OUTSIDE_WORDS = ("failed on setup with ", "failed on teardown with ")
COLLECTION = "collection failure"
LOADER = "unittest.loader._FailedTest"
RUNTIMES = {"go.version": "Go", "java.version": "Java"}


@dataclass
class _Attempts:
    """The test cases that belong to one test."""

    cases: list[TestCase]
    read: list[Case]
    #: Whether only the equal name says that they belong together.
    by_name: bool = False
    beside: list[TestCase] = field(default_factory=list)


def read(raw: bytes, root: str | None = None, tool_name: str | None = None) -> Found:
    """Read a report.

    Args:
        raw: The content of the file.
        root: The job's workspace; paths below it become relative to it.
        tool_name: The caller's name of the tool, for a file that does not say it.

    Returns:
        What the file holds.
    """
    tree = parse(raw)
    checked = check(tree)
    found = Found(about=About(timing=_time(tree)))
    if checked.unwritten:
        found.unnamed[Outcome.SKIPPED] = checked.unwritten
    _Suite(found, checked, root, forms_of_file(tree, tool_name)).add()
    found.about.retries = any("flakes" in suite.attrs for suite in tree.walk())
    totals = [tree.comments.get(name, "0") for name in ("fail", "cancelled")]
    for suite in tree.walk():
        totals += [suite.attrs.get(name, "0") for name in ("failures", "errors")]
    if any(total.strip(" 0") for total in totals):
        found.must_show("the totals count a failed test that is not in the file")
    for name, language in RUNTIMES.items():
        versions = {s.properties[name] for s in tree.walk() if name in s.properties}
        if len(versions) == 1 and "" not in versions:
            found.about.runtime = tool(language, versions.pop())
    return found


class _Suite:
    """Adds the tests of one suite and of the suites in it."""

    def __init__(
        self, found: Found, checked: Checked, root: str | None, forms: Forms
    ) -> None:
        self.found = found
        self.checked = checked
        self.root = root
        self.forms = forms
        #: How many skipped tests that look like passed ones are still to come.
        self.todo = checked.reading.todo
        # Vitest writes a group whose hook failed beside the tests in it.
        self.groups = {
            case.name[: match.start()]
            for case in checked.suite.cases
            for match in re.finditer(" > ", case.name[:LONG])
        }

    def add(self) -> None:
        """Add all of them in the order of the file."""
        inner, tests = iter(self.checked.inner), self.tests()
        for result in self.checked.suite.loose:
            if result.kind != SKIPPED:
                name = self.checked.suite.attrs.get("name")
                self.found.outside(id=name, message=result.message)
        for item in self.checked.suite.items:
            if isinstance(item, Suite):
                forms = forms_of_suite(item, self.forms)
                _Suite(self.found, next(inner), self.root, forms).add()
            elif id(item) in tests:
                self._add(tests[id(item)])

    def tests(self) -> dict[int, _Attempts]:
        """Return each test with all its attempts, by its first test case."""
        tests: dict[int, _Attempts] = {}
        latest: dict[tuple[str | None, ...], _Attempts] = {}
        suite = self.checked.suite
        for case in suite.cases:
            known = latest.get(case.key)
            if known is not None and is_pair(known.cases[-1], case):
                known.beside.append(case)
            elif known and names_file(known.cases[-1], suite) and failed(case):
                continue
            elif known is not None and self._again(known, case):
                known.cases.append(case)
                known.read.append(self._read(case))
            else:
                new = _Attempts(cases=[case], read=[self._read(case)])
                latest[case.key] = tests[id(case)] = new
        return tests

    def _again(self, known: _Attempts, case: TestCase) -> bool:
        """Tell whether a test case with the same name is the next attempt."""
        before = known.read[-1]
        if before.outcome is Outcome.PASSED and self.checked.reading.reruns:
            # The failure of this attempt is not in the file; that it failed is.
            known.read[-1] = Case(Outcome.FAILED, before.test)
            return True
        if before.outcome is not Outcome.FAILED or any(
            failed(item) and self._is_outside(item) for item in (known.cases[-1], case)
        ):
            return False
        known.by_name = True
        return True

    def _add(self, test: _Attempts) -> None:
        """Add one test, or what is written like one."""
        case, settled = test.cases[-1], settle(test.read)
        ended = test.read[-1]
        if not test.by_name and ended.outcome is not Outcome.PASSED:
            # The suite counts these as one test, so its last attempt is its end.
            number_run = settled.test.attempts or ended.test.attempts
            settled = Case(ended.outcome, replace(ended.test, attempts=number_run))
        if test.by_name:
            settled = replace(settled, repeats=tuple(test.read))
        reading = self.checked.reading
        if settled.outcome is Outcome.FAILED and self._is_outside(case):
            counted = not (
                reading.outside_uncounted and is_outside(case, self.checked.suite)
            )
            self.found.no_test(settled.test, counted=counted)
        elif settled.outcome is Outcome.PASSED and self.todo and no_time(case):
            # Which of the passed tests it is cannot be told, so it gets no name.
            self.found.unnamed[Outcome.SKIPPED] += 1
            self.todo -= 1
        else:
            self.found.cases.append(settled)
        for error in test.beside:
            read_one = self._read(error).test
            self.found.no_test(read_one, counted=reading.pairs_counted)

    def _is_outside(self, case: TestCase) -> bool:
        """Tell whether a failed case is no test but a file or a set-up."""
        failures = case.of(*FAILURES, *FAILED_AGAIN)
        said = failures[-1].message if failures else ""
        return (
            is_outside(case, self.checked.suite)
            or case.classname == LOADER
            or case.name in self.groups
            or said == COLLECTION
            or said.startswith(OUTSIDE_WORDS)
        )

    def _read(self, case: TestCase) -> Case:
        """Return one test case with its outcome and its texts."""
        suite = self.checked.suite
        kind, results = _outcome(case)
        place, texts, short = None, _reasons(case, kind, self.forms), False
        if failed(case) or (results and "reason" not in texts):
            told = [_failure(one, self.forms, case, suite) for one in results]
            place, short = told[0][0], any(cut for *_, cut in told)
            texts["message"] = together(said for _, said, _ in told)
        named = _file(case, suite)
        if place is None and named and "line" in case.attrs:
            place = (named, int(number(case.attrs["line"]) or 0))
        if named and (place is None or "/" not in place[0]):
            place = (named, place[1] if place else 0)
        if case.of(*PASSED_LATER, *FAILED_AGAIN):
            texts["attempts"] = 1 + len(case.of(*PASSED_LATER, *FAILED_AGAIN))
        test = entry(
            Test,
            id=suite.attrs.get("name") if is_package(case) else _id(case),
            suite=suite.attrs.get("name") if _repeats(case) else case.classname,
            name=case.name,
            **where(place, self.root),
            **texts,
        )
        if short and "message" not in test.cut:
            test = replace(test, cut=(*test.cut, "message"))
        return Case(outcome=kind, test=test)


def _reasons(case: TestCase, kind: Outcome, suite: Forms) -> dict[str, Any]:
    """Return why a test was skipped or was expected to fail, when it says so."""
    if kind is Outcome.SKIPPED:
        return {"reason": _reason(case.of(SKIPPED)[0], suite, case)}
    marks = [r for r in case.of(SKIPPED) if r.attrs.get("type") in REASONED]
    if kind is Outcome.EXPECTED_FAILURE and marks:
        return {"reason": _reason(marks[0], suite, case)}
    return {}


def _repeats(case: TestCase) -> bool:
    """Tell whether the class says nothing that the name does not say too."""
    return not case.classname.strip() or case.classname in case.name


def _id(case: TestCase) -> str:
    """Return class and name, or the name alone when it says the class already."""
    if not case.name.strip():
        return case.classname
    return case.name if _repeats(case) else f"{case.classname}::{case.name}"


def _outcome(case: TestCase) -> tuple[Outcome, list[Result]]:
    """Return how a test case ended and the results that say so."""
    skipped = case.of(SKIPPED)
    failures = case.of(*FAILURES) or case.of(*FAILED_AGAIN)
    if failures:
        if any(result.attrs.get("type") == "todo" for result in skipped):
            # A test marked as to do may fail: the run does not fail with it.
            return Outcome.EXPECTED_FAILURE, [*failures]
        return Outcome.FAILED, failures
    earlier = case.of(*PASSED_LATER)
    if earlier:
        return Outcome.FLAKY, earlier
    declared = [r for r in skipped if r.attrs.get("type") in XFAILED]
    if declared:
        return Outcome.EXPECTED_FAILURE, declared
    return (Outcome.SKIPPED, skipped) if skipped else (Outcome.PASSED, [])


def _failure(
    result: Result, around: Forms, case: TestCase, suite: Suite
) -> tuple[tuple[str, int] | None, str, bool]:
    """Return one of the failures of a test, for a test can have several.

    Args:
        result: The failure.
        around: The forms of its suite.
        case: Its test case.
        suite: Its suite.

    Returns:
        Where the test failed, what it said, and whether a part of that is missing.
    """
    forms = forms_of(result, around, case)
    if forms is PLAYWRIGHT and (below := untitled(result.text, case)):
        result = Result(result.kind, result.attrs, [below])
    message, short = unshortened(result.message, result.text)
    return *_said(result, message, forms, case, suite), short


def _said(
    result: Result, message: str, forms: Forms, case: TestCase, suite: Suite
) -> tuple[tuple[str, int] | None, str]:
    """Return where a test failed and what it said, from its whole ``message``."""
    go = go_broken if is_package(case) else go_said
    if forms is GO and (said := go(result.text)):
        return said[0], without_stack(said[1], forms)
    names = [suite.attrs.get("name", "")]
    if not _repeats(case):
        names.append(case.classname)
    if "." in case.name and " " not in case.name.partition("(")[0]:
        names.append(case.name.partition("(")[0])
    place = spot(
        f"{result.attrs.get('message', '')}\n{result.text}", _file(case, suite), names
    )
    if result.message.strip() == COLLECTION:
        return place, pytest_said(result.text) or fuller(message, result.text, forms)
    if result.message is result.text:
        lines = result.text.lstrip().split("\n", 1)
        repeats = len(lines) == 2 and lines[0].strip() == _id(case)
        # PHPUnit names the test in the first line.
        return place, without_stack(lines[1] if repeats else result.text, forms)
    if case.classname == LOADER:  # unittest puts the stack into the message
        return place, without_stack(message, PYTHON)
    return place, fuller(message, result.text, forms)


def _file(case: TestCase, suite: Suite) -> str:
    """Return the file the report names for a test case or its suite."""
    file = case.attrs.get("file") or suite.attrs.get("file", "")
    return "" if installed(file) else file


def _reason(result: Result, suite: Forms, case: TestCase) -> str:
    """Return why a test was skipped or declared to fail, as a whole."""
    go = forms_of(result, suite, case) is GO and go_said(result.message)
    logged = go_log(result.message) if go else []
    if logged:
        return logged[-1][1]
    marked = result.attrs.get("type") == "todo" and result.message == "true"
    return "todo" if marked else result.message.strip()


def _time(tree: Suite) -> Timing | None:
    """Return start and duration: of the root, or of the only suite in it."""
    suites = tree.suites
    holder = suites[0] if len(suites) == 1 and "time" not in tree.attrs else tree
    seconds, reported = number(holder.attrs.get("time", "")), holder.attrs.get("time")
    if "duration_ms" in tree.comments:
        reported = tree.comments["duration_ms"]
        milliseconds = number(reported)
        seconds = None if milliseconds is None else milliseconds / 1000
    started = utc(tree.attrs.get("timestamp"))
    known = {id(suite): utc(suite.attrs.get("timestamp")) for suite in suites}
    if started is None and all(known[id(suite)] for suite in suites if suite.items):
        started = min(filter(None, known.values()), default=None)
    return timing(seconds=seconds, reported=reported, started=started)
