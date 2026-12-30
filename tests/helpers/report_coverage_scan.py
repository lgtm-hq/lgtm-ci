# SPDX-License-Identifier: MIT
"""A small counter of coverage files that uses no reader (#2123).

``scan`` says what a coverage file says about itself: the figure of each metric,
counted from its lines and compared with every total it gives. A file that
contradicts itself raises ``Wrong``: no number may come out of it. The tests of
the readers compare this counter with them (``report_coverage_damage.py``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from xml.etree import ElementTree

MAX = 999_999_999
FOUR = ("lines", "branches", "functions", "statements")
SUMS = {"lines": ("LH", "LF"), "branches": ("BRH", "BRF"), "functions": ("FNH", "FNF")}
UNITS = ("DA", "BRDA", "FN", "FNDA", "FNL", "FNA")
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
_BLOCK = re.compile(r"(.+):(\d{1,9}\.\d{1,9},\d{1,9}\.\d{1,9}) (\d{1,9}) (\d{1,18})")
_RATE = re.compile(r"[0-9]{1,12}(\.[0-9]{1,40})?([eE][-+]?[0-9]{1,2})?")
_WAYS = re.compile(r"\(([0-9]{1,9})/([0-9]{1,9})\)")
Pair = tuple[int, int]
Units = dict[Any, int]


class Wrong(Exception):
    """The file contradicts itself or holds a number that cannot be one."""


@dataclass
class Said:
    """What a file says about its coverage."""

    #: Covered and total of each metric; a total of 0 is no figure.
    figures: dict[str, Pair] = field(default_factory=dict)
    #: Metrics the file gives as a rate only, which no counter can check.
    rates: set[str] = field(default_factory=set)


def whole(value: Any) -> int:
    """Return a count of a file, or say that it is none."""
    text = value.strip() if isinstance(value, str) else value
    if isinstance(text, str) and re.fullmatch(r"[0-9]{1,9}", text):
        return int(text)
    if isinstance(text, bool) or not isinstance(text, int) or not 0 <= text <= MAX:
        raise Wrong(f"{value!r} is no count")
    return text


def pair(covered: Any, total: Any) -> Pair:
    """Return covered and total, which must be possible."""
    found = (whole(covered), whole(total))
    if found[0] > found[1]:
        raise Wrong(f"{found[0]} covered of {found[1]}")
    return found


def added(pairs: Iterable[Pair]) -> Pair:
    """Return the sum of figures that do not overlap."""
    parts = list(pairs)
    return pair(sum(part[0] for part in parts), sum(part[1] for part in parts))


def same(*pairs: Pair | None) -> Pair | None:
    """Return the one figure that all places give, or say that they differ."""
    given = {found for found in pairs if found is not None}
    if len(given) > 1:
        raise Wrong(f"the file says {sorted(given)}")
    return given.pop() if given else None


def fits(percent: Any, figure: Pair | None) -> None:
    """Say that a percentage is no number or far from its counts."""
    if isinstance(percent, (bool, list, dict)):
        raise Wrong(f"{percent!r} is no percentage")
    if not isinstance(percent, (int, float)) or not figure or not figure[1]:
        return
    if abs(percent - 100 * figure[0] / figure[1]) >= 1 or not 0 <= percent <= 100:
        raise Wrong(f"{percent}% for {figure}")


def integer(value: Any) -> bool:
    """Tell whether a JSON value is a whole number; true and false are none."""
    return isinstance(value, int) and not isinstance(value, bool)


def tally(units: Units) -> Pair:
    """Count units: covered are those that ran."""
    return sum(1 for hits in units.values() if hits), len(units)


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
            return _lcov(text) if form == "lcov" else _go(text)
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


def _lcov_unit(
    tag: str, parts: list[str], begins: dict[str, Any]
) -> tuple[str, Any, int]:
    """Return the metric, the key and the hits of one line of a record.

    Args:
        tag: The kind of line.
        parts: Its fields.
        begins: Where each function begins, which this line may say: a line, or
            as text the index of the ``FNL`` line that gives it.
    """
    if len(parts) < {"BRDA": 4, "FNA": 3}.get(tag, 2):
        raise Wrong(f"a short {tag}")
    if tag == "FNA":
        name = ",".join(parts[2:])
        begins[name] = parts[0].strip()
        return "functions", name, whole(parts[1])
    first = whole(parts[0])
    if tag == "DA":
        return "lines", first, whole(parts[1])
    if tag == "BRDA":
        taken = 0 if parts[-1].strip() == "-" else whole(parts[-1])
        return "branches", (first, parts[1], ",".join(parts[2:-1])), taken
    if tag == "FNDA":
        return "functions", ",".join(parts[1:]), first
    ended = len(parts) > 2 and parts[1].strip().isdigit()
    name = ",".join(parts[2 if ended else 1 :])
    begins[name] = first
    return "functions", name, 0


def _lcov_functions(record: dict[str, Any]) -> str:
    """Count the functions as the record's own count does.

    Several names on one line are one function to lcov 2 and llvm-cov and
    several to Istanbul; with both in one record the count lies between.

    Returns:
        How the functions are named now: by line, by name, or only counted.
    """
    names, sums = record["functions"], record["sums"]
    lines: Units = {}
    for name, hits in names.items():
        at = record["begins"].get(name)
        line = record["spots"].get(at) if isinstance(at, str) else at
        if line is None or "FNF" not in sums or "FNH" not in sums:
            return "name"
        lines[line] = lines.get(line, 0) + hits
    if not names:
        return "name"
    said, low, high = (sums["FNH"], sums["FNF"]), tally(lines), tally(names)
    if said == low:
        record["functions"] = lines
        return "line"
    if said != high and all(low[at] <= said[at] <= high[at] for at in (0, 1)):
        record["functions"] = {}
        return "count"
    return "name"


def _lcov(text: str) -> Said | None:
    """Count an LCOV tracefile: units by source file, counts once for each."""
    units: dict[str, Units] = {metric: {} for metric in SUMS}
    counts: dict[tuple[str, str], Pair | None] = {}
    ways: dict[str, str] = {}
    record: dict[str, Any] | None = None
    sources = 0
    for line in text.splitlines():
        tag, _, rest = line.strip().partition(":")
        if tag == "SF" and record is None:
            record = {"source": rest.strip(), "sums": {}, "begins": {}, "spots": {}}
            record |= {metric: {} for metric in SUMS}
            sources += 1
        elif tag == "SF" or (record is None and tag in (*UNITS, "end_of_record")):
            raise Wrong(f"{tag} in the wrong place")
        elif record is None and any(tag in tags for tags in SUMS.values()):
            raise Wrong(f"{tag} outside a record")
        elif record is not None and tag == "end_of_record":
            _lcov_close(record, units, counts, ways)
            record = None
        elif record is not None:
            _lcov_line(record, tag, rest)
    if not sources:
        return None
    if record is not None:
        raise Wrong("cut off")
    said = Said()
    for metric, named in units.items():
        only = [
            found for (_, name), found in counts.items() if name == metric and found
        ]
        said.figures[metric] = added([tally(named), *only])
    return said


def _lcov_line(record: dict[str, Any], tag: str, rest: str) -> None:
    """Take one line of an open record."""
    parts = rest.split(",")
    if tag == "FNL":
        if len(parts) < 2:
            raise Wrong("a short FNL")
        record["spots"][parts[0].strip()] = whole(parts[1])
    elif tag in UNITS:
        metric, key, hits = _lcov_unit(tag, parts, record["begins"])
        record[metric][key] = record[metric].get(key, 0) + hits
    elif any(tag in tags for tags in SUMS.values()):
        record["sums"][tag] = whole(rest)


def _lcov_close(
    record: dict[str, Any],
    units: dict[str, Units],
    counts: dict[tuple[str, str], Pair | None],
    ways: dict[str, str],
) -> None:
    """Check one record's own counts and add its units."""
    source, sums = record["source"], record["sums"]
    way = _lcov_functions(record)
    if record["functions"] and ways.setdefault(source, way) != way:
        raise Wrong("functions by line and by name")
    for metric, (hit, found) in SUMS.items():
        named = record[metric]
        if (hit in sums) != (found in sums):
            raise Wrong("half a count")
        said = pair(sums[hit], sums[found]) if hit in sums else None
        if named:
            same(None if _per_function(metric, said, record) else said, tally(named))
            said = None
        elif not (said and said[1]):
            continue
        if (source, metric) in counts and (said or counts[(source, metric)]):
            raise Wrong("a source file is counted twice")
        counts[(source, metric)] = said
        for key, hits in named.items():
            units[metric][(source, key)] = units[metric].get((source, key), 0) + hits


