# SPDX-License-Identifier: MIT
"""Read the JSON report of Playwright (#2123).

Each test has a verdict of Playwright (``expected``, ``unexpected``, ``flaky``
or ``skipped``), the status its author expected, and one result per attempt.
The id is the one Playwright prints, ``file:line:column › suite › title``; the
project is the variant.

- ``expected`` and declared to fail: an expected failure.
- ``unexpected`` and declared to fail: failed, because the run fails with it.
- ``skipped`` although it was not to be skipped: Playwright did not run or did
  not finish it, as after ``maxFailures``. That is another outcome.
"""

from __future__ import annotations

import posixpath
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

from ..declare import SHORT, Clock
from .forms import PLAYWRIGHT, without_stack
from .gather import About, Found, Outcome, tool
from .messages import as_given, together
from .places import spot
from .values import (
    Unreadable,
    agree,
    count,
    first_words,
    inside,
    load,
    may,
    need,
    objects,
    timing,
    utc,
    within,
    xml,
)

STATUSES = ("expected", "unexpected", "flaky", "skipped")
#: How an attempt can end that is neither passed nor skipped.
BROKEN = ("failed", "timedOut", "interrupted")
NO_TESTS = "Error: No tests found"
REASONS = ("skip", "fixme", "fail")


def read(raw: bytes, root: str | None = None) -> Found:
    """Read a report.

    Args:
        raw: The content of the file.
        root: The job's workspace; paths below it become relative to it.

    Returns:
        What the file holds.
    """
    data = load(raw)
    config = need(data, "config", dict)
    stats = need(data, "stats", dict)
    need(data, "suites", list)
    found = Found(about=About(retries=True))
    places = _Places(config, root)
    seen: Counter[str] = Counter()
    for titles, spec in _specs(data):
        verdicts = [
            _test(found, titles, spec, test, places) for test in objects(spec, "tests")
        ]
        seen.update(verdicts)
        if may(spec, "ok", bool) is False and "unexpected" not in verdicts:
            found.missing(f"{spec.get('title')} is not ok, and no test of it failed")
    for status in STATUSES:
        agree(f"stats.{status}", count(stats, status), seen[status])
    _errors(found, objects(data, "errors"), places)
    version = may(config, "version", str)
    found.about.tool = tool("Playwright", version)
    milliseconds = may(stats, "duration", Decimal)
    found.about.timing = timing(
        seconds=None if milliseconds is None else milliseconds / 1000,
        reported=str(milliseconds),
        started=utc(may(stats, "startTime", str)),
        measures=Clock.WALL_CLOCK,
    )
    return found


class _Places:
    """Paths of the report, which are relative to the folder of the tests."""

    def __init__(self, config: dict[str, Any], root: str | None) -> None:
        self.tests = may(config, "rootDir", str) or ""
        file = may(config, "configFile", str)
        self.project = posixpath.dirname(file) if file else self.tests
        self.root = root

    def shown(self, file: str) -> str:
        """Return a path as Playwright prints it: from the project's folder."""
        return inside(posixpath.join(self.tests, file), self.project)

    def path(self, file: str) -> str:
        """Return a path in the repository."""
        return within(posixpath.join(self.tests, file), self.root, self.project)


def _specs(data: dict[str, Any]) -> Iterator[tuple[tuple[str, ...], dict[str, Any]]]:
    """Give every spec with the titles of its suites, in the order of the file."""
    waiting: list[tuple[tuple[str, ...], dict[str, Any]]] = [
        ((), suite) for suite in reversed(objects(data, "suites"))
    ]
    while waiting:
        titles, suite = waiting.pop()
        if len(titles) > xml.MAX_DEPTH:
            raise Unreadable(f"suites nested deeper than {xml.MAX_DEPTH}")
        for spec in objects(suite, "specs"):
            yield titles, spec
        waiting += [
            ((*titles, may(inner, "title", str) or ""), inner)
            for inner in reversed(objects(suite, "suites"))
        ]


