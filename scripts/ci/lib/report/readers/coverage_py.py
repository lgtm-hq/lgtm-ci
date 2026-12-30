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
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

from ..declare import SHORT, MetricName, bounded
from ..measured import Tool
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
#: The lists of a file: what ran and what did not.
LISTS = {
    LINES: ("executed_lines", "missing_lines"),
    BRANCHES: ("executed_branches", "missing_branches"),
}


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
    found = Held(tool=Tool(name="coverage.py", version=version), measures=names)
    found.units = {name: {} for name in names}
    for path, entry in need(data, "files", dict).items():
        if not isinstance(entry, dict):
            raise Unreadable(f"files: {path[:80]} is not an object")
        _file(found, path, entry, branching)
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
    both = (lines[0] + branches[0], lines[1] + branches[1])
    percent = digits(need(totals, "percent_covered", Decimal), "percent_covered")
    found.say(BOTH, *both, percent, "totals")
    return found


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


def _file(found: Held, path: str, entry: dict[str, Any], branching: bool) -> None:
    """Add the lines and branches of one source file, checked with its summary."""
    summary = may(entry, "summary", dict)
    if not branching:
        _no_branches(entry, path[:80])
        _no_branches(summary or {}, path[:80])
    for metric in (LINES, BRANCHES) if branching else (LINES,):
        ran, all_of_them = set(), set()
        for place, hits in _listed(path, entry, metric):
            all_of_them.add(place)
            if hits:
                ran.add(place)
            for name in (metric, BOTH) if branching else (metric,):
                found.hit(name, place, hits)
        own = (len(ran), len(all_of_them))
        if summary is not None and _count(summary, metric, path[:80]) != own:
            raise Unreadable(
                f"{path[:80]}: its summary does not fit the {own[0]} of {own[1]} "
                f"{metric} that it names"
            )


def _listed(
    path: str, entry: dict[str, Any], metric: MetricName
) -> Iterator[tuple[Key, int]]:
    """Give every line or branch a file lists: with 1 when it ran, 0 when not."""
    for key, hits in zip(LISTS[metric], (1, 0), strict=True):
        for unit in may(entry, key, list) or []:
            pair = isinstance(unit, list) and len(unit) == 2
            if metric is BRANCHES and not pair:
                raise Unreadable(f"{key} of {path[:80]} holds no pair of lines")
            parts = unit if metric is BRANCHES else [unit]
            yield (path, *map(_whole, parts)), hits


def _whole(value: Any) -> int:
    """Return a line number of the report."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise Unreadable("a line number is not a whole number")
    return value
