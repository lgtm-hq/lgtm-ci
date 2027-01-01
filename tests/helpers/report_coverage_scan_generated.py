# SPDX-License-Identifier: MIT
"""Count the LCOV of ReportGenerator, without the code of the readers (#2123).

It adds up its records, so a line of a source file in two assemblies counts twice. Here
an export is one text that has to match one pattern; the readers go line by line.
"""

from __future__ import annotations

import re
from collections import defaultdict

from report_coverage_count import Wrong

_KEPT = re.compile(
    r"\s*((?:TN|SF|FN|FNL|FNA|FNDA|FNF|FNH|BRDA|BRF|BRH|DA|LH|LF):.*|TN|end_of_record\b.*)"
)
_RECORD = re.compile(
    r"SF:(?P<source>.*)\n(?P<begins>(?:FN:\d+,.*\n)*)(?P<hits>(?:FNDA:\d+,.*\n)*)"
    r"FNF:\d+\nFNH:(?P<called>\d+)\n(?P<ways>(?:BRDA:(\d+),\6,\d+,(?:\d+|-)\n)*)"
    r"BRF:\d+\nBRH:\d+\n(?P<lines>(?:DA:\d+,\d+\n)*)LH:\d+\nLF:\d+\nend_of_record\n"
)


def _record(
    match: re.Match[str], branches: list[int]
) -> tuple[set[str], set[str], bool]:
    """Return the lines and the functions of a record, and if their hits say who ran.

    Raises:
        Wrong: ReportGenerator does not write such a record.
    """
    lines = {int(n): int(h) for n, h in re.findall(r"DA:(\d+),(\d+)", match["lines"])}
    begins = [row.split(",", 1) for row in match["begins"].splitlines()]
    at = [(int(number.removeprefix("FN:")), name) for number, name in begins]
    known = [(line, name) for line, name in at if line <= max(lines, default=0)]
    hits = "".join(f"FNDA:{lines.get(line, 0)},{name}\n" for line, name in known)
    numbers = [int(row.split(",")[2]) for row in match["ways"].splitlines()]
    called = int(match["called"])
    below = [line for line, _ in at if any(h and n >= line for n, h in lines.items())]
    first = len(branches)
    branches += numbers
    if (
        hits != match["hits"]
        or called > len(below)
        or numbers != [*range(first, first + len(numbers))]
    ):
        raise Wrong("not written by ReportGenerator")
    shown = sum(lines.get(line, 0) > 0 for line, _ in known)
    return {str(line) for line in lines}, {str(line) for line, _ in at}, shown == called


def _export(text: str) -> dict[str, tuple[bool, bool]] | None:
    """Return of which source files an export counts the lines and functions itself."""
    branches: list[int] = []
    found: dict[str, list[tuple[set[str], set[str], bool]]] = defaultdict(list)
    end = 0
    for match in _RECORD.finditer(text):
        if match.start() != end:
            return None
        end = match.end()
        try:
            found[match["source"]].append(_record(match, branches))
        except Wrong:
            return None
    if end != len(text):
        return None
    answer = {}
    for source, records in found.items():
        lines = sum(len(one[0]) for one in records)
        names = sum(len(one[1]) for one in records)
        answer[source] = (
            lines > len(set().union(*(one[0] for one in records))),
            names > len(set().union(*(one[1] for one in records)))
            or not all(one[2] for one in records),
        )
    return answer


def own_counts(text: str) -> list[set[str]]:
    """Return for each record the metrics whose sums ReportGenerator adds up.

    Raises:
        Wrong: A source file with lines in two assemblies is in two exports.
    """
    rows = [row.removesuffix("\r") for row in text.split("\n")]
    rows = [re.sub(r"^\s*\ufeff(?=TN)", "", row) for row in rows]
    kept = [found[1] for found in map(_KEPT.match, rows) if found]
    exports = re.split(
        r"^TN(?::.*)?\n", "".join(f"{row}\n" for row in kept), flags=re.M
    )
    answers: list[set[str]] = []
    for place, export in enumerate(exports):
        counted = _export(export) if place else None
        others = "".join(exports[:place] + exports[place + 1 :])
        for source in re.findall(r"^SF:(.*)$", export, re.M):
            lines, functions = (counted or {}).get(source, (False, False))
            if lines and re.search(rf"^SF:{re.escape(source)}$", others, re.M):
                raise Wrong("a source file with two assemblies in two exports")
            added = {"lines": lines, "functions": functions}
            answers.append({metric for metric, yes in added.items() if yes})
    return answers
