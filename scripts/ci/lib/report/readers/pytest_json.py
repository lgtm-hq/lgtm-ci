# SPDX-License-Identifier: MIT
"""Read the JSON report of pytest (pytest-json-report) (#2123).

The file has one entry per test with the outcome of its set-up, call and
tear-down, and one per collected module. What it leaves out stays out: the
attempts before a rerun, and the reason of an ``xfail`` mark. pytest's JUnit file has
that reason; ``with_reasons`` takes it from there.

Known difference to the file's own totals: a module skipped as a whole is a
skipped test for pytest's terminal and JUnit file, and here, but is not in
``summary``.
"""

from __future__ import annotations

import ast
import posixpath
import re
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from typing import Any

from ..declare import Clock
from ..tested import Tests
from . import junit
from .gather import About, Found, Outcome, tool
from .messages import as_given, pytest_said
from .values import (
    Unreadable,
    agree,
    count,
    epoch,
    inside,
    installed,
    load,
    may,
    need,
    objects,
    timing,
    within,
)

OUTCOMES = {
    "passed": Outcome.PASSED,
    "failed": Outcome.FAILED,
    "skipped": Outcome.SKIPPED,
    "xfailed": Outcome.EXPECTED_FAILURE,
    "xpassed": Outcome.PASSED_UNEXPECTEDLY,
}
STAGES = ("setup", "call", "teardown")
#: How a stage of a test that did not fail can end; pytest has no other word.
FINE = ("passed", "skipped", None)
XFAILED = "_pytest.outcomes.XFailed: "
MAX_LITERAL = 10_000
MAX_CODE = 255


def read(raw: bytes, root: str | None = None) -> Found:
    """Read a report.

    Args:
        raw: The content of the file.
        root: The job's workspace; paths below it become relative to it.

    Returns:
        What the file holds.
    """
    data = load(raw)
    tests = objects(data, "tests")
    code = may(data, "exitcode", int)
    if code is not None and not 0 <= code <= MAX_CODE:
        raise Unreadable(f"exitcode is {str(code)[:20]}, outside 0 to {MAX_CODE}")
    about = About(retries=True, exit_code=code)
    found = Found(about=about)
    places = _Places(base=may(data, "root", str) or "", root=root)
    for collector in objects(data, "collectors"):
        _collector(found, collector, places)
    for test in tests:
        _Test(found, test, places).add()
    _summary(found, data, tests)
    seconds = may(data, "duration", Decimal)
    created = may(data, "created", Decimal)
    about.timing = timing(
        seconds=seconds,
        reported=str(seconds),
        finished=epoch(created * 1000) if created is not None else None,
        measures=Clock.WALL_CLOCK,
    )
    _environment(about, may(data, "environment", dict) or {})
    return found


def _summary(found: Found, data: dict[str, Any], tests: list[dict[str, Any]]) -> None:
    """Check totals and exit status, also for a summary with no test names."""
    about = found.about
    summary = need(data, "summary", dict)
    seen = Counter(need(test, "outcome", str) for test in tests)
    total, kinds = count(summary, "total"), {*seen, *OUTCOMES, "error", "rerun"}
    if total is None:
        raise Unreadable(
            "summary.total is missing; pytest-json-report always writes it"
        )
    if "tests" in data:
        agree("summary.total", total, len(tests))
        for outcome in kinds:
            agree(f"summary.{outcome}", count(summary, outcome) or 0, seen[outcome])
    else:
        _numbers(found, summary, total)
    unnamed = found.unnamed[Outcome.FAILED] or found.unnamed_errors
    empty = about.exit_code == 5 and not total
    if about.exit_code and not (empty or seen["failed"] or unnamed or found.errors):
        about.unexplained = f"the pytest report gives exit code {about.exit_code}"
    not_run = _not_run(summary, total)
    if not_run:
        found.missing(not_run)


def _numbers(found: Found, summary: dict[str, Any], total: int) -> None:
    """Count the tests of ``--json-report-summary``, which names none."""
    numbers = {
        name: count(summary, name) or 0 for name in (*OUTCOMES, "error", "rerun")
    }
    agree("summary.total", total, sum(numbers.values()))
    found.unnamed.update({kind: numbers[name] for name, kind in OUTCOMES.items()})
    found.unnamed_errors = numbers["error"]
    if numbers["rerun"]:
        found.missing(f"how {numbers['rerun']} repeated tests ended is not told")


