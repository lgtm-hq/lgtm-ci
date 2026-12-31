# SPDX-License-Identifier: MIT
"""Where a test failed and what it said, from the text a tool wrote (#2123).

A place is taken only from a file that is the test's own: the file the report
names, one its class or suite is named after, or one whose name says that it
holds tests. A place in any other file could be a helper or a library, so then
the line is missing.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Sequence
from typing import Any

from .values import inside, installed, plain

Place = tuple[str, int]
MAX_HEAD = 4000

_SPOT = re.compile(
    r"File \"(?P<python>[^\"\n]+)\", line (?P<python_line>\d{1,9})"
    r"|test file (?P<bats>[^\n]{1,1000}?), line (?P<bats_line>\d{1,9})\)"
    r"|\bin (?P<net>[^\s:]+):line (?P<net_line>\d{1,9})"
    # Only from the start of a word: a long line of output must not take long.
    r"|(?<![\w@.+~/\\-])(?P<any>[\w@.+~/\\-]*\w\.[A-Za-z]\w*):(?P<any_line>\d{1,9})\b"
    r"(?!:\d{1,9} › )"  # Playwright's title of a test: where it begins
)
_TEST_FILE = re.compile(r"[._-](test|tests|spec)\.\w+$|(^|/)test_[^/]*\.py$")
_BATS_HEAD = re.compile(
    r"\s*\((?:from function [^\n]*\n\s*)*[^\n]*?test file [^\n]*?, line \d+\)[ \t]*\n?"
)
_GO_FRAME = re.compile(
    r"\s*(?:=== (?:RUN|PAUSE|CONT|NAME) +\S+"
    r"|--- (?:PASS|FAIL|SKIP): \S+ \(\d+\.\d+s\)|--- BENCH: \S+)\s*$"
)
#: The output of one test from its first line to its verdict.
_GO_WHOLE = re.compile(
    r"\s*=== RUN +\S+[ \t]*\n(?:.*\n)*?[ \t]*--- (?:PASS|FAIL|SKIP): \S+ \(\d+\.\d+s\)"
)
_GO_SAID = re.compile(r"\s+([^\s:]+\.go):(\d{1,9}): (.*)")
_GO_NOISE = re.compile(r"(FAIL|PASS|ok  |\?   |coverage: |exit status |# |=== |--- )")
_GO_BUILD = re.compile(r"([^\s:]+\.go):(\d{1,9}):(?:\d+:)? (.*)")
_GO_PANIC = re.compile(r"panic: .*|fatal error: .*")

#: Names tools give to what is no test: a set-up or a file that could not run.
_OUTSIDE = re.compile(
    r"(setup|teardown)_(file|suite) failed|bats-gather-tests"  # BATS
    r"|(setUp|tearDown)(Class|Module) \(.*\)"  # unittest
    r"|initializationError|executionError|classMethod"  # JUnit 4 and 5
    r"|.*\"(before|after) (all|each)\" hook\b.*",  # Mocha
    re.DOTALL,
)
_FILE = re.compile(r"[^\s:]+\.[A-Za-z][A-Za-z0-9]*")


def outside(name: str) -> bool:
    """Tell whether a name is one that a tool gives to what is no test."""
    return not name.strip() or _OUTSIDE.fullmatch(name) is not None


def is_file(name: str, *holders: str | None) -> bool:
    """Tell whether a test bears the name of its own file, which did not load."""
    if _FILE.fullmatch(name) is None:
        return False
    return any(held == name or (held or "").endswith(f"/{name}") for held in holders)


def spot(text: str, file: str = "", names: Sequence[str] = ()) -> Place | None:
    """Return the place in the test's own file that a failure names.

    Args:
        text: The failure as written, with its stack.
        file: The test's file, when the report names it.
        names: Its class and suite.

    Returns:
        Path and line as written: the innermost place in that file.
    """
    found: list[Place] = []
    for match in _SPOT.finditer(plain(text)):
        kind = next(k for k in ("python", "bats", "net", "any") if match.group(k))
        path = re.sub(r"^/{2,}", "/", match.group(kind).replace("\\", "/"))
        # BATS says itself which file is the test's.
        own = kind == "bats" or _own(path, file, names)
        if own and not installed(path):
            found.append((path, int(match.group(f"{kind}_line"))))
    if not found:
        return None
    # Python writes the innermost call last, every other tool writes it first.
    first = found[0][0]
    return found[-1] if first.endswith(".py") else found[0]


def _own(path: str, file: str, names: Sequence[str]) -> bool:
    """Tell whether a path is the test's own file."""
    base = posixpath.basename(path)
    if file:
        return posixpath.basename(file.replace("\\", "/")) == base
    if any(path in name or base in name for name in names):
        return True
    stem = base.partition(".")[0]
    if any(stem in re.split(r"[^\w-]+", name) for name in names):
        return True
    return _TEST_FILE.search(path) is not None


def where(place: Place | None, root: str | None) -> dict[str, Any]:
    """Return a place as the file and line of a test."""
    if place is None:
        return {"file": None, "line": None}
    return {"file": inside(place[0], root), "line": place[1]}


def bats_said(text: str) -> str | None:
    """Return all BATS says about a failure, below the lines that only say where.

    The first line is the assertion; what the command did and printed follows it.
    None when the text is not from BATS.
    """
    head = _BATS_HEAD.match(text[:MAX_HEAD])
    return text[head.end() :].strip("\n") if head else None


def is_go(text: str) -> bool:
    """Tell whether a text is the output of a Go test, from its start to its end."""
    return _GO_WHOLE.match(plain(text)) is not None


def go_said(text: str) -> tuple[Place | None, str] | None:
    """Return place and message of a Go test's output.

    Go marks no line as the failure, so the message is all the test wrote. The place
    is that of a panic, else of the first line it logged.

    Args:
        text: The output of one test, frames such as ``=== RUN`` included.

    Returns:
        None when the text is not the output of a Go test.
    """
    lines = plain(text).splitlines()
    if not any(_GO_FRAME.match(line) for line in lines):
        return None
    wrote = "\n".join(line for line in lines if not _GO_FRAME.match(line))
    if any(_GO_PANIC.match(line) for line in lines):
        return spot(text), wrote
    logged = go_log(text)
    return logged[0][0] if logged else None, wrote


def go_broken(output: str) -> tuple[Place | None, str]:
    """Return place and message of a Go package that failed outside its tests."""
    said = [line for line in plain(output).splitlines() if line.strip()]
    lines = [line for line in said if not _GO_NOISE.match(line)]
    match = next(filter(None, map(_GO_BUILD.match, said)), None)
    place = (match.group(1), int(match.group(2))) if match else None
    return place, "\n".join(lines or said[:1])


def go_log(text: str) -> list[tuple[Place | None, str]]:
    """Return what a Go test logged, each with its place; more lines may follow."""
    found: list[tuple[Place | None, list[str]]] = []
    for line in plain(text).splitlines():
        match = _GO_SAID.match(line)
        if match:
            found.append(((match.group(1), int(match.group(2))), [match.group(3)]))
        elif found and line.strip() and not _GO_FRAME.match(line):
            found[-1][1].append(line)
    return [(place, "\n".join(lines)) for place, lines in found]
