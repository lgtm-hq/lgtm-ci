# SPDX-License-Identifier: MIT
"""Read the JSON report of Jest and of Vitest, which writes the same form (#2123).

A test that passed on a retry has ``invocations`` above 1 (Jest), or keeps the
messages of its failed attempts beside ``passed`` (Vitest). A test declared to
fail is ``passed`` with ``failing: true`` in Jest; Vitest does not say so, and
such a test stays passed.

The file does not name its tool or a version. It has no end time either: the
duration runs from the start to the end of the last test file.
"""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal
from typing import Any

from ..declare import Clock
from .gather import Found, Outcome
from .values import (
    agree,
    epoch,
    inside,
    load,
    may,
    need,
    objects,
    plain,
    suite_words,
    timing,
)

SKIPPED = ("pending", "skipped", "disabled")
TOTALS = {
    "numPassedTests": ("passed",),
    "numFailedTests": ("failed",),
    "numPendingTests": SKIPPED,
    "numTodoTests": ("todo",),
}


def read(raw: bytes, root: str | None = None) -> Found:
    """Read a report.

    Args:
        raw: The content of the file.
        root: The job's workspace; paths below it become relative to it.

    Returns:
        What the file holds.
    """
    data = load(raw)
    total = need(data, "numTotalTests", int)
    need(data, "testResults", list)
    files = objects(data, "testResults")
    seen: Counter[str] = Counter()
    found = Found()
    for file in files:
        seen.update(_file(found, file, root))
    agree("numTotalTests", total, sum(seen.values()))
    for name, statuses in TOTALS.items():
        agree(name, may(data, name, int), sum(seen[status] for status in statuses))
    if may(data, "wasInterrupted", bool):
        found.gap = "the run was interrupted"
    start = may(data, "startTime", Decimal)
    ends = [may(file, "endTime", Decimal) for file in files]
    ends = [end for end in [may(data, "endTime", Decimal), *ends] if end is not None]
    known = start is not None and bool(ends) and max(ends) >= start
    found.about.timing = timing(
        seconds=(max(ends) - start) / 1000 if known and start is not None else None,
        started=epoch(start),
        measures=Clock.WALL_CLOCK,
    )
    return found


def _file(found: Found, file: dict[str, Any], root: str | None) -> Counter[str]:
    """Add the tests of one file, and an error in the file outside its tests."""
    path = need(file, "name", str)
    tests = objects(file, "assertionResults")
    seen = Counter(need(test, "status", str) for test in tests)
    for test in tests:
        _test(found, test, path, root)
    if may(file, "status", str) == "failed" and not seen["failed"]:
        # The file could not be loaded, or a hook outside a test failed.
        message = plain(may(file, "message", str) or "")
        found.outside(
            id=inside(path, root),
            file=inside(path, root),
            line=_line(message, path),
            message=suite_words(message),
        )
    return seen


def _test(found: Found, test: dict[str, Any], path: str, root: str | None) -> None:
    """Add one test."""
    status = need(test, "status", str)
    messages = may(test, "failureMessages", list) or []
    texts = [plain(text) for text in messages if isinstance(text, str)]
    runs = may(test, "invocations", int)
    found.about.retries = found.about.retries or runs is not None
    reason = None
    if status == "passed":
        kind = Outcome.PASSED
        if may(test, "failing", bool):
            kind = Outcome.EXPECTED_FAILURE
        elif texts or (runs or 1) > 1:
            kind = Outcome.FLAKY
    elif status == "failed":
        kind = Outcome.FAILED
    elif status in SKIPPED:
        kind = Outcome.SKIPPED
    elif status == "todo":
        kind, reason = Outcome.SKIPPED, "todo"
    else:
        kind = Outcome.OTHER
    location = may(test, "location", dict) or {}
    lines = [line for line in (_line(text, path) for text in texts) if line]
    found.add(
        kind,
        id=may(test, "fullName", str) or may(test, "title", str),
        suite=inside(path, root),
        name=may(test, "title", str),
        file=inside(path, root),
        line=lines[0] if lines else may(location, "line", int),
        message=texts[0] if texts else None,
        reason=reason,
        attempts=runs if kind in (Outcome.FLAKY, Outcome.FAILED) else None,
    )


def _line(text: str, path: str) -> int | None:
    """Return the line of the test file in a stack trace."""
    match = re.search(rf"{re.escape(path)}:(\d{{1,9}}):\d", text)
    return int(match.group(1)) if match else None
