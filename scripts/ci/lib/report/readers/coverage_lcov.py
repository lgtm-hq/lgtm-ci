# SPDX-License-Identifier: MIT
"""Read an LCOV tracefile (#2123).

A record is the lines from ``SF:`` to ``end_of_record``. Its ``DA``, ``BRDA``,
``FN`` and ``FNDA`` lines name single lines, branches and functions; they are
the units. ``LF``/``LH``, ``BRF``/``BRH`` and ``FNF``/``FNH`` are the record's
own counts of them:

- with units, the counts must fit them, else the file contradicts itself;
- without units (bun writes ``FNF`` and ``FNH`` only) the counts are the figure,
  and files of several shards cannot be merged for that metric.

The same source file in two records is one file, as ``lcov`` itself reads it.
LCOV has no statements. Lines it does not know (``TN``, ``VER``, ``FNL``) are
passed over.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..declare import MetricName
from .coverage_units import Held, Key, count, counted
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


@dataclass
class _Record:
    """One source file's part of the tracefile."""

    source: str
    units: dict[MetricName, dict[Key, int]] = field(default_factory=dict)
    #: [hit, found] as the record says, for each metric it sums up.
    sums: dict[MetricName, list[int | None]] = field(default_factory=dict)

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
            count(parts[0], tag)
            ended = len(parts) > 2 and parts[1].strip().isdigit()
            self._hit(FUNCTIONS, (",".join(parts[2 if ended else 1 :]),), 0)
        elif tag == "FNDA" and len(parts) >= 2:
            self._hit(FUNCTIONS, (",".join(parts[1:]),), count(parts[0], tag))
        elif tag in ("DA", "BRDA", "FN", "FNDA"):
            raise Unreadable(f"{tag}:{rest[:40]} has too few fields")

    def _hit(self, metric: MetricName, key: Key, hits: int) -> None:
        """Add the hits of one unit of this source file."""
        units = self.units.setdefault(metric, {})
        units[key] = units.get(key, 0) + hits

    def close(self, held: Held, loose: dict[MetricName, list[int]]) -> None:
        """Check the record's counts against its units and hand both on."""
        for metric, (hit, found) in self.sums.items():
            units = self.units.get(metric)
            if hit is None or found is None:
                raise Unreadable(f"{self.source[:80]}: half a count of {metric}")
            if units is None:
                loose[metric][0] += hit
                loose[metric][1] += found
            elif (hit, found) != ((own := counted(units)).covered, own.total):
                raise Unreadable(
                    f"{self.source[:80]}: the record counts {hit} of {found} "
                    f"{metric} and holds {own.covered} of {own.total}"
                )
        for metric, units in self.units.items():
            for key, hits in units.items():
                held.hit(metric, (self.source, *key), hits)


def read(raw: bytes) -> Held:
    """Read a tracefile.

    Args:
        raw: The content of the file.

    Returns:
        The lines, branches and functions it names.
    """
    held, record, records = Held(), None, 0
    loose = {metric: [0, 0] for metric in (LINES, BRANCHES, FUNCTIONS)}
    for number, line in enumerate(xml.decode_strict(raw).splitlines(), start=1):
        tag, _, rest = line.strip().partition(":")
        try:
            if tag == "SF":
                if record is not None:
                    raise Unreadable("a record starts inside another one")
                record, records = _Record(source=rest.strip()), records + 1
            elif tag == "end_of_record" and record is not None:
                record.close(held, loose)
                record = None
            elif record is not None:
                record.take(tag, rest)
        except Unreadable as error:
            raise Unreadable(f"line {number}: {error}") from None
    if record is not None:
        raise Unreadable("the file is cut off: its last record has no end_of_record")
    if not records:
        raise Unreadable("no record of a source file (SF:)")
    for metric, (hit, found) in loose.items():
        if found:
            own = counted(held.units.pop(metric, {}))
            held.total(metric, hit + (own.covered or 0), found + (own.total or 0))
    return held
