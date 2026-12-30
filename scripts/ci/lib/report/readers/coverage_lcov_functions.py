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

llvm-cov also counts a line once for every function it lies in. Real files
show where that is: on the first and the last line of a closure, when the
function around it has code there too. ``LF`` and ``LH`` of a record with names
of rustc may be larger than the lines named by that much: two for every nested
function, and as lines that ran only where it ran.

The readers catch a file that is cut off, broken or contradicts itself. Whoever
changes such a count by hand so that the record still agrees with itself gets
what the record says.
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
#: A name of rustc for a closure or a function inside a function. Its older
#: names do not tell, so there every function may be one.
_NESTED = re.compile(r"_RI?N[Cv]I?N[Cv]")
#: A name that Istanbul or c8 made up, numbered anew in every file.
_MADE_UP = re.compile(r"\((?:anonymous_[0-9]+|empty-report)\)")
#: What tells the crates of two test binaries apart in a name of rustc.
_CRATE_HASH = re.compile(r"Cs[0-9A-Za-z]{1,16}_")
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
        """Note where a name begins; every time it is named is one function."""
        self.begins.setdefault(name, []).append(place)
        self.rust = self.rust or rust(name)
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

    def proven(self, way: str, named: dict[Key, int]) -> bool:
        """Tell whether another file means the same functions by the same names.

        Counted by line, a function is its line. Counted by name, it is its name
        and its line, unless the tool made the name up for this one file, as
        Istanbul's ``(anonymous_0)``.
        """
        made_up = any(
            line is None or _MADE_UP.fullmatch(name) for name, line, _ in named
        )
        return way == "line" or not made_up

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
        self, named: dict[Key, int], lines: dict[Key, int], said: list[int]
    ) -> tuple[int, int] | None:
        """Return how much larger than the lines named llvm-cov's counts may be.

        Real files show what llvm-cov counts twice: the first and the last line
        of a closure, where the function around it has code too. Lines inside
        the closure and a function written inside a function count once. So
        each nested function gives at most two more counts, on lines from the
        one it begins on, and they count as run only if it ran. A line lies in
        no more functions than have begun on it or above it.

        Args:
            named: The hits of every function, by name and line.
            lines: The hits of every line the record names.
            said: How many functions ran and how many there are, as the record
                sums them up.

        Returns:
            The most that ``LH`` and ``LF`` may exceed the lines named, or None
            when nothing proves llvm-cov or a function has no line.
        """
        if not self.rust or any(line is None for _, line, _ in named):
            return None
        order = sorted({line for _, line, _ in named})
        begun, ran = _nested(named)
        most_hit = most = 0
        for (line,), hits in lines.items():
            around = max(said[1] - (len(order) - bisect_right(order, line)), 1) - 1
            inner = bisect_right(begun, line)  # nested functions begun up to here
            most += min(around, inner)
            if hits:
                most_hit += max(min(around, said[0] - 1, ran[inner]), 0)
        return min(most_hit, 2 * ran[-1]), min(most, 2 * len(begun))


def _nested(named: dict[Key, int]) -> tuple[list[int], list[int]]:
    """Return the lines on which nested functions begin, and how many of them ran.

    Returns:
        The lines in order, and for each number of them how many of those ran.
    """
    inner: dict[str, tuple[int, int]] = {}
    for (name, line, _), hits in named.items():
        if not name.startswith("_R") or _NESTED.match(name):
            plain = _CRATE_HASH.sub("C", name)  # one name for two test binaries
            inner[plain] = (line, max(hits, inner.get(plain, (0, 0))[1]))
    spots, ran = sorted(inner.values()), [0]
    for _, hits in spots:
        ran.append(ran[-1] + bool(hits))
    return [line for line, _ in spots], ran


def _by_line(named: dict[Key, int]) -> dict[Key, int] | None:
    """Return the hits of every line a function begins on, if all have a line."""
    lines: dict[Key, int] = {}
    for (_, line, _), hits in named.items():
        if line is None:
            return None
        lines[(line,)] = min(lines.get((line,), 0) + hits, MAX_COUNT)
    return lines
