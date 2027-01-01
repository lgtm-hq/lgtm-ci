# SPDX-License-Identifier: MIT
"""The functions of one LCOV record, and how its counts name them (#2123).

A function is its name and the line it begins on. ``FN`` gives both and
``FNDA`` the hits of a name; lcov 2 writes ``FNL`` and ``FNA`` instead. A name
that begins on several lines is several functions, and its hit counts belong to
them in the order of the file.

Neither a name nor a line says which function of another file is the same, so
functions are counted in one file and never joined across files. Tools count
them in two ways, and the record's ``FNF`` and ``FNH`` say which:

- **by line**: the names that begin on one line are one function, run when one
  of them ran. llvm-cov and lcov 2 count so: a generic function has a name for
  each type, and each test binary names every function again.
- **by name**: Istanbul counts two functions that begin on one line as two.

llvm-cov counts by line and column, and LCOV has no column. So a record of
llvm-cov may count between the two ways, and only so: on each line at
least one function and at most its names, the ones that ran and the others
apart. Such a count stands, because the names cannot give it.

The readers catch a file that is cut off, broken or contradicts itself. Whoever
changes such a count by hand so that the record still agrees with itself gets
what the record says.
"""

from __future__ import annotations

import re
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
    #: Whether llvm-cov wrote the record: a name of rustc proves it.
    llvm: bool = False

    def begin(self, name: str, place: int | str) -> bool:
        """Note where a name begins; every time it is named is one function."""
        self.begins.setdefault(name, []).append(place)
        self.llvm = self.llvm or rust(name)
        return True

    def hit(self, name: str, hits: int) -> bool:
        """Note a hit count of a name, and tell whether it has no place yet."""
        ran = self.ran.setdefault(name, [])
        ran.append(hits)
        return len(ran) > len(self.begins.get(name, ()))

    def named(self) -> dict[Key, int]:
        """Return the hits of every function: its name, its line and which it is.

        Istanbul's own merge names two functions alike on one line, so a name
        that begins several times is as many functions, in the order of the file.
        """
        found: dict[Key, int] = {}
        for name in {**self.begins, **self.ran}:
            places = [
                self.spots.get(at) if isinstance(at, str) else at
                for at in self.begins.get(name, ())
            ] or [None]
            for index, place in enumerate(places):
                found[(name, place, index)] = 0
            for index, hits in enumerate(self.ran.get(name, ())):
                if index >= len(places) > 1:
                    raise Unreadable(
                        f"{name[:40]} begins {len(places)} times and has more hit "
                        "counts than that"
                    )
                key = (name, places[min(index, len(places) - 1)], index)
                key = key if len(places) > 1 else (name, places[0], 0)
                found[key] = min(found[key] + hits, MAX_COUNT)
        return found

    def paired(self) -> bool:
        """Tell whether every name has as many places as hit counts."""
        begun = {name: len(places) for name, places in self.begins.items()}
        return begun == {name: len(hits) for name, hits in self.ran.items()}

    def places(self) -> list[tuple[int, int]] | None:
        """Return the line and the hits of every name; None when one has no line."""
        places = [(line, hits) for (_, line, _), hits in self.named().items()]
        known = [(line, hits) for line, hits in places if isinstance(line, int)]
        return known if len(known) == len(places) else None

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
        if said != high and self.llvm and between:
            return "count", None
        return "name", named


def _by_line(named: dict[Key, int]) -> dict[Key, int] | None:
    """Return the hits of every line a function begins on, if all have a line."""
    lines: dict[Key, int] = {}
    for (_, line, _), hits in named.items():
        if line is None:
            return None
        lines[(line,)] = min(lines.get((line,), 0) + hits, MAX_COUNT)
    return lines
