# SPDX-License-Identifier: MIT
"""A small counter of coverage files that uses no reader (#2123).

``scan`` says what a coverage file says about itself: the figure of each metric,
counted from its lines and compared with every total it gives. A file that
contradicts itself raises ``Wrong``: no number may come out of it. The tests of
the readers compare this counter with them (``report_coverage_damage.py``).
"""

from __future__ import annotations

import json
import math
import re
from array import array
from decimal import Decimal
from typing import Any
from xml.etree import ElementTree

from report_coverage_count import (
    Pair,
    Said,
    Units,
    Wrong,
    added,
    fits,
    integer,
    near,
    pair,
    same,
    tally,
    times,
    whole,
)
from report_coverage_scan_lcov import lcov

__all__ = ["Said", "Wrong", "scan"]
FOUR = ("lines", "branches", "functions", "statements")
KEYS = {
    "lines": ("covered_lines", "num_statements", "missing_lines"),
    "branches": ("covered_branches", "num_branches", "missing_branches"),
}
MAPS = (("s", "statementMap"), ("f", "fnMap"), ("b", "branchMap"))
ROOT = {
    "lines": ("lines-covered", "lines-valid", "line-rate"),
    "branches": ("branches-covered", "branches-valid", "branch-rate"),
}
JACOCO = {"LINE": "lines", "BRANCH": "branches", "METHOD": "functions"}
JACOCO["INSTRUCTION"] = "instructions"
NAMED = ("group", "package", "sourcefile", "class", "method")
_BLOCK = re.compile(r"(.+):(\d{1,9}\.\d{1,9},\d{1,9}\.\d{1,9}) (\d{1,9}) (\d{1,20})")
_RATE = re.compile(r"[0-9]{1,12}(\.[0-9]{1,40})?([eE][-+]?[0-9]{1,2})?")
_WAYS = re.compile(r"\(([0-9]{1,9})/([0-9]{1,9})\)")


def scan(form: str, raw: bytes) -> Said | None:
    """Count a file without the readers.

    Returns:
        What the file says, or None when it is not even a file of its format.

    Raises:
        Wrong: When the file contradicts itself, so that no number may come out.
    """
    try:
        text = raw.decode("utf-8")
        if form in ("lcov", "go-cover"):
            return lcov(text) if form == "lcov" else _go(text)
        if form in ("cobertura", "jacoco"):
            root = ElementTree.fromstring(text)
            return _cobertura(root) if form == "cobertura" else _jacoco(root)
        data = json.loads(text)
    except (ValueError, ElementTree.ParseError):
        return None
    return _json(form, data)


def _json(form: str, data: Any) -> Said | None:
    """Count a JSON report: coverage.py's, or one of Istanbul's two."""
    if not isinstance(data, dict):
        return None
    if form == "coverage.py":
        return _coverage_py(data)
    return _summary(data) if "total" in data else _final(data)


