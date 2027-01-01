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

A function is its name and its line; how records count them is in
``coverage_lcov_functions``. llvm-cov makes its counts in another way than its
units, see ``coverage_llvm``. Where they differ for that reason, its counts are the
figure, as the tool's own: the units cannot give it, so such a record only counts them.

The name of a source file is all that follows ``SF:`` up to the end of the
line: a space is part of a name. How often a line ran may be a very large
number; only whether it ran matters. LCOV has no statements. Lines it does not
know (``TN``, ``VER``) are passed over.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from ..declare import MAX_COUNT, MetricName
from .coverage_assemblies import added_up, sums_fit
from .coverage_generated_lcov import generated
from .coverage_lcov_functions import Functions, tally
from .coverage_llvm import branches_fit, ends, lines_fit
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

    def close(self, once: Once, ways: Ways, *, llvm: bool) -> None:
        """Check the record's counts against its units and hand both on.

        Args:
            once: What earlier records gave for each source file and metric. A
                source file whose metric is only counted counts once.
            ways: How earlier records count the functions of each source file.
            llvm: Whether llvm-cov wrote the record.
        """
        source = shown(self.source)
        self.functions.llvm = self.functions.llvm or llvm
        self._functions(ways)
        if llvm:
            self._as_llvm()
        for metric, (hit, found) in self.sums.items():
            if hit is None or found is None:
                raise Unreadable(f"{source}: half a count of {metric}")
            if hit > found:
                raise Unreadable(f"{source}: {hit} hit of {found} {metric}")
            units = self.units.get(metric)
            own = (sum(map(bool, (units or {}).values())), len(units or {}))
            if metric is BRANCHES and self._unnamed(hit - own[0], found - own[1]):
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

    def add_up(self, once: Once, *, again: bool) -> None:
        """Add the record's sums to those of the file, as coverlet does.

        Args:
            once: What earlier records gave for each source file and metric.
            again: Whether the file has more records of this source file. Without one,
                its lines stay as they are listed, so that shards can be joined.
        """
        named = self.functions.named()
        said = {
            metric: [given or 0 for given in pair] for metric, pair in self.sums.items()
        }
        lines, branches = self.units.get(LINES, {}), self.units.get(BRANCHES, {})
        if not sums_fit(
            (said[LINES], lines),
            (said[BRANCHES], branches),
            (said[FUNCTIONS], named),
        ):
            return  # the checks of every other record say what is wrong
        self._stand(once, LINES if again else None, BRANCHES, FUNCTIONS)

    def add_generated(self, once: Once, *, lines: bool, functions: bool) -> None:
        """Add the sums that ``coverage_generated_lcov.py`` lets stand, if they fit.

        Args:
            once: What earlier records gave for each source file and metric.
            lines: Whether two assemblies have the source file, and so its lines.
            functions: Whether the functions that ran are not those with hits.
        """
        units = self.units.get(LINES, {})
        if [*map(bool, units.values())].count(True) == self.sums[LINES][0] and (
            len(units) == self.sums[LINES][1]
            and len(self.functions.named()) == self.sums[FUNCTIONS][1]
        ):
            self._stand(
                once, LINES if lines else None, FUNCTIONS if functions else None
            )

    def _stand(self, once: Once, *metrics: MetricName | None) -> None:
        """Let the sums of these metrics stand, added to those of earlier records."""
        for metric in filter(None, metrics):
            hit, found = (given or 0 for given in self.sums.pop(metric))
            place = (self.source, metric)
            if place in once and once[place] is None:
                self._once(once, metric, (hit, found))  # refuses it
            before = once.get(place) or (0, 0)
            if found:
                once[place] = (before[0] + hit, before[1] + found)
            self.units.pop(metric, None)
            if metric is FUNCTIONS:
                self.functions = Functions()

    def _unnamed(self, taken: int, more: int) -> bool:
        """Tell whether the tool counts branches that it names nowhere.

        coverage.py counts a branch that cannot be taken as taken.

        Args:
            taken: How many more were taken than are named as taken.
            more: How many more there are than are named.
        """
        return not self.numbered and taken == more > 0

    def _functions(self, ways: Ways) -> None:
        """Count the functions as the record does."""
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
        if self.sums.get(FUNCTIONS) == [None, len(named)] and self.functions.paired():
            # tarpaulin says how many functions it names, and never how many ran.
            del self.sums[FUNCTIONS]

    def _as_llvm(self) -> None:
        """Let the counts of llvm-cov stand where its units differ, as they may."""
        said = {
            metric: (hit, found)
            for metric, (hit, found) in self.sums.items()
            if hit is not None and found is not None and hit <= found
        }
        begins = self.functions.places()
        for metric in (LINES, BRANCHES):
            units = self.units.get(metric)
            if not units or metric not in said or list(said[metric]) == tally(units):
                continue
            if metric is BRANCHES:
                fits = branches_fit(said[metric][0], units)
            else:
                known = FUNCTIONS in said and begins is not None
                fits = known and lines_fit(
                    said[metric], said[FUNCTIONS], units, begins or []
                )
            if fits:
                del self.units[metric]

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


def _dotnet(rows: list[str]) -> Callable[[_Record, int, Once], None]:
    """Return what adds up the records of .NET tools, from the lines of a file."""
    coverlet, made = added_up(rows), generated(rows)
    names = Counter(row.strip() for row in rows)

    def add(record: _Record, number: int, once: Once) -> None:
        """Add the sums of the record that ends at this line, if it is one of theirs."""
        if number in coverlet:
            record.add_up(once, again=names[f"SF:{record.source}"] > 1)
        elif number in made:
            lines, functions = made[number]
            record.add_generated(once, lines=lines, functions=functions)

    return add


def read(raw: bytes) -> Held:
    """Read a tracefile.

    Args:
        raw: The content of the file.

    Returns:
        The lines, branches and functions it names.
    """
    held, record, records = Held(), None, 0
    known: tuple[Once, Ways] = ({}, {})
    rows = xml.decode_strict(raw).split("\n")
    llvm, dotnet = ends(rows), _dotnet(rows)
    for number, line in enumerate(rows, start=1):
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
                dotnet(record, number, known[0])
                record.close(*known, llvm=number in llvm)
                record = None
            elif record is not None:
                record.take(tag, rest)
        except Unreadable as error:
            raise Unreadable(f"line {number}: {error}") from None
    if record is not None:
        raise Unreadable("the file is cut off: its last record has no end_of_record")
    if not records:
        raise Unreadable("no record of a source file (SF:)")
    _say(held, known[0])
    return held


def _say(held: Held, once: Once) -> None:
    """Add what records only count to the units that others name."""
    for metric in (LINES, BRANCHES, FUNCTIONS):
        counts = [pair for (_, name), pair in once.items() if name is metric and pair]
        if counts:
            own = held.count(metric)
            held.units.pop(metric, None)
            covered = sum(hit for hit, _ in counts) + (own.covered or 0)
            total = sum(found for _, found in counts) + (own.total or 0)
            held.say(metric, covered, total)
