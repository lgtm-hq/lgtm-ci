# SPDX-License-Identifier: MIT
"""The laws of the written report: every count and every job, from the text (#2123).

``report_laws`` proves the headline. Here the whole report is read as a reader
does and compared with the records and with how GitHub shows the jobs. Nothing of
the renderer is used: how many different tests there are is worked out again.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import report_build as sample
from report_build import declare, model, tested
from report_laws import One, wrong_alone, wrong_among
from report_rules import ALERTS, tables

# How a kind is headed, and whether it is in full view or folded.
HEADINGS = {
    "failed": "### ❌ Failed tests",
    "errors": "### 💥 Errors outside a test",
    "flaky": "<summary>🔁 Tests that passed on a retry",
    "expected_failures": "<summary>☑️ Expected failures",
    "unexpected_passes": "<summary>❗ Tests expected to fail that passed",
    "skipped": "<summary>⏭️ Skipped tests",
}
KINDS = tuple(HEADINGS)
ALWAYS = ("failed", "errors")
CELLS = {"passed": "✅ Passed", "failed": "❌ Failed", "skipped": "⏭️ Skipped"}
UNNAMED = re.compile(r"^\*\*Not named in the record:\*\* (.*)$", re.MULTILINE)
STRONGEST = {"❌": "failed", "⚠️": "attention", "✅": "passed", "ℹ️": "note"}


@dataclass
class Told:
    """What the caller hands over: records, the end of each job, one word for all."""

    records: Sequence[Any]
    ended: Mapping[str, str] = field(default_factory=dict)
    overall: str | None = None

    @property
    def names(self) -> list[str]:
        """Return every job anybody knows of."""
        legs = [record.leg for record in self.records if record.leg]
        known = [name for leg in legs for name in (*leg.members, leg.leg_id)]
        return list(dict.fromkeys([*known, *self.ended]))

    @property
    def ones(self) -> list[One]:
        """Return the jobs in the terms of the laws of the headline."""
        if len(self.names) < 2:
            word = next(iter(self.ended.values()), self.overall)
            return [One(self.records[0] if self.records else None, word)]
        found = {record.leg.leg_id: record for record in self.records}
        return [One(found.get(name), self.ended.get(name)) for name in self.names]


def count_of(record: Any, kind: str) -> int:
    """Return how many tests of a kind a job counts."""
    if kind == "errors":
        errors = record.tests.errors
        return len(errors.tests) + errors.omitted if errors else 0
    return getattr(record.tests.counts, kind, None) or 0


def named_in(record: Any, kind: str) -> list[Any]:
    """Return the tests of a kind a job names."""
    found = getattr(record.tests, kind)
    return list(found.tests) if found else []


def different(records: Sequence[Any], kind: str) -> int:
    """Return how many different tests are named: equal ones of a job count twice."""
    most: Counter[Any] = Counter()
    for index, record in enumerate(records):
        own: Counter[Any] = Counter()
        for test in named_in(record, kind):
            alone = index if {"id", "message", "reason"} & set(test.cut) else None
            own[test.id, test.message, getattr(test, "reason", None), alone] += 1
        most |= own
    return sum(most.values())


def headline(report: str) -> tuple[str, str]:
    """Return the sentence of the box as it reads, and the kind of box."""
    alert, line = re.findall(r"^> \[!(\w+)\]\n> (.*)$", report, re.MULTILINE)[0]
    icon = ALERTS[alert]
    text = re.sub(r"\\([^\w\s])", r"\1", line.replace("**", "").replace("&#8203;", ""))
    return html.unescape(text).removeprefix(icon).strip(), STRONGEST[icon]


def wrong_text(told: Told, report: str, *, whole: bool = True) -> Iterator[str]:
    """Return everything the report says wrongly; ``whole`` when nothing was cut."""
    ones, (sentence, box) = told.ones, headline(report)
    if len(ones) == 1:
        yield from wrong_alone(ones[0], sentence, box)
    else:
        yield from wrong_among(ones, told.overall, sentence, box)
        yield from _wrong_rows(told, report, box, whole=whole)
    for kind in KINDS:
        yield from _wrong_kind(told, report, kind, whole=whole)


def _wrong_rows(told: Told, report: str, box: str, *, whole: bool) -> Iterator[str]:
    """Check that each job has one row with its own counts."""
    found = {record.leg.leg_id: record for record in told.records}
    rows = [
        dict(zip(head, row, strict=True))
        for head, body in tables(report)
        if head[1:2] == ["Result"]
        for row in body
    ]
    seen = [list(row.values())[0].strip("*") for row in rows]
    for name, row in zip(seen, rows, strict=True):
        counts = found[name].tests.counts if name in found else None
        for key, label in CELLS.items():
            want = None if counts is None else str(getattr(counts, key))
            if row.get(label) != want:
                yield f"{name}: {label} is {row.get(label)}, not {want}"
    if sorted(seen) != sorted(told.names) if whole else set(seen) - set(told.names):
        yield f"rows for {seen}, the jobs are {told.names}"
    if len(seen) == len(told.names) and "GitHub shows at least one job" not in report:
        boxes = [STRONGEST[row["Result"].split(" ")[0]] for row in rows]
        if min(boxes, key=list(STRONGEST.values()).index) != box:
            yield f"the box is {box}, the rows are {boxes}"


def _wrong_kind(told: Told, report: str, kind: str, *, whole: bool) -> Iterator[str]:
    """Check the number in the heading of a kind and what is said to be left out."""
    records = told.records
    counts = [count_of(record, kind) for record in records]
    names = [len(named_in(record, kind)) for record in records]
    heading = rf"^{re.escape(HEADINGS[kind])} \((at least )?(\d+)(, [^)]*)?\)"
    found = re.findall(heading, report, re.MULTILINE)
    due = any(counts) if kind in ALWAYS else any(names)
    if len(found) != due:
        # A folded list may give way; the count stays in the table of results.
        if whole or found or kind in ALWAYS:
            yield f"{kind}: {len(found)} headings, {counts} counted, {names} named"
        return
    for least, number, everywhere in found:
        exact = counts == names
        want = max(different(records, kind), *counts)
        if int(number) != want or bool(least) != (len(told.names) > 1 and not exact):
            yield f"{kind}: ({least}{number}), true is {want}, all named: {exact}"
        if everywhere and not (exact and len(records) == len(told.names)):
            yield f"{kind}: not known to be everywhere"
        if len(told.names) > 1:
            yield from _wrong_rest(records, report, kind)


def _wrong_rest(records: Sequence[Any], report: str, kind: str) -> Iterator[str]:
    """Check that each job with more tests than names is listed with the number."""
    left = {
        record.leg.leg_id: count_of(record, kind) - len(named_in(record, kind))
        for record in records
    }
    left = {name: number for name, number in left.items() if number}
    part = report.partition(HEADINGS[kind])[2]
    part = re.split(r"^### |^<summary>[🔁☑❗⏭🔎]", part, maxsplit=1, flags=re.M)[0]
    said = re.findall(r"([^,]+?) \((\d+) more\)(?:, )?", "".join(UNNAMED.findall(part)))
    if {name: int(number) for name, number in said} != left and len(left) <= 10:
        yield f"{kind}: not named {said}, true is {left}"


# --- lists of every shape -------------------------------------------------------------
# How many a job counts, and the tests it names; "a!" is "a" with another message.
SHAPES: tuple[tuple[int, str | None], ...] = (
    (0, None),
    (2, "a b"),
    (2, "a a"),
    (2, "a! c"),
    (4, "a"),
    (3, None),
)


def shaped(kind: str, shape: tuple[int, str | None]) -> Any:
    """Return tests of which a job counts so many and names these."""
    number, names = shape
    make = tested.Entry if kind == "errors" else tested.Test
    listed = tuple(
        make(id=name[0], message=f"m{name}") for name in (names or "").split()
    )
    tests = sample.counted(3)
    if kind == "errors":
        found = tested.Errors(tests=listed, omitted=number - len(listed), counted=0)
        return replace(tests, errors=found if number else None)
    tests = replace(tests, counts=replace(tests.counts, **{kind: number}))
    if names is None:
        return tests
    omitted = number - len(listed)
    return replace(tests, **{kind: tested.Named(tests=listed, omitted=omitted)})


def job(name: str, tests: Any, members: tuple[str, ...] = (), **more: Any) -> Any:
    """Return a job of a matrix; without members it is a merged run of shards."""
    group = declare.Group.MATRIX if members else None
    return sample.record(
        tests, leg=model.Leg(leg_id=name, group=group, members=members), **more
    )
