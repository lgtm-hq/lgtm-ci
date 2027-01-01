# SPDX-License-Identifier: MIT
"""What the Cobertura report of ReportGenerator says about its branches (#2123).

ReportGenerator merges reports of other tools, mostly for .NET. Its root counts every
branch, also one on a line that no tool measured, as Istanbul's LCOV has them. It writes
no such line (``CoberturaReportBuilder.cs``). The rate of a class is that of its lines,
and the rates of a package and of the root are those of all branches.

So the root may have more branches than the lines only where a package has another rate
than its lines, or where the additional branches leave the rate as it is.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field

#: How its root begins, and the version it always writes.
ROOT = (["line-rate", "branch-rate", "lines-covered"], "0")
Pair = tuple[int, int]


def _rate(text: str | None) -> float:
    """Return a rate; one that is missing or none is no number, which equals nothing."""
    try:
        found = float(text or "")
    except ValueError:
        return math.nan
    return found if 0 <= found <= 1 else math.nan


def _same(rate: float, pair: Pair) -> bool:
    """Tell whether a rate is that of counts; nothing at all is a rate of 1."""
    return math.isclose(rate, pair[0] / pair[1] if pair[1] else 1, rel_tol=1e-12)


def _sum(pairs: Iterable[Pair]) -> Pair:
    """Add pairs of taken and all branches."""
    found = [*pairs]
    return sum(pair[0] for pair in found), sum(pair[1] for pair in found)


@dataclass
class Generated:
    """The branch rates of a report beside what its lines have."""

    #: The rate of each package, and of each class in it.
    packages: list[tuple[float, list[float]]] = field(default_factory=list)
    #: A line that says it has branches and not how many.
    unsure: bool = False

    def take(self, path: list[str], attributes: dict[str, str]) -> None:
        """Take an element of the report."""
        if path[-1] == "package":
            self.packages.append((_rate(attributes.get("branch-rate")), []))
        elif path[-1] == "class" and self.packages:
            self.packages[-1][1].append(_rate(attributes.get("branch-rate")))
        elif path[-3:] == ["class", "lines", "line"]:
            marked = attributes.get("branch") == "true"
            self.unsure |= marked and "condition-coverage" not in attributes

    def counts_more(self, said: Pair, classes: list[Pair]) -> bool:
        """Tell whether the root can have more branches than the lines.

        Args:
            said: The taken and all branches of the root.
            classes: Those of the lines of each class, in the order of the report.
        """
        rest = iter(classes)
        apart = False
        for rate, inner in self.packages:
            pairs = [next(rest) for _ in inner]
            if math.isnan(rate) or not all(map(_same, inner, pairs)):
                return False
            if len(self.packages) == 1 and not _same(rate, said):
                return False
            apart = apart or not _same(rate, _sum(pairs))
        alike = _same(said[0] / said[1], _sum(classes))
        return not self.unsure and (apart or alike)
