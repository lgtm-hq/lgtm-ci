# SPDX-License-Identifier: MIT
"""What a coverage file holds, and how that becomes the record's coverage (#2123).

A reader fills ``Held`` with two kinds of facts and judges neither:

- ``units``: every line, branch, function or statement the file names, with its
  hits. They are counted here, and they can be merged: the same unit in two
  files of two shards is one unit, covered when either covered it.
- ``totals``: a figure the file gives as written, covered and total or only a
  percentage. One file keeps the tool's own figure. Totals of shards overlap, so
  they are never added: files that give a metric as a total only are refused
  together, with the reason.

A total of 0 is not a figure. A percentage that does not fit its own counts is
refused. No metric is worked out from another one.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from .. import figures
from ..declare import MAX_COUNT, PERCENT, CoverageState, MetricName
from ..measured import Coverage, Metric, Metrics, Tool
from .values import Unreadable, inside

#: What identifies a unit: the file and, for example, the line.
Key = tuple[Any, ...]
#: Units of all files together. A report with more is not one a person reads.
MAX_UNITS = 20_000_000
_COUNT = re.compile(r"[0-9]{1,9}")
_ABSOLUTE = re.compile(r"/|[A-Za-z]:/")


@dataclass
class Held:
    """What one coverage file holds."""

    units: dict[MetricName, dict[Key, int]] = field(default_factory=dict)
    totals: dict[MetricName, Metric] = field(default_factory=dict)
    tool: Tool | None = None

    def hit(self, metric: MetricName, key: Key, hits: int) -> None:
        """Add the hits of one unit; a unit named twice is one unit."""
        units = self.units.setdefault(metric, {})
        units[key] = min(units.get(key, 0) + hits, MAX_COUNT)

    def total(
        self, metric: MetricName, covered: int, total: int, percent: str | None = None
    ) -> None:
        """Keep a figure as the file gives it; one that cannot be true is refused."""
        name = words(metric)
        if covered > total:
            raise Unreadable(f"{name}: {covered} covered of {total}")
        found = Metric(covered=covered, total=total, percent=percent if total else None)
        if not figures.agrees(found):
            why = f"{name}: {percent}% does not fit {covered} of {total}"
            raise Unreadable(why)
        self.totals[metric] = found


def words(metric: MetricName) -> str:
    """Return the name of a metric as a person writes it."""
    return metric.value.replace("_", " ")


def count(text: str | None, name: str) -> int:
    """Return a whole number of a file; anything else makes the file unreadable."""
    if text is None or not _COUNT.fullmatch(text.strip()):
        raise Unreadable(f"{name} is not a whole number of at most nine digits")
    return int(text)


def digits(value: Decimal | int | None, name: str) -> str | None:
    """Return a percentage in the tool's own digits, or None when there is none."""
    if value is None:
        return None
    text = format(Decimal(value), "f")
    if not re.fullmatch(PERCENT, text):
        raise Unreadable(f"{name} is no percentage from 0 to 100: {text[:40]}")
    return text


def counted(units: dict[Key, int]) -> Metric:
    """Count the units: covered are those with a hit."""
    return Metric(covered=sum(1 for hits in units.values() if hits), total=len(units))


def joined(parts: Sequence[Held], form: str, root: str | None = None) -> Held:
    """Merge the files of shards unit by unit; one file stays as it is.

    A unit is the same in two shards when both name its source file alike.
    Paths below the root are compared relative to it. A path that stays
    absolute proves nothing: shards on two machines name one file in two ways,
    and it would count twice. So every shard must name the same absolute paths.
    """
    if len(parts) == 1:
        return parts[0]
    lone = {
        name
        for part in parts
        for name, metric in part.totals.items()
        if figures.measured(metric) and name not in part.units
    }
    if lone:
        names = ", ".join(words(name) for name in MetricName if name in lone)
        raise Unreadable(
            f"{len(parts)} {form} files cannot be merged: they give {names} only "
            "as totals, and the totals of shards overlap",
            "Merge the tool's own data and hand in one report.",
        )
    merged = Held(
        tool=parts[0].tool if len({part.tool for part in parts}) == 1 else None
    )
    outside: list[set[str]] = []
    short: dict[str, str] = {}
    for part in parts:
        outside.append(set())
        for name, units in part.units.items():
            for key, hits in units.items():
                first = str(key[0]) if key else ""
                source = short.get(first)
                if source is None:
                    source = short[first] = inside(first, root)
                if _ABSOLUTE.match(source):
                    outside[-1].add(source)
                merged.hit(name, (source, *key[1:]), hits)
    odd = set.union(*outside) - set.intersection(*outside)
    if odd:
        raise Unreadable(
            f"{len(parts)} {form} files cannot be merged: "
            f"{figures.number(len(odd), 'absolute path')} not named by every "
            f"file, such as {min(odd)[:200]}, so one source file could count twice",
            "Hand in the workspace of the job, so that paths can be compared.",
        )
    return merged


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
    if sum(map(len, held.units.values())) > MAX_UNITS:
        raise Unreadable(f"more than {MAX_UNITS} lines, branches and functions")
    found = {
        name: held.totals.get(name) or counted(held.units[name])
        for name in MetricName
        if name in held.totals or name in held.units
    }
    measured = {
        name.value: metric for name, metric in found.items() if figures.measured(metric)
    }
    if not measured:
        state = CoverageState.NOTHING_TO_MEASURE
        return Coverage(state=state, format=form, tool=held.tool)
    return Coverage(
        state=CoverageState.MEASURED,
        format=form,
        tool=held.tool,
        metrics=Metrics(**measured),
    )
