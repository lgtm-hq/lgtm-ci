# SPDX-License-Identifier: MIT
"""Damage real coverage files and hold the coverage readers to one law (#2123).

Every number a file gives about itself is compared with what was read; a
difference is a reason, never a number. ``damaged`` changes a real file: it
deletes, doubles, swaps or re-words single lines, elements and values, changes
numbers, or cuts the file off. ``scan`` (``report_coverage_scan.py``) then counts
the file with a small counter of its own, and ``broken_law`` compares.

By hand, with 2,000 changes for each file::

    uv run python tests/helpers/report_coverage_damage.py 2000
"""

from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import report_changes as changes
import report_coverage as sample
import report_coverage_inside as inside
import report_coverage_scan as counter
import report_damage

RUNNERS = report_damage.samples.FIXTURES / "runners"
#: File names of the real collection, and the format of each.
FORMS = {
    "lcov.info": "lcov",
    "coverage.lcov": "lcov",
    "cover.out": "go-cover",
    "coverage.json": "coverage.py",
    "coverage-summary.json": "istanbul",
    "coverage-final.json": "istanbul",
    "cobertura.xml": "cobertura",
    "coverage.xml": "cobertura",
    "jacoco.xml": "jacoco",
}
#: The format of the parts of real files, whose names say which tool wrote them.
ENDINGS = {".info": "lcov", ".xml": "cobertura"}
TAGS = [
    *("package", "class", "method", "lines", "line", "counter", "sourcefile"),
    *("group", "sessioninfo", "packages", "classes", "methods", "report", "coverage"),
]
NUMBERS = ["0", "1", "2", "7", "-1", "x", "", "10000000000000", "1e999999999", "0.5"]


def broken_law(form: str, raw: bytes) -> str:
    """Return how a reader breaks the law with a file, or an empty text."""
    start = time.perf_counter()
    try:
        coverage = sample.coverage_read.read([("damaged", raw)])
    except report_damage.CRASHES as error:
        return f"{type(error).__name__}: {error}"
    if time.perf_counter() - start > report_damage.SECONDS:
        return "it took too long"
    state = str(coverage.state)
    if state == "unreadable":
        return "" if coverage.reason else "unreadable without a reason"
    return _differs(form, raw, coverage)


def _differs(form: str, raw: bytes, coverage: Any) -> str:
    """Return how the figures a reader gave differ from what the file says."""
    state = str(coverage.state)
    try:
        said = counter.scan(form, raw)
    except counter.Wrong as error:
        return f"{state}, and the file contradicts itself: {error}"
    if said is None:
        return f"{state}, and this is no {form} file"
    read = {name: found[:2] for name, found in sample.figures(coverage).items()}
    expected = {name: found for name, found in said.figures.items() if found[1]}
    shown = {name: found for name, found in read.items() if name not in said.rates}
    if shown != expected:
        return f"{state} with {shown}, and the file says {expected}"
    wrong = {name for name in sample.none_of(coverage) if name in {*expected, *read}}
    if wrong:
        return f"{state} without {wrong}, and the file says {expected}"
    return ""


def _damage_xml(text: str, dice: random.Random) -> tuple[str, str]:
    """Change one element or attribute of an XML coverage report."""
    root = ElementTree.fromstring(text)
    node, what = dice.choice(list(root.iter())), dice.randrange(5)
    if what == 0 and len(node):
        items = list(node)
        said = f"{changes.shuffled(items, dice)} in {node.tag}"
        node[:] = items
    elif what == 1 and node is not root:
        said = changes.renamed(node, TAGS, dice)
    elif what == 2 and node.attrib:
        name = dice.choice(list(node.attrib))
        said = f"no {name} in {node.tag}"
        del node.attrib[name]
    elif node.attrib:
        name = dice.choice(list(node.attrib))
        old = node.get(name, "")
        more = [str(int(old) + 1)] if old.isdigit() else []
        node.set(name, dice.choice([*NUMBERS, *more]))
        said = f"{node.tag} {name}={node.get(name)}"
    else:
        said = changes.grown(node, TAGS, dice)
    return said, ElementTree.tostring(root, encoding="unicode")


