# SPDX-License-Identifier: MIT
"""Read a Cobertura XML report, as coverage.py, kcov, gcovr and others write it (#2123).

The root element gives the figures: ``lines-covered`` of ``lines-valid`` with
``line-rate``, and the same for branches. They are kept as written. A rate is a
fraction, so ``0.571`` is the percentage 57.1.

The ``<line>`` elements of every class give the hits of single lines. They are
what files of several shards are merged by. Branches are a count per line
(``condition-coverage``) that does not say which branch ran, so reports with
branches cannot be merged. A root without counts gets its lines counted; with
neither counts nor lines, the rate alone is the figure.

Cobertura has no functions and no statements. kcov writes 0 branches of 0,
which is no figure.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from ..declare import MetricName
from ..measured import Metric
from .coverage_units import Held, count, digits
from .coverage_xml import COBERTURA, walk
from .values import Unreadable

#: Root attributes by metric: covered, total and rate.
ROOT = {
    MetricName.LINES: ("lines-covered", "lines-valid", "line-rate"),
    MetricName.BRANCHES: ("branches-covered", "branches-valid", "branch-rate"),
}


def read(raw: bytes) -> Held:
    """Read a report.

    Args:
        raw: The content of the file.

    Returns:
        The figures of the root element and the hits of every line.
    """
    held, root, source = Held(), {}, [""]

    def visit(path: list[str], attributes: dict[str, str]) -> None:
        """Take the root's figures and the lines of each class."""
        if len(path) == 1:
            if "clover" in attributes:
                raise Unreadable("this is a Clover report, which is not read yet")
            if path[0] != "coverage":
                raise Unreadable("the root element is not Cobertura's <coverage>")
            root.update(attributes)
        elif path[-1] == "class":
            source[0] = attributes.get("filename") or attributes.get("name") or ""
        elif path[-3:] == ["class", "lines", "line"]:
            key = (source[0], count(attributes.get("number"), "number of a line"))
            held.hit(MetricName.LINES, key, count(attributes.get("hits"), "hits"))

    walk(raw, COBERTURA, visit, lambda _path, _attributes: None)
    for metric, (covered, total, rate) in ROOT.items():
        percent = _percent(root.get(rate), rate)
        if covered in root or total in root:
            figure = count(root.get(covered), covered), count(root.get(total), total)
            held.total(metric, *figure, percent)
        elif percent is not None and metric not in held.units:
            held.totals[metric] = Metric(percent=percent)
    return held


def _percent(rate: str | None, name: str) -> str | None:
    """Return a rate from 0 to 1 as a percentage with the same digits."""
    if rate is None:
        return None
    try:
        return digits(Decimal(rate.strip()).scaleb(2), name)
    except InvalidOperation:
        raise Unreadable(f"{name} is not a number") from None
