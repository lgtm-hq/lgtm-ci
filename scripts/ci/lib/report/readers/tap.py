# SPDX-License-Identifier: MIT
"""Read TAP as BATS and node:test write it (#2123).

- ``# SKIP`` is skipped. ``# TODO`` is skipped too, as in the tools' own counts;
  a ``not ok`` with ``# TODO`` is an expected failure. BATS has no TODO directive.
- node:test writes suites as tests with ``type: 'suite'``. They are not counted,
  but a suite whose own hook failed is an error outside a test.
- The plan says how many tests there should be. When the stream has fewer or
  more, no plan, or ``Bail out!``, the results are incomplete.
- node:test and Mocha end with their totals. They must fit what was read.

TAP has no mark for a retry. Vitest nests its tests in braces, which is no TAP;
such a file is refused, and its JSON report has everything.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from ..declare import Clock
from ..measured import Tool
from ..tested import Plan
from .forms import BATS, without_stack
from .gather import Found, Outcome
from .messages import as_given
from .places import is_file, outside, spot, where
from .tap_stream import Point, Stream
from .values import Unreadable, agree, number, plain, timing, xml

MAX_BYTES = 64 * 1024 * 1024
_DIRECTIVE = re.compile(r"(?:^|\s)# ?((?i:skip)|TODO)\b\S*[ \t]*(.*)")
_BATS_SKIP = re.compile(r"(?:^|\s)# (skip)\b[ \t]*(.*)")
_TIME_MARK = re.compile(r" # in (\d{1,9}) ms$")
_TIME_WORDS = re.compile(r" in (\d{1,9})ms(?= #|$)")
_INNER = re.compile(r"(\d{1,9}) subtests? failed")
#: Totals that only node:test writes; Mocha has tests, pass and fail.
NODE = {"suites", "cancelled", "skipped", "todo"}


def read(raw: bytes, root: str | None = None, *, bats: Tool | None = None) -> Found:
    """Read a stream.

    Args:
        raw: The content of the file.
        bats: BATS writes a leading dash and TODO literally in a title.
        root: The job's workspace; paths below it become relative to it.

    Returns:
        What the file holds.
    """
    if len(raw) > MAX_BYTES:
        raise Unreadable(f"larger than {MAX_BYTES} bytes")
    stream = Stream()
    for line in plain(xml.decode_strict(raw)).split("\n"):
        stream.line(line.rstrip("\r"), bats=bats is not None)
    if not stream.points and stream.plan is None and not stream.gaps:
        raise Unreadable("no TAP: neither a plan nor a test")
    stream.end()
    found = Found()
    adder = _Adder(found, root, bats, _has_times(stream, bats))
    for point in stream.points:
        adder.add(point)
    for why in [*stream.gaps, *adder.lost(stream)]:
        found.missing(why)
    totals = _totals(stream)
    _check(found, totals, sum(map(_is_suite, stream.points)))
    if stream.plan is not None:
        reported = len(stream.waiting.get(0, ()))
        found.about.plan = Plan(planned=stream.plan[0], reported=reported)
        if not stream.points:
            found.note = stream.plan[1]
    whole = (stream.summary or {}).get("duration_ms", "")
    milliseconds = number(whole)
    if milliseconds is not None:
        found.about.timing = timing(seconds=milliseconds / 1000, reported=whole)
    elif adder.times and None not in adder.times:
        found.about.timing = timing(
            seconds=Decimal(sum(time or 0 for time in adder.times)) / 1000,
            measures=Clock.SUM_OF_TESTS,
        )
    return found


def _has_times(stream: Stream, bats: Tool | None) -> bool:
    """Do the results have timings, or can a time be part of a title?"""
    if not bats:
        passed = [point.text for point in stream.points if point.passed]
        return bool(passed) and all(map(_TIME_WORDS.search, passed))
    if any(_TIME_MARK.search(point.text) for point in stream.points):
        return True
    # In older BATS only tests that ran have a time.
    ran = [
        p.text for p in stream.points if not (p.passed and _BATS_SKIP.search(p.text))
    ]
    if ran:
        return all(map(_TIME_WORDS.search, ran))
    return any(_TIME_WORDS.search(p.text) for p in stream.points)


def _totals(stream: Stream) -> dict[str, int]:
    """Return the totals at the end of the stream."""
    totals = {}
    for name, value in (stream.summary or {}).items():
        if name != "duration_ms":
            if not value.isdigit() or len(value) > 9:
                raise Unreadable(f"# {name} is not a whole number of nine digits")
            totals[name] = int(value)
    return totals


def _check(found: Found, totals: dict[str, int], suites: int) -> None:
    """Compare the totals of node:test or Mocha with what was read."""
    ends = Counter(case.outcome for case in found.cases)
    counted = sum(counted for _, counted in found.errors)
    failed = ends[Outcome.FAILED] + counted
    node = bool(NODE & totals.keys())
    agree("# suites", totals.get("suites"), suites)
    agree("# pass", totals.get("pass"), ends[Outcome.PASSED])
    ran = len(found.cases) + counted if node else ends[Outcome.PASSED] + failed
    agree("# tests", totals.get("tests"), ran)
    left = ends[Outcome.SKIPPED] + ends[Outcome.EXPECTED_FAILURE]
    for names, held in ((("fail", "cancelled"), failed), (("skipped", "todo"), left)):
        # node:test writes them all, so one that is gone counts as 0 and is missed.
        if totals.keys() & set(names):
            whole = sum(totals.get(name, 0) for name in names)
            there = [f"# {name}" for name in names if name in totals]
            agree(" and ".join(there), whole, held)
    if totals.get("fail") or totals.get("cancelled"):
        found.must_show("the totals count a failed test that is not in the stream")


def _is_suite(point: Point) -> bool:
    """Tell whether node:test calls a test a suite."""
    return point.said("type") == "suite"


@dataclass
class _Adder:
    """Adds the tests of a stream to what is found."""

    found: Found
    root: str | None
    bats: Tool | None
    timed: bool
    #: How many of the tests in a test failed.
    failed: Counter[int] = field(default_factory=Counter)
    #: The milliseconds of each test that ran.
    times: list[int | None] = field(default_factory=list)

    def parts(self, point: Point) -> tuple[str, int | None, re.Match[str] | None]:
        """Read the time before discarding a directive or any part of the title."""
        if self.bats:
            version = (self.bats.version or "").removeprefix("v")
            return _bats(
                point, timed=self.timed, double_time=version.startswith("1.5.")
            )
        text, milliseconds = _timed(point.text, words=self.timed)
        return text, milliseconds, _directive(point, text)

    def title(self, point: Point) -> str:
        """Return the title without time and directive."""
        text, _, directive = self.parts(point)
        title = text[: directive.start()] if directive else text
        if self.bats:
            return title
        title = title.strip()
        if "type" in point.block:  # node:test escapes these two, BATS does not
            title = re.sub(r"\\([\\#])", r"\1", title)
        return title

    def add(self, point: Point) -> None:
        """Add one test, or the error of a suite or a file."""
        _, milliseconds, directive = self.parts(point)
        if self.bats and directive and not self.timed:
            self.found.note = (
                "Untimed BATS TAP cannot distinguish a skip from a title containing "
                "'# skip'. These tests are counted under Another outcome."
            )
            self.found.add(Outcome.OTHER, id=point.text)
            return
        if directive is None:
            self.times.append(milliseconds)
            if not point.passed and point.parent:
                self.failed[id(point.parent)] += 1
        titles, around = [self.title(point)], point.parent
        while around:
            titles.insert(0, self.title(around))
            around = around.parent
        texts: dict[str, Any] = {"id": " > ".join(titles)}
        if not point.passed:
            texts |= _failure(point, self.root)
        if _is_suite(point):
            inner = point.said("failureType") == "subtestsFailed"
            if not point.passed and not (inner and self.failed[id(point)]):
                self.found.outside(**texts)
            return
        if not point.passed and directive is None:
            file = point.said("location").rsplit(":", 2)[0]
            if outside(titles[-1]) or is_file(titles[-1], file):
                self.found.outside(counted=True, **texts)
                return
        texts |= {"suite": " > ".join(titles[:-1]), "name": titles[-1]}
        kind = Outcome.PASSED if point.passed else Outcome.FAILED
        if directive:
            todo = "todo" if directive.group(1) == "TODO" else ""
            texts["reason"] = directive.group(2).strip(" -") or todo
            kind = Outcome.SKIPPED if point.passed else Outcome.EXPECTED_FAILURE
        self.found.add(kind, **texts)

    def lost(self, stream: Stream) -> list[str]:
        """Say where a test counts more failed tests in it than there are."""
        gaps = []
        for point in stream.points:
            said = _INNER.fullmatch(point.said("error"))
            held = self.failed[id(point)]
            if said and int(said.group(1)) != held:
                gaps.append(f"a test says {said.group()!r} and has {held} of them")
        return gaps


def _bats(
    point: Point, *, timed: bool, double_time: bool
) -> tuple[str, int | None, re.Match[str] | None]:
    """A time follows the whole BATS title, but precedes an actual skip."""
    text = point.text
    mark = _TIME_MARK.search(text)
    if mark:
        title = text[: mark.start()]
        if double_time:
            title = title.removesuffix(f" in {mark[1]}ms")
        return title, int(mark[1]), None
    words = _TIME_WORDS.search(text) if timed else None
    if words and words.end() == len(text):
        return text[: words.start()], int(words[1]), None
    if words:
        text = text[: words.start()] + text[words.end() :]
    skip = (
        _BATS_SKIP.search(text, words.start() if words else 0) if point.passed else None
    )
    return text, None, skip


def _directive(point: Point, text: str) -> re.Match[str] | None:
    """Return a TAP directive unless it can only be part of the title."""
    match = _DIRECTIVE.search(text)
    if match is None:
        return None
    todo = match.group(1) == "TODO"
    return match if (point.dashed if todo else point.passed) else None


def _failure(point: Point, root: str | None) -> dict[str, Any]:
    """Return place and message of a failure: from its details, else its notes."""
    location = re.fullmatch(r"(.+):(\d{1,9}):\d+", point.said("location"))
    file = location.group(1) if location else ""
    notes = "\n".join(point.notes)
    place = spot(point.said("stack") or notes, file)
    if place is None and location:
        place = (file, int(location.group(2)))
    message = point.said("error") or point.said("message")
    said = as_given(message) or without_stack(notes, BATS)
    return where(place, root) | {"message": said}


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
