# SPDX-License-Identifier: MIT
"""Read an LCOV tracefile (#2123).

A record is the lines from ``SF:`` to ``end_of_record``. Its ``DA``, ``BRDA``,
``FN`` and ``FNDA`` lines name single lines, branches and functions; they are
the units. ``LF``/``LH``, ``BRF``/``BRH`` and ``FNF``/``FNH`` are the record's
own counts of them:

- with units, the counts must fit them, else the file contradicts itself;
- without units (bun writes ``FNF`` and ``FNH`` only) the counts are the figure,
  and files of several shards cannot be merged for that metric.

The same source file in two records is one file, as ``lcov`` itself reads it:
its units are merged. Counts cannot be merged, so a source file whose metric is
only counted may have one record that says so. A line of a record that stands
outside every record makes the file unreadable: its numbers would be lost.

A function is named by ``FN`` and ``FNDA``, or as lcov 2 writes it by ``FNL``
and ``FNA``. Several names that begin on one line are one function to lcov 2 and
to llvm-cov (the instances of a generic function, one name for each test
binary) and several functions to Istanbul. The record's own count says which:
functions are counted by line where that fits, else by name. Where both happen
in one record the count lies between the two and stands as the record gives it.

llvm-cov counts a line once for every function it lies in, so with a closure
inside a function its ``LF`` and ``LH`` are larger than the lines it names. The
lines named are the figure then.

LCOV has no statements. Lines it does not know (``TN``, ``VER``) are passed over.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..declare import MetricName
from .coverage_units import Held, Key, count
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
#: Source file and metric: what its one counting record says, or None when
#: records name the units.
Once = dict[tuple[str, MetricName], "tuple[int, int] | None"]


@dataclass
class _Record:
    """One source file's part of the tracefile."""

    source: str
    held: Held
    units: dict[MetricName, dict[Key, int]] = field(default_factory=dict)
    #: [hit, found] as the record says, for each metric it sums up.
    sums: dict[MetricName, list[int | None]] = field(default_factory=dict)
    #: Where each function begins: its line, or the index of its ``FNL`` line.
    begins: dict[str, int | str] = field(default_factory=dict)
    #: The line each ``FNL`` line gives, by its index.
    spots: dict[str, int] = field(default_factory=dict)
    size: int = 0

    def take(self, tag: str, rest: str) -> None:
        """Take one line of the record."""
        parts = rest.split(",")
        if tag in SUMS:
            metric, place = SUMS[tag]
            self.sums.setdefault(metric, [None, None])[place] = count(rest, tag)
        elif tag == "DA" and len(parts) >= 2:
            self._hit(LINES, (count(parts[0], tag),), count(parts[1], tag))
        elif tag == "BRDA" and len(parts) >= 4:
            taken = 0 if parts[-1].strip() == "-" else count(parts[-1], tag)
            key = (count(parts[0], tag), parts[1], ",".join(parts[2:-1]))
            self._hit(BRANCHES, key, taken)
        elif tag == "FN" and len(parts) >= 2:
            ended = len(parts) > 2 and parts[1].strip().isdigit()
            name = ",".join(parts[2 if ended else 1 :])
            self.begins[name] = count(parts[0], tag)
            self._hit(FUNCTIONS, (name,), 0)
        elif tag == "FNDA" and len(parts) >= 2:
            self._hit(FUNCTIONS, (",".join(parts[1:]),), count(parts[0], tag))
        elif tag == "FNL" and len(parts) >= 2:
            self.size += parts[0].strip() not in self.spots
            self.held.room(self.size)
            self.spots[parts[0].strip()] = count(parts[1], tag)
        elif tag == "FNA" and len(parts) >= 3:
            name = ",".join(parts[2:])
            self.begins[name] = parts[0].strip()
            self._hit(FUNCTIONS, (name,), count(parts[1], tag))
        elif tag in DATA:
            raise Unreadable(f"{tag}:{rest[:40]} has too few fields")

    def _hit(self, metric: MetricName, key: Key, hits: int) -> None:
        """Add the hits of one unit of this source file."""
        units = self.units.setdefault(metric, {})
        if key not in units:
            self.size += 1
            self.held.room(self.size)
        units[key] = units.get(key, 0) + hits

    def close(self, once: Once) -> None:
        """Check the record's counts against its units and hand both on.

        Args:
            once: What earlier records gave for each source file and metric. A
                source file whose metric is only counted counts once.
        """
        source = self.source[:80]
        self._functions()
        self._lines()
        for metric, (hit, found) in self.sums.items():
            if hit is None or found is None:
                raise Unreadable(f"{source}: half a count of {metric}")
            if hit > found:
                raise Unreadable(f"{source}: {hit} hit of {found} {metric}")
            units = self.units.get(metric)
            own = (sum(map(bool, (units or {}).values())), len(units or {}))
            if units is not None and (hit, found) != own:
                raise Unreadable(
                    f"{source}: the record counts {hit} of {found} {metric} and "
                    f"holds {own[0]} of {own[1]}"
                )
            if units is None and found:
                self._once(once, metric, (hit, found))
        for metric, units in self.units.items():
            self._once(once, metric, None)
            for key, hits in units.items():
                self.held.hit(metric, (self.source, *key), hits)

    def _functions(self) -> None:
        """Count the functions the way the record's own count does."""
        names = self.units.get(FUNCTIONS)
        if not names:
            return
        said = [count for count in self.sums.get(FUNCTIONS, []) if count is not None]
        lines: dict[Key, int] = {}
        for (name,), hits in names.items():
            begin = self.begins.get(name)
            line = self.spots.get(begin) if isinstance(begin, str) else begin
            if line is None or len(said) != 2:
                self.held.way(FUNCTIONS, self.source, "name")
                return
            lines[(line,)] = lines.get((line,), 0) + hits
        low, high = _tally(lines), _tally(names)
        if said == low:
            self.units[FUNCTIONS] = lines
            self.held.way(FUNCTIONS, self.source, "line")
        elif said != high and all(map(_between, low, said, high)):
            del self.units[FUNCTIONS]  # neither way fits: the count stands
        else:
            self.held.way(FUNCTIONS, self.source, "name")

    def _lines(self) -> None:
        """Let a line count once for every function it lies in, as llvm-cov does."""
        said, lines = self.sums.get(LINES), self.units.get(LINES)
        if lines is None or said is None or None in said or len(self.begins) < 2:
            return
        hit, found = _tally(lines)
        more = (said[0] or 0) - hit, (said[1] or 0) - found
        if 0 <= more[0] <= more[1] <= found * (len(self.begins) - 1):
            del self.sums[LINES]

    def _once(
        self, once: Once, metric: MetricName, counts: tuple[int, int] | None
    ) -> None:
        """Refuse a second record of a source file whose metric is only counted."""
        place = (self.source, metric)
        if place in once and (counts or once[place]):
            raise Unreadable(
                f"{self.source[:80]}: two records give its {metric}, and one of "
                "them only counts, so they cannot be merged"
            )
        once[place] = counts


