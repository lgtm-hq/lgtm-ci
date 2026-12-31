# SPDX-License-Identifier: MIT
"""A small web page of one run, for a site the caller publishes (#2123).

It has the headline of the report, one row for each job, and links to the records it
is made from. A page is public, so it holds counts and names of jobs alone: names of
tests and messages stay in the records' own report.
"""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

from . import figures, gate
from .results import among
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
        "</table>\n</body>\n</html>\n",
    )
    return "\n".join(parts)


def _row(entry: Entry, overall: Job | None) -> str:
    """Return the row of one job; a cell without a number stays empty."""
    record = entry.record
    counts = record.tests.counts if record else None
    metric = gate.main_figure(record) if record else None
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
        figures.percentage(metric) or "",
        "" if timing is None else figures.duration(timing),
    )
    return f"<tr>{''.join(f'<td>{escape(cell)}</td>' for cell in cells)}</tr>"
