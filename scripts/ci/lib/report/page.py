# SPDX-License-Identifier: MIT
"""A small web page of one run, for a site the caller publishes (#2123).

It has the headline of the report, one row for each job, and links to the records it
is made from. A page is public, so it holds counts and names of jobs alone: names of
tests and files, and messages, stay in the records' own report.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from html import escape

from . import figures, gate
from .model import Record
from .results import among
from .show_coverage import WHY
from .table import Job
from .view import Entry

STYLE = (
    "body{font-family:system-ui,sans-serif;margin:2rem}"
    "table{border-collapse:collapse}"
    "td,th{border:1px solid #ccc;padding:.4rem .8rem;text-align:left}"
)
HEAD = ("Job", "Result", "Passed", "Failed", "Skipped", "Total", "Coverage", "Duration")


def html(
    title: str,
    entries: Sequence[Entry],
    overall: Job | None = None,
    miscount: str = "",
) -> str:
    """Return the page.

    Args:
        title: The heading.
        entries: One for each expected job.
        overall: How all jobs ended together, when known.
        miscount: Why these are not as many results as the caller expects.

    Returns:
        A whole HTML document. Every text in it is escaped.
    """
    verdict = gate.judge(entries, overall, miscount)
    rows = [_row(entry, overall) for entry in entries]
    parts = (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">',
        f"<title>{escape(title)}</title>",
        f"<style>{STYLE}</style>\n</head>\n<body>",
        f"<h1>{escape(title)}</h1>",
        f"<p><strong>{escape(verdict.result)}</strong></p>",
        f"<table>\n<tr>{''.join(f'<th>{name}</th>' for name in HEAD)}</tr>",
        *rows,
        "</table>",
        *_not_measured(entries),
        "</body>\n</html>\n",
    )
    return "\n".join(parts)


def _not_measured(entries: Sequence[Entry]) -> list[str]:
    """Say why a coverage is not about every file; the page counts them by reason."""
    whys = Counter(
        one.why
        for entry in entries
        if entry.record and entry.record.coverage.scope
        for one in entry.record.coverage.scope.not_measured
    )
    if not whys:
        return []
    items = [
        f"<li>{number}: {escape(WHY[why].replace('`', ''))}</li>"
        for why, number in whys.items()
    ]
    return ["<h2>Files not measured</h2>", f"<ul>{''.join(items)}</ul>"]


def _coverage(record: Record | None) -> str:
    """Return the percentage of a job, never without the files it is not about."""
    percentage = figures.percentage(gate.main_figure(record)) if record else None
    scope = record.coverage.scope if record else None
    said = scope.said if scope else ""
    return " · ".join(filter(None, (percentage, said if percentage else "")))


def _row(entry: Entry, overall: Job | None) -> str:
    """Return the row of one job; a cell without a number stays empty."""
    record = entry.record
    counts = record.tests.counts if record else None
    timing = record.timing.duration_ms if record and record.timing else None
    name = entry.name or (record.tool.name if record else "tests")
    numbers = (
        (counts.passed, counts.failed, counts.skipped, counts.total)
        if counts
        else (None,) * 4
    )
    cells = (
        name,
        among(entry, overall).headline,
        *("" if number is None else str(number) for number in numbers),
        _coverage(record),
        "" if timing is None else figures.duration(timing),
    )
    return f"<tr>{''.join(f'<td>{escape(cell)}</td>' for cell in cells)}</tr>"