def _go(text: str) -> Said | None:
    """Count a cover profile: each block once, weighing its statements."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or not re.fullmatch(r"mode: (set|count|atomic)", lines[0]):
        return None
    blocks: dict[tuple[str, str], Pair] = {}
    for line in lines[1:]:
        block = _BLOCK.fullmatch(line)
        if line == lines[0]:
            continue
        if block is None:
            raise Wrong("no block")
        place, size = (block.group(1), block.group(2)), int(block.group(3))
        if blocks.setdefault(place, (0, size))[1] != size:
            raise Wrong("two sizes")
        blocks[place] = (blocks[place][0] + int(block.group(4)), size)
    sizes = [(size if runs else 0, size) for runs, size in blocks.values()]
    return Said({"statements": added(sizes)})


def _py_counts(summary: dict[str, Any], kind: str) -> Pair | None:
    """Return covered and total of a coverage.py summary, checked with its rest."""
    covered, total, missing = KEYS[kind]
    if not any(key in summary for key in KEYS[kind]):
        return None
    found = pair(summary.get(covered), summary.get(total))
    if missing in summary and whole(summary[missing]) != found[1] - found[0]:
        raise Wrong(f"{missing} does not fit")
    return found


def _py_listed(path: str, entry: dict[str, Any], kind: str) -> Units:
    """Return what one file lists as run and as missing; nothing is both."""
    own: Units = {}
    for word, ran in (("executed", 1), ("missing", 0)):
        listed = entry.get(f"{word}_{kind}")
        if not isinstance(listed, (list, type(None))):
            raise Wrong("no list")
        for unit in listed or []:
            parts = unit if kind == "branches" else [unit]
            if not isinstance(parts, list) or len(parts) != len(kind) // 4:
                raise Wrong("no pair")
            if not all(map(integer, parts)):
                raise Wrong("no line number")
            if own.setdefault((path, *parts), ran) != ran:
                raise Wrong("both executed and missing")
    return own


def _py_file(
    path: str, entry: Any, kinds: tuple[str, ...], version: tuple[int, int]
) -> tuple[dict[str, Units], dict[str, Pair]]:
    """Return the lines and branches of one file, checked with its summary.

    Two older ways of coverage.py are let through, each for its versions only:
    before 6.5 a file counts its branches and lists none, and up to 7.13 lines
    that are no statements stand among those that ran.

    Returns:
        What the file names, and what it only counts, by metric.
    """
    summary = entry.get("summary") if isinstance(entry, dict) else None
    if not isinstance(entry, dict) or not isinstance(summary, (dict, type(None))):
        raise Wrong(f"{path} is no file")
    found: dict[str, Units] = {}
    counted: dict[str, Pair] = {}
    for kind in KEYS:
        lists = [f"{word}_{kind}" in entry for word in ("executed", "missing")]
        said = _py_counts(summary or {}, kind)
        if kind not in kinds:
            if said or any(lists):
                raise Wrong(f"{kind} without branch coverage")
        elif kind == "branches" and version < (6, 5) and not any(lists):
            counted[kind] = said or pair(None, None)
        else:
            own = _py_listed(path, entry, kind)
            more = (tally(own)[0] - (said or (0, 0))[0], len(own) - (said or (0, 0))[1])
            if summary is None or said == tally(own):
                found[kind] = own
            elif (
                said
                and kind == "lines"
                and version < (7, 14)
                and more[0] == more[1] > 0
            ):
                counted[kind] = said
            elif said and kind == "branches" and more[0] == more[1] < 0:
                counted[kind] = said  # credited by "pragma: no branch"
            else:
                raise Wrong(f"the summary of {path} does not fit its {kind}")
    return found, counted


def _py_figures(
    files: dict[str, Any], kinds: tuple[str, ...], version: str
) -> dict[str, Pair]:
    """Return covered and total of what the files name and of what they count."""
    numbers = re.match(r"([0-9]{1,4})\.([0-9]{1,4})", version)
    wrote = (int(numbers.group(1)), int(numbers.group(2))) if numbers else (9999, 0)
    units: dict[str, Units] = {kind: {} for kind in kinds}
    loose: dict[str, list[Pair]] = {kind: [] for kind in kinds}
    for path, entry in files.items():
        named, counted = _py_file(path, entry, kinds, wrote)
        for kind, own in named.items():
            units[kind] |= own
        for kind, figure in counted.items():
            loose[kind].append(figure)
    return {kind: added([tally(units[kind]), *loose[kind]]) for kind in kinds}


def _coverage_py(data: dict[str, Any]) -> Said | None:
    """Count coverage.py's report from the lists of its files."""
    meta, totals, files = (data.get(key) for key in ("meta", "totals", "files"))
    if not isinstance(meta, dict) or not isinstance(totals, dict):
        return None
    branching = meta.get("branch_coverage")
    if not isinstance(files, dict) or not isinstance(branching, (bool, type(None))):
        raise Wrong("no files, or no choice of branch coverage")
    kinds = tuple(KEYS) if branching else ("lines",)
    figures = _py_figures(files, kinds, str(meta.get("version", "")))
    for kind in KEYS:
        said = _py_counts(totals, kind)
        if kind in kinds:
            same(said or pair(None, None), figures[kind])
        elif said:
            raise Wrong("branches without branch coverage")
    if branching:
        figures["lines_and_branches"] = added(figures.values())
    _py_percents(totals, figures)
    return Said(figures)