def _per_function(metric: str, said: Pair | None, record: dict[str, Any]) -> bool:
    """Tell whether lines are counted once for each function, as llvm-cov does."""
    functions = len(record["begins"])
    if metric != "lines" or said is None or functions < 2:
        return False
    hit, found = tally(record["lines"])
    return 0 <= said[0] - hit <= said[1] - found <= found * (functions - 1)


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
    ran = [(size if runs else 0, size) for runs, size in blocks.values()]
    return Said({"statements": added(ran)})


def _py_counts(summary: dict[str, Any], kind: str) -> Pair | None:
    """Return covered and total of a coverage.py summary, checked with its rest."""
    covered, total, missing = KEYS[kind]
    if not any(key in summary for key in KEYS[kind]):
        return None
    found = pair(summary.get(covered), summary.get(total))
    if missing in summary and whole(summary[missing]) != found[1] - found[0]:
        raise Wrong(f"{missing} does not fit")
    return found


def _py_file(path: str, entry: Any, kinds: tuple[str, ...]) -> dict[str, Units]:
    """Return the lines and branches of one file, checked with its summary."""
    summary = entry.get("summary") if isinstance(entry, dict) else None
    if not isinstance(entry, dict) or not isinstance(summary, (dict, type(None))):
        raise Wrong(f"{path} is no file")
    found: dict[str, Units] = {}
    for kind in KEYS:
        lists = [entry.get(f"{word}_{kind}") for word in ("executed", "missing")]
        said = _py_counts(summary or {}, kind)
        if kind not in kinds:
            if said or f"executed_{kind}" in entry or f"missing_{kind}" in entry:
                raise Wrong(f"{kind} without branch coverage")
            continue
        own: Units = {}
        for listed, ran in zip(lists, (1, 0), strict=True):
            if not isinstance(listed, (list, type(None))):
                raise Wrong("no list")
            for unit in listed or []:
                parts = unit if kind == "branches" else [unit]
                size = 2 if kind == "branches" else 1
                if not isinstance(parts, list) or len(parts) != size:
                    raise Wrong("no pair")
                if not all(map(integer, parts)):
                    raise Wrong("no line number")
                own[(path, *parts)] = max(own.get((path, *parts), 0), ran)
        if summary is not None:
            same(said or pair(None, None), tally(own))
        found[kind] = own
    return found


