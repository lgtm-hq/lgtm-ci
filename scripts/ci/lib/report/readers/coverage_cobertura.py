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
Lines are also what files of several shards are joined by. Branches are a count
per line that does not say which branch ran, so across files they are left out.

A root without counts gets its lines counted. With neither counts nor lines,
a rate between 0 and 1 alone is the figure; a rate of exactly 0 or 1 is what
tools write for no code and is no figure.

Istanbul, whose report Jest, Vitest, nyc and c8 write, names a line only where a
statement begins. The root counts all branches, also those on other lines, as in a
default value or a condition over several lines. So the root may count more branches
than the lines have, and its figure stands.

coverlet leaves a method without lines out and counts its branches all the same, so
there, too, the root may have more. And it counts a source file once for each assembly
that it is compiled into, as it lists it: then the root has every line as often as the
classes do. ReportGenerator, which many use to merge such reports, counts the lines in
the same way; ``coverage_generated.py`` says when it has more branches.

Cobertura has no functions and no statements. kcov writes 0 branches of 0,
which is no figure. The rates and counts of single packages and classes are not
compared.
"""

from __future__ import annotations

import math
import re
import struct
from decimal import Decimal

from ..declare import MetricName
from ..measured import Metric
from . import coverage_paths
from .coverage_generated import ROOT as GENERATED
from .coverage_generated import Generated
from .coverage_units import Held, Key, count, digits, times
from .coverage_xml import COBERTURA, walk
from .values import Unreadable, number

LINES, BRANCHES = MetricName.LINES, MetricName.BRANCHES
#: Root attributes by metric: covered, total and rate.
ROOT = {
    LINES: ("lines-covered", "lines-valid", "line-rate"),
    BRANCHES: ("branches-covered", "branches-valid", "branch-rate"),
}
#: The digits a binary fraction gives exactly: a rate with more is one written out.
EXACT = 15
#: The digits that a number of 32 bits needs at most.
SINGLE = 9
CLASSES = "the lines of the classes"
#: Which lines of one class ran, and the taken and all branches of a line.
Listed = tuple[dict[Key, bool], dict[Key, tuple[int, int]]]
#: What Istanbul writes as the version of its report, whatever its own version is.
ISTANBUL = "0.1"
#: How the tools of .NET say whether a line has branches: coverlet, dotnet-coverage.
DOTNET = {"True", "False"}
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
    folders: list[str] = []
    marked: set[str] = set()  # how the lines say whether they are a branch
    classes: list[Listed] = []
    rates = Generated()

    def text(path: list[str], piece: str) -> None:
        """Take the name of a source folder."""
        if path[1:] == ["sources", "source"] and folders:
            folders[-1] += piece

    def visit(path: list[str], attributes: dict[str, str]) -> None:
        """Take the root's figures and the lines of each class."""
        if len(path) == 1:
            if "clover" in attributes:
                raise Unreadable("this is a Clover report, which is not read yet")
            if path[0] != "coverage" or "line-rate" not in attributes:
                raise Unreadable("no Cobertura report: <coverage> with a line-rate")
            root.update(attributes)
            return
        rates.take(path, attributes)
        if path[1:] == ["sources", "source"]:
            folders.append("")
        elif path[-1] == "class":
            if "class" in path[:-1]:
                raise Unreadable("a class inside a class, so whose lines are these")
            source[0] = attributes.get("filename") or attributes.get("name") or ""
            classes.append(({}, {}))
        elif path[-3:] == ["class", "lines", "line"]:
            marked.update(v for name, v in attributes.items() if name == "branch")
            key = (source[0], count(attributes.get("number"), "number of a line"))
            ran = times(attributes.get("hits"), "hits")
            held.hit(LINES, key, ran)
            classes[-1][0][key] = classes[-1][0].get(key, False) or ran > 0
            said = _CONDITIONS.search(attributes.get("condition-coverage", "(0/0)"))
            if said is None or int(said.group(1)) > int(said.group(2)):
                raise Unreadable("condition-coverage of a line is not like 50% (1/2)")
            if "condition-coverage" in attributes:
                conditions[key] = (int(said.group(1)), int(said.group(2)))
                classes[-1][1][key] = conditions[key]

    walk(raw, COBERTURA, visit, lambda _path, _attributes: None, text)
    _below(held, set(folders))
    generated = ([*root][:3], root.get("version")) == GENERATED
    apart = generated or (marked and marked <= DOTNET)
    _figures(
        held,
        root,
        conditions,
        classes if apart else [],
        rates if generated else None,
    )
    if not marked:
        held.none.discard(BRANCHES)  # never looked for: 0 of 0 says nothing
    return held


