# SPDX-License-Identifier: MIT
"""What the action pytest-results refuses, beside a file nobody can read (#1834).

Its caller ran pytest and hands over the files, so nothing but them says how the run
ended. Files that contradict each other or the caller are no result: publishing one
of the two answers could show a failed run as green.
"""

from __future__ import annotations

import re

from . import evidence
from .declare import CoverageState, TestsState
from .given import Given, Misuse
from .measured import Coverage
from .readers import Format, read
from .readers.gather import Report
from .tested import Tests

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
NO_TESTS = 5  # pytest's exit code when it collected no test
CALM = (0, NO_TESTS)


def check(given: Given) -> None:
    """Refuse inputs that make no sense, before any file is read.

    Raises:
        Misuse: Names the input and what is wrong with it.
    """
    for name, what in (
        ("TESTS_FILES", "report"),
        ("JUNIT_FILE", "junit"),
        ("COVERAGE_FILES", "coverage"),
    ):
        if re.search(r"[\r\n]", given.text(name)):
            raise Misuse(f"the input {what} has a line break; it is one path")
    given.need("TESTS_FILES", "the input report, the path of pytest's JSON report")
    given.whole("EXIT_CODE", 255)
    key, value = given.text("ACTION_KEY"), given.text("ACTION_VALUE")
    if bool(key) != bool(value):
        raise Misuse("set matrix-key and matrix-value together, or neither")
    for name, text in (("matrix-key", key), ("matrix-value", value)):
        if text and not NAME.fullmatch(text):
            raise Misuse(
                f"{name} may hold letters, digits, '.', '_' and '-', and starts with "
                "a letter or a digit"
            )


def problem(given: Given, got: Report, exit_code: int | None) -> str:
    """Say why these results cannot be used, or return an empty text."""
    return _junit(given) or _ending(got, exit_code)


def covered(given: Given, found: Coverage) -> Coverage:
    """Return coverage that is unreadable when the caller's file is not there."""
    if not given.flag("STRICT") or found.state is not CoverageState.MISSING:
        return found
    return Coverage(state=CoverageState.UNREADABLE, reason=found.reason)


def usable(tests: Tests, coverage: Coverage) -> bool:
    """Tell whether the action can publish this: a result, also a red one."""
    broken = (TestsState.UNREADABLE, TestsState.MISSING)
    return tests.state not in broken and coverage.state is not CoverageState.UNREADABLE


def ended(got: Report, exit_code: int | None) -> int | None:
    """Return the exit code to record; that of no tests at all says nothing more."""
    code = got.exit_code if exit_code is None else exit_code
    return None if code == NO_TESTS and not _total(got.tests) else code


def _total(tests: Tests) -> int:
    """Return how many tests the report counts."""
    counted = tests.errors.counted if tests.errors else 0
    return counted + (tests.counts.total if tests.counts else 0)


def _junit(given: Given) -> str:
    """Say why the JUnit file of the same run cannot be read."""
    if not given.text("JUNIT_FILE"):
        return ""
    found = evidence.find(given, "JUNIT_FILE", *evidence.began(given))
    if found.broken or not found.files:
        return found.broken or "; ".join(found.lost) or "The JUnit file is missing"
    tests = read(Format.JUNIT, found.files[:1]).tests
    if tests.state in (TestsState.UNREADABLE, TestsState.MISSING):
        return (
            f"{found.files[0][0]} is no JUnit report that can be read: {tests.reason}"
        )
    return ""


def _ending(got: Report, given: int | None) -> str:
    """Say how the exit codes and the results contradict each other."""
    errors, own, total = got.tests.errors, got.exit_code, _total(got.tests)
    broken = errors is not None and errors.number > errors.counted
    if given in CALM and broken:
        return f"exit-code is {given}, but the report has files that did not load"
    if given in CALM and own is not None and own not in CALM:
        return f"exit-code is {given}, but the report records exit code {own}"
    code = own if given is None else given
    if code == NO_TESTS and total:
        return f"exit code 5 means no tests, but the report counts {total}"
    if given is None and broken and (own is None or own in CALM):
        told = "no exit code" if own is None else f"exit code {own}"
        return (
            f"the report has files that did not load and records {told}; "
            "pass pytest's exit code as exit-code"
        )
    return ""