def _coverage_py(data: dict[str, Any]) -> Said | None:
    """Count coverage.py's report from the lists of its files."""
    meta, totals, files = (data.get(key) for key in ("meta", "totals", "files"))
    if not isinstance(meta, dict) or not isinstance(totals, dict):
        return None
    branching = meta.get("branch_coverage")
    if not isinstance(files, dict) or not isinstance(branching, (bool, type(None))):
        raise Wrong("no files, or no choice of branch coverage")
    kinds = tuple(KEYS) if branching else ("lines",)
    units: dict[str, Units] = {kind: {} for kind in kinds}
    for path, entry in files.items():
        for kind, own in _py_file(path, entry, kinds).items():
            units[kind] |= own
    figures = {kind: tally(named) for kind, named in units.items()}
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
    fits(None if isinstance(figure.get("pct"), str) else figure.get("pct"), found)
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
        figure = same(pair(root.get(covered), root.get(total)) if has else None, own)
        text = root.get(rate, "0").strip()
        if not _RATE.fullmatch(text) or float(text) > 1:
            raise Wrong(f"{rate} is no rate")
        if rate in root.attrib:
            fits(float(text) * 100, figure)
        if figure is not None:
            found.figures[metric] = figure
        elif rate in root.attrib and 0 < float(text) < 1:
            found.rates.add(metric)
    return found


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
            lines[key] = lines.get(key, 0) + whole(line.get("hits"))
            said = _WAYS.search(line.get("condition-coverage", "(0/0)"))
            if said is None:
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
