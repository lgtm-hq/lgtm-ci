# SPDX-License-Identifier: MIT
"""Count an LCOV tracefile without the readers (#2123).

Units are counted by source file, and the counts of each record are compared
with them. Three tools count in their own way, and each is let through only as
far as its way of counting goes:

- **lcov 2 and llvm-cov** count the names that begin on one line as one
  function, **Istanbul** as several: ``FNF`` and ``FNH`` are one of the two.
- **llvm-cov** counts functions by line and column. Only a record with a name
  of rustc may count between the two: at least one function for a line, at most
  its names, the ones that ran and the others apart.
- **llvm-cov** counts a line once for every function it lies in. Only a record
  with a name of rustc may give more lines than it names, and no more than the
  functions that begin on or above each line allow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from report_coverage_count import (
    Pair,
    Said,
    Units,
    Wrong,
    added,
    pair,
    same,
    tally,
    times,
    whole,
)

SUMS = {"lines": ("LH", "LF"), "branches": ("BRH", "BRF"), "functions": ("FNH", "FNF")}
COUNTS = tuple(tag for tags in SUMS.values() for tag in tags)
UNITS = ("DA", "BRDA", "FN", "FNDA", "FNL", "FNA")
_CRATE = re.compile(r"C(?:s[0-9A-Za-z]{1,16}_)?[0-9]{1,3}[A-Za-z_]")
_HASH = re.compile(r"17h[0-9a-f]{16}E$")


@dataclass
class Record:
    """What one record of a tracefile holds."""

    source: str
    sums: dict[str, int] = field(default_factory=dict)
    lines: Units = field(default_factory=dict)
    branches: Units = field(default_factory=dict)
    #: The places each name begins and its hit counts, in the order of the file.
    begins: dict[str, list[Any]] = field(default_factory=dict)
    hits: dict[str, list[int]] = field(default_factory=dict)
    spots: dict[str, int] = field(default_factory=dict)

    def take(self, tag: str, rest: str) -> None:
        """Take one line of the record."""
        parts = rest.split(",")
        if tag in COUNTS:
            self.sums[tag] = whole(rest)
        if tag not in UNITS:
            return
        if len(parts) < {"BRDA": 4, "FNA": 3}.get(tag, 2):
            raise Wrong(f"a short {tag}")
        if tag == "DA":
            self.lines[whole(parts[0])] = self.lines.get(whole(parts[0]), 0) + times(
                parts[1]
            )
        elif tag == "BRDA":
            taken = 0 if parts[-1].strip() == "-" else times(parts[-1])
            key = (whole(parts[0]), parts[1], ",".join(parts[2:-1]))
            self.branches[key] = self.branches.get(key, 0) + taken
        elif tag == "FNL":
            self.spots[parts[0].strip()] = whole(parts[1])
        elif tag == "FNDA":
            self.hits.setdefault(",".join(parts[1:]), []).append(times(parts[0]))
        elif tag == "FNA":
            self.begins.setdefault(",".join(parts[2:]), []).append(parts[0].strip())
            self.hits.setdefault(",".join(parts[2:]), []).append(times(parts[1]))
        else:
            ended = len(parts) > 2 and parts[1].strip().isdigit()
            places = self.begins.setdefault(",".join(parts[2 if ended else 1 :]), [])
            places.append(whole(parts[0]))

    def in_words(self) -> bool:
        """Tell whether every branch is named in words, as coverage.py names them."""
        return all(re.search("[A-Za-z]{2}", key[2]) for key in self.branches)

    def rust(self) -> bool:
        """Tell whether a name that begins here is one of rustc."""
        for name in self.begins:
            plain = re.fullmatch(r"[0-9A-Za-z_.$]{6,512}", name) is not None
            new = name.startswith("_R") and _CRATE.search(name) is not None
            old = name.startswith("_ZN") and _HASH.search(name) is not None
            if plain and (new or old):
                return True
        return False

    def named(self) -> Units:
        """Return the hits of every function: a function is a name and a line."""
        found: Units = {}
        for name in [*self.begins, *(n for n in self.hits if n not in self.begins)]:
            places = [
                self.spots.get(at) if isinstance(at, str) else at
                for at in self.begins.get(name, [])
            ] or [None]
            apart = len(places) > 1
            for index, place in enumerate(places):
                found[(name, place, index)] = 0
            for index, hits in enumerate(self.hits.get(name, [])):
                if apart and index >= len(places):
                    raise Wrong("more hit counts than places of a name")
                at = index if apart else 0
                found[(name, places[at], at)] += hits
        return found


def _between(record: Record, said: Pair, low: Pair, high: Pair) -> bool:
    """Tell whether llvm-cov may count so, between lines and names."""
    missed = (low[1] - low[0], said[1] - said[0], high[1] - high[0])
    inside = low[0] <= said[0] <= high[0] and missed[0] <= missed[1] <= missed[2]
    return record.rust() and said != high and inside


def _functions(record: Record) -> tuple[str, Units]:
    """Return how the record counts its functions, and the functions so counted."""
    named, sums = record.named(), record.sums
    lines: Units = {}
    for (_, line, _), hits in named.items():
        lines[line] = lines.get(line, 0) + hits
    if not named or None in lines or "FNF" not in sums or "FNH" not in sums:
        return "name", named
    said = (sums["FNH"], sums["FNF"])
    if said == tally(lines):
        return "line", lines
    if _between(record, said, tally(lines), tally(named)):
        return "count", {}
    return "name", named


def _twice(record: Record, said: Pair) -> bool:
    """Tell whether llvm-cov can count these lines, each once for a function.

    This is no second copy of the reader's bound: it only says what no record
    can exceed. A line lies in no more functions than there are, and counts as
    run for no more functions than ran. The numbers of the real file are in the
    tests of the readers.
    """
    begun = [line for _, line, _ in record.named()]
    sums = record.sums
    if not record.rust() or None in begun or "FNF" not in sums or "FNH" not in sums:
        return False
    ran, lines = tally(record.lines)
    more_hit, more = said[0] - ran, said[1] - lines
    most_hit = ran * max(min(sums["FNF"], sums["FNH"]) - 1, 0)
    return bool(0 <= more_hit <= most_hit and more_hit <= more <= lines * sums["FNF"])


def _beyond(record: Record, said: Pair) -> bool:
    """Tell whether llvm-cov counts more lines than the record names."""
    return tuple(said) != tuple(tally(record.lines)) and _twice(record, said)


def _credited(record: Record, said: Pair) -> bool:
    """Tell whether coverage.py counts more branches taken than it names.

    With "pragma: no branch" a branch that cannot be taken counts as taken and
    is named nowhere: as many more are covered as there are more.
    """
    ran, named = tally(record.branches)
    return record.in_words() and said[0] - ran == said[1] - named > 0


def _close(
    record: Record,
    units: dict[str, Units],
    counts: dict[tuple[str, str], Pair | None],
    ways: dict[str, str],
) -> None:
    """Check one record's own counts and add its units."""
    way, functions = _functions(record)
    if functions and ways.setdefault(record.source, way) != way:
        raise Wrong("functions by line and by name")
    held = {"lines": record.lines, "branches": record.branches, "functions": functions}
    for metric, (hit, found) in SUMS.items():
        named, place = held[metric], (record.source, metric)
        if (hit in record.sums) != (found in record.sums):
            raise Wrong("half a count")
        said = (
            pair(record.sums[hit], record.sums[found]) if hit in record.sums else None
        )
        if named and said and metric == "branches" and _credited(record, said):
            named = {}  # coverage.py's count of a branch it does not name stands
        elif named and metric == "lines" and said and _beyond(record, said):
            named = {}  # llvm-cov's count of lines it names once stands
        elif named:
            same(said, tally(named))
            said = None
        elif not (said and said[1]):
            continue
        if place in counts and (said or counts[place]):
            raise Wrong("a source file is counted twice")
        counts[place] = said
        for key, hits in named.items():
            key = (record.source, key)
            units[metric][key] = units[metric].get(key, 0) + hits


