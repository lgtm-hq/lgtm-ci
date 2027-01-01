# SPDX-License-Identifier: MIT
"""What the totals of llvm-cov may say about one source file (#2216).

llvm-cov exports the coverage of Rust, C, C++ and Swift. It makes the list and the
totals of a record in two ways, so they differ in files that are in perfect order
(``CoverageReport::prepareSingleFileReport``, ``CoverageSummaryInfo.cpp`` and
``CoverageExporterLcov.cpp`` of LLVM):

- **The list** (``DA``, ``BRDA``) joins the regions of all functions in the file.
- **The totals** (``LF``, ``LH``, ``BRF``, ``BRH``) are sums over functions. Those
  that begin at one line and column are one, as the copies of a generic function are.
  The largest number of lines in one copy counts, and the largest that ran in one.

So a total is larger where functions share lines, as a closure does with the function
around it. It is smaller where two copies ran different lines, and where a line of the
list belongs to no function of the file, as in a macro of a C header. A line that ran
can stand in the list as one that did not, because a closure, another copy or a macro
has the last word there. No amount is too small or too large by itself. These bounds
hold for every file:

- A function that is counted has a line, and one that ran has a line that ran.
- A function has no line above the one it begins on and none below the last of the list.
- A line ran only in a function that ran.

A branch of a macro is one entry in the list for all branches of that call, and a branch
that is always taken is in the list only. So totals of branches have no bound but this:
none ran if none of the list did. Every condition is in the list twice, as true and as
false.

The totals of llvm-cov are the figure, as in its own report.
"""

from __future__ import annotations

import re
from collections import Counter
from functools import partial

from .coverage_units import Key

#: The order of the lines in a record of llvm-cov. Among the tools that write LCOV only
#: llvm-cov has it, and it writes no ``TN``. Names prove less: C has plain ones, and gcc
#: writes those of C++ in the same way.
LAYOUT = re.compile(r"(FN )?(FNDA )?FNF FNH (DA )?(BRDA )?(BRF BRH )?LF LH")
#: The first record of geninfo (lcov 1). Without branches it has the order of llvm-cov.
GENINFO = re.compile(r"TN SF FN FNDA FNF FNH (BRDA )?(BRF BRH )?DA LF LH")
#: The tags that stand on many lines in a row.
LISTS = ("FN", "FNDA", "DA", "BRDA")
#: More than that is another order, and is not kept.
LONGEST = 60


def ends(rows: list[str]) -> set[int]:
    """Return the numbers of the lines that end a record of llvm-cov.

    Records of geninfo can have the same order, and only its first one has a ``TN``. So
    what follows such a first record is its own, up to the next ``TN``.

    Args:
        rows: The lines of the whole file. Records of other tools may be among them.
    """
    found: set[int] = set()
    order, geninfo = "", False
    for number, row in enumerate(rows, start=1):
        tag = row.strip().partition(":")[0]
        if tag == "SF" and order != " TN":
            # A line between them that nobody knows does not hide the TN.
            order = " TN SF" if order.startswith(" TN ") else ""
        elif tag == "end_of_record":
            if order.startswith(" TN SF"):
                geninfo = GENINFO.fullmatch(order.strip()) is not None
            elif LAYOUT.fullmatch(order.strip()) and not geninfo:
                found.add(number)
            order = ""
        elif tag in LISTS and order.endswith(f" {tag}"):
            continue
        elif tag and len(order) < LONGEST:
            order += f" {tag}"
    return found


def lines_fit(
    said: tuple[int, int],
    functions: tuple[int, int],
    lines: dict[Key, int],
    begins: list[tuple[int, int]],
) -> bool:
    """Tell whether llvm-cov can count a file's lines like this.

    Args:
        said: How many lines ran and how many there are, as the record sums them up.
        functions: The same for its functions.
        lines: The hits of every line in the list.
        begins: The line every name begins on, and its hits; a name for each copy.
    """
    begun = sorted(line for line, _ in begins)
    ran = sorted(line for line, hits in begins if hits)
    room = partial(_room, first=min(begun[:1] + [min(lines)[0]]), last=max(lines)[0])
    return (
        (any(lines.values()) or not said[0])
        and functions[0] <= said[0] <= room(functions[0], ran)
        and functions[1] <= said[1] <= room(functions[1], begun)
    )


def _room(functions: int, begins: list[int], first: int, last: int) -> int:
    """Return how many lines so many functions can have together.

    Each line on which a name begins has one function at least, and more only for more
    names. A function without a name may begin on the first line.
    """
    again = [
        line for line, before in zip(begins[1:], begins, strict=False) if line == before
    ]
    places = [*sorted(set(begins)), *again][:functions]
    places += [first] * (functions - len(places))
    return sum(max(last - line + 1, 0) for line in places)


def branches_fit(hit: int, branches: dict[Key, int]) -> bool:
    """Tell whether llvm-cov can count so many branches that ran."""
    on_a_line = Counter(line for line, *_ in branches)
    pairs = all(number % 2 == 0 for number in on_a_line.values())
    return pairs and (not hit or any(branches.values()))