def _py_percents(totals: dict[str, Any], figures: dict[str, Pair]) -> None:
    """Check the percentages of coverage.py's totals against its figures."""
    percents = {"percent_statements_covered": figures["lines"]}
    percents["percent_covered"] = figures["lines"]
    if "lines_and_branches" in figures:
        percents["percent_branches_covered"] = figures["branches"]
        percents["percent_covered"] = figures["lines_and_branches"]
        if not isinstance(totals.get("percent_covered"), (int, float)):
            raise Wrong("no percent_covered")
    for key, figure in percents.items():
        fits("" if isinstance(totals.get(key), str) else totals.get(key), figure)
        if isinstance(totals.get(key), str):
            raise Wrong(f"{key} is text")


def _istanbul_figure(item: Any, metric: str) -> Pair | None:
    """Return one metric of an Istanbul summary, with its percentage checked."""
    figure = item.get(metric) if isinstance(item, dict) else item
    if figure is None and isinstance(item, dict):
        return None
    if not isinstance(figure, dict):
        raise Wrong("no figure")
    found = pair(figure.get("covered"), figure.get("total"))
    if isinstance(figure.get("pct"), str):
        if figure["pct"] != "Unknown" or found[1]:  # Istanbul's word for 0 of 0
            raise Wrong("pct is text")
        return found
    fits(figure.get("pct"), found)
    return found


def _summary(data: dict[str, Any]) -> Said | None:
    """Count Istanbul's summary: the total is the sum of the files."""
    total = data.get("total")
    if not isinstance(total, dict) or not isinstance(total.get("lines"), dict):
        return None
    files = [entry for path, entry in data.items() if path != "total"]
    said = Said()
    for metric in FOUR:
        parts = added(_istanbul_figure(entry, metric) or (0, 0) for entry in files)
        whole_file = _istanbul_figure(total, metric)
        if whole_file is None and parts[1]:
            raise Wrong(f"the files have {metric}, the total has not")
        if whole_file is not None:
            said.figures[metric] = same(whole_file, parts if files else None) or (0, 0)
    return said


def _hits(value: Any) -> int:
    """Return how often something ran."""
    if not integer(value) or value < 0:
        raise Wrong("no hits")
    return int(value)


def _final(data: dict[str, Any]) -> Said | None:
    """Count Istanbul's full report from the hits of every file."""
    entries = list(data.items())
    if not entries or any(
        not isinstance(entry, dict) or "statementMap" not in entry
        for _, entry in entries
    ):
        return None
    units: dict[str, Units] = {metric: {} for metric in FOUR}
    for path, entry in entries:
        _final_file(path, entry, units)
    return Said({metric: tally(named) for metric, named in units.items()})


def _final_file(path: str, entry: Any, units: dict[str, Units]) -> None:
    """Add the statements, lines, functions and branches of one source file."""
    for hit, mapped in MAPS:
        both = (entry.get(hit), entry.get(mapped))
        if not all(isinstance(part, dict) for part in both) or set(both[0]) != set(
            both[1]
        ):
            raise Wrong(f"{hit} and {mapped} differ")
    for name, ran in entry["s"].items():
        units["statements"][(path, name)] = _hits(ran)
        line = _first_line(entry["statementMap"][name])
        if integer(line):
            units["lines"][(path, line)] = units["lines"].get((path, line), 0) + ran
    for name, ran in entry["f"].items():
        units["functions"][(path, name)] = _hits(ran)
    for name, arms in entry["b"].items():
        places = entry["branchMap"][name]
        places = places.get("locations") if isinstance(places, dict) else None
        fitting = not isinstance(places, list) or len(places) == len(arms or [])
        if not isinstance(arms, list) or not fitting:
            raise Wrong("arms and locations differ")
        for index, ran in enumerate(arms):
            units["branches"][(path, name, index)] = _hits(ran)


def _first_line(place: Any) -> Any:
    """Return the line a statement starts on, as the map of statements gives it."""
    start = place.get("start") if isinstance(place, dict) else None
    return start.get("line") if isinstance(start, dict) else None


