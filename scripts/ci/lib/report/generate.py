#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate the schema of results.v2 and the result table of its page (#2123).

Usage: python3 -I scripts/ci/lib/report/generate.py [--check]

``--check`` writes nothing and exits 1 when a file is not up to date.
"""

from __future__ import annotations

import json
import sys
from importlib import import_module
from pathlib import Path

LIB = Path(__file__).resolve().parents[1]
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

codec = import_module("report.codec")
results = import_module("report.results")

ROOT = Path(__file__).resolve().parents[4]
SCHEMA = "schemas/results.v2.json"
PAGE = "docs/contract/results-v2-rules.md"
START = "<!-- Begin result table: scripts/ci/lib/report/generate.py -->"
END = "<!-- End result table -->"


def table() -> str:
    """Return the result table as Markdown."""
    rows = [("State", "When", "Box", "Headline", "Among several jobs")]
    rows += [
        (f"`{row.state}`", row.when, row.box, row.headline, row.among)
        for row in results.ROWS
    ]
    widths = [max(len(row[index]) for row in rows) for index in range(len(rows[0]))]
    lines = [
        "| "
        + " | ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True))
        + " |"
        for row in rows
    ]
    lines.insert(1, "| " + " | ".join("-" * width for width in widths) + " |")
    return "\n".join(lines)


def render(root: Path) -> dict[Path, str]:
    """Return the content of every generated file."""
    page = root / PAGE
    before, _, rest = page.read_text(encoding="utf-8").partition(START)
    _, found, after = rest.partition(END)
    if not found:
        raise ValueError(f"{PAGE}: the markers of the result table are missing")
    return {
        root / SCHEMA: json.dumps(codec.schema(), indent=2) + "\n",
        page: f"{before}{START}\n\n{table()}\n\n{END}{after}",
    }


def _same(path: Path, current: str, content: str) -> bool:
    """Compare a file; of JSON only the meaning, its layout is the formatter's."""
    if path.suffix == ".json" and current:
        return bool(json.loads(current) == json.loads(content))
    return current == content


def main(arguments: list[str], root: Path = ROOT) -> int:
    """Write the files, or check them."""
    stale = 0
    for path, content in render(root).items():
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        if _same(path, current, content):
            continue
        if "--check" in arguments:
            print(f"{path.relative_to(root)} is not up to date; run {__file__}")
            stale = 1
        else:
            path.write_text(content, encoding="utf-8")
    return stale


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
