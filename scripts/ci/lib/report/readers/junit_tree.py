# SPDX-License-Identifier: MIT
"""The suites and test cases of a JUnit XML file, as written (#2123).

The text checks, the parser and the limits are those of today's reader
(``testing/junit_cases.py``): strict UTF-8, no DOCTYPE, no entity. This module
only keeps what that reader drops, and judges nothing.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from .values import Unreadable, xml

SUITES = ("testsuite", "testsuites")
SKIPPED = "skipped"
FAILURES = ("failure", "error")
#: Attempts before the last one, as Surefire and nextest write them.
PASSED_LATER = ("flakyFailure", "flakyError")
FAILED_AGAIN = ("rerunFailure", "rerunError")
RESULTS = (SKIPPED, *FAILURES, *PASSED_LATER, *FAILED_AGAIN)
#: Output inside a result; it is not the message.
OUTPUT = ("system-out", "system-err")
_COUNT = re.compile(r"\s*([0-9]{1,9})\s*")
_NODE_TIME = re.compile(r"\s*duration_ms ([0-9.]{1,30})\s*")


@dataclass
class Result:
    """What a test case says about its end: a failure, a skip, an attempt."""

    kind: str
    attrs: dict[str, str]
    text: str = ""

    @property
    def message(self) -> str:
        """Return the message, or the whole text when there is none."""
        message = self.attrs.get("message", "")
        return message if message.strip() else self.text


@dataclass
class TestCase:
    """One ``<testcase>``."""

    __test__ = False
    attrs: dict[str, str]
    results: list[Result] = field(default_factory=list)

    @property
    def name(self) -> str:
        """Return the name as written."""
        return self.attrs.get("name", "")

    @property
    def classname(self) -> str:
        """Return the class as written."""
        return self.attrs.get("classname", "")

    @property
    def key(self) -> tuple[str | None, ...]:
        """Return what tells this test apart from others of its suite."""
        return tuple(self.attrs.get(k) for k in ("classname", "name", "file", "line"))

    def of(self, *kinds: str) -> list[Result]:
        """Return the results of these kinds."""
        return [result for result in self.results if result.kind in kinds]


@dataclass
class Suite:
    """One ``<testsuite>`` or ``<testsuites>`` with what it holds, in order."""

    attrs: dict[str, str]
    items: list[TestCase | Suite] = field(default_factory=list)
    properties: dict[str, str] = field(default_factory=dict)
    #: The duration node:test writes as a comment, in milliseconds.
    comment_ms: str = ""

    @property
    def cases(self) -> list[TestCase]:
        """Return the test cases directly in this suite."""
        return [item for item in self.items if isinstance(item, TestCase)]

    @property
    def suites(self) -> list[Suite]:
        """Return the suites directly in this suite."""
        return [item for item in self.items if isinstance(item, Suite)]

    def count(self, name: str) -> int | None:
        """Return one of the suite's own totals, or None when it has none."""
        value = self.attrs.get(name)
        if value is None:
            return None
        match = _COUNT.fullmatch(value)
        if match is None:
            raise Unreadable(f"{name} is not a whole number of at most nine digits")
        return int(match.group(1))

    def walk(self) -> Iterator[Suite]:
        """Give this suite and all suites in it, in the order of the file."""
        yield self
        for suite in self.suites:
            yield from suite.walk()


class _Builder:
    """Expat handlers that build the tree."""

    def __init__(self) -> None:
        self.root: Suite | None = None
        self.names: list[str] = []
        self.suites: list[Suite] = []
        self.case: TestCase | None = None
        self.result: Result | None = None
        self.muted = 0
        self.number = 0

    def start(self, name: str, attrs: dict[str, str]) -> None:
        """Handle an element start."""
        parent = self.names[-1] if self.names else None
        self.names.append(name)
        if len(self.names) > xml.MAX_DEPTH:
            raise Unreadable(f"elements nested deeper than {xml.MAX_DEPTH}")
        if parent is None and name not in SUITES:
            shown = xml.safe_name(name)
            raise Unreadable(f"root element <{shown}> is not a test suite")
        if name in SUITES:
            self._suite(parent, attrs)
        elif name == "testcase":
            if parent not in SUITES:
                raise Unreadable("a test case outside a test suite")
            self.number += 1
            if self.number > xml.MAX_CASES:
                raise Unreadable(f"more than {xml.MAX_CASES} test cases")
            self.case = TestCase(attrs)
            self.suites[-1].items.append(self.case)
        elif parent == "testcase" and name in RESULTS and self.case:
            self.result = Result(name, attrs)
            self.case.results.append(self.result)
        elif self.result and (name in OUTPUT or self.muted):
            self.muted += 1
        elif name == "property" and self.case is None:
            self.suites[-1].properties[attrs.get("name", "")] = attrs.get("value", "")

    def _suite(self, parent: str | None, attrs: dict[str, str]) -> None:
        """Open a suite."""
        if parent is not None and parent not in SUITES:
            raise Unreadable("a test suite inside a test case")
        suite = Suite(attrs)
        if self.suites:
            self.suites[-1].items.append(suite)
        else:
            self.root = suite
        self.suites.append(suite)

    def text(self, data: str) -> None:
        """Keep the text of a result, without output captured inside it."""
        if self.result and not self.muted:
            self.result.text += data

    def comment(self, data: str) -> None:
        """Keep the duration that node:test writes as a comment."""
        match = _NODE_TIME.fullmatch(data)
        if match and self.suites and self.case is None:
            self.suites[-1].comment_ms = match.group(1)

    def end(self, name: str) -> None:
        """Handle an element end."""
        self.names.pop()
        if self.muted:
            self.muted -= 1
        elif name == "testcase":
            self.case = None
        elif self.result and name == self.result.kind:
            self.result = None
        elif name in SUITES:
            self.suites.pop()


def parse(raw: bytes) -> Suite:
    """Return the root suite of a file, or raise ``Unreadable``."""
    if len(raw) > xml.MAX_FILE_BYTES:
        raise Unreadable(f"larger than {xml.MAX_FILE_BYTES} bytes")
    xml.check_text(raw)
    builder = _Builder()
    parser = xml.safe_parser(builder.start, builder.end)
    parser.buffer_text = True
    parser.CharacterDataHandler = builder.text
    parser.CommentHandler = builder.comment
    xml.parse_strict(parser, raw)
    if builder.root is None:
        raise Unreadable("no test suite element")
    return builder.root
