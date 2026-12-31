#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate the schema, the result table and the example reports (#2123).

Usage: python3 -I scripts/ci/lib/report/generate.py [--check]

``--check`` writes nothing and exits 1 when a file is not up to date.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping
from importlib import import_module
from pathlib import Path

LIB = Path(__file__).resolve().parents[1]
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

codec = import_module("report.codec")
examples = import_module("report.examples")
limits = import_module("report.limits")
table = import_module("report.table")

ROOT = Path(__file__).resolve().parents[4]
SCHEMA = "schemas/results.v2.json"
PAGE = "docs/contract/results-v2-rules.md"
START = "<!-- Begin result table: scripts/ci/lib/report/generate.py -->"
END = "<!-- End result table -->"
READERS = "docs/contract/results-v2-readers.md"
GAPS = "<!-- Begin table of limits: scripts/ci/lib/report/generate.py -->"
GAPS_END = "<!-- End table of limits -->"
COLOURS = {"failed": "red", "attention": "yellow", "passed": "green", "note": "blue"}


def schema(current: str) -> str:
    """Return the schema; its layout is the formatter's, so equal JSON stays."""
    new = codec.schema()
    if current and json.loads(current) == new:
        return current
    return json.dumps(new, indent=2) + "\n"


def page(current: str) -> str:
    """Return the page with the result table between its markers."""
    rows: list[tuple[str, ...]] = [
        (
            "State",
            "When",
            "Box",
            "Gate",
            "Leading",
            "Beside another",
            "Among several jobs",
            "In a job's row",
        )
    ]
    rows += [
        (
            f"`{row.state}`" if row.state else "never leads",
            row.when,
            f"{row.box} ({COLOURS[row.box]})" if row.box else "unchanged",
            str(row.gate or "no say"),
            row.headline or "not said",
            row.beside or "not said",
            row.among.box.replace(" {where}", " …") or "not said",
            row.among.brief or "not said",
        )
        for row in table.ROWS
    ]
    return _between(current, START, END, rows)


def readers(current: str) -> str:
    """Return the page of the readers with the table of what a file leaves out."""
    rows: list[tuple[str, ...]] = [
        ("Tool and file", "What is missing", "What shows it")
    ]
    rows += [(one.label, one.missing, one.shown_by) for one in limits.LIMITS]
    return _between(current, GAPS, GAPS_END, rows)


def _between(current: str, start: str, end: str, rows: list[tuple[str, ...]]) -> str:
    """Return a page with a table between its two markers."""
    before, _, rest = current.partition(start)
    _, found, after = rest.partition(end)
    if not found:
        raise ValueError(f"the markers of a table are missing: {start}")
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    rows.insert(1, tuple("-" * width for width in widths))
    lines = [f"| {' | '.join(map(str.ljust, row, widths))} |" for row in rows]
    return f"{before}{start}\n\n{chr(10).join(lines)}\n\n{end}{after}"


FILES: dict[str, Callable[[str], str]] = {
    SCHEMA: schema,
    PAGE: page,
    READERS: readers,
    examples.PAGE: examples.page,
}


def main(
    arguments: list[str],
    root: Path = ROOT,
    files: Mapping[str, Callable[[str], str]] | None = None,
) -> int:
    """Write the files, or check them."""
    stale = 0
    for name, render in (files or FILES).items():
        path = root / name
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        content = render(current)
        if current == content:
            continue
        if "--check" in arguments:
            print(f"{name} is not up to date; run {__file__}")
            stale = 1
        else:
            path.write_text(content, encoding="utf-8")
    return stale


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
