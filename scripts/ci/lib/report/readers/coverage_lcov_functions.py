# SPDX-License-Identifier: MIT
"""The functions of one LCOV record, and what its counts may say (#2123).

A function is its name and the line it begins on. ``FN`` gives both and
``FNDA`` the hits of a name; lcov 2 writes ``FNL`` and ``FNA`` instead. A name
that begins on several lines is several functions, and its hit counts belong to
them in the order of the file.

Tools count functions in two ways, and the record's ``FNF`` and ``FNH`` say
which:

- **by line**: the names that begin on one line are one function, run when one
  of them ran. llvm-cov and lcov 2 count so: a generic function has a name for
  each type, and each test binary names every function again.
- **by name**: Istanbul counts two functions that begin on one line as two.

llvm-cov counts by line and column, and LCOV has no column. So a record with
names of rustc may count between the two ways, and only so: on each line at
least one function and at most its names, the ones that ran and the others
apart. Such a count stands, because the names cannot give it.

llvm-cov also counts a line once for every function it lies in. A function
begins on its line and no line says where it ends, so a line may lie in each
function that begins on it or above it, and in no other. ``LF`` and ``LH`` of a
record with names of rustc may be larger than the lines named by that much.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field

from ..declare import MAX_COUNT
from .coverage_units import Key
from .values import Unreadable

_SYMBOL = re.compile(r"[0-9A-Za-z_.$]{6,512}")
#: The crate at the root of every name in rustc's own mangling (v0).
_CRATE = re.compile(r"C(?:s[0-9A-Za-z]{1,16}_)?[0-9]{1,3}[A-Za-z_]")
#: The hash that ends a name in rustc's older mangling.
_HASH = re.compile(r"17h[0-9a-f]{16}E$")


def rust(name: str) -> bool:
    """Tell whether a name is one of rustc: only llvm-cov writes them to LCOV."""
    if not _SYMBOL.fullmatch(name):
        return False
    if name.startswith("_R"):
        return _CRATE.search(name) is not None
    return name.startswith("_ZN") and _HASH.search(name) is not None


def tally(units: dict[Key, int]) -> list[int]:
    """Return how many units ran and how many there are, as a record sums up."""
    return [sum(map(bool, units.values())), len(units)]


@dataclass
class Functions:
    """What one record says about its functions."""

    #: Where each name begins, in the order of the file: a line, or as text the
    #: index of the ``FNL`` line that gives it.
    begins: dict[str, list[int | str]] = field(default_factory=dict)
    #: The hit counts of each name, in the order of the file.
    ran: dict[str, list[int]] = field(default_factory=dict)
    #: The line each ``FNL`` line gives, by its index.
    spots: dict[str, int] = field(default_factory=dict)
    #: Whether a name proves that llvm-cov wrote the record.
    rust: bool = False

    def begin(self, name: str, place: int | str) -> bool:
        """Note where a name begins, and tell whether that is a new place."""
        places = self.begins.setdefault(name, [])
        self.rust = self.rust or rust(name)
        if isinstance(place, int) and place in places:
            return False
        places.append(place)
        return True

    def hit(self, name: str, hits: int) -> bool:
        """Note a hit count of a name, and tell whether it has no place yet."""
        ran = self.ran.setdefault(name, [])
        ran.append(hits)
        return len(ran) > len(self.begins.get(name, ()))

    def named(self) -> dict[Key, int]:
        """Return the hits of every function, by its name and its line."""
        found: dict[Key, int] = {}
        for name in {**self.begins, **self.ran}:
            places = [
                self.spots.get(at) if isinstance(at, str) else at
                for at in self.begins.get(name, ())
            ] or [None]
            several = len(set(places)) > 1
            for place in places:
                found.setdefault((name, place), 0)
            for index, hits in enumerate(self.ran.get(name, ())):
                if several and index >= len(places):
                    raise Unreadable(
                        f"{name[:40]} begins on {len(set(places))} lines and has "
                        "more hit counts than that"
                    )
                key = (name, places[index if several else 0])
                found[key] = min(found[key] + hits, MAX_COUNT)
        return found

    def counted(
        self, named: dict[Key, int], said: list[int] | None
    ) -> tuple[str, dict[Key, int] | None]:
        """Count the functions the way the record's own count does.

        Args:
            named: The hits of every function, by name and line.
            said: Hit and found functions as the record sums them up, if it does.

        Returns:
            The way, and the functions counted so: by ``line``, by ``name``, or
            as a ``count`` that stands without functions.
        """
        lines = _by_line(named)
        if said is None or lines is None:
            return "name", named
        low, high = tally(lines), tally(named)
        if said == low:
            return "line", lines
        between = (
            low[0] <= said[0] <= high[0]
            and low[1] - low[0] <= said[1] - said[0] <= high[1] - high[0]
        )
        if said != high and self.rust and between:
            return "count", None
        return "name", named

    def beyond(
        self, named: dict[Key, int], lines: dict[Key, int], groups: int
    ) -> tuple[int, int] | None:
        """Return how much larger than the lines named llvm-cov's counts may be.

        Args:
            named: The hits of every function, by name and line.
            lines: The hits of every line the record names.
            groups: How many functions the record says it has.

        Returns:
            The most that ``LH`` and ``LF`` may exceed the lines named, or None
            when nothing proves llvm-cov or a function has no line.
        """
        begun = [line for _, line in named]
        if not self.rust or None in begun:
            return None
        starts = sorted(set(begun))
        most_hit = most = 0
        for (line,), hits in lines.items():
            later = len(starts) - bisect_right(starts, line)
            room = max(groups - later, 1) - 1
            most, most_hit = most + room, most_hit + (room if hits else 0)
        return most_hit, most


def _by_line(named: dict[Key, int]) -> dict[Key, int] | None:
    """Return the hits of every line a function begins on, if all have a line."""
    lines: dict[Key, int] = {}
    for (_, line), hits in named.items():
        if line is None:
            return None
        lines[(line,)] = min(lines.get((line,), 0) + hits, MAX_COUNT)
    return lines
