# SPDX-License-Identifier: MIT
"""Read the cover profile of ``go test -coverprofile`` (#2123).

After ``mode:`` one line is one block of code: where it is, how many statements
it holds and how often it ran. Statements are all a profile measures; Go has no
lines, branches or functions here. A block that is named again, as it is when
several packages test one, is the same statements, covered when any run of it
counts. A block is one unit that weighs as many statements as it holds, so a
profile never grows while it is read.
"""

from __future__ import annotations

import re

from ..declare import MetricName
from .coverage_units import Held
from .values import Unreadable, xml

_MODE = re.compile(r"mode: (set|count|atomic)")
_BLOCK = re.compile(
    r"(.+):([0-9]{1,9}\.[0-9]{1,9},[0-9]{1,9}\.[0-9]{1,9}) ([0-9]{1,9}) ([0-9]{1,18})"
)


def read(raw: bytes) -> Held:
    """Read a cover profile.

    Args:
        raw: The content of the file.

    Returns:
        The statements of every block.
    """
    held, mode = Held(), ""
    for number, line in enumerate(xml.decode_strict(raw).splitlines(), start=1):
        line = line.strip()
        if not mode and line:
            mode = line
            if not _MODE.fullmatch(mode):
                break
        elif line and line != mode:  # profiles may be written one after the other
            block = _BLOCK.fullmatch(line)
            if block is None:
                raise Unreadable(f"line {number} is no block of a cover profile")
            place, size, runs = block.group(1, 2), *map(int, block.group(3, 4))
            try:
                held.hit(MetricName.STATEMENTS, place, runs, size)
            except Unreadable as error:
                raise Unreadable(f"line {number}: {error}") from None
    if not _MODE.fullmatch(mode):
        raise Unreadable("a cover profile starts with mode: set, count or atomic")
    return held
