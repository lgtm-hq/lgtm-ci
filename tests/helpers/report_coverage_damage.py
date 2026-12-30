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
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import report_coverage as sample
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
    return ""


def _shuffle(items: list[Any], dice: random.Random) -> str:
    """Delete, double or swap one item of a list that is not empty."""
    index, other = dice.randrange(len(items)), dice.randrange(len(items))
    what = dice.choice(["del", "double", "swap"])
    if what == "del":
        del items[index]
    elif what == "double":
        items.insert(other, items[index])
    else:
        items[index], items[other] = items[other], items[index]
    return f"{what} {index} {other}"


def _damage_xml(text: str, dice: random.Random) -> tuple[str, str]:
    """Change one element or attribute of an XML coverage report."""
    root = ElementTree.fromstring(text)
    node, what = dice.choice(list(root.iter())), dice.randrange(5)
    if what == 0 and len(node):
        items = list(node)
        said = f"{_shuffle(items, dice)} in {node.tag}"
        node[:] = items
    elif what == 1 and node is not root:
        node.tag = dice.choice(TAGS)
        said = f"tag {node.tag}"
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
        added = ElementTree.SubElement(node, dice.choice(TAGS))
        said = f"{added.tag} in {node.tag}"
    return said, ElementTree.tostring(root, encoding="unicode")


def _damage_json(text: str, dice: random.Random) -> tuple[str, str]:
    """Change one value of a JSON report: a number, a list, a choice or a key."""
    data = json.loads(text)
    places = [(item, key) for item in counter.objects(data) for key in item]
    if not places:
        return "nothing", text
    item, key = dice.choice(places)
    value = item[key]
    if isinstance(value, list) and value and dice.random() < 0.9:
        return f"{key}: {_shuffle(value, dice)}", json.dumps(data)
    if isinstance(value, bool):
        item[key] = not value
    elif isinstance(value, (int, float)) and dice.random() < 0.9:
        others = [0, 1, -1, 10**15, value + 1, value + 50.5, "7", None, True]
        item[key] = dice.choice(others)
    else:
        del item[key]
    return f"{key} -> {str(item.get(key, 'gone'))[:40]}", json.dumps(data)


def damaged(form: str, raw: bytes, dice: random.Random) -> tuple[str, bytes]:
    """Return a real file with one or two changes, and what was changed."""
    if form in ("lcov", "go-cover"):
        said, changed = report_damage.damaged("tap", raw, dice)
        return str(said), bytes(changed)
    if dice.random() < 0.08:
        end = dice.randrange(1, max(2, len(raw)))
        return f"cut at {end}", raw[:end].decode("utf-8", "ignore").encode("utf-8")
    text, changes = raw.decode("utf-8"), []
    change = _damage_xml if form in ("cobertura", "jacoco") else _damage_json
    for _ in range(1 if dice.random() < 0.7 else 2):
        what, text = change(text, dice)
        changes.append(what)
    return ", ".join(changes), text.encode("utf-8")


def real_files() -> list[tuple[str, Path]]:
    """Return every real coverage file with its format."""
    files = [path for path in sorted(RUNNERS.glob("*/*/**/*")) if path.name in FORMS]
    return [(FORMS[path.name], path) for path in files if "project" not in path.parts]


def violations(
    form: str, path: Path, number: int, seed: int = 0
) -> tuple[list[str], int]:
    """Damage one file many times.

    Returns:
        Every way the law was broken, and how many damaged files were still read.
    """
    dice = random.Random(f"{path.relative_to(RUNNERS)} {seed}")
    raw = path.read_bytes()
    found, read = [broken_law(form, raw)], 0
    for _ in range(number):
        said, changed = damaged(form, raw, dice)
        why = broken_law(form, changed)
        state = sample.coverage_read.read([("damaged", changed)]).state
        read += str(state) == "measured"
        if why:
            found.append(f"{path.parent.name}/{path.name}: {said}: {why}")
    return [why for why in found if why], read


def main(arguments: list[str]) -> int:
    """Damage every real file as often as asked and print what broke the law."""
    number, seed = int(arguments[0]), int(arguments[1]) if arguments[1:] else 0
    files = real_files()
    with ProcessPoolExecutor(4) as pool:
        jobs = [
            pool.submit(violations, form, path, number, seed) for form, path in files
        ]
        done = [job.result() for job in jobs]
    found = [why for broken, _ in done for why in broken]
    print("\n".join(found[:200]))
    read = sum(count for _, count in done)
    print(f"{len(files)} files, {number} changes each: {read} still read")
    print(f"{len(found)} broke the law")
    return bool(found)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
