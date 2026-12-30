# SPDX-License-Identifier: MIT
"""Read coverage.py's JSON report (#2123).

``totals`` holds what coverage.py counted, and ``files`` each line and branch:

- **lines** are ``covered_lines`` of ``num_statements``: coverage.py calls a
  line that can run a statement;
- **branches** exist when ``meta.branch_coverage`` is true;
- **lines and branches** is then coverage.py's own figure ``percent_covered``:
  covered lines and branches of all lines and branches. It is no line coverage.

The report holds the lines of each function, and no count of covered functions,
so it gives none. Totals that do not fit the files are a contradiction.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..declare import MetricName
from ..measured import Tool
from .coverage_units import Held, counted, digits
from .values import Unreadable, may, need

LINES, BRANCHES, BOTH = (
    MetricName.LINES,
    MetricName.BRANCHES,
    MetricName.LINES_AND_BRANCHES,
)


def held(data: dict[str, Any]) -> Held:
    """Return what a report holds.

    Args:
        data: The JSON object of the file.

    Returns:
        Lines, and with branch coverage also branches and the combined figure.
    """
    meta, totals = need(data, "meta", dict), need(data, "totals", dict)
    found = Held(tool=Tool(name="coverage.py", version=may(meta, "version", str)))
    branching = bool(may(meta, "branch_coverage", bool))
    for path, entry in (may(data, "files", dict) or {}).items():
        if not isinstance(entry, dict):
            raise Unreadable(f"files: {path[:80]} is not an object")
        _file(found, path, entry, branching)
    lines = need(totals, "covered_lines", int), need(totals, "num_statements", int)
    percent = may(totals, "percent_statements_covered", Decimal)
    if percent is None and not branching:  # before 7.10 there was one percentage
        percent = may(totals, "percent_covered", Decimal)
    _total(found, LINES, lines, percent)
    if branching:
        branches = (
            need(totals, "covered_branches", int),
            need(totals, "num_branches", int),
        )
        percent = may(totals, "percent_branches_covered", Decimal)
        _total(found, BRANCHES, branches, percent)
        both = (lines[0] + branches[0], lines[1] + branches[1])
        _total(found, BOTH, both, need(totals, "percent_covered", Decimal))
    return found


def _file(found: Held, path: str, entry: dict[str, Any], branching: bool) -> None:
    """Add the lines and branches of one source file."""
    for key, hits in (("executed_lines", 1), ("missing_lines", 0)):
        for line in may(entry, key, list) or []:
            for metric in (LINES, BOTH) if branching else (LINES,):
                found.hit(metric, (path, _whole(line)), hits)
    if not branching:
        return
    for key, hits in (("executed_branches", 1), ("missing_branches", 0)):
        for branch in may(entry, key, list) or []:
            if not isinstance(branch, list):
                raise Unreadable(f"{key} of {path[:80]} holds no pair of lines")
            for metric in (BRANCHES, BOTH):
                found.hit(metric, (path, *map(_whole, branch)), hits)


def _whole(value: Any) -> int:
    """Return a line number of the report."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise Unreadable("a line number is not a whole number")
    return value


def _total(
    found: Held, metric: MetricName, figure: tuple[int, int], percent: Decimal | None
) -> None:
    """Keep a figure of ``totals`` after checking it against the files."""
    units = found.units.get(metric)
    own = counted(units) if units else None
    if own and (own.covered, own.total) != figure:
        raise Unreadable(
            f"totals say {figure[0]} of {figure[1]} {metric.value.replace('_', ' ')} "
            f"and the files hold {own.covered} of {own.total}"
        )
    found.total(metric, *figure, digits(percent, f"the percentage of {metric}"))
