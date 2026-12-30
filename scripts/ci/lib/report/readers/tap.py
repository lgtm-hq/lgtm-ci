# SPDX-License-Identifier: MIT
"""Read TAP as BATS and node:test write it (#2123).

- ``# SKIP`` is skipped. ``# TODO`` is skipped too, as in the tools' own counts;
  a ``not ok`` with ``# TODO`` is an expected failure and fails no run.
- node:test writes suites as tests with ``type: 'suite'``. They are not counted,
  but a suite whose own hook failed is an error outside a test.
- The plan says how many tests there should be. When the stream has fewer or
  more, no plan, or ``Bail out!``, the results are incomplete.

TAP has no mark for a retry. Vitest nests its tests in braces, which is no TAP;
such a file is refused, and its JSON report has everything.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from ..declare import Clock
from ..tested import Plan
from .gather import Found, Outcome
from .places import is_file, outside, spot, where, without_place
from .values import Unreadable, agree, first_words, number, plain, timing, xml

MAX_BYTES = 64 * 1024 * 1024
_POINT = re.compile(r"( *)(not )?ok\b(?: +(\d{1,9}))?( +-)?(?: +(.*))?")
_PLAN = re.compile(r"( *)1\.\.(\d{1,9})[ \t]*(?:#[ \t]*(.*))?")
_BAIL = re.compile(r" *Bail out!\s*(.*)")
_DIRECTIVE = re.compile(r"(?:^|\s)# ?((?i:skip)|TODO)\b\S*[ \t]*(.*)")
_TIME_MARK = re.compile(r" # in (\d{1,9}) ms$")
_TIME_WORDS = re.compile(r" in (\d{1,9})ms(?= #|$)")
_FIELD = re.compile(r"\s+(\w+): ?(.*)")
_SUMMARY = re.compile(
    r"# (tests|suites|pass|fail|cancelled|duration_ms) ([0-9.]{1,30})"
)


@dataclass
class _Point:
    """One line ``ok`` or ``not ok`` with what follows it."""

    depth: int
    passed: bool
    text: str
    dashed: bool
    notes: list[str] = field(default_factory=list)
    block: dict[str, str] = field(default_factory=dict)
    inner: list[_Point] = field(default_factory=list)


def read(raw: bytes, root: str | None = None) -> Found:
    """Read a stream.

    Args:
        raw: The content of the file.
        root: The job's workspace; paths below it become relative to it.

    Returns:
        What the file holds.
    """
    if len(raw) > MAX_BYTES:
        raise Unreadable(f"larger than {MAX_BYTES} bytes")
    stream = _Stream()
    for line in plain(xml.decode_strict(raw)).split("\n"):
        stream.line(line.rstrip("\r"))
    points = stream.points.get(0, [])
    if not points and stream.plan is None and stream.bail is None:
        raise Unreadable("no TAP: neither a plan nor a test")
    found = Found()
    words = all(_TIME_WORDS.search(p.text) for p in points if p.passed) and any(
        p.passed for p in points
    )
    adder = _Adder(found=found, root=root, words=words)
    adder.points(points, ())
    summary = stream.summary
    if {"tests", "suites", "cancelled"} <= set(summary):
        held = len(found.cases) + sum(counted for _, counted in found.errors)
        agree("# tests", int(number(summary["tests"]) or 0), held)
    if stream.plan is not None:
        found.plan = Plan(planned=stream.plan, reported=len(points))
    found.gap = stream.gap(len(points))
    found.nothing = stream.plan_note
    whole = number(summary.get("duration_ms", ""))
    if whole is not None:
        found.about.timing = timing(
            seconds=whole / 1000, reported=summary["duration_ms"]
        )
    elif adder.times and None not in adder.times:
        found.about.timing = timing(
            seconds=Decimal(sum(time or 0 for time in adder.times)) / 1000,
            measures=Clock.SUM_OF_TESTS,
        )
    return found


class _Stream:
    """The lines of a stream, sorted into tests by their depth."""

    def __init__(self) -> None:
        self.points: dict[int, list[_Point]] = {}
        self.plan: int | None = None
        self.plan_note = ""
        self.bail: str | None = None
        self.summary: dict[str, str] = {}
        self.last: _Point | None = None
        #: The open field of a YAML block; empty before the first one.
        self.key: str | None = None

    def line(self, line: str) -> None:
        """Take the next line."""
        if self.key is not None:
            self._block(line)
            return
        point = _POINT.fullmatch(line)
        if point:
            self._point(point)
            return
        if self.last and line.strip() == "---":
            self.key = ""
            return
        plan = _PLAN.fullmatch(line)
        if plan:
            self._plan(plan)
            return
        bail = _BAIL.fullmatch(line)
        if bail:
            self.bail = bail.group(1)
            return
        summary = _SUMMARY.fullmatch(line)
        if summary:
            self.summary[summary.group(1)] = summary.group(2)
        elif self.last and line.startswith(("# ", "  ")):
            # BATS comments on a failure, Mocha indents what it says about it.
            self.last.notes.append(line[2:])

    def gap(self, reported: int) -> str:
        """Return why the results are not complete, or an empty text."""
        if self.bail is not None:
            return f"the tests stopped early: {self.bail or 'Bail out!'}"
        if self.plan is None:
            return "the stream has no plan, so it may have been cut off"
        if self.plan != reported:
            return f"{self.plan} tests were planned and {reported} reported"
        return ""

    def _point(self, match: re.Match[str]) -> None:
        """Open a test; the deeper ones before it are its own."""
        text = match.group(5) or ""
        if text.endswith("{"):
            raise Unreadable("tests nested in braces are not TAP; use the JSON report")
        depth = len(match.group(1))
        point = _Point(
            depth=depth,
            passed=not match.group(2),
            text=text,
            dashed=match.group(4) is not None,
        )
        deeper = [level for level in self.points if level > depth]
        if deeper:
            point.inner = self.points[min(deeper)]
            for level in deeper:
                del self.points[level]
        self.points.setdefault(depth, []).append(point)
        self.last = point

    def _plan(self, match: re.Match[str]) -> None:
        """Take the plan of the stream; an inner one must fit its tests."""
        depth, planned = len(match.group(1)), int(match.group(2))
        self.last = None
        if depth:
            held = len(self.points.get(depth, []))
            if held and held != planned:
                raise Unreadable(f"an inner plan of {planned} with {held} tests")
        elif self.plan is not None:
            raise Unreadable("the stream has two plans")
        else:
            self.plan, self.plan_note = planned, match.group(3) or ""

    def _block(self, line: str) -> None:
        """Take a line of the YAML block below a test: its simple fields."""
        point = self.last
        if point is None or line.strip() == "...":
            self.key = None
            return
        match = _FIELD.fullmatch(line)
        indent = len(line) - len(line.lstrip())
        if match and indent <= point.depth + 2:
            self.key, value = match.group(1), match.group(2)
            if value in ("|-", "|", ">-", ">"):
                value = ""
            elif len(value) > 1 and value[0] == value[-1] == "'":
                value = value[1:-1].replace("''", "'")
            point.block[self.key] = value
        elif self.key:
            text = point.block[self.key]
            point.block[self.key] = f"{text}\n{line.strip()}" if text else line.strip()


@dataclass
class _Adder:
    """Adds the tests of a stream to what is found."""

    found: Found
    root: str | None
    #: Whether every passed test has a time that could be part of its title.
    words: bool
    #: The milliseconds of each test that ran.
    times: list[int | None] = field(default_factory=list)

    def points(self, points: Sequence[_Point], titles: tuple[str, ...]) -> None:
        """Add tests, each after the tests in it, as the stream has them."""
        for point in points:
            text, milliseconds = _timed(point.text, words=self.words)
            directive = _directive(point, text)
            title = (text[: directive.start()] if directive else text).strip()
            if "type" in point.block:  # node:test escapes these two, BATS does not
                title = re.sub(r"\\([\\#])", r"\1", title)
            self.points(point.inner, (*titles, title))
            if directive is None:
                self.times.append(milliseconds)
            self._point(point, (*titles, title), directive)

    def _point(
        self,
        point: _Point,
        titles: tuple[str, ...],
        directive: re.Match[str] | None,
    ) -> None:
        """Add one test, or the error of a suite or a file."""
        title = titles[-1]
        texts: dict[str, Any] = {"id": " > ".join(titles)}
        if not point.passed:
            texts |= _failure(point, self.root)
        if point.block.get("type") == "suite":
            broken = point.block.get("failureType") != "subtestsFailed"
            if broken and not point.passed:
                self.found.outside(**texts)
            return
        if not point.passed and directive is None:
            file = point.block.get("location", "").rsplit(":", 2)[0]
            if outside(title) or is_file(title, file):
                self.found.outside(counted=True, **texts)
                return
        texts |= {"suite": " > ".join(titles[:-1]), "name": title}
        kind = Outcome.PASSED if point.passed else Outcome.FAILED
        if directive:
            todo = "todo" if directive.group(1) == "TODO" else ""
            texts["reason"] = directive.group(2).strip(" -") or todo
            kind = Outcome.SKIPPED if point.passed else Outcome.EXPECTED_FAILURE
        self.found.add(kind, **texts)


def _directive(point: _Point, text: str) -> re.Match[str] | None:
    """Return the directive of a test, unless it can only be part of the title.

    BATS writes ``not ok 3 title`` and leaves a ``#`` in the title as it is. So a
    failure never becomes a skipped test, and only a stream that writes
    ``not ok 3 - title`` can say ``# TODO``.
    """
    match = _DIRECTIVE.search(text)
    if match is None:
        return None
    todo = match.group(1) == "TODO"
    return match if (point.dashed if todo else point.passed) else None


def _failure(point: _Point, root: str | None) -> dict[str, Any]:
    """Return place and message of a failure: from its block, else its notes."""
    location = re.fullmatch(r"(.+):(\d{1,9}):\d+", point.block.get("location", ""))
    file = location.group(1) if location else ""
    notes = "\n".join(point.notes)
    place = spot(point.block.get("stack") or notes, file)
    if place is None and location:
        place = (file, int(location.group(2)))
    message = point.block.get("error") or point.block.get("message")
    text = message or without_place(f"{notes}\n")
    return where(place, root) | {"message": first_words(text)}


def _timed(text: str, *, words: bool) -> tuple[str, int | None]:
    """Split the time off that BATS adds to a title: ``# in 2 ms`` or ``in 2ms``.

    The second form could be part of a title, so it counts only when every
    passed test of the stream has it.
    """
    for pattern, used in ((_TIME_MARK, True), (_TIME_WORDS, words)):
        match = pattern.search(text) if used else None
        if match:
            return text[: match.start()] + text[match.end() :], int(match.group(1))
    return text, None
