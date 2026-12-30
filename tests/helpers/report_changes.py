# SPDX-License-Identifier: MIT
"""What the two damage generators share (#2123).

``report_damage.py`` damages result files of tests and ``report_coverage_damage.py``
coverage files. Both change lists, XML elements and JSON objects in the same
small ways and run over every real file in the same way; those parts are here.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any
from xml.etree import ElementTree


def objects(value: Any) -> Iterator[dict[str, Any]]:
    """Give every object in a JSON value."""
    waiting = [value]
    while waiting:
        item = waiting.pop()
        if isinstance(item, dict):
            yield item
            waiting += item.values()
        elif isinstance(item, list):
            waiting += item


def shuffled(items: list[Any], dice: random.Random) -> str:
    """Delete, double or swap one item of a list, and say which."""
    if not items:
        return "nothing"
    index, what = dice.randrange(len(items)), dice.choice(["del", "double", "swap"])
    other = dice.randrange(len(items))
    if what == "del":
        del items[index]
    elif what == "double":
        items.insert(other, items[index])
    else:
        items[index], items[other] = items[other], items[index]
    return f"{what} {index} {other}"


def renamed(node: ElementTree.Element, tags: list[str], dice: random.Random) -> str:
    """Give an XML element another name, and say which."""
    node.tag = dice.choice(tags)
    return f"tag {node.tag}"


def grown(node: ElementTree.Element, tags: list[str], dice: random.Random) -> str:
    """Put a new empty element into an XML element, and say which."""
    added = ElementTree.SubElement(node, dice.choice(tags))
    return f"{added.tag} in {node.tag}"


def on_every_file(
    violations: Callable[..., Any],
    files: Iterable[tuple[str, Path]],
    arguments: list[str],
) -> tuple[int, list[Any]]:
    """Damage every real file as often as asked, four files at a time.

    Args:
        violations: Damages one file: called with its format, its path, the
            number of changes and the seed.
        files: Every real file with its format.
        arguments: The number of changes for each file, and a seed if any.

    Returns:
        The number of changes for each file, and what each file gave.
    """
    number, seed = int(arguments[0]), int(arguments[1]) if arguments[1:] else 0
    with ProcessPoolExecutor(4) as pool:
        jobs = [
            pool.submit(violations, form, path, number, seed) for form, path in files
        ]
        return number, [job.result() for job in jobs]
