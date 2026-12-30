# SPDX-License-Identifier: MIT
"""Read JaCoCo's XML report, for Java and Kotlin (#2123).

The ``<counter>`` elements directly under ``<report>`` are JaCoCo's own totals,
as missed and covered: ``LINE`` gives lines, ``BRANCH`` branches, ``METHOD``
functions and ``INSTRUCTION`` instructions of bytecode. They are kept as
written. ``COMPLEXITY`` and ``CLASS`` are no metric of a record.

Each ``<line>`` of a source file says how many instructions and branches on it
ran, not which. Lines and methods can therefore be merged, instructions and
branches cannot, so reports of several shards are refused together: JaCoCo
merges its ``.exec`` files instead.
"""

from __future__ import annotations

from ..declare import MetricName
from .coverage_units import Held, count
from .coverage_xml import JACOCO, walk
from .values import Unreadable

COUNTERS = {
    "LINE": MetricName.LINES,
    "BRANCH": MetricName.BRANCHES,
    "METHOD": MetricName.FUNCTIONS,
    "INSTRUCTION": MetricName.INSTRUCTIONS,
}
#: Elements whose name is part of where a line or a method is.
NAMED = ("group", "package", "sourcefile", "class", "method")


def read(raw: bytes) -> Held:
    """Read a report.

    Args:
        raw: The content of the file.

    Returns:
        JaCoCo's totals, and every line and method.
    """
    held, names = Held(), []

    def visit(path: list[str], attributes: dict[str, str]) -> None:
        """Take a total, a line or a method."""
        if len(path) == 1 and path[0] != "report":
            raise Unreadable("the root element is not JaCoCo's <report>")
        kind = attributes.get("type", "")
        if path[-1] in NAMED:
            names.append(attributes.get("name", "") + attributes.get("desc", ""))
        elif path[-1] == "line" and path[-2] == "sourcefile":
            key = (*names, count(attributes.get("nr"), "nr of a line"))
            held.hit(MetricName.LINES, key, count(attributes.get("ci"), "ci of a line"))
        elif path[-1] == "counter" and kind in COUNTERS:
            covered = count(attributes.get("covered"), f"covered {kind}")
            missed = count(attributes.get("missed"), f"missed {kind}")
            if len(path) == 2:
                held.total(COUNTERS[kind], covered, covered + missed)
            elif path[-2] == "method" and kind == "METHOD":
                held.hit(MetricName.FUNCTIONS, tuple(names), covered)

    def leave(path: list[str], _attributes: dict[str, str]) -> None:
        """Forget the name of an element that ends."""
        if path[-1] in NAMED:
            names.pop()

    walk(raw, JACOCO, visit, leave)
    return held
