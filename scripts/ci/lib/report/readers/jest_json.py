# SPDX-License-Identifier: MIT
"""Read the JSON report of Jest and of Vitest, which writes the same form (#2123).

A test that passed on a retry has ``invocations`` above 1 (Jest), or keeps the
messages of its failed attempts beside ``passed`` (Vitest). A test declared to
fail is ``passed`` with ``failing: true`` in Jest; Vitest does not say so, and
such a test stays passed.

Jest counts files as suites, Vitest files and groups. Jest also counts the
files with an error outside a test; one that has a failed test too does not name
that error, so it is only counted here.

The file does not name its tool or a version. It has no end time either: the
duration runs from the start to the end of the last test file.
"""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal
from typing import Any

from ..declare import Clock
from .forms import JAVASCRIPT, JEST, without_stack
from .gather import Found, Outcome
from .messages import together
from .values import (
    Unreadable,
    agree,
    count,
    epoch,
    inside,
    load,
    may,
    need,
    objects,
    plain,
    timing,
    xml,
)

SKIPPED = ("pending", "skipped", "disabled")
#: How a file without a failure can end.
FINE = ("passed", *SKIPPED, "todo", "focused", None)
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
    need(data, "numTotalTests", int)
    need(data, "testResults", list)
    files = objects(data, "testResults")
    seen: Counter[str] = Counter()
    found = Found()
    names = [need(file, "name", str) for file in files]
    for file in files:
        seen.update(_file(found, file, root, names))
    agree("numTotalTests", count(data, "numTotalTests"), sum(seen.values()))
    for name, statuses in TOTALS.items():
        agree(name, count(data, name), sum(seen[status] for status in statuses))
    _suites(found, data, files)
    if may(data, "wasInterrupted", bool):
        found.missing("the run was interrupted")
    failed = may(data, "success", bool) is False
    if failed and not (seen["failed"] or found.errors or found.unnamed_errors):
        why = "the tool reports a failure that the file does not explain"
        found.about.unexplained = why
    start = may(data, "startTime", Decimal)
    ends = [may(file, "endTime", Decimal) for file in files]
    ends = [end for end in [may(data, "endTime", Decimal), *ends] if end is not None]
    known = start is not None and bool(ends) and max(ends) >= start > 0
    found.about.timing = timing(
        seconds=(max(ends) - start) / 1000 if known and start is not None else None,
        started=epoch(start),
        measures=Clock.WALL_CLOCK,
    )
    return found


def _suites(found: Found, data: dict[str, Any], files: list[dict[str, Any]]) -> None:
    """Compare the totals of the suites with the files, and add unnamed errors."""
    total, broken = count(data, "numTotalTestSuites"), count(
        data, "numFailedTestSuites"
    )
    failed = sum(may(file, "status", str) == "failed" for file in files)
    errors = count(data, "numRuntimeErrorTestSuites")
    if errors is not None:  # Jest
        agree("numTotalTestSuites", total, len(files))
        agree("numFailedTestSuites", broken, failed)
        named = len(found.errors)
        if not named <= errors <= failed:
            agree("numRuntimeErrorTestSuites", errors, named)
        found.unnamed_errors = errors - named
        return
    passed = count(data, "numPassedTestSuites") or 0
    if total is not None and passed + (broken or 0) > total:
        agree("numTotalTestSuites", total, passed + (broken or 0))
    groups, grouped = _groups(files)
    # Two groups with one name look like one, so with groups there may be more.
    if total is not None and (total < len(files) + len(groups) or not grouped):
        agree("numTotalTestSuites", total, len(files) + len(groups))
    if broken is not None and (broken < failed or not grouped):
        agree("numFailedTestSuites", broken, failed)
    if broken:
        found.must_fail(f"{broken} suite(s) failed and none of them is in the file")


def _groups(files: list[dict[str, Any]]) -> tuple[set[tuple[int | str, ...]], bool]:
    """Return the groups of all files, and whether any test is in one."""
    groups: set[tuple[int | str, ...]] = set()
    grouped = False
    for index, file in enumerate(files):
        tests = [
            tuple(map(str, may(test, "ancestorTitles", list) or []))
            for test in objects(file, "assertionResults")
        ]
        if any(len(titles) > xml.MAX_DEPTH for titles in tests):
            raise Unreadable(f"groups nested deeper than {xml.MAX_DEPTH}")
        grouped = grouped or any(tests)
        least = int(_of_types(str(file["name"]), tests))
        for titles in tests:
            groups |= {(index, *titles[: end + 1]) for end in range(least, len(titles))}
    return groups, grouped


def _of_types(path: str, tests: list[tuple[str, ...]]) -> bool:
    """Tell whether Vitest checked the types of a file and did not run it.

    The first group of every test is then the file itself, as its path from Vitest's
    root, which can lie beside the file: ``../src/a.test.ts``. It is counted already.
    """
    first = {titles[:1] for titles in tests}
    if len(first) != 1 or not (title := "".join(*first)):
        return False
    return f"/{path}".endswith(f"/{re.sub(r'^(?:[.][.]?/)+', '', title)}")


def _file(
    found: Found, file: dict[str, Any], root: str | None, names: list[str]
) -> Counter[str]:
    """Add the tests of one file, and an error in the file outside its tests.

    ``names`` are the paths of all files of the report.
    """
    path = need(file, "name", str)
    tests = objects(file, "assertionResults")
    seen = Counter(need(test, "status", str) for test in tests)
    for test in tests:
        _test(found, test, path, root)
    if may(file, "status", str) not in FINE and not seen["failed"]:
        # The file could not be loaded, or a hook outside a test failed.
        message = plain(may(file, "message", str) or "")
        found.outside(
            id=inside(path, root),
            file=inside(path, root),
            line=_line(message, *_endings(path, names)),
            message=without_stack(message, JEST),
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
        declared = may(test, "failing", bool)
        if texts or (runs or 1) > 1:
            kind = Outcome.FLAKY
            reason = "failing: true" if declared else None
        elif declared:
            kind = Outcome.EXPECTED_FAILURE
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
        message=together(without_stack(text, JAVASCRIPT) for text in texts),
        reason=reason,
        attempts=runs if kind in (Outcome.FLAKY, Outcome.FAILED) else None,
    )


def _endings(path: str, names: list[str]) -> list[str]:
    """Return a path and its shorter endings, the longest first.

    Jest writes the path in a message relative to a root that the report does not
    name. An ending that fits another file of the report too says nothing.
    """
    parts = re.split(r"[/\\]", path)
    ends = [re.split(r"[/\\]", name) for name in names if name != path]
    shorter = [
        path[len(path) - len("/".join(parts[start:])) :]
        for start in range(1, len(parts))
        if parts[start:] not in [end[start - len(parts) :] for end in ends]
    ]
    return [path, *filter(None, shorter)]


def _line(text: str, *paths: str) -> int | None:
    """Return the line that a stack trace gives for the first path it names.

    A path counts only as a whole, never as the end of another one.
    """
    for path in paths:
        whole = rf"(?:(?<=file://)|(?<![\w./\\@~+-])){re.escape(path)}"
        match = re.search(rf"{whole}:(\d{{1,9}}):\d", text)
        if match:
            return int(match.group(1))
    return None
