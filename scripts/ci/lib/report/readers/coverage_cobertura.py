# SPDX-License-Identifier: MIT
"""Read a Cobertura XML report, as coverage.py, kcov, gcovr and others write it (#2123).

Real files of coverage.py, kcov, gcovr, coverlet, Istanbul, cargo-llvm-cov,
PHPUnit, SimpleCov and gocover-cobertura are read in the tests.

The root element gives the figures: ``lines-covered`` of ``lines-valid`` with
``line-rate``, and the same for branches. They are kept as written. A rate is a
fraction, so ``0.571`` is the percentage 57.1. Every Cobertura report has a
``line-rate``; a ``<coverage>`` without one is another format.

The ``<line>`` elements of every class give the hits of single lines, and
``condition-coverage`` the branches on a line. The root's figures are compared
with them: each line of a source file counts once, however often it is listed.
Lines are also what files of several shards are merged by. Branches are a count
per line that does not say which branch ran, so reports with branches cannot be
merged.

A root without counts gets its lines counted. With neither counts nor lines,
a rate between 0 and 1 alone is the figure; a rate of exactly 0 or 1 is what
tools write for no code and is no figure.

Cobertura has no functions and no statements. kcov writes 0 branches of 0,
which is no figure. The rates and counts of single packages and classes are not
compared.
"""

from __future__ import annotations

import re
from decimal import Context, Decimal

from .. import figures
from ..declare import MetricName
from ..measured import Metric
from .coverage_units import Held, Key, count, digits
from .coverage_xml import COBERTURA, walk
from .values import Unreadable, number

LINES, BRANCHES = MetricName.LINES, MetricName.BRANCHES
#: Root attributes by metric: covered, total and rate.
ROOT = {
    LINES: ("lines-covered", "lines-valid", "line-rate"),
    BRANCHES: ("branches-covered", "branches-valid", "branch-rate"),
}
#: The digits a binary fraction gives exactly; what follows them is noise.
EXACT = 15
CLASSES = "the lines of the classes"
_CONDITIONS = re.compile(r"\(([0-9]{1,9})/([0-9]{1,9})\)")


def read(raw: bytes) -> Held:
    """Read a report.

    Args:
        raw: The content of the file.

    Returns:
        The figures of the root element and the hits of every line.
    """
    held, root, source = Held(), {}, [""]
    conditions: dict[Key, tuple[int, int]] = {}

    def visit(path: list[str], attributes: dict[str, str]) -> None:
        """Take the root's figures and the lines of each class."""
        if len(path) == 1:
            if "clover" in attributes:
                raise Unreadable("this is a Clover report, which is not read yet")
            if path[0] != "coverage" or "line-rate" not in attributes:
                raise Unreadable("no Cobertura report: <coverage> with a line-rate")
            root.update(attributes)
        elif path[-1] == "class":
            if "class" in path[:-1]:
                raise Unreadable("a class inside a class, so whose lines are these")
            source[0] = attributes.get("filename") or attributes.get("name") or ""
        elif path[-3:] == ["class", "lines", "line"]:
            key = (source[0], count(attributes.get("number"), "number of a line"))
            held.hit(LINES, key, count(attributes.get("hits"), "hits"))
            said = _CONDITIONS.search(attributes.get("condition-coverage", "(0/0)"))
            if said is None:
                raise Unreadable("condition-coverage of a line is not like 50% (1/2)")
            if "condition-coverage" in attributes:
                conditions[key] = (int(said.group(1)), int(said.group(2)))

    walk(raw, COBERTURA, visit, lambda _path, _attributes: None)
    named = {
        LINES: held.count(LINES),
        BRANCHES: Metric(
            covered=sum(covered for covered, _ in conditions.values()),
            total=sum(total for _, total in conditions.values()),
        ),
    }
    for metric, (covered, total, rate) in ROOT.items():
        percent, own = _percent(root.get(rate), rate), named[metric]
        figure = (own.covered or 0, own.total or 0)
        if covered in root or total in root:
            said = count(root.get(covered), covered), count(root.get(total), total)
            held.say(metric, *said, _fitted(percent, said), "the root")
            held.say(metric, *figure, None, CLASSES)
        elif own.total:
            held.say(metric, *figure, _fitted(percent, figure), CLASSES)
        elif percent is not None and 0 < Decimal(percent) < 100:
            held.said[metric] = Metric(percent=percent)
    return held


def _fitted(percent: str | None, said: tuple[int, int]) -> str | None:
    """Return a percentage without the noise of a binary fraction.

    coverlet cuts its rate to four decimals and writes the binary fraction that
    comes out: ``0.5832999999999999`` for 58.33 %. Digits past the fifteenth are
    such noise. They go only where the rate does not fit its counts as written.
    """
    covered, total = said
    if percent is None or len(Decimal(percent).as_tuple().digits) <= EXACT:
        return percent
    if covered > total:
        return percent  # refused where the figure is kept
    if figures.agrees(Metric(covered=covered, total=total, percent=percent)):
        return percent
    return digits(Decimal(percent).normalize(Context(prec=EXACT)), "a rate")


def _percent(rate: str | None, name: str) -> str | None:
    """Return a rate from 0 to 1 as a percentage with the same digits."""
    if rate is None:
        return None
    value = number(rate.strip())
    if value is None:
        raise Unreadable(f"{name} is not a number")
    return digits(value.scaleb(2), name)
