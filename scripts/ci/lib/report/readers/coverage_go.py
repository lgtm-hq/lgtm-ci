# SPDX-License-Identifier: MIT
"""Read the cover profile of ``go test -coverprofile`` (#2123).

After ``mode:`` one line is one block of code: where it is, how many statements
it holds and how often it ran. Statements are all a profile measures; Go has no
lines, branches or functions here. A block that is named again, as it is when
several packages test one, is the same statements, covered when any run of it
counts.
"""

from __future__ import annotations

import re

from ..declare import MetricName
from .coverage_units import Held
from .values import Unreadable, xml

_MODE = re.compile(r"mode: (set|count|atomic)")
_BLOCK = re.compile(
    r"(.+):([0-9]{1,9}\.[0-9]{1,9},[0-9]{1,9}\.[0-9]{1,9}) ([0-9]{1,5}) ([0-9]{1,18})"
)


def read(raw: bytes) -> Held:
    """Read a cover profile.

    Args:
        raw: The content of the file.

    Returns:
        The statements of every block.
    """
    held = Held()
    sizes: dict[tuple[str, str], int] = {}
    lines = [line for line in xml.decode_strict(raw).splitlines() if line.strip()]
    if not lines or not _MODE.fullmatch(lines[0].strip()):
        raise Unreadable("a cover profile starts with mode: set, count or atomic")
    for number, line in enumerate(lines[1:], start=2):
        if line.strip() == lines[0].strip():
            continue  # profiles written one after the other
        block = _BLOCK.fullmatch(line.strip())
        if block is None:
            raise Unreadable(f"line {number} is no block of a cover profile")
        place = (block.group(1), block.group(2))
        statements = int(block.group(3))
        if sizes.setdefault(place, statements) != statements:
            raise Unreadable(f"line {number} gives a block another size than before")
        for index in range(statements):
            held.hit(MetricName.STATEMENTS, (*place, index), int(block.group(4)))
    return held
