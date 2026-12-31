# SPDX-License-Identifier: MIT
"""Damage a coverage file where a reader makes an allowance (#2123).

A reader lets some tools count in their own way: llvm-cov its lines and its
functions, coverlet its rate, an older coverage.py its lists, Istanbul its
"Unknown" and its ``NaN``. General damage rarely lands in such a place, so these
changes aim there: a count moves by one, lines go, a function gets a name that
looks like rustc's, a report gets a version that earns an allowance.
"""

from __future__ import annotations

import json
import math
import random
import re
from typing import Any
from xml.etree import ElementTree

import report_changes as changes

FORMS = ("lcov", "cobertura", "istanbul", "coverage.py")
COUNTS = ("LF", "LH", "FNF", "FNH", "BRF", "BRH")
ROOT = ("lines-covered", "lines-valid", "branches-covered", "branches-valid")
SUMMARY = [
    *("covered_lines", "num_statements", "missing_lines"),
    *("covered_branches", "num_branches", "missing_branches"),
]
VERSIONS = ["5.5", "6.2", "6.4.4", "6.5", "7.0", "7.13.0", "7.14", "8", "x"]
#: What a name of rustc starts with: a crate, and then the function.
RUSTC = "_RNvCs1a2b3c_4calc"
_NAMED = re.compile(r"(FN:\d+,(?:\d+,)?|FNDA:\d+,|FNA:[^,]*,\d+,)(.*)")
_WAYS = re.compile(r"\((\d+)/(\d+)\)")


def _moved(text: str, dice: random.Random) -> str:
    """Return a whole number moved by one or two, never below 0."""
    return str(max(int(text) + dice.choice((-2, -1, 1, 2)), 0))


def _flipped(text: str) -> str:
    """Return hits that say the opposite: none for some, one for none."""
    return "0" if text.strip().isdigit() and int(text) else "1"


def _rustc(line: str) -> str:
    """Return a line of LCOV with the name of its function as rustc writes one."""
    named = _NAMED.fullmatch(line)
    if named is None:
        return line
    plain = re.sub(r"\W", "_", named.group(2)) or "f"
    return f"{named.group(1)}{RUSTC}{len(plain)}{plain}"


def _lcov(text: str, dice: random.Random) -> tuple[str, str]:
    """Change a count, the lines or the functions of an LCOV tracefile."""
    lines, what = text.split("\n"), dice.randrange(7)
    at = {
        "count": [n for n, line in enumerate(lines) if line.split(":")[0] in COUNTS],
        "line": [n for n, line in enumerate(lines) if line.startswith("DA:")],
        "name": [n for n, line in enumerate(lines) if _NAMED.fullmatch(line)],
    }
    if what == 0 and at["count"]:
        index = dice.choice(at["count"])
        tag, _, number = lines[index].partition(":")
        lines[index] = f"{tag}:{_moved(number, dice) if number.isdigit() else 1}"
        said = lines[index]
    elif what == 1 and at["line"]:
        gone = dice.sample(at["line"], dice.randrange(1, len(at["line"]) + 1))
        lines = [line for n, line in enumerate(lines) if n not in gone]
        said = f"{len(gone)} DA lines gone"
    elif what in (2, 3) and at["line" if what == 2 else "name"]:
        index = dice.choice(at["line" if what == 2 else "name"])
        tag, _, rest = lines[index].partition(":")
        parts = rest.split(",")
        place = 1 if tag in ("DA", "FNA") else 0
        parts[place] = _flipped(parts[place]) if tag != "FN" else _moved(parts[0], dice)
        lines[index] = said = f"{tag}:{','.join(parts)}"
    elif what == 4 and at["name"]:
        lines = [_rustc(line) for line in lines]
        said = "names of rustc"
    elif what == 5 and at["name"]:
        index = dice.choice(at["name"])
        lines.insert(index, lines[index])
        said = f"twice {lines[index][:40]}"
    elif at["name"]:
        index = dice.choice(at["name"])
        said = f"no {lines.pop(index)[:40]}"
    else:
        said = "nothing"
    return said, "\n".join(lines)


def _rates(old: str, dice: random.Random) -> str:
    """Return a rate close to another one: its neighbours, cut, or no number."""
    try:
        rate = float(old)
    except ValueError:
        return "0.5"
    if not math.isfinite(rate):
        return "0.5"
    near = [
        *(repr(math.nextafter(rate, side)) for side in (0.0, 1.0)),
        *(repr(math.floor(rate * size) / size) for size in (10, 100, 10000)),
        *(f"{rate:.17f}", f"{rate:.4f}", repr(rate + 0.01), "NaN", "nan"),
        *(repr(math.floor(rate * 10000) / 100 / 100), old + "0000000000001"),
    ]
    return dice.choice(near)


