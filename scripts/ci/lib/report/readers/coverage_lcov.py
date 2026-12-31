# SPDX-License-Identifier: MIT
"""Read an LCOV tracefile (#2123).

A record is the lines from ``SF:`` to ``end_of_record``. Its ``DA``, ``BRDA``,
``FN`` and ``FNDA`` lines name single lines, branches and functions; they are
the units. ``LF``/``LH``, ``BRF``/``BRH`` and ``FNF``/``FNH`` are the record's
own counts of them:

- with units, the counts must fit them, else the file contradicts itself;
- without units (bun writes ``FNF`` and ``FNH`` only) the counts are the figure.

The same source file in two records is one file, as ``lcov`` itself reads it:
its units are merged. Counts cannot be merged, so a source file whose metric is
only counted may have one record that says so. A line of a record that stands
outside every record makes the file unreadable: its numbers would be lost.

A function is its name and its line; how records count them, and what
llvm-cov may count beyond the lines it names, is in ``coverage_lcov_functions``.
Where ``LF`` and ``LH`` are larger for that reason, they are the figure, as the
tool's own: the lines named cannot give it, so such a record only counts them.

The name of a source file is all that follows ``SF:`` up to the end of the
line: a space is part of a name. How often a line ran may be a very large
number; only whether it ran matters. LCOV has no statements. Lines it does not
know (``TN``, ``VER``) are passed over.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..declare import MAX_COUNT, MetricName
from .coverage_lcov_functions import Functions, tally
from .coverage_paths import shown
from .coverage_units import Held, Key, count, times
from .values import Unreadable, xml

LINES, BRANCHES, FUNCTIONS = (
    MetricName.LINES,
    MetricName.BRANCHES,
    MetricName.FUNCTIONS,
)
#: The record's own counts: found and hit, by metric.
SUMS = {
    "LF": (LINES, 1),
    "LH": (LINES, 0),
    "BRF": (BRANCHES, 1),
    "BRH": (BRANCHES, 0),
    "FNF": (FUNCTIONS, 1),
    "FNH": (FUNCTIONS, 0),
}


DATA, END = ("DA", "BRDA", "FN", "FNDA", "FNL", "FNA"), "end_of_record"
#: coverage.py names a branch in words, as "jump to line 7".
_WORDS = re.compile(r"[A-Za-z]{2}")
#: Source file and metric: what its one counting record says, or None when
#: records name the units.
Once = dict[tuple[str, MetricName], "tuple[int, int] | None"]
#: How the functions of each source file are counted: by line or by name.
Ways = dict[str, str]


@dataclass
class _Record:
    """One source file's part of the tracefile."""

    source: str
    held: Held
    units: dict[MetricName, dict[Key, int]] = field(default_factory=dict)
    #: [hit, found] as the record says, for each metric it sums up.
    sums: dict[MetricName, list[int | None]] = field(default_factory=dict)
    functions: Functions = field(default_factory=Functions)
    #: Whether a branch has a number for a name; coverage.py writes words.
    numbered: bool = False
    size: int = 0

    def take(self, tag: str, rest: str) -> None:
        """Take one line of the record."""
        parts = rest.split(",")
        if tag in SUMS:
            metric, place = SUMS[tag]
            given, number = self.sums.setdefault(metric, [None, None]), count(rest, tag)
            if given[place] not in (None, number):
                raise Unreadable(f"{tag} is there twice, with two numbers")
            given[place] = number
        elif tag == "DA" and len(parts) >= 2:
            self._hit(LINES, (count(parts[0], tag),), times(parts[1], tag))
        elif tag == "BRDA" and len(parts) >= 4:
            taken = 0 if parts[-1].strip() == "-" else times(parts[-1], tag)
            self.numbered = self.numbered or not _WORDS.search(",".join(parts[2:-1]))
            key = (count(parts[0], tag), parts[1], ",".join(parts[2:-1]))
            self._hit(BRANCHES, key, taken)
        elif tag in ("FN", "FNDA", "FNL", "FNA"):
            self._function(tag, parts, rest)
        elif tag in DATA:
            raise Unreadable(f"{tag}:{rest[:40]} has too few fields")

    def _function(self, tag: str, parts: list[str], rest: str) -> None:
        """Take a line that names a function, its place or its hits."""
        if len(parts) < (3 if tag == "FNA" else 2):
            raise Unreadable(f"{tag}:{rest[:40]} has too few fields")
        if tag == "FN":
            ended = len(parts) > 2 and parts[1].strip().isdigit()
            name = ",".join(parts[2 if ended else 1 :])
            self._room(self.functions.begin(name, count(parts[0], tag)))
        elif tag == "FNDA":
            self._room(self.functions.hit(",".join(parts[1:]), times(parts[0], tag)))
        elif tag == "FNL":
            self._room(parts[0].strip() not in self.functions.spots)
            self.functions.spots[parts[0].strip()] = count(parts[1], tag)
        else:
            name = ",".join(parts[2:])
            self._room(self.functions.begin(name, parts[0].strip()))
            self.functions.hit(name, times(parts[1], tag))

    def _room(self, more: bool) -> None:
        """Count what the record holds, so that a file cannot take all memory."""
        self.size += more
        self.held.room(self.size)

    def _hit(self, metric: MetricName, key: Key, ran: int) -> None:
        """Add the hits of one unit of this source file."""
        units = self.units.setdefault(metric, {})
        self._room(key not in units)
        units[key] = min(units.get(key, 0) + ran, MAX_COUNT)

    def close(self, once: Once, ways: Ways) -> None:
        """Check the record's counts against its units and hand both on.

        Args:
            once: What earlier records gave for each source file and metric. A
                source file whose metric is only counted counts once.
            ways: How earlier records count the functions of each source file.
        """
        source = shown(self.source)
        self._functions(ways)
        for metric, (hit, found) in self.sums.items():
            if hit is None or found is None:
                raise Unreadable(f"{source}: half a count of {metric}")
            if hit > found:
                raise Unreadable(f"{source}: {hit} hit of {found} {metric}")
            units = self.units.get(metric)
            own = (sum(map(bool, (units or {}).values())), len(units or {}))
            credited = metric is BRANCHES and not self.numbered
            if credited and hit - own[0] == found - own[1] > 0:
                # coverage.py counts a branch that cannot be taken as taken and
                # names none for it: its count stands.
                units = self.units.pop(metric, None) and None
            if units is not None and (hit, found) != own:
                raise Unreadable(
                    f"{source}: the record counts {hit} of {found} {metric} and "
                    f"holds {own[0]} of {own[1]}"
                )
            if units is None and found:
                self._once(once, metric, (hit, found))
        for metric, units in self.units.items():
            self._once(once, metric, None)
            for key, ran in units.items():
                self.held.hit(metric, (self.source, *key), ran)

    def _functions(self, ways: Ways) -> None:
        """Count the functions as the record does, and its lines as llvm-cov may."""
        named = self.functions.named()
        said = [part for part in self.sums.get(FUNCTIONS, []) if part is not None]
        if named:
            way, units = self.functions.counted(named, said if len(said) == 2 else None)
            if units is not None and ways.setdefault(self.source, way) != way:
                raise Unreadable(
                    f"{shown(self.source)}: its functions are named by "
                    f"{ways[self.source]} here and by {way} there, so they cannot "
                    "be counted together"
                )
            if units is not None:
                self.units[FUNCTIONS] = units
        counts, lines = self.sums.get(LINES), self.units.get(LINES)
        if len(said) != 2 or lines is None or counts is None or None in counts:
            return
        most = self.functions.beyond(named, lines, said)
        more = [
            (given or 0) - own for given, own in zip(counts, tally(lines), strict=True)
        ]
        allowed = most and 0 <= more[0] <= most[0] and more[0] <= more[1] <= most[1]
        if allowed and any(more):
            del self.units[LINES]  # llvm-cov's own count is the figure

    def _once(
        self, once: Once, metric: MetricName, counts: tuple[int, int] | None
    ) -> None:
        """Refuse a second record of a source file whose metric is only counted."""
        place = (self.source, metric)
        if place in once and (counts or once[place]):
            raise Unreadable(
                f"{shown(self.source)}: two records give its {metric}, and one of "
                "them only counts, so they cannot be merged"
            )
        once[place] = counts