def _damage_json(text: str, dice: random.Random) -> tuple[str, str]:
    """Change one value of a JSON report: a number, a list, a choice or a key."""
    data = json.loads(text)
    places = [(item, key) for item in changes.objects(data) for key in item]
    if not places:
        return "nothing", text
    item, key = dice.choice(places)
    value = item[key]
    if isinstance(value, list) and value and dice.random() < 0.9:
        return f"{key}: {changes.shuffled(value, dice)}", json.dumps(data)
    if isinstance(value, bool):
        item[key] = not value
    elif isinstance(value, (int, float)) and dice.random() < 0.9:
        others = [0, 1, -1, 10**15, value + 1, value + 50.5, "7", None, True]
        item[key] = dice.choice(others)
    else:
        del item[key]
    return f"{key} -> {str(item.get(key, 'gone'))[:40]}", json.dumps(data)


def damaged(form: str, raw: bytes, dice: random.Random) -> tuple[str, bytes]:
    """Return a real file with a few changes, and what was changed.

    Four times in ten the changes aim at what a reader allows a tool.
    """
    if form in inside.FORMS and dice.random() < 0.4:
        text, done = raw.decode("utf-8"), []
        for _ in range(dice.randrange(1, 4)):
            what, text = inside.change(form, text, dice)
            done.append(what)
        return ", ".join(done), text.encode("utf-8")
    if form in ("lcov", "go-cover"):
        said, changed = report_damage.damaged("tap", raw, dice)
        return str(said), bytes(changed)
    if dice.random() < 0.08:
        end = dice.randrange(1, max(2, len(raw)))
        return f"cut at {end}", raw[:end].decode("utf-8", "ignore").encode("utf-8")
    text, done = raw.decode("utf-8"), []
    change = _damage_xml if form in ("cobertura", "jacoco") else _damage_json
    for _ in range(1 if dice.random() < 0.7 else 2):
        what, text = change(text, dice)
        done.append(what)
    return ", ".join(done), text.encode("utf-8")


def _measured(raw: bytes) -> bool:
    """Tell whether a file is still read; a reader that crashes reads nothing."""
    try:
        state = sample.coverage_read.read([("damaged", raw)]).state
    except report_damage.CRASHES:
        return False
    return str(state) == "measured"


def real_files() -> list[tuple[str, Path]]:
    """Return every real coverage file with its format."""
    files = [path for path in sorted(RUNNERS.glob("*/*/**/*")) if path.name in FORMS]
    found = [(FORMS[path.name], path) for path in files if "project" not in path.parts]
    parts = sorted((RUNNERS.parent / "coverage-real").iterdir())
    return found + [(ENDINGS[path.suffix], path) for path in parts]


def violations(
    form: str, path: Path, number: int, seed: int = 0
) -> tuple[list[str], int]:
    """Damage one file many times.

    Returns:
        Every way the law was broken, and how many damaged files were still read.
    """
    dice = random.Random(f"{path.relative_to(RUNNERS.parent)} {seed}")
    raw = path.read_bytes()
    found, read = [broken_law(form, raw)], 0
    for _ in range(number):
        said, changed = damaged(form, raw, dice)
        why = broken_law(form, changed)
        read += _measured(changed)
        if why:
            found.append(f"{path.parent.name}/{path.name}: {said}: {why}")
    return [why for why in found if why], read


def main(arguments: list[str]) -> int:
    """Damage every real file as often as asked and print what broke the law."""
    number, done = changes.on_every_file(violations, real_files(), arguments)
    found = [why for broken, _ in done for why in broken]
    print("\n".join(found[:200]))
    read = sum(count for _, count in done)
    print(f"{len(done)} files, {number} changes each: {read} still read")
    print(f"{len(found)} broke the law")
    return bool(found)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
