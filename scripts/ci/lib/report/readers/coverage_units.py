# SPDX-License-Identifier: MIT
"""What a coverage file holds, and how that becomes the record's coverage (#2123).

A reader fills ``Held`` with two kinds of facts and judges neither:

- ``units``: every line, branch, function or statement the file names, with its
  hits. They are counted here, and they can be merged: the same unit in two
  files of two shards is one unit, covered when either covered it.
- ``said``: every figure the file gives about itself, covered and total or only
  a percentage. One file keeps the tool's own figure. Totals of shards overlap,
  so they are never added: files that give a metric as a total only are refused
  together, with the reason.

One law holds for all formats: **every number a file gives about itself is
compared with what was read, and a difference is a reason, never a number.**
``say`` refuses a figure that cannot be true or that the file gives twice in two
ways, and ``settle`` refuses one that does not fit the units. A total of 0 is not
a figure, and no metric is worked out from another one.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from .. import figures
from ..declare import MAX_COUNT, PERCENT, CoverageState, MetricName
from ..measured import ALWAYS, Coverage, Metric, Metrics, Tool
from .values import Unreadable, inside

#: What identifies a unit: the file and, for example, the line.
Key = tuple[Any, ...]
#: Units of all files together, looked at while reading: memory stays bounded.
MAX_UNITS = 5_000_000
#: What to do instead when shards give a metric only as totals, where a tool
#: has no data of its own to merge or writes a report that can be merged.
ADVICE = {
    "lcov": (
        "Run the tests in one job or hand in the reports one by one; llvm-cov can "
        "merge its own data instead."
    ),
    "istanbul": "Hand in coverage-final.json or lcov.info, which can be merged.",
}
OWN_DATA = "Merge the tool's own data and hand in one report."
_COUNT = re.compile(r"[0-9]{1,9}")
_HITS = re.compile(r"[0-9]{1,20}")
_ABSOLUTE = re.compile(r"/|[A-Za-z]:/")


@dataclass
class Named:
    """How one coverage file names its source files and what it counts in them."""

    #: How the units of a source file are named, where a format knows two ways.
    ways: dict[tuple[MetricName, str], str] = field(default_factory=dict)
    #: How the counters of each source file are numbered, where units are
    #: numbers that only a map in the same file explains: the map, in short.
    numbered: dict[str, str] = field(default_factory=dict)
    #: Why the names of its source files compare with those of no other file.
    apart: str = ""


@dataclass
class Held:
    """What one coverage file holds."""

    units: dict[MetricName, dict[Key, int]] = field(default_factory=dict)
    #: Units that stand for more than one: the statements of a block of Go.
    weights: dict[Key, int] = field(default_factory=dict)
    said: dict[MetricName, Metric] = field(default_factory=dict)
    #: The metrics the tool says it measured, where a format says so.
    measures: tuple[MetricName, ...] | None = None
    tool: Tool | None = None
    #: What the tool says the code has none of. A total of 0 alone does not say it:
    #: some tools write one for what they never measured.
    none: set[MetricName] = field(default_factory=set)
    named: Named = field(default_factory=Named)

    @property
    def size(self) -> int:
        """Return how many units are held."""
        return sum(map(len, self.units.values()))

    def way(self, metric: MetricName, source: str, name: str) -> None:
        """Keep how a source file's units are named; two ways do not add up."""
        other = self.named.ways.setdefault((metric, source), name)
        if other != name:
            raise Unreadable(
                f"{source[:80]}: its {words(metric)} are named by {other} here and "
                f"by {name} there, so they cannot be counted together"
            )

    def room(self, more: int = 0) -> None:
        """Refuse a file that names more units than a report may hold."""
        if self.size + more > MAX_UNITS:
            raise Unreadable(f"more than {MAX_UNITS} lines, branches and functions")

    def hit(self, metric: MetricName, key: Key, hits: int, weight: int = 1) -> None:
        """Add the hits of one unit; a unit named twice is one unit."""
        units = self.units.setdefault(metric, {})
        if key not in units:
            self.room(1)
            if weight != 1:
                self.weights[key] = weight
        elif self.weights.get(key, 1) != weight:
            raise Unreadable(f"{words(metric)}: a block is given two sizes")
        units[key] = min(units.get(key, 0) + hits, MAX_COUNT)

    def count(self, metric: MetricName) -> Metric:
        """Count the units of a metric: covered are those with a hit."""
        units = self.units.get(metric, {})
        covered = total = 0
        for key, ran in units.items():
            size = self.weights.get(key, 1)
            covered, total = covered + (size if ran else 0), total + size
        if total > MAX_COUNT:
            raise Unreadable(f"more than {MAX_COUNT} {words(metric)}")
        return Metric(covered=covered, total=total)

    def say(
        self,
        metric: MetricName,
        covered: int,
        total: int,
        percent: str | None = None,
        where: str = "the file",
    ) -> None:
        """Keep a figure the file gives; one that cannot be true is refused.

        Args:
            metric: The metric the figure is of.
            covered: How much the file says is covered.
            total: How much it says there is.
            percent: Its own percentage, when it writes one.
            where: The place of the figure, for the reason.
        """
        name = words(metric)
        if not total and percent is not None and Decimal(percent) == 100:
            self.none.add(metric)
        if not 0 <= covered <= total <= MAX_COUNT:
            raise Unreadable(f"{name}: {where} says {covered} covered of {total}")
        found = Metric(covered=covered, total=total, percent=percent if total else None)
        if not figures.agrees(found):
            why = f"{name}: {percent}% does not fit {covered} of {total}"
            raise Unreadable(why)
        before = self.said.get(metric)
        if before and before.total is not None and (covered, total) != _pair(before):
            raise Unreadable(
                f"{name}: {where} says {covered} of {total}, and elsewhere the "
                f"file says {before.covered} of {before.total}"
            )
        self.said[metric] = found if percent or not before else before

    def settle(self) -> Held:
        """Refuse a file whose own figure differs from what it names."""
        for metric, figure in self.said.items():
            own = self.count(metric) if metric in self.units else None
            if own and figure.total is not None and _pair(figure) != _pair(own):
                raise Unreadable(
                    f"{words(metric)}: the file says {figure.covered} of "
                    f"{figure.total} and names {own.covered} of {own.total}"
                )
        return self


