# SPDX-License-Identifier: MIT
"""Readers of test results: from a tool's own file to the record's tests (#2123).

Each reader is a pure function from the bytes of a file to what it holds. The
caller names the format, because the caller knows which file it asked for;
nothing here guesses it. No workflow uses the readers yet.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial

from ..declare import TestsState, Word, bounded
from ..measured import Tool
from ..tested import Tests
from . import go_json, jest_json, junit, playwright_json, pytest_json, tap
from .gather import Found, Report, report
from .values import Unreadable


class Format(Word):
    """The formats that can be read."""

    PYTEST = "pytest-json"
    JUNIT = "junit"
    JEST = "jest-json"
    PLAYWRIGHT = "playwright-json"
    TAP = "tap"
    GO = "go-json"


READERS: dict[Format, Callable[[bytes, str | None], Found]] = {
    Format.PYTEST: pytest_json.read,
    Format.JUNIT: junit.read,
    Format.JEST: jest_json.read,
    Format.PLAYWRIGHT: playwright_json.read,
    Format.TAP: tap.read,
    Format.GO: go_json.read,
}


def read(
    form: Format,
    files: Sequence[tuple[str, bytes]],
    root: str | None = None,
    exit_code: int | None = None,
    tool: Tool | None = None,
) -> Report:
    """Read the result files of one run.

    Args:
        form: The format of all the files.
        tool: The producer: for the TAP of BATS, and for a JUnit file that does not
            say which tool wrote it.
        files: Name and content of each, such as one JUnit file per class.
        root: The job's workspace. Paths below it become relative to it.
        exit_code: The exit code of the tool. Without it, two test cases with one
            name are never taken for a retry on the strength of the name alone.

    Returns:
        The tests and what else the files say. When there is no file the state
        is ``missing``. When one cannot be trusted it is ``unreadable``, and the
        reason names the file: the other files alone would hide its failures.
    """
    if not files:
        reason = f"There is no {form} file"
        return Report(tests=Tests(state=TestsState.MISSING, reason=reason))
    reader = READERS[form]
    if form is Format.TAP and tool and tool.name.casefold() == "bats":
        reader = partial(tap.read, bats=tool)
    if form is Format.JUNIT and tool:
        reader = partial(junit.read, tool_name=tool.name)
    found = []
    for name, raw in files:
        try:
            found.append(reader(raw, root))
        except Unreadable as error:
            why = ". ".join(filter(None, (str(error), error.cause)))
            reason = bounded(f"{name}: {why}")[0]
            return Report(tests=Tests(state=TestsState.UNREADABLE, reason=reason))
    return report(found, exit_code)
