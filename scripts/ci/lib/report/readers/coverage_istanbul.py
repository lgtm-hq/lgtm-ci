# SPDX-License-Identifier: MIT
"""Read Istanbul's two JSON reports, as Jest, Vitest and nyc write them (#2123).

``coverage-summary.json`` holds figures: covered, total and Istanbul's own
percentage for lines, branches, functions and statements under ``total``. They
are kept as written, and summaries of several shards cannot be merged.

``coverage-final.json`` holds every statement, function and branch of each file
with its hits, so it can be counted and merged. A line is Istanbul's own notion
there, as its ``getLineCoverage`` has it: a line on which a statement starts,
covered when one of these statements ran.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..declare import MetricName
from .coverage_units import Held, digits
from .values import Unreadable, may, need

LINES, BRANCHES, FUNCTIONS, STATEMENTS = (
    MetricName.LINES,
    MetricName.BRANCHES,
    MetricName.FUNCTIONS,
    MetricName.STATEMENTS,
)


def is_summary(data: dict[str, Any]) -> bool:
    """Tell whether a JSON object is a summary: it has figures under ``total``."""
    total = data.get("total")
    return isinstance(total, dict) and isinstance(total.get("lines"), dict)


def is_final(data: dict[str, Any]) -> bool:
    """Tell whether a JSON object holds the hits of at least one file."""
    entries = list(data.values())
    return bool(entries) and all(
        isinstance(entry, dict) and "statementMap" in entry for entry in entries
    )


def summary(data: dict[str, Any]) -> Held:
    """Return the figures of a summary, exactly as Istanbul wrote them."""
    held, total = Held(), need(data, "total", dict)
    for metric in (LINES, BRANCHES, FUNCTIONS, STATEMENTS):
        figure = may(total, metric.value, dict)
        if figure is None:
            continue
        percent = figure.get("pct")
        if isinstance(percent, str):  # "Unknown" when there is nothing to count
            percent = None
        elif percent is not None:
            percent = may(figure, "pct", Decimal)
        covered, whole = need(figure, "covered", int), need(figure, "total", int)
        held.total(metric, covered, whole, digits(percent, f"pct of {metric}"))
    return held


def final(data: dict[str, Any]) -> Held:
    """Return every statement, function, branch and line of the files."""
    held = Held()
    for path, entry in data.items():
        if not isinstance(entry, dict):
            raise Unreadable(f"{path[:80]} is not an object")
        starts = may(entry, "statementMap", dict) or {}
        for name, hits in need(entry, "s", dict).items():
            held.hit(STATEMENTS, (path, name), _hits(hits))
            line = _start(starts.get(name))
            if line is not None:
                held.hit(LINES, (path, line), _hits(hits))
        for name, hits in need(entry, "f", dict).items():
            held.hit(FUNCTIONS, (path, name), _hits(hits))
        for name, arms in need(entry, "b", dict).items():
            if not isinstance(arms, list):
                raise Unreadable(f"branch {name[:40]} of {path[:80]} is no list")
            for index, hits in enumerate(arms):
                held.hit(BRANCHES, (path, name, index), _hits(hits))
    return held


def _hits(value: Any) -> int:
    """Return how often something ran."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise Unreadable("a hit count is not a whole number from 0 on")
    return value


def _start(place: Any) -> int | None:
    """Return the line on which a statement starts, if the report says it."""
    start = place.get("start") if isinstance(place, dict) else None
    line = start.get("line") if isinstance(start, dict) else None
    return line if isinstance(line, int) and not isinstance(line, bool) else None
