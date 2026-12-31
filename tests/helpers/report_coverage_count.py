# SPDX-License-Identifier: MIT
"""The small parts of the counter of coverage files (#2123).

``report_coverage_scan.py`` counts a coverage file without the readers. What
every format needs for that is here: a count, a figure, and the ways to say
that two of them differ.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Any

MAX = 999_999_999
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


def times(value: Any) -> int:
    """Return how often something ran: as large as 64 bits can count."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,20}", value.strip()):
        raise Wrong(f"{value!r} is no number of hits")
    return int(value)


def integer(value: Any) -> bool:
    """Tell whether a JSON value is a whole number; true and false are none."""
    return isinstance(value, int) and not isinstance(value, bool)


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


def tally(units: Units) -> Pair:
    """Count units: covered are those that ran."""
    return sum(1 for hits in units.values() if hits), len(units)


def near(digits: str, figure: Pair) -> bool:
    """Tell whether a percentage is its counts, cut or rounded where it ends."""
    try:
        percent = Fraction(Decimal(digits))
    except (InvalidOperation, ValueError, OverflowError):
        return False
    unit = Fraction(1, 10 ** min(len(digits.partition(".")[2]), 9))
    exact = Fraction(100 * figure[0], figure[1])
    return 0 <= percent <= 100 and abs(exact - percent) < unit


def fits(percent: Any, figure: Pair | None) -> None:
    """Say that a percentage of a JSON report is no number or not its counts."""
    if isinstance(percent, (bool, list, dict)):
        raise Wrong(f"{percent!r} is no percentage")
    if not isinstance(percent, (int, float)) or not figure or not figure[1]:
        return
    if not near(format(Decimal(repr(percent)), "f"), figure):
        raise Wrong(f"{percent}% for {figure}")
