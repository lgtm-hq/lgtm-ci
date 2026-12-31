# SPDX-License-Identifier: MIT
"""The tests of a TAP stream with what belongs to each, as written (#2123).

A stream is read line by line. A test of a test is indented by four spaces and
comes before it, as node:test writes it; its details are a block between ``---``
and ``...``, indented by two. Whatever does not fit in this order, or says
``not ok`` in a place where no test can be, is kept as a gap: the stream is not
all there, or not what it seems.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .values import Unreadable, xml

STEP = 4  # spaces from a test to the tests in it
_POINT = re.compile(r"( *)(not )?ok\b(?: +(\d{1,9}))?( +-)?(?: +(.*))?")
_PLAN = re.compile(r"( *)1\.\.(\d{1,9})[ \t]*(?:#[ \t]*(.*))?")
_BAIL = re.compile(r"\s*Bail out!\s*(.*)")
_FAILS = re.compile(r"\s*(not ok\b|Bail out!)")
_NUMBERED = re.compile(r"\s*not ok \d")
_FIELD = re.compile(r"\s+(\w+): ?(.*)")
_SUMMARY = re.compile(
    r"# (tests|suites|pass|fail|cancelled|skipped|todo|duration_ms) ([0-9.]{1,30})"
)


@dataclass(eq=False)
class Point:
    """One line ``ok`` or ``not ok`` with what belongs to it."""

    depth: int
    passed: bool
    text: str
    dashed: bool
    #: The test or suite it is in.
    parent: Point | None = None
    notes: list[str] = field(default_factory=list)
    block: dict[str, list[str]] = field(default_factory=dict)

    def said(self, name: str) -> str:
        """Return a field of its details."""
        return "\n".join(self.block.get(name, ()))


class Stream:
    """The lines of a stream, sorted into tests."""

    def __init__(self) -> None:
        #: Every test, in the order of the stream: the inner ones come first.
        self.points: list[Point] = []
        #: The tests of each depth whose own test has not come yet.
        self.waiting: dict[int, list[Point]] = {}
        #: The plan of each depth and what is said about it.
        self.plans: dict[int, tuple[int, str]] = {}
        self.gaps: list[str] = []
        #: The totals after the last test; None when the plan came first, because
        #: such a stream (BATS) has none, and what looks like one was printed.
        self.summary: dict[str, str] | None = {}
        self.last: Point | None = None
        #: The open field of a block; empty before the first one.
        self.key: str | None = None

    @property
    def plan(self) -> tuple[int, str] | None:
        """Return the plan of the whole stream."""
        return self.plans.get(0)

    def line(self, line: str, *, bats: bool = False) -> None:
        """Take the next line."""
        if self.key is not None and self._block(line):
            return
        point = _POINT.fullmatch(line)
        plan = _PLAN.fullmatch(line)
        bail = _BAIL.fullmatch(line)
        if point and _is_test(point):
            self._point(point, bats=bats)
        elif self.last and line == " " * (self.last.depth + 2) + "---":
            self.key = ""
        elif plan and len(plan.group(1)) % STEP == 0:
            self._plan(plan)
        elif bail:
            why = bail.group(1) or "Bail out!"
            self.gaps.append(f"the tests stopped early: {why}")
        else:
            self._note(line)

    def end(self) -> None:
        """Say what is still open at the end of the stream."""
        if self.key is not None:
            self.gaps.append("the stream ends in the details of a test")
        lost = sum(len(tests) for depth, tests in self.waiting.items() if depth)
        if lost:
            self.gaps.append(f"{lost} inner test(s) have no test that they belong to")
        elif any(self.plans.keys() - {0}):
            self.gaps.append("an inner plan has no test that it belongs to")
        reported = len(self.waiting.get(0, ()))
        if self.plan is None:
            self.gaps.append("the stream has no plan, so it may have been cut off")
        elif self.plan[0] != reported:
            self.gaps.append(
                f"{self.plan[0]} tests were planned and {reported} reported"
            )

    def _point(self, match: re.Match[str], *, bats: bool) -> None:
        """Take a test; the deeper ones before it are its own."""
        text = match.group(5) or ""
        if bats and match.group(3):
            # BATS writes one separator, then the exact title including any dash.
            text = match.string[match.end(3) + 1 :]
        elif text.endswith("{"):
            raise Unreadable("tests nested in braces are not TAP; use the JSON report")
        depth = len(match.group(1))
        if depth > STEP * xml.MAX_DEPTH:
            raise Unreadable(f"tests nested deeper than {xml.MAX_DEPTH}")
        point = Point(
            depth=depth,
            passed=not match.group(2),
            text=text,
            dashed=match.group(4) is not None,
        )
        self._adopt(point)
        if depth == 0 and self.plan and 0 not in self.waiting:
            self.summary = None
        self.waiting.setdefault(depth, []).append(point)
        self.points.append(point)
        self.last = point

    def _adopt(self, point: Point) -> None:
        """Give a test the tests in it, which came before it."""
        own = point.depth + STEP
        levels = {level for level in self.waiting if level > point.depth}
        plans = {level for level in self.plans if level > point.depth}
        if (levels | plans) - {own}:
            self.gaps.append("inner tests are indented in a way no tool writes")
        planned, held = self.plans.get(own), len(self.waiting.get(own, ()))
        if planned and planned[0] != held:
            raise Unreadable(f"an inner plan of {planned[0]} with {held} tests")
        for level in levels:
            for inner in self.waiting.pop(level):
                inner.parent = point
        for level in plans:
            del self.plans[level]

    def _plan(self, match: re.Match[str]) -> None:
        """Take a plan."""
        depth = len(match.group(1))
        if depth in self.plans:
            raise Unreadable("the stream has two plans for the same tests")
        self.plans[depth] = (int(match.group(2)), match.group(3) or "")
        self.last = None

    def _block(self, line: str) -> bool:
        """Take a line of a test's details; False when they ended without a mark."""
        point = self.last
        base = point.depth + 2 if point else 0
        indent = len(line) - len(line.lstrip())
        if point is None or (line.strip() and indent < base):
            self.gaps.append("the details of a test have no end")
            self.key = None
            return False
        if line == " " * base + "...":
            self.key = None
            return True
        if _FAILS.match(line) and (point.passed or indent == base):
            self.gaps.append(f"the details of a test say {line.strip()[:80]!r}")
        match = _FIELD.fullmatch(line) if indent == base else None
        if match:
            self.key, value = match.group(1), match.group(2)
            if value in ("|-", "|", ">-", ">"):
                value = ""
            elif len(value) > 1 and value[0] == value[-1] == "'":
                value = value[1:-1].replace("''", "'")
            point.block[self.key] = [value] if value else []
        elif self.key:
            # Below its name a text is indented by two more; the rest is its own.
            own = line[base + 2 :] if indent >= base + 2 else line.strip()
            point.block[self.key].append(own)
        return True

    def _note(self, line: str) -> None:
        """Take a line that is neither a test nor a plan."""
        total = _SUMMARY.fullmatch(line)
        if total and self.summary is not None:
            name, value = total.groups()
            if self.summary.setdefault(name, value) != value:
                raise Unreadable(f"# {name} is there twice, with two numbers")
            return
        # BATS comments on a failure, Mocha indents what it says about it.
        told = self.last is not None and line.startswith(("# ", "  "))
        # A failure can quote such words; with a number it is a result out of place.
        quoted = told and self.last and not self.last.passed
        if _FAILS.match(line) and not (quoted and not _NUMBERED.match(line)):
            self.gaps.append(f"a line that is no test says {line.strip()[:80]!r}")
        if told and self.last:
            self.last.notes.append(line[2:])


def _is_test(match: re.Match[str]) -> bool:
    """Tell whether a line is a test: an inner one always has number and dash."""
    depth = len(match.group(1))
    inner = depth % STEP == 0 and match.group(3) and match.group(4)
    return not depth or bool(inner)
