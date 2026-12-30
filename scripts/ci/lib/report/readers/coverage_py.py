# SPDX-License-Identifier: MIT
"""Read coverage.py's JSON report (#2123).

``totals`` holds what coverage.py counted, and ``files`` each line and branch:

- **lines** are ``covered_lines`` of ``num_statements``: coverage.py calls a
  line that can run a statement;
- **branches** exist when ``meta.branch_coverage`` is true;
- **lines and branches** is then coverage.py's own figure ``percent_covered``:
  covered lines and branches of all lines and branches. It is no line coverage.

The report holds the lines of each function, and no count of covered functions,
so it gives none.

Every count is compared with what the files name: the totals, the ``summary``
of each file, and the number of missing lines and branches. A report that holds
branches and says that it measured none contradicts itself. The percentages of
single files and the parts for functions and classes are not compared.

Three ways of coverage.py to count what it does not list are read, the two
older ones only from a report whose ``meta.version`` is one of those versions:

- before 6.5 a file counts its branches and does not list them;
- with ``# pragma: no branch`` a branch that cannot be taken counts as taken
  and is in no list: the summary counts more branches than the file lists, as
  many more covered as there are more;
- up to 7.13 the lines that ran also hold lines that are no statements, as the
  docstring of a module. The missing lines must still be all of them, and the
  lines that ran can only be more than the summary counts.

What a file only counts is a total: it is compared with the totals of the
report, and reports of several shards cannot be merged for it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from ..declare import SHORT, MetricName, bounded
from ..measured import Tool
from .coverage_paths import shown
from .coverage_units import Held, Key, digits, whole
from .values import Unreadable, may, need

LINES, BRANCHES, BOTH = (
    MetricName.LINES,
    MetricName.BRANCHES,
    MetricName.LINES_AND_BRANCHES,
)
#: The keys of a count: covered, total, and what is missing between them.
KEYS = {
    LINES: ("covered_lines", "num_statements", "missing_lines"),
    BRANCHES: ("covered_branches", "num_branches", "missing_branches"),
}
#: coverage.py lists the branches of each file from 6.5 on. Before, a file only
#: counts them.
BRANCHES_LISTED = (6, 5)
#: Up to 7.13 ``executed_lines`` also holds lines that ran and are no statements,
#: as the docstring of a module: more lines ran than the summary counts.
ONLY_STATEMENTS = (7, 14)
NEWEST = (9999, 0)
#: The lists of a file: what ran and what did not.
LISTS = {
    LINES: ("executed_lines", "missing_lines"),
    BRANCHES: ("executed_branches", "missing_branches"),
}


@dataclass
class _Report:
    """A report while it is read."""

    found: Held
    branching: bool
    #: The first two numbers of the version of coverage.py that wrote it.
    version: tuple[int, int]
    #: Covered and total of what files count and do not name, by metric.
    loose: dict[MetricName, list[int]] = field(
        default_factory=lambda: {LINES: [0, 0], BRANCHES: [0, 0]}
    )

    def settled(self) -> Held:
        """Return what the report holds; what is only counted cannot be merged."""
        for metric, (covered, total) in self.loose.items():
            if total:
                named = self.found.count(metric)
                figure = ((named.covered or 0) + covered, (named.total or 0) + total)
                for name in (metric, BOTH):
                    self.found.units.pop(name, None)
                self.found.say(metric, *figure, None, "the summaries of the files")
        return self.found


def held(data: dict[str, Any]) -> Held:
    """Return what a report holds.

    Args:
        data: The JSON object of the file.

    Returns:
        Lines, and with branch coverage also branches and the combined figure.
    """
    meta, totals = need(data, "meta", dict), need(data, "totals", dict)
    version = bounded(may(meta, "version", str) or "", SHORT)[0] or None
    branching = bool(may(meta, "branch_coverage", bool))
    names = (LINES, BRANCHES, BOTH) if branching else (LINES,)
    tool = Tool(name="coverage.py", version=version)
    report = _Report(Held(tool=tool, measures=names), branching, _numbers(version))
    report.found.units = {name: {} for name in names}
    for path, entry in need(data, "files", dict).items():
        if not isinstance(entry, dict):
            raise Unreadable(f"files: {shown(path)} is not an object")
        _file(report, path, entry)
    return _with_totals(report.settled(), totals, branching)


def _with_totals(found: Held, totals: dict[str, Any], branching: bool) -> Held:
    """Add the totals of a report to what its files hold; both must agree."""
    lines = _count(totals, LINES, "totals")
    percents = ["percent_statements_covered"]
    percents += [] if branching else ["percent_covered"]  # the same without branches
    for key in percents:
        found.say(LINES, *lines, digits(may(totals, key, Decimal), key), "totals")
    if not branching:
        _no_branches(totals, "totals")
        return found
    branches = _count(totals, BRANCHES, "totals")
    percent = digits(may(totals, "percent_branches_covered", Decimal), "its percentage")
    found.say(BRANCHES, *branches, percent, "totals")
    if not branches[1]:  # measured, and older versions give no percentage of it
        found.none.add(BRANCHES)
    both = (lines[0] + branches[0], lines[1] + branches[1])
    percent = digits(need(totals, "percent_covered", Decimal), "percent_covered")
    found.say(BOTH, *both, percent, "totals")
    return found


def _numbers(version: str | None) -> tuple[int, int]:
    """Return the first two numbers of a version; without one it is a new one."""
    parts = re.match(r"([0-9]{1,4})\.([0-9]{1,4})", version or "")
    return (int(parts.group(1)), int(parts.group(2))) if parts else NEWEST


def _count(summary: dict[str, Any], metric: MetricName, where: str) -> tuple[int, int]:
    """Return covered and total of a summary, checked against its own rest."""
    covered, total, missing = (
        whole(summary.get(key), f"{key} of {where}") if key in summary else None
        for key in KEYS[metric]
    )
    if covered is None or total is None:
        raise Unreadable(f"{KEYS[metric][covered is not None]} is missing in {where}")
    if missing is not None and missing != total - covered:
        raise Unreadable(
            f"{where}: {missing} {metric} are missing, and {covered} of {total} "
            "are covered"
        )
    return covered, total


def _no_branches(item: dict[str, Any], where: str) -> None:
    """Refuse branches in a report that says it measured none."""
    held_ones = [key for key in (*KEYS[BRANCHES], *LISTS[BRANCHES][:1]) if key in item]
    if held_ones:
        raise Unreadable(
            f"{where} holds {held_ones[0]}, and the report says that it measured "
            "no branches"
        )


def _file(report: _Report, path: str, entry: dict[str, Any]) -> None:
    """Add the lines and branches of one source file, checked with its summary."""
    summary, where = may(entry, "summary", dict), shown(path)
    if not report.branching:
        _no_branches(entry, where)
        _no_branches(summary or {}, where)
    listed = report.version >= BRANCHES_LISTED or any(
        key in entry for key in LISTS[BRANCHES]
    )
    if report.branching and not listed:
        _add(report.loose[BRANCHES], _count(summary or {}, BRANCHES, where))
    for metric in (LINES, BRANCHES) if report.branching and listed else (LINES,):
        seen = _seen(path, entry, metric)
        own = (sum(seen.values()), len(seen))
        said = own if summary is None else _count(summary, metric, where)
        more = own[0] - said[0] if own[1] - said[1] == own[0] - said[0] else 0
        if said == own:
            for place, hits in seen.items():
                for name in (metric, BOTH) if report.branching else (metric,):
                    report.found.hit(name, place, hits)
        elif metric is LINES and report.version < ONLY_STATEMENTS and more > 0:
            _add(report.loose[LINES], said)  # lines that ran and are no statements
        elif metric is BRANCHES and more < 0:
            _add(report.loose[BRANCHES], said)  # credited by "pragma: no branch"
        else:
            raise Unreadable(
                f"{where}: its summary does not fit the {own[0]} of {own[1]} "
                f"{metric} that it names"
            )


def _add(total: list[int], more: tuple[int, int]) -> None:
    """Add covered and total to a running sum."""
    total[0], total[1] = total[0] + more[0], total[1] + more[1]


def _seen(path: str, entry: dict[str, Any], metric: MetricName) -> dict[Key, int]:
    """Return every line or branch a file lists: 1 when it ran, 0 when not."""
    seen: dict[Key, int] = {}
    for place, hits in _listed(path, entry, metric):
        if seen.setdefault(place, hits) != hits:
            raise Unreadable(
                f"{shown(path)}: one of its {metric} is both executed and missing"
            )
    return seen


def _listed(
    path: str, entry: dict[str, Any], metric: MetricName
) -> Iterator[tuple[Key, int]]:
    """Give every line or branch a file lists: with 1 when it ran, 0 when not."""
    for key, hits in zip(LISTS[metric], (1, 0), strict=True):
        for unit in may(entry, key, list) or []:
            pair = isinstance(unit, list) and len(unit) == 2
            if metric is BRANCHES and not pair:
                raise Unreadable(f"{key} of {shown(path)} holds no pair of lines")
            parts = unit if metric is BRANCHES else [unit]
            yield (path, *map(_whole, parts)), hits


def _whole(value: Any) -> int:
    """Return a line number of the report."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise Unreadable("a line number is not a whole number")
    return value
