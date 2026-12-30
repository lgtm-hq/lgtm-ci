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
from functools import cached_property

from .values import Unreadable, xml

SUITES = ("testsuite", "testsuites")
SKIPPED = "skipped"
FAILURES = ("failure", "error")
#: Attempts before the last one, as Surefire and nextest write them.
PASSED_LATER = ("flakyFailure", "flakyError")
FAILED_AGAIN = ("rerunFailure", "rerunError")
RETRIED = (*PASSED_LATER, *FAILED_AGAIN)
RESULTS = (SKIPPED, *FAILURES, *PASSED_LATER, *FAILED_AGAIN)
#: Output inside a result; it is not the message.
OUTPUT = ("system-out", "system-err")
_COUNT = re.compile(r"\s*([0-9]{1,9})\s*")
_NODE_TOTAL = re.compile(
    r"\s*(tests|suites|pass|fail|cancelled|skipped|todo|duration_ms)"
    r" ([0-9.]{1,30})\s*"
)
#: Words in ``status`` or ``result`` of a test case that say that it failed.
FAILED_WORDS = {"fail", "failed", "failure", "error", "broken"}


@dataclass
class Result:
    """What a test case says about its end: a failure, a skip, an attempt."""

    kind: str
    attrs: dict[str, str]
    parts: list[str] = field(default_factory=list)

    @cached_property
    def text(self) -> str:
        """Return the text, which is not asked for before the file is read."""
        return "".join(self.parts)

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

    def close(self) -> None:
        """Take what the attributes say about a failure that has no element."""
        if not self.of(*FAILURES, *RETRIED):
            self.results += list(_said_failed(self.attrs))[:1]

    @property
    def name(self) -> str:
        """Return the name; jest-junit puts a space before one without a group."""
        return self.attrs.get("name", "").strip()

    @property
    def classname(self) -> str:
        """Return the class, without a space around it."""
        return self.attrs.get("classname", "").strip()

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
    #: Failures written into the suite itself, outside a test case.
    loose: list[Result] = field(default_factory=list)
    #: The totals and the duration that node:test writes as comments; all of a
    #: file are kept at its root.
    comments: dict[str, str] = field(default_factory=dict)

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
        #: Holds the root suite, and the comments of all levels.
        self.file = Suite({})
        self.names: list[str] = []
        self.suites = [self.file]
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
        elif self.result is None and parent in SUITES and name in RESULTS:
            self.result = Result(name, attrs)
            self.suites[-1].loose.append(self.result)
        elif self.muted or name in OUTPUT:
            self.muted += 1
        elif name in RESULTS:
            raise Unreadable(f"a <{name}> where no tool writes one")
        elif name == "property" and self.case is None:
            self.suites[-1].properties[attrs.get("name", "")] = attrs.get("value", "")

    def _suite(self, parent: str | None, attrs: dict[str, str]) -> None:
        """Open a suite."""
        if parent is not None and parent not in SUITES:
            raise Unreadable("a test suite inside a test case")
        suite = Suite(attrs)
        self.suites[-1].items.append(suite)
        self.suites.append(suite)

    def text(self, data: str) -> None:
        """Keep the text of a result, without output captured inside it."""
        if self.result and not self.muted:
            self.result.parts.append(data)

    def comment(self, data: str) -> None:
        """Keep the totals that node:test writes as comments, wherever they are."""
        match = _NODE_TOTAL.fullmatch(data)
        if match:
            name, value = match.groups()
            if self.file.comments.setdefault(name, value) != value:
                raise Unreadable(f"{name} is there twice, with two numbers")

    def end(self, name: str) -> None:
        """Handle an element end."""
        self.names.pop()
        if self.muted:
            self.muted -= 1
        elif name == "testcase":
            if self.case:
                self.case.close()
            self.case = None
        elif self.result and name == self.result.kind:
            self.result = None
        elif name in SUITES:
            self.suites.pop()


def _said_failed(attrs: dict[str, str]) -> Iterator[Result]:
    """Give the failures that the attributes of a test case speak of.

    node:test repeats the message there, other tools have a word for the end.
    """
    for kind in FAILURES:
        if kind in attrs:
            yield Result(kind, {"message": attrs[kind]})
    for name in ("status", "result"):
        if attrs.get(name, "").lower() in FAILED_WORDS:
            yield Result("failure", {})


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
    root = builder.file.suites[0]  # a well-formed file has exactly one
    root.comments = builder.file.comments
    return root