def _pair(metric: Metric) -> tuple[int | None, int | None]:
    """Return covered and total of a figure."""
    return metric.covered, metric.total


def words(metric: MetricName) -> str:
    """Return the name of a metric as a person writes it."""
    return metric.value.replace("_", " ")


def count(text: str | None, name: str) -> int:
    """Return a whole number of a file; anything else makes the file unreadable."""
    if text is None or not _COUNT.fullmatch(text.strip()):
        raise Unreadable(f"{name} is not a whole number of at most nine digits")
    return int(text)


def times(text: str | None, name: str) -> int:
    """Return how often something ran: only whether it is above 0 matters.

    A hot loop runs more often than there may be lines, so a counter of 64 bits
    is read in full and kept at the largest count.
    """
    if text is None or not _HITS.fullmatch(text.strip()):
        raise Unreadable(f"{name} is not a whole number of at most twenty digits")
    return min(int(text), MAX_COUNT)


def whole(value: Any, name: str) -> int:
    """Return a count of a JSON file: a whole number from 0 to the limit."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise Unreadable(f"{name} is not a whole number")
    if not 0 <= value <= MAX_COUNT:
        raise Unreadable(f"{name} is {str(value)[:20]}, outside 0 to {MAX_COUNT}")
    return value


def digits(value: Decimal | int | None, name: str) -> str | None:
    """Return a percentage in the tool's own digits, or None when there is none."""
    if value is None:
        return None
    text = format(Decimal(value), "f")
    if not re.fullmatch(PERCENT, text):
        raise Unreadable(f"{name} is no percentage from 0 to 100: {text[:40]}")
    return text