def _not_run(summary: dict[str, Any], ran: int) -> str:
    """Say how many collected tests did not run, as after an import error."""
    collected = count(summary, "collected") or 0
    collected -= count(summary, "deselected") or 0
    if collected <= ran:
        return ""
    return f"{collected - ran} of {collected} collected tests did not run"


class _Places:
    """Where a test failed: its own file first, then the crash, then its start."""

    def __init__(self, base: str, root: str | None) -> None:
        self.base = base
        self.root = root

    def path(self, name: str) -> str:
        """Return a path of the report as a path in the repository."""
        return within(posixpath.join(self.base, name), self.root, self.base)

    def of(
        self, nodeid: str, stage: dict[str, Any], start: int | None
    ) -> dict[str, Any]:
        """Return file and line of one stage of a test."""
        own = nodeid.partition("::")[0]
        crash = may(stage, "crash", dict) or {}
        for entry in [*reversed(objects(stage, "traceback")), crash]:
            path = inside(may(entry, "path", str) or "", self.base)
            if path and (path == own or own.endswith(f"/{path}")):
                return {"file": self.path(own), "line": may(entry, "lineno", int)}
        path = may(crash, "path", str) or ""
        if path.startswith(f"{self.base}/") and not installed(path):
            return {"file": self.path(path), "line": may(crash, "lineno", int)}
        return {"file": self.path(own), "line": None if start is None else start + 1}


class _Test:
    """One test with the outcome of each of its stages."""

    def __init__(self, found: Found, test: dict[str, Any], places: _Places) -> None:
        self.found = found
        self.places = places
        self.outcome = need(test, "outcome", str)
        self.start = may(test, "lineno", int)
        nodeid = need(test, "nodeid", str)
        suite, _, name = nodeid.rpartition("::")
        self.names = {"id": nodeid, "suite": suite, "name": name}
        self.stages = {name: may(test, name, dict) or {} for name in STAGES}

    def add(self) -> None:
        """Add the test, and the error of its set-up or tear-down."""
        if self.outcome == "error":
            self.add_error()
            return
        if self.outcome == "rerun":
            self.add_rerun()
            return
        kind = OUTCOMES.get(self.outcome, Outcome.OTHER)
        told = [name for name in STAGES if self._ended(name) in ("failed", "skipped")]
        stage = told[0] if told else "call"
        message = _message(self.stages[stage])
        if kind is Outcome.SKIPPED:
            self.found.add(kind, **self.names, **self._place({}), reason=message)
        elif kind is Outcome.EXPECTED_FAILURE:
            reason = may(self.stages[stage], "wasxfail", str)
            if reason is None and message.startswith(XFAILED):
                reason, message = message.removeprefix(XFAILED), ""
            self._add(kind, stage, message=message, reason=reason)
        else:
            self._add(kind, stage, message=message)
        if kind is not Outcome.FAILED:
            # The file calls the test something else, and a stage failed all the same.
            for name in STAGES:
                if self._ended(name) not in FINE:
                    self._outside(name, counted=False)

    def add_rerun(self) -> None:
        """Add a retried test. Only its last attempt is in the file.

        It is flaky when that attempt passed. When a stage says something else,
        or nothing, the file does not say how the test ended.
        """
        ends = {name: self._ended(name) for name in STAGES}
        for end, kind in (("failed", Outcome.FAILED), ("skipped", Outcome.SKIPPED)):
            for name in STAGES:
                if ends[name] == end:
                    self._add(kind, name, message=_message(self.stages[name]))
                    return
        if ends["call"] == "passed" and set(ends.values()) <= {"passed", None}:
            self._add(Outcome.FLAKY, "call")
            return
        self._add(Outcome.OTHER, "call")
        self.found.missing(f"the file does not say how {self.names['id']} ended")

    def add_error(self) -> None:
        """Add a test whose set-up or tear-down broke.

        pytest counts it as an error. When its call failed too, it is a failed
        test with an error beside it.
        """
        failed = self._ended("call") == "failed"
        if failed:
            message = _message(self.stages["call"])
            self._add(Outcome.FAILED, "call", message=message)
        broken = [
            name for name in ("setup", "teardown") if self._ended(name) == "failed"
        ]
        for name in broken or ([] if failed else ["setup"]):
            self._outside(name, counted=not failed)
            failed = True

    def _outside(self, stage: str, *, counted: bool) -> None:
        """Add a stage that failed as an error outside a test."""
        self.found.outside(
            counted=counted,
            id=self.names["id"],
            message=_message(self.stages[stage]),
            **self._place(self.stages[stage]),
        )

    def _ended(self, stage: str) -> str | None:
        """Return the outcome of a stage."""
        ended: str | None = may(self.stages[stage], "outcome", str)
        return ended

    def _place(self, stage: dict[str, Any]) -> dict[str, Any]:
        """Return file and line of a stage."""
        return self.places.of(self.names["id"], stage, self.start)

    def _add(self, kind: Outcome, stage: str, **texts: Any) -> None:
        """Add the test with what one of its stages says."""
        self.found.add(kind, **self.names, **self._place(self.stages[stage]), **texts)