def _figure(
    metric: str, units: dict[str, Units], counts: dict[tuple[str, str], Pair | None]
) -> Pair:
    """Return what all records name of a metric, and what some only count."""
    only = [found for (_, name), found in counts.items() if name == metric and found]
    return added([tally(units[metric]), *only])


def lcov(text: str) -> Said | None:
    """Count an LCOV tracefile: units by source file, counts once for each."""
    units: dict[str, Units] = {metric: {} for metric in SUMS}
    counts: dict[tuple[str, str], Pair | None] = {}
    ways: dict[str, str] = {}
    record: Record | None = None
    sources = 0
    for line in text.split("\n"):
        tag, _, rest = line.strip().partition(":")
        if tag == "SF" and record is None:
            # A name is all that follows up to the end of its line, spaces too.
            name = line.removesuffix("\r").partition(":")[2]
            record, sources = Record(name), sources + 1
        elif tag == "SF" or (record is None and tag in (*UNITS, "end_of_record")):
            raise Wrong(f"{tag} in the wrong place")
        elif record is None and tag in COUNTS:
            raise Wrong(f"{tag} outside a record")
        elif record is not None and tag == "end_of_record":
            _close(record, units, counts, ways)
            record = None
        elif record is not None:
            record.take(tag, rest)
    if not sources:
        return None
    if record is not None:
        raise Wrong("cut off")
    return Said({metric: _figure(metric, units, counts) for metric in units})