def _figures(
    held: Held,
    root: dict[str, str],
    conditions: dict[Key, tuple[int, int]],
    apart: list[Listed],
    rates: Generated | None,
) -> None:
    """Compare the figures of the root with the lines of the classes, and keep them.

    Args:
        held: What the report holds, with its lines.
        root: The attributes of the root.
        conditions: Taken and all branches of every line.
        apart: What each class lists, if the tool counts every class by itself.
        rates: The branch rates of a report of ReportGenerator.
    """
    named = {
        LINES: held.count(LINES),
        BRANCHES: Metric(
            covered=sum(covered for covered, _ in conditions.values()),
            total=sum(total for _, total in conditions.values()),
        ),
    }
    for metric, (covered, total, rate) in ROOT.items():
        own = named[metric]
        figure = (own.covered or 0, own.total or 0)
        if covered in root or total in root:
            said = count(root.get(covered), covered), count(root.get(total), total)
            held.say(metric, *said, _rate(root, rate, said), "the root")
            if figure != said and apart and _by_assembly(metric, said, apart, rates):
                held.units.pop(metric, None)  # the root stands
            elif not (
                metric is BRANCHES
                and root.get("version") == ISTANBUL
                and _more(said, figure)
            ):
                held.say(metric, *figure, None, CLASSES)
            continue
        percent = _rate(root, rate, figure)
        if own.total:
            held.say(metric, *figure, percent, CLASSES)
        elif percent is not None and 0 < Decimal(percent) < 100:
            held.said[metric] = Metric(percent=percent)
        elif percent is not None and Decimal(percent) == 100:
            held.none.add(metric)  # complete, and no class names one


def _by_assembly(
    metric: MetricName,
    said: tuple[int, int],
    classes: list[Listed],
    rates: Generated | None,
) -> bool:
    """Tell whether the root is the sum of all classes, each by itself."""
    if metric is LINES:
        ran = [hit for lines, _ in classes for hit in lines.values()]
        return said == (sum(ran), len(ran))
    ways = [
        (sum(taken for taken, _ in pairs), sum(total for _, total in pairs))
        for pairs in (branches.values() for _, branches in classes)
    ]
    own = sum(taken for taken, _ in ways), sum(total for _, total in ways)
    if rates is None or said == own:
        return _more(said, own)
    return _more(said, own) and rates.counts_more(said, ways)


def _more(said: tuple[int, int], listed: tuple[int, int]) -> bool:
    """Tell whether the root counts what is listed and more, taken or not."""
    return 0 <= said[0] - listed[0] <= said[1] - listed[1]


def _below(held: Held, folders: set[str]) -> None:
    """Name every source file below the one source folder of the report.

    coverage.py run in each package of a workspace names a ``util.py`` in both
    reports; only the folder tells the two files apart. With several folders
    nobody can tell which one a name belongs to, so such reports are no shards.
    """
    if len(folders) > 1:
        held.named.apart = (
            f"a report names its files below {len(folders)} source folders, so "
            "one name can be two files"
        )
    lines = held.units.get(LINES)
    if len(folders) != 1 or lines is None:
        return
    folder = next(iter(folders))
    held.units[LINES] = {
        (coverage_paths.below(folder, name), line): ran
        for (name, line), ran in lines.items()
    }


def _rate(root: dict[str, str], name: str, counts: tuple[int, int]) -> str | None:
    """Return a rate of the root as a percentage that fits its counts.

    Istanbul divides 0 by 0 and writes ``NaN``: no rate, and only for 0 of 0.
    """
    text = root.get(name)
    if text is None or text.strip() != "NaN":
        return _fitted(_percent(text, name), counts)
    if counts != (0, 0):
        raise Unreadable(f"{name} is NaN for {counts[0]} of {counts[1]}")
    return None


def _single(number_: float) -> float:
    """Return a number as 32 bits hold it."""
    return float(struct.unpack("f", struct.pack("f", number_))[0])


def _fitted(percent: str | None, said: tuple[int, int]) -> str | None:
    """Return a rate as the percentage that its tool meant.

    gocover-cobertura divides in 32 bits: ``0.90987533`` for 3796 of 4172, which is
    0.90987535. A rate that is the same number in 32 bits says no more than the counts.

    coverlet cuts its percentage to two decimals, divides it by 100 and writes
    the binary fraction that comes out: ``0.5832999999999999`` for 58.33 % of 7
    of 12. Only a rate that is this very fraction, digit for digit, is read as
    that percentage; every other rate must fit its counts as it is written.

    It also calculates in binary before it cuts, so 57 of 100 become 56.99 %. The counts
    decide then: that percentage is no cut of theirs.
    """
    covered, total = said
    if percent is None or not 0 <= covered <= total or not total:
        return percent
    rate, long = float(Decimal(percent).scaleb(-2)), len(Decimal(percent).as_tuple()[1])
    divided = _single(_single(covered) / _single(total))
    if long <= SINGLE and _single(rate) == divided != rate:
        return None
    cut = math.floor(covered / total * 10000)
    if rate != cut / 100 / 100:
        return percent
    if cut != covered * 10000 // total:
        return None
    return percent if long <= EXACT else digits(Decimal(repr(cut / 100)), "a rate")


def _percent(rate: str | None, name: str) -> str | None:
    """Return a rate from 0 to 1 as a percentage with the same digits."""
    if rate is None:
        return None
    value = number(rate.strip())
    if value is None:
        raise Unreadable(f"{name} is not a number")
    return digits(value.scaleb(2), name)