def _classes(root: ElementTree.Element) -> list[ElementTree.Element]:
    """Return every class of a report; none may lie inside another."""
    classes = list(root.iter("class"))
    if any(len(list(one.iter("class"))) > 1 for one in classes):
        raise Wrong("a class inside a class")
    return classes


def _cobertura(root: ElementTree.Element) -> Said | None:
    """Count a Cobertura report: each line of a source file once."""
    if root.tag != "coverage" or "line-rate" not in root.attrib:
        return None
    if "clover" in root.attrib:
        return None
    named = _cobertura_lines(root)
    found = Said()
    for metric, (covered, total, rate) in ROOT.items():
        has = covered in root.attrib or total in root.attrib
        own = named[metric] if has or named[metric][1] else None
        said = pair(root.get(covered), root.get(total)) if has else None
        if said and own and _elsewhere(root, metric, said, own):
            own = None  # the root's count stands
        figure = same(said, own)
        text = root.get(rate, "0").strip()
        if text == "NaN" and (figure or (0, 0)) == (0, 0):
            continue  # Istanbul divides 0 by 0
        if not _RATE.fullmatch(text) or float(text) > 1:
            raise Wrong(f"{rate} is no rate")
        if (
            rate in root.attrib
            and figure
            and figure[1]
            and not _rate_fits(text, figure)
        ):
            raise Wrong(f"{rate} {text} for {figure}")
        if figure is not None:
            found.figures[metric] = figure
        elif rate in root.attrib and 0 < float(text) < 1:
            found.rates.add(metric)
    return found


def _elsewhere(root: ElementTree.Element, metric: str, said: Pair, own: Pair) -> bool:
    """Tell whether the root counts what no line shows.

    Istanbul's version is always 0.1. It names the lines on which statements begin, and
    counts all branches. coverlet writes True and False. It leaves methods without lines
    out and counts their branches, and it counts a file once for each assembly.
    """
    marks = {
        line.get("branch")
        for one in _classes(root)
        for line in one.iterfind("lines/line")
    } - {None}
    first = ["line-rate", "branch-rate", "lines-covered"]
    generated = root.get("version") == "0" and [*root.attrib][:3] == first
    if generated or (marks and marks <= {"True", "False"}):
        apart = []
        for one in _classes(root):
            alone = ElementTree.Element("coverage")
            alone.append(one)
            apart.append(_cobertura_lines(alone)[metric])
        own = added(apart)
        if metric == "lines":
            return bool(said == own)
    elif root.get("version") != "0.1" or metric == "lines":
        return False
    if generated and said != own and not _not_measured(root, said, own):
        return False
    missed, missed_here = said[1] - said[0], own[1] - own[0]
    return bool(said[0] >= own[0] and missed >= missed_here)


def _not_measured(root: ElementTree.Element, said: Pair, own: Pair) -> bool:
    """Tell whether ReportGenerator has branches on lines that it does not write.

    Then a package's rate is not that of its lines, or all rates stay the same. The rate
    of a class is always that of its lines, and a line with branches says how many.
    """

    def off(part: ElementTree.Element, covered: int, total: int) -> bool:
        """Tell whether the rate of an element is not that of the counts."""
        rate = Decimal(part.get("branch-rate", "-1"))
        if not 0 <= rate <= 1:
            raise Wrong("a branch-rate that is none")
        return abs(rate * total - covered) * 10**10 > total if total else rate != 1

    def ways(part: ElementTree.Element) -> Pair:
        """Count the branches of every class below an element, each by itself."""
        found = []
        for one in part.iter("class"):
            alone = ElementTree.Element("coverage")
            alone.append(one)
            found.append(_cobertura_lines(alone)["branches"])
        return added(found)

    lines = [line for one in _classes(root) for line in one.iterfind("lines/line")]
    if any(
        line.get("branch") == "true" and "condition-coverage" not in line.attrib
        for line in lines
    ):
        return False
    try:
        classes = [off(one, *ways(one)) for one in _classes(root)]
        packages = [off(one, *ways(one)) for one in root.iter("package")]
        alone = len(packages) == 1 and off(next(root.iter("package")), *said)
    except (Wrong, ArithmeticError):
        return False
    if any(classes) or alone:
        return False
    if any(packages):
        return True
    if not own[1]:
        return bool(said[0] == said[1])
    return bool(own[0] * said[1] == said[0] * own[1])


