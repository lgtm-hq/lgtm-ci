# SPDX-License-Identifier: MIT
"""Count an LCOV tracefile without the readers (#2123).

Units are counted by source file, and the counts of each record are compared
with them. Three tools count in their own way, and each is let through only as
far as its way of counting goes:

- **lcov 2 and llvm-cov** count the names that begin on one line as one
  function, **Istanbul** as several: ``FNF`` and ``FNH`` are one of the two.
- **llvm-cov** counts functions by line and column. Only its records, or one with
  a name of rustc, may count between the two: at least one function for a line, at
  most its names, the ones that ran and the others apart.
- **llvm-cov** sums lines and branches over functions, so its records may give more
  or fewer than they name. Its records are known by the order of their lines.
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
from report_coverage_scan_generated import own_counts

SUMS = {"lines": ("LH", "LF"), "branches": ("BRH", "BRF"), "functions": ("FNH", "FNF")}
COUNTS = tuple(tag for tags in SUMS.values() for tag in tags)
UNITS = ("DA", "BRDA", "FN", "FNDA", "FNL", "FNA")
_CRATE = re.compile(r"C(?:s[0-9A-Za-z]{1,16}_)?[0-9]{1,3}[A-Za-z_]")
_HASH = re.compile(r"17h[0-9a-f]{16}E$")
#: The record of llvm-cov, line by line, without any blanks.
_ORDER = re.compile(
    r"SF:.*?(FN:[0-9].*?)*(FNDA:[0-9].*?)*FNF:\d+FNH:\d+(DA:[\d,]+)*"
    r"(BRDA:[\d,-]+)*(BRF:\d+BRH:\d+)?LF:\d+LH:\d+"
)

#: The tags of the sums at the end of a record of coverlet, which has no title.
_COVERLET = re.compile(r"SF ((FN|FNDA|DA|BRDA) )*LF LH BRF BRH FNF FNH ")


@dataclass
class Record:
    """What one record of a tracefile holds."""

    #: Everything from the record before to its end.
    text: str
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

    @property
    def source(self) -> str:
        """Return the name of the source file: all up to the end of its line."""
        found = re.search(r"^\s*SF:(.*?)\r?$", self.text, re.MULTILINE)
        return found[1] if found else ""

    def llvm(self) -> bool:
        """Tell whether the lines have the order that only llvm-cov writes."""
        return _ORDER.fullmatch("".join(self.text.split())) is not None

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
    return (record.rust() or record.llvm()) and said != high and inside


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


def _summed(record: Record, metric: str, said: Pair) -> bool:
    """Tell whether llvm-cov can count these lines or branches over its functions.

    This is no second copy of the reader's bound: it only says what no record can
    exceed. A function has a line, one that ran has one that ran, and none has more
    lines than there are from the first to the last. The numbers of the real files are
    in the tests of the readers.
    """
    named = record.lines if metric == "lines" else record.branches
    if not record.llvm() or tuple(said) == tuple(tally(named)):
        return False
    if metric == "branches":
        return not said[0] or tally(named)[0] > 0
    begun = [line for _, line, _ in record.named()]
    if None in begun:
        return False
    span = max(named) - min([*named, *begun]) + 1
    ran, functions = record.sums["FNH"], record.sums["FNF"]
    known = not said[0] or tally(named)[0] > 0
    most = functions * span
    lines = ran <= said[0] <= ran * span and functions <= said[1] <= most
    return bool(known and lines)


def _half(record: Record, metric: str) -> bool:
    """Tell whether only one of the two counts of a metric is there.

    tarpaulin's number of the functions it names is no half a count.
    """
    hit, found = (record.sums.get(tag) for tag in SUMS[metric])
    names = metric == "functions" and found == len(record.named())
    return (hit is None) != (found is None) and not names


def _tags(text: str) -> str:
    """Return the tags of a record in their order, without lines nobody knows."""
    known = re.compile(rf"\s*(TN|SF|{'|'.join((*UNITS, *COUNTS))}):")
    found = (known.match(row) for row in text.split("\n"))
    return "".join(f"{tag[1]} " for tag in found if tag)


def _by_record(record: Record) -> dict[str, Pair]:
    """Return the sums of a record that coverlet adds to those of the others.

    coverlet ends a record with its six sums in an order of its own. It counts branches
    of methods without lines, and a method as run when any line of it ran.
    """
    if not _COVERLET.fullmatch(_tags(record.text)):
        return {}
    said = {name: pair(record.sums[h], record.sums[f]) for name, (h, f) in SUMS.items()}
    lines, ways = tally(record.lines), tally(record.branches)
    names = tally(record.named())
    exact = tuple(said["lines"]) == tuple(lines) and said["functions"][1] == names[1]
    missed = said["branches"][1] - said["branches"][0]
    more = said["branches"][0] >= ways[0] and missed >= ways[1] - ways[0]
    return said if exact and more and said["functions"][0] >= names[0] else {}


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
        if _half(record, metric):
            raise Wrong("half a count")
        said = (
            pair(record.sums[hit], record.sums[found]) if hit in record.sums else None
        )
        if named and said and metric == "branches" and _credited(record, said):
            named = {}  # coverage.py's count of a branch it does not name stands
        elif metric != "functions" and named and said and _summed(record, metric, said):
            named = {}  # llvm-cov's own count stands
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


def _add(
    source: str, own: dict[str, Pair], counts: dict[tuple[str, str], Pair | None]
) -> None:
    """Add the sums of one record to what the file counts."""
    for metric, said in own.items():
        before = counts.get((source, metric), (0, 0))
        if before is None:
            raise Wrong("a source file is counted twice")
        if said[1]:
            counts[(source, metric)] = (before[0] + said[0], before[1] + said[1])


def _of_generated(record: Record, metrics: set[str]) -> dict[str, Pair]:
    """Take the sums out of a record that ReportGenerator adds up."""
    own = {}
    for metric in metrics:
        hit, found = SUMS[metric]
        own[metric] = pair(record.sums.pop(hit), record.sums.pop(found))
    if "lines" in own:
        same(own["lines"], tally(record.lines))
        record.lines = {}
    if "functions" in own:
        if own["functions"][1] != len(record.named()):
            raise Wrong("another number of functions than are named")
        record.begins, record.hits = {}, {}
    return own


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
    bodies = re.split(r"^\s*end_of_record\s*$", text, flags=re.MULTILINE)
    sources, made = 0, own_counts(text)
    for line in text.split("\n"):
        tag, _, rest = line.strip().partition(":")
        if tag == "SF" and record is None:
            record, sources = Record(bodies[sources]), sources + 1
        elif tag == "SF" or (record is None and tag in (*UNITS, "end_of_record")):
            raise Wrong(f"{tag} in the wrong place")
        elif record is None and tag in COUNTS:
            raise Wrong(f"{tag} outside a record")
        elif record is not None and tag == "end_of_record":
            own = _by_record(record)
            if own:
                _add(record.source, own, counts)
            else:
                _add(record.source, _of_generated(record, made[sources - 1]), counts)
                _close(record, units, counts, ways)
            record = None
        elif record is not None:
            record.take(tag, rest)
    if not sources:
        return None
    if record is not None:
        raise Wrong("cut off")
    return Said({metric: _figure(metric, units, counts) for metric in units})