def _between(low: int, value: int, high: int) -> bool:
    """Tell whether a count lies between two ways of counting."""
    return low <= value <= high


def _tally(units: dict[Key, int]) -> list[int]:
    """Return how many units ran and how many there are, as a record sums up."""
    return [sum(map(bool, units.values())), len(units)]


def read(raw: bytes) -> Held:
    """Read a tracefile.

    Args:
        raw: The content of the file.

    Returns:
        The lines, branches and functions it names.
    """
    held, record, records = Held(), None, 0
    once: Once = {}
    for number, line in enumerate(xml.decode_strict(raw).splitlines(), start=1):
        tag, _, rest = line.strip().partition(":")
        try:
            if tag == "SF":
                if record is not None:
                    raise Unreadable("a record starts inside another one")
                record, records = _Record(source=rest.strip(), held=held), records + 1
            elif record is None and (tag in DATA or tag in SUMS or tag == END):
                raise Unreadable(f"{tag} stands outside every record")
            elif tag == END and record is not None:
                record.close(once)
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
        counts = [pair for (_, name), pair in once.items() if name is metric and pair]
        if counts:
            own = held.count(metric)
            held.units.pop(metric, None)
            covered = sum(hit for hit, _ in counts) + (own.covered or 0)
            total = sum(found for _, found in counts) + (own.total or 0)
            held.say(metric, covered, total)
    return held