def _test(
    found: Found,
    titles: tuple[str, ...],
    spec: dict[str, Any],
    test: dict[str, Any],
    places: _Places,
) -> str:
    """Add one test in one project and return Playwright's verdict on it."""
    status: str = need(test, "status", str)
    if status not in STATUSES:
        raise Unreadable(f"the status {status[:SHORT]!r} is not one of Playwright's")
    declared = may(test, "expectedStatus", str)
    results = objects(test, "results")
    kind = {
        "expected": Outcome.PASSED,
        "unexpected": Outcome.FAILED,
        "flaky": Outcome.FLAKY,
        "skipped": Outcome.SKIPPED if declared == "skipped" else Outcome.OTHER,
    }[status]
    if status == "expected" and declared == "failed":
        kind = Outcome.EXPECTED_FAILURE
    failures = [text for text in map(_message, results) if text]
    message = None
    if failures:
        message = failures[0] if kind is Outcome.FLAKY else failures[-1]
    file, title = need(spec, "file", str), need(spec, "title", str)
    line, column = need(spec, "line", int), need(spec, "column", int)
    found.add(
        kind,
        id=" › ".join((f"{places.shown(file)}:{line}:{column}", *titles, title)),
        suite=" › ".join(titles) or places.path(file),
        name=title,
        variant=may(test, "projectName", str),
        file=places.path(file),
        line=_line(results, places.shown(file), places, first=kind is Outcome.FLAKY)
        or line,
        message=message,
        reason=_reason(objects(test, "annotations")),
        attempts=len(results) if kind in (Outcome.FAILED, Outcome.FLAKY) else None,
    )
    if kind in (Outcome.PASSED, Outcome.SKIPPED) and (
        failures or any(need(r, "status", str) in BROKEN for r in results)
    ):
        found.missing(f"{title} is {status}, and an attempt of it failed")
    return status


def _line(
    results: list[dict[str, Any]], file: str, places: _Places, *, first: bool
) -> int | None:
    """Return the line of the test's file where the failure that is shown happened.

    An error in another file, such as a helper, has that line in its stack.
    """
    lines = []
    for result in results:
        error = next(iter(objects(result, "errors")), {})
        location = may(error, "location", dict) or {}
        line = may(location, "line", int)
        if places.shown(may(location, "file", str) or "") != file:
            whole = may(result, "error", dict) or error
            place = spot(may(whole, "stack", str) or "", file)
            line = place[1] if place else None
        if line:
            lines.append(line)
    return lines[0 if first else -1] if lines else None


def _message(result: dict[str, Any]) -> str:
    """Return all errors of an attempt; ``expect.soft`` goes on after the first.

    ``error`` has the message of the first alone; in ``errors`` excerpt and place
    follow it, and the error that caused it.
    """
    error = may(result, "error", dict) or {}
    alone = _said(error)
    first, *more = [_said(one) for one in objects(result, "errors")] or [""]
    if alone and (not first or (first.startswith(alone) and not error.get("cause"))):
        first = as_given(alone)
    else:
        first = without_stack(first, PLAYWRIGHT)
    return together([first, *(without_stack(one, PLAYWRIGHT) for one in more)])


def _said(error: dict[str, Any]) -> str:
    """Return an error, or a thrown value that is none."""
    return may(error, "message", str) or may(error, "value", str) or ""


def _reason(annotations: list[dict[str, Any]]) -> str | None:
    """Return why a test was skipped or declared to fail."""
    for note in annotations:
        text: str | None = may(note, "description", str)
        if text and may(note, "type", str) in REASONS:
            return text
    return None


def _errors(found: Found, errors: list[dict[str, Any]], places: _Places) -> None:
    """Add what failed outside a test, such as a broken file or global set-up."""
    texts = [_said(error) for error in errors]
    firsts = [first_words(text) for text in texts]
    if not found.cases and len(texts) == 1 and firsts[0] in (NO_TESTS, f"{NO_TESTS}."):
        found.note = found.about.unexplained = firsts[0]
        return
    for error, first, text in zip(errors, firsts, texts, strict=True):
        location = may(error, "location", dict) or {}
        file = may(location, "file", str)
        found.outside(
            id=places.shown(file) if file else first,
            file=places.path(file) if file else None,
            line=may(location, "line", int),
            message=as_given(text),
        )