def _cobertura(text: str, dice: random.Random) -> tuple[str, str]:
    """Change a rate, a count, the conditions or the lines of a Cobertura report."""
    root, what = ElementTree.fromstring(text), dice.randrange(5)
    lines = list(root.iter("line"))
    counts = [name for name in ROOT if root.get(name, "").isdigit()]
    if what == 0:
        name = dice.choice(("line-rate", "branch-rate"))
        root.set(name, _rates(root.get(name, "x"), dice))
        said = f"{name}={root.get(name)}"
    elif what == 1 and counts:
        name = dice.choice(counts)
        root.set(name, _moved(root.get(name, "0"), dice))
        said = f"{name}={root.get(name)}"
    elif what == 2 and any("condition-coverage" in node.attrib for node in lines):
        node = dice.choice(
            [node for node in lines if "condition-coverage" in node.attrib]
        )
        ways = _WAYS.search(node.get("condition-coverage", ""))
        pair = [int(ways.group(1)), int(ways.group(2))] if ways else [0, 0]
        pair[dice.randrange(2)] += dice.choice((-1, 1, 3))
        node.set("condition-coverage", f"50% ({max(pair[0], 0)}/{max(pair[1], 0)})")
        said = node.get("condition-coverage", "")
    elif what == 3 and lines:
        node = dice.choice(lines)
        node.set("hits", dice.choice([_flipped(node.get("hits", "0")), "9" * 19]))
        said = f"hits={node.get('hits')}"
    else:
        groups = [node for node in root.iter("lines") if len(node)]
        said = "nothing"
        if groups:
            group = dice.choice(groups)
            group[:] = dice.sample(list(group), dice.randrange(len(group)))
            said = f"{len(group)} lines left"
    return said, ElementTree.tostring(root, encoding="unicode")


def _lists(entry: dict[str, Any], dice: random.Random) -> str:
    """Change the lines one file of coverage.py lists, or drop its branch lists."""
    ran = entry.get("executed_lines")
    what = dice.randrange(4)
    if what == 0 or not isinstance(ran, list):
        entry.pop("executed_branches", None)
        entry.pop("missing_branches", None)
        return "no branch lists"
    taken = entry.get("executed_branches")
    if what == 1 and isinstance(taken, list) and taken and dice.random() < 0.5:
        return f"branch {taken.pop(dice.randrange(len(taken)))} is in no list"
    if what == 1:
        ran.append(dice.randrange(1, 60))
        return f"line {ran[-1]} ran too"
    if what == 2 and ran:
        return f"line {ran.pop(dice.randrange(len(ran)))} ran no more"
    missing = entry.setdefault("missing_lines", [])
    if ran and isinstance(missing, list):
        missing.append(ran.pop(dice.randrange(len(ran))))
        return f"line {missing[-1]} is missing now"
    return "nothing"


def _json(text: str, dice: random.Random) -> tuple[str, str]:
    """Change a percentage, a count, the version or the lists of a JSON report."""
    data, what = json.loads(text), dice.randrange(5)
    figures = [item for item in changes.objects(data) if "pct" in item]
    files = data.get("files") if isinstance(data, dict) else None
    entries = [entry for entry in (files or {}).values() if isinstance(entry, dict)]
    meta = data.get("meta") if isinstance(data, dict) else None
    said = "nothing"
    if what == 0 and figures:
        figure = dice.choice(figures)
        figure["pct"] = dice.choice(["Unknown", "x", "", "100", None, 100, 0])
        said = f"pct {figure['pct']!r}"
    elif what == 1 and figures:
        figure, key = dice.choice(figures), dice.choice(("covered", "total"))
        if isinstance(figure.get(key), int):
            figure[key] = int(_moved(str(figure[key]), dice))
            said = f"{key} {figure[key]}"
    elif what == 2 and entries:
        counts = dice.choice(entries).get("summary")
        key = dice.choice(SUMMARY)
        if isinstance(counts, dict) and isinstance(counts.get(key), int):
            counts[key] = int(_moved(str(counts[key]), dice))
            said = f"{key} {counts[key]}"
    elif entries:
        said = _lists(dice.choice(entries), dice)
    if isinstance(meta, dict) and dice.random() < 0.5:
        meta["version"] = dice.choice(VERSIONS)
        said += f", version {meta['version']}"
    return said, json.dumps(data)


def change(form: str, text: str, dice: random.Random) -> tuple[str, str]:
    """Change a file of one of ``FORMS`` where its reader makes an allowance.

    Args:
        form: The format of the file.
        text: Its content, which must be the format's own.
        dice: Where the choices come from.

    Returns:
        What was changed, and the changed content.
    """
    if form == "lcov":
        return _lcov(text, dice)
    if form == "cobertura":
        return _cobertura(text, dice)
    return _json(text, dice)
