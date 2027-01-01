# SPDX-License-Identifier: MIT
"""LCOV of coverlet, the coverage tool of .NET, which adds up its records (#2123).

coverlet writes a record for every source file of every assembly. So a source file that
is compiled into two assemblies has two records. Its figure is the sum of all records,
in every format it writes (``CoverageSummary.cs``). Two records are therefore added here
and not joined line by line, as they are for other tools.

coverlet counts the branches of a method without lines and names nothing of such a
method, and a method ran when any of its lines did. So its branches and functions may
count more than is named as having run.

Two exports that somebody put into one file look like one export of two assemblies.
"""

from __future__ import annotations

from .coverage_units import Key

SUMS = ("LF", "LH", "BRF", "BRH", "FNF", "FNH")
#: Every other line says nothing to the reader.
KNOWN = {"TN", "SF", "FN", "FNDA", "FNL", "FNA", "DA", "BRDA", *SUMS}


def added_up(rows: list[str]) -> set[int]:
    """Find the records of coverlet.

    It ends each record with its six sums in an order of its own, and writes no ``TN``.

    Args:
        rows: The lines of the whole file.

    Returns:
        The number of the line that ends each of them.
    """
    found: set[int] = set()
    tags: list[str] = []
    for number, row in enumerate(rows, start=1):
        tag = row.strip().partition(":")[0]
        if tag == "end_of_record":
            sums = tuple(tag for tag in tags if tag in SUMS)
            if "TN" not in tags and sums == SUMS and tags[-6:] == [*SUMS]:
                found.add(number)
            tags = []
        elif tag in KNOWN:
            tags.append(tag)
    return found


def sums_fit(
    lines: tuple[list[int], dict[Key, int]],
    branches: tuple[list[int], dict[Key, int]],
    functions: tuple[list[int], dict[Key, int]],
) -> bool:
    """Tell whether the sums of a record are what coverlet can count.

    Args:
        lines: How many ran and how many there are as the record says, and its list.
        branches: The same for the branches. They may be more than are named.
        functions: The same for the functions. More may have run than are named as such.
    """
    ran, taken, called = (
        said[0] - sum(map(bool, units.values()))
        for said, units in (lines, branches, functions)
    )
    same = ran == 0 and lines[0][1] == len(lines[1])
    named = functions[0][0] <= functions[0][1] == len(functions[1])
    more = branches[0][1] - len(branches[1])
    return same and named and 0 <= taken <= more and called >= 0
