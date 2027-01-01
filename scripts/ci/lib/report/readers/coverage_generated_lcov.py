# SPDX-License-Identifier: MIT
"""LCOV of ReportGenerator, which has a record for each class and file (#2123).

ReportGenerator merges reports of other tools, mostly for .NET. Its figure is the sum of
all its records (``SummaryResult.cs``). So two records of one source file are added
where they name the same line: that is one line in two assemblies. Where they name
different lines, two classes share a file, and the lines stay as they are listed.

It says how often a function ran by the hits of its first line, and counts one as run
when any line of it ran and the merged report does not say that it was never called. So
the number that ran can be larger or smaller than the functions with hits.

No other tool writes an export like this (``LCovSummaryReportBuilder.cs``): one ``TN``
at its top, one order of lines in every record, the hits of a function that are those of
its first line, and branches that are numbered through the whole export.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .coverage_paths import shown
from .values import Unreadable

LAYOUT = re.compile(
    r"SF(?: FN)*(?: FNDA)* FNF FNH(?: BRDA)* BRF BRH(?: DA)* LH LF end_of_record"
)
#: Every other line says nothing to the reader.
KNOWN = re.compile(
    r"(TN|SF|FN|FNL|FNA|FNDA|FNF|FNH|BRDA|BRF|BRH|DA|LH|LF|end_of_record)(?=:|$)"
)


@dataclass
class _Part:
    """One record of an export."""

    source: str = ""
    end: int = 0
    tags: list[str] = field(default_factory=list)
    #: The number and the name of every FN, and of every FNDA.
    functions: dict[str, list[tuple[str, str]]] = field(
        default_factory=lambda: {"FN": [], "FNDA": []}
    )
    lines: dict[int, int] = field(default_factory=dict)
    branches: list[list[str]] = field(default_factory=list)
    called: int = 0

    def take(self, tag: str, row: str) -> None:
        """Take one line of the record."""
        rest = row.strip().partition(":")[2]
        self.tags.append(tag)
        if tag == "SF":
            self.source = row.removesuffix("\r").partition(":")[2]
        elif tag in ("FN", "FNDA"):
            number, _, name = rest.partition(",")
            self.functions[tag].append((str(int(number)), name))
        elif tag == "DA":
            number, _, ran = rest.partition(",")
            self.lines[int(number)] = int(ran)
        elif tag == "BRDA":
            self.branches.append(rest.split(","))
        elif tag == "FNH":
            self.called = int(rest)

    def fits(self, branch: int) -> bool:
        """Tell whether ReportGenerator can have written the record.

        Args:
            branch: How many branches the records before it have.
        """
        if not LAYOUT.fullmatch(" ".join(self.tags)):
            return False
        last = max(self.lines, default=0)
        expected = [
            (str(self.lines.get(int(number), 0)), name)
            for number, name in self.functions["FN"]
            if int(number) <= last
        ]
        ran = max((number for number, hits in self.lines.items() if hits), default=0)
        reached = sum(int(number) <= ran for number, _ in self.functions["FN"])
        return (
            self.functions["FNDA"] == expected
            and self.called <= reached
            and all(
                len(row) == 4 and row[0] == row[1] and row[2] == str(number)
                for number, row in enumerate(self.branches, start=branch)
            )
        )

    def counts_apart(self) -> bool:
        """Tell whether another number of functions ran than have hits."""
        return self.called != sum(hits != "0" for hits, _ in self.functions["FNDA"])


def _exports(rows: list[str]) -> list[list[_Part]]:
    """Return the records of a tracefile below each ``TN``, the first list without one.

    A record that is no record, or with numbers that are none, has no fitting layout.
    """
    exports: list[list[_Part]] = [[]]
    part = _Part()
    for number, row in enumerate(rows, start=1):
        # Before 5.4 an export begins with a byte order mark, also inside a file.
        found = KNOWN.match(row.strip().removeprefix("\ufeff"))
        if found is None:
            continue
        tag = found[1]
        if tag == "TN" and not part.tags:
            exports.append([])
            continue
        try:
            part.take(tag, row)
        except ValueError:
            part.tags.append("?")
        if tag == "end_of_record":
            part.end = number
            exports[-1].append(part)
            part = _Part()
    return exports


def _written(export: list[_Part]) -> bool:
    """Tell whether ReportGenerator wrote an export."""
    branch = 0
    for part in export:
        if not part.fits(branch):
            return False
        branch += len(part.branches)
    return True


def _shared(parts: list[_Part]) -> tuple[bool, bool]:
    """Tell whether the lines and the functions of a source file are added.

    Args:
        parts: All records of the file in one export.
    """
    lines = Counter(line for part in parts for line in part.lines)
    # The name can differ: a signature with another type in each assembly.
    begins = [{line for line, _ in part.functions["FN"]} for part in parts]
    places = Counter(line for lines_ in begins for line in lines_)
    twice = max(lines.values(), default=0) > 1
    same = max(places.values(), default=0) > 1
    return twice, same or any(part.counts_apart() for part in parts)


def generated(rows: list[str]) -> dict[int, tuple[bool, bool]]:
    """Find the records of ReportGenerator whose counts stand.

    Args:
        rows: The lines of the whole file.

    Returns:
        The number of the line that ends each of them, and whether its counts of lines
        and of functions are added to those of the same source file.

    Raises:
        Unreadable: A source file with lines in two assemblies stands in two exports.
            Nobody can tell which of its lines is which.
    """
    exports = _exports(rows)
    found: dict[int, tuple[bool, bool]] = {}
    for export in exports[1:]:
        if not _written(export):
            continue
        sources: dict[str, list[_Part]] = {}
        for part in export:
            sources.setdefault(part.source, []).append(part)
        for source, parts in sources.items():
            added = _shared(parts)
            others = (one for other in exports if other is not export for one in other)
            if added[0] and any(one.source == source for one in others):
                raise Unreadable(
                    f"{shown(source)} is in two reports in one file, and "
                    "ReportGenerator counts it once for each assembly. Give all "
                    "reports to ReportGenerator and export once"
                )
            if any(added):
                found |= {part.end: added for part in parts}
    return found