def joined(parts: Sequence[Held], form: str, root: str | None = None) -> Held:
    """Merge the files of shards unit by unit; one file stays as it is.

    A unit is the same in two shards when both name its source file alike.
    Paths below the root are compared relative to it. A path that stays
    absolute proves nothing: shards on two machines name one file in two ways,
    and it would count twice. So every shard must name the same absolute paths.
    """
    if len(parts) == 1:
        return parts[0]
    start = f"{len(parts)} {form} files cannot be merged: "
    _mergeable(parts, form)
    merged = Held(
        measures=parts[0].measures,
        tool=parts[0].tool if len({part.tool for part in parts}) == 1 else None,
        none=set.intersection(*(part.none for part in parts)),
    )
    outside: list[set[str]] = []
    short: dict[str, str] = {}
    for part in parts:
        outside.append(_taken(merged, part, short, root))
        _ways(merged, part, short, start)
        _numbered(merged, part, short, start)
    odd = set.union(*outside) - set.intersection(*outside)
    if odd:
        raise Unreadable(
            f"{start}{figures.number(len(odd), 'absolute path')} not named by "
            f"every file, such as {min(odd)[:200]}, so one source file could count "
            "twice",
            "Hand in the workspace of the job, so that paths can be compared.",
        )
    return merged


def _mergeable(parts: Sequence[Held], form: str) -> None:
    """Refuse shards that give a metric only as a total, or measure differently."""
    start = f"{len(parts)} {form} files cannot be merged: "
    lone = {
        name
        for part in parts
        for name, metric in part.said.items()
        if figures.measured(metric) and name not in part.units
    }
    if lone:
        names = ", ".join(words(name) for name in MetricName if name in lone)
        raise Unreadable(
            f"{start}they give {names} only as totals, and the totals of shards "
            "overlap",
            ADVICE.get(form, OWN_DATA),
        )
    apart = next((part.named.apart for part in parts if part.named.apart), "")
    if apart:
        raise Unreadable(f"{start}{apart}", OWN_DATA)
    kinds = {part.measures for part in parts}
    if len(kinds) > 1:
        told = sorted(", ".join(map(words, kind or ())) or "nothing" for kind in kinds)
        raise Unreadable(
            f"{start}they do not measure the same. One measures "
            f"{', another '.join(told)}"
        )


def _taken(
    merged: Held, part: Held, short: dict[str, str], root: str | None
) -> set[str]:
    """Add the units of one shard, each under the short path of its source file.

    Returns:
        The paths of this shard that stay absolute.
    """
    outside = set()
    for name, units in part.units.items():
        for key, hits in units.items():
            source = str(key[0]) if key else ""
            if source not in short:
                short[source] = inside(source, root)
            source = short[source]
            if _ABSOLUTE.match(source):
                outside.add(source)
            merged.hit(name, (source, *key[1:]), hits, part.weights.get(key, 1))
    return outside


def _ways(merged: Held, part: Held, short: dict[str, str], start: str) -> None:
    """Keep how a shard names the units of each source file; all must agree."""
    for (metric, source), way in part.named.ways.items():
        try:
            merged.way(metric, short.get(source, source), way)
        except Unreadable as error:
            raise Unreadable(f"{start}{error}") from None


def _numbered(merged: Held, part: Held, short: dict[str, str], start: str) -> None:
    """Refuse shards that number the counters of one source file differently.

    Istanbul numbers statements, functions and branches as it instruments a
    file. Two shards that did not instrument it alike give the same number to
    two things, and adding them covers what never ran.
    """
    for source, digest in part.named.numbered.items():
        name = short.get(source, source)
        if merged.named.numbered.setdefault(name, digest) != digest:
            raise Unreadable(
                f"{start}{name[:200]}: the files number its statements, functions "
                "and branches differently, so their counts do not add up",
                "Instrument every shard alike, or merge them with Istanbul's own "
                "tools and hand in one report.",
            )


def coverage(parts: Sequence[Held], form: str, root: str | None = None) -> Coverage:
    """Return the coverage part of a record from the files of one run.

    Args:
        parts: What each file holds: one file, or one per shard.
        form: The format of the files.
        root: The job's workspace, by which the paths of shards are compared.

    Returns:
        The figures, or that there was nothing to measure.
    """
    held = joined(parts, form, root)
    found = {
        name: held.said.get(name) or held.count(name)
        for name in MetricName
        if name in held.said or name in held.units
    }
    measured = {
        name.value: metric for name, metric in found.items() if figures.measured(metric)
    }
    none = {name.value: Metric(covered=0, total=0) for name in held.none - {*ALWAYS}}
    if not measured:
        state = CoverageState.NOTHING_TO_MEASURE
        return Coverage(state=state, format=form, tool=held.tool)
    return Coverage(
        state=CoverageState.MEASURED,
        format=form,
        tool=held.tool,
        metrics=Metrics(**{**none, **measured}),
    )