def _rate_fits(text: str, figure: Pair) -> bool:
    """Tell whether a rate is its counts, cut or rounded where it ends.

    gocover-cobertura writes the quotient of 32 bits with the digits it needs.

    coverlet cuts its percentage to two decimals, divides it by 100 and writes
    the binary fraction: only that very fraction is let through beside.
    """
    percent = format(Decimal(text).scaleb(2), "f")
    cut_off = math.floor(figure[0] / figure[1] * 10000) / 100
    written_out = len(Decimal(percent).as_tuple().digits) > 15
    short = array("f", [array("f", [figure[0]])[0] / array("f", [figure[1]])[0]])
    single = len(text.strip("0.")) <= 9 and array("f", [float(text)]) == short
    coverlet = written_out and float(text) == cut_off / 100
    below = cut_off * 100 < figure[0] * 10000 // figure[1] - 0.5  # cut in binary
    floor = below and float(text) == cut_off / 100
    return near(percent, figure) or coverlet or single or floor


def _cobertura_lines(root: ElementTree.Element) -> dict[str, Pair]:
    """Count the lines of the classes, and the branches that lines say they have."""
    lines: Units = {}
    ways: dict[Any, Pair] = {}
    for one in _classes(root):
        source = one.get("filename") or one.get("name") or ""
        for line in (line for group in one.findall("lines") for line in group):
            if line.tag != "line":
                continue
            key = (source, whole(line.get("number")))
            lines[key] = lines.get(key, 0) + times(line.get("hits"))
            said = _WAYS.search(line.get("condition-coverage", "(0/0)"))
            if said is None or int(said.group(1)) > int(said.group(2)):
                raise Wrong("no conditions")
            if "condition-coverage" in line.attrib:
                ways[key] = (int(said.group(1)), int(said.group(2)))
    return {"lines": tally(lines), "branches": added(ways.values())}


def _counter(item: ElementTree.Element) -> Pair:
    """Return covered and total of a JaCoCo counter."""
    covered = whole(item.get("covered"))
    return pair(covered, covered + whole(item.get("missed")))


def _jacoco(root: ElementTree.Element) -> Said | None:
    """Count a JaCoCo report: its totals against methods and lines."""
    parts = ("sessioninfo", "group", "package", "counter")
    if root.tag != "report" or any(child.tag not in parts for child in root):
        return None
    lines: Units = {}
    methods: Units = {}
    sums: dict[str, list[Pair]] = {metric: [] for metric in JACOCO.values()}
    loose: list[Pair] = []

    def walk(node: ElementTree.Element, names: tuple[str, ...]) -> None:
        """Visit every element with the names of those around it."""
        for child in node:
            inner = names
            if child.tag in NAMED:
                inner = (*names, child.get("name", "") + child.get("desc", ""))
            kind = JACOCO.get(child.get("type", ""))
            if child.tag == "line" and node.tag == "sourcefile":
                key = (*names, whole(child.get("nr")))
                lines[key] = lines.get(key, 0) + whole(child.get("ci"))
            elif child.tag == "counter" and kind and node is not root:
                found = _counter(child)
                if node.tag == "method":
                    sums[kind].append(found)
                    if kind == "functions":
                        methods[names] = methods.get(names, 0) + found[0]
                sourceless = node.tag == "class" and "sourcefilename" not in node.attrib
                if sourceless and kind == "lines":
                    loose.append(found)
            walk(child, inner)

    walk(root, ())
    report: dict[str, Pair | None] = {}
    for item in root.findall("counter"):
        kind = JACOCO.get(item.get("type", ""))
        if kind:
            report[kind] = same(report.get(kind), _counter(item))
    named = {"lines": added([tally(lines), *loose])}
    named["functions"] = same(added(sums["functions"]), tally(methods)) or (0, 0)
    named |= {metric: added(sums[metric]) for metric in ("branches", "instructions")}
    figures = {
        name: same(report.get(name), own) or (0, 0) for name, own in named.items()
    }
    return Said(figures)