def read(raw: bytes) -> Held:
    """Read a tracefile.

    Args:
        raw: The content of the file.

    Returns:
        The lines, branches and functions it names.
    """
    held, record, records = Held(), None, 0
    known: tuple[Once, Ways] = ({}, {})
    for number, line in enumerate(xml.decode_strict(raw).split("\n"), start=1):
        tag, _, rest = line.strip().partition(":")
        try:
            if tag == "SF":
                if record is not None:
                    raise Unreadable("a record starts inside another one")
                record = _Record(line.removesuffix("\r").partition(":")[2], held)
                records += 1
            elif record is None and (tag in DATA or tag in SUMS or tag == END):
                raise Unreadable(f"{tag} stands outside every record")
            elif tag == END and record is not None:
                record.close(*known)
                record = None
            elif record is not None:
                record.take(tag, rest)
        except Unreadable as error:
            raise Unreadable(f"line {number}: {error}") from None
    if record is not None:
        raise Unreadable("the file is cut off: its last record has no end_of_record")
    if not records:
        raise Unreadable("no record of a source file (SF:)")
    for metric in (LINES, BRANCHES, FUNCTIONS):
        counts = [
            pair for (_, name), pair in known[0].items() if name is metric and pair
        ]
        if counts:
            own = held.count(metric)
            held.units.pop(metric, None)
            covered = sum(hit for hit, _ in counts) + (own.covered or 0)
            total = sum(found for _, found in counts) + (own.total or 0)
            held.say(metric, covered, total)
    return held