def _collector(found: Found, item: dict[str, Any], places: _Places) -> None:
    """Add a module that could not be imported, or was skipped as a whole."""
    outcome = need(item, "outcome", str)
    if outcome == "passed":
        return
    nodeid, text = need(item, "nodeid", str), _message(item)
    file = nodeid.partition("::")[0]
    if outcome == "skipped":
        found.add(Outcome.SKIPPED, id=nodeid, file=places.path(file), reason=text)
        return
    whole = may(item, "longrepr", str) or ""
    # The innermost call and the error of a chain that ended the import come last.
    lines = re.findall(rf"^{re.escape(file)}:(\d{{1,9}}): ", whole, re.MULTILINE)
    found.outside(
        id=nodeid,
        file=places.path(file) if file else "",
        line=int(lines[-1]) if lines and file else None,
        message=text,
    )


def _message(stage: dict[str, Any]) -> str:
    """Return the message of a stage: of the crash, or from the long text.

    pytest starts the lines of the error itself with ``E`` and writes a skip as
    ``(file, line, reason)``.
    """
    crash = may(stage, "crash", dict) or {}
    message: str | None = may(crash, "message", str)
    if message is not None:
        return as_given(message)
    text = may(stage, "longrepr", str) or ""
    if text.startswith("(") and len(text) <= MAX_LITERAL:
        try:
            parts = ast.literal_eval(text)
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            parts = ()
        if isinstance(parts, tuple) and len(parts) == 3:
            return str(parts[2])
    return pytest_said(text) or as_given(text)


def _environment(about: About, data: dict[str, Any]) -> None:
    """Take the versions that pytest-metadata adds to the report."""
    packages = data.get("Packages")
    version = packages.get("pytest") if isinstance(packages, dict) else None
    if isinstance(version, str) and version:
        about.tool = tool("pytest", version)
    python = data.get("Python")
    if isinstance(python, str) and python:
        about.runtime = tool("Python", python)


def with_reasons(tests: Tests, raw: bytes) -> Tests:
    """Return the tests with the reasons of their ``xfail`` marks.

    Args:
        tests: What the JSON report of a run says.
        raw: The JUnit file of the same run.

    Returns:
        The tests. A reason is taken only when the file has one for this very test;
        two tests of one name with different reasons get none.
    """
    listed = tests.expected_failures
    if listed is None:
        return tests
    reasons: dict[str, set[str | None]] = {}
    for case in junit.read(raw).cases:
        if case.outcome is Outcome.EXPECTED_FAILURE:
            reasons.setdefault(case.test.id, set()).add(case.test.reason)
    named = []
    for test in listed.tests:
        found = reasons.get(_junit_id(test.id), set())
        reason = next(iter(found)) if len(found) == 1 else None
        named.append(replace(test, reason=reason) if reason else test)
    return replace(tests, expected_failures=replace(listed, tests=tuple(named)))


def _junit_id(nodeid: str) -> str:
    """Return the name pytest gives a test in JUnit XML: a/b.py::C::t is a.b.C::t."""
    path, bracket, parameters = nodeid.partition("[")
    file, *names = path.split("::")
    if not names:
        return nodeid
    module = file.replace("/", ".").removesuffix(".py")
    return f"{'.'.join([module, *names[:-1]])}::{names[-1]}{bracket}{parameters}"
