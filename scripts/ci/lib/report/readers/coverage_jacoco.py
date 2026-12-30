# SPDX-License-Identifier: MIT
"""Read JaCoCo's XML report, for Java and Kotlin (#2123).

The ``<counter>`` elements directly under ``<report>`` are JaCoCo's own totals,
as missed and covered: ``LINE`` gives lines, ``BRANCH`` branches, ``METHOD``
functions and ``INSTRUCTION`` instructions of bytecode. They are kept as
written. ``COMPLEXITY`` and ``CLASS`` are no metric of a record.

The totals are compared with what the report names below them:

- instructions, branches and methods with the counters of every ``<method>``;
- lines with the ``<line>`` elements of every source file, a line being covered
  when an instruction on it ran. A class compiled without the name of its
  source file has no such lines; its own ``LINE`` counter stands for them.

Each ``<line>`` says how many instructions and branches on it ran, not which.
Lines and methods can therefore be merged, instructions and branches cannot, so
reports of several shards are refused together: JaCoCo merges its ``.exec``
files instead. The counters of groups, packages, classes and source files are
not compared.
"""

from __future__ import annotations

from ..declare import MetricName
from .coverage_units import Held, count
from .coverage_xml import JACOCO, walk
from .values import Unreadable

LINES, FUNCTIONS = MetricName.LINES, MetricName.FUNCTIONS
COUNTERS = {
    "LINE": LINES,
    "BRANCH": MetricName.BRANCHES,
    "METHOD": FUNCTIONS,
    "INSTRUCTION": MetricName.INSTRUCTIONS,
}
#: Elements whose name is part of where a line or a method is.
NAMED = ("group", "package", "sourcefile", "class", "method")
#: The DTD gcovr names in its JaCoCo report, whose lines have no hits.
GCOVR = b"//www.jacoco.org/jacoco/trunk/coverage/report.dtd"
#: What stands directly in a report.
PARTS = ("sessioninfo", "group", "package", "counter")


def read(raw: bytes) -> Held:
    """Read a report.

    Args:
        raw: The content of the file.

    Returns:
        JaCoCo's totals, and every line and method.
    """
    if GCOVR in raw[:2000]:
        raise Unreadable(
            "gcovr's JaCoCo report does not say which lines ran",
            "Use gcovr's Cobertura report.",
        )
    held = Held()
    names: list[str] = []
    #: Covered and total: of all methods by metric, and of classes without lines.
    methods = {metric: [0, 0] for metric in COUNTERS.values()}
    sourceless, seen = [0, 0], {"sourceless": False}

    def visit(path: list[str], attributes: dict[str, str]) -> None:
        """Take a total, a line or a method."""
        if path[0] != "report" or (len(path) == 2 and path[1] not in PARTS):
            raise Unreadable(f"no JaCoCo report: it holds <{path[-1][:40]}>")
        kind = attributes.get("type", "")
        if path[-1] in NAMED:
            names.append(attributes.get("name", "") + attributes.get("desc", ""))
            if path[-1] == "class":
                seen["sourceless"] = "sourcefilename" not in attributes
        elif path[-1] == "line" and path[-2] == "sourcefile":
            key = (*names, count(attributes.get("nr"), "nr of a line"))
            held.hit(LINES, key, count(attributes.get("ci"), "ci of a line"))
        elif path[-1] == "counter" and kind in COUNTERS:
            covered = count(attributes.get("covered"), f"covered {kind}")
            total = covered + count(attributes.get("missed"), f"missed {kind}")
            if len(path) == 2:
                held.say(COUNTERS[kind], covered, total, None, "the report")
            elif path[-2] == "method":
                methods[COUNTERS[kind]][0] += covered
                methods[COUNTERS[kind]][1] += total
                if kind == "METHOD":
                    held.hit(FUNCTIONS, tuple(names), covered)
            elif path[-2] == "class" and kind == "LINE" and seen["sourceless"]:
                sourceless[0] += covered
                sourceless[1] += total

    def leave(path: list[str], _attributes: dict[str, str]) -> None:
        """Forget the name of an element that ends."""
        if path[-1] in NAMED:
            names.pop()

    walk(raw, JACOCO, visit, leave)
    lines = held.count(LINES)
    held.units.setdefault(FUNCTIONS, {})
    if sourceless[1]:
        held.units.pop(LINES, None)  # no merging with lines nobody names
    figure = ((lines.covered or 0) + sourceless[0], (lines.total or 0) + sourceless[1])
    held.say(LINES, *figure, None, "the lines of the source files")
    for metric, (covered, total) in methods.items():
        if metric is not LINES:
            held.say(metric, covered, total, None, "the methods")
    return held
