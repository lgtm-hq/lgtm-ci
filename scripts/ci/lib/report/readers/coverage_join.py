# SPDX-License-Identifier: MIT
"""From the coverage files of shards to the coverage of one run (#2123).

One file keeps the figures of its tool. Several files are the shards of one run
and are joined unit by unit: the same line in two files is one line, covered
when either file covered it. Totals are never added, because they overlap.

What is joined depends on the format alone, never on what one file seems to
prove (the table in docs/contract/results-v2-readers.md):

- LCOV and Cobertura: lines. A branch or a function there is a counter that the
  tool made up for one file.
- JSON of coverage.py, Istanbul and c8, and Go's profile: whatever their maps
  identify. A metric is left out where a file only counts it, where a file does
  not measure it, and where two files map one source file differently.
- Every other format joins nothing.

What is left out has no figure, and one sentence says so. Where nothing is left
to join, the files are refused together.

A source file is the same in two files when a worker wrote the same place for
it (``coverage_paths``). A file that a tool lists although no test loaded it
gives way to the same file from a shard that did load it, as in the tool's own
merge, and is gone before anything else is looked at.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from .. import figures
from ..declare import CoverageState, MetricName
from ..measured import ALWAYS, Coverage, Metric, Metrics, Tool
from . import coverage_paths
from .coverage_units import Held, Key, words
from .values import Unreadable

OWN_DATA = "Merge the tool's own data and hand in one report."
_MERGED = (
    "Hand in one report that the tool merged itself: c8 report on the raw V8 "
    "files of all shards, nyc merge for Istanbul"
)
#: What to hand in instead, where the tool is one of a few that are known.
ADVICE = {
    "lcov": (
        f"{_MERGED}, coverage combine for coverage.py. For Rust, merge the raw "
        "profiles with cargo llvm-cov and export once. For .NET, let coverlet "
        "merge (MergeWith), or give all its reports to ReportGenerator at once."
    ),
    "istanbul": f"{_MERGED}.",
}
#: Formats whose files join their lines and nothing else.
BY_LINES = ("lcov", "cobertura")
#: Formats whose files say by a map of their own which unit is which.
BY_MAPS = ("coverage.py", "istanbul", "go-cover")
WHY = "nothing in the files says which of {} is the same in two files"


def _source(key: Key) -> str:
    """Return the source file a unit is in: the first part of what names it."""
    return str(key[0]) if key else ""


def _sources(part: Held) -> set[str]:
    """Return the source files whose units a file names."""
    return {_source(key) for units in part.units.values() for key in units}


def _key(source: str) -> str:
    """Return what tells a source file from every other: its place or its path."""
    place = coverage_paths.place(source)
    return source if place is None else place


def _listed(names: set[MetricName]) -> str:
    """Return metrics in words, in the order of every report."""
    combined = {MetricName.LINES_AND_BRANCHES: "the combined figure"}
    known = [combined.get(name, words(name)) for name in MetricName if name in names]
    return " and ".join(filter(None, (", ".join(known[:-1]), known[-1])))


def _loaded(parts: Sequence[Held]) -> list[Held]:
    """Return the files without what a tool only listed and another file loaded.

    Such a source file leaves with all it has: its units, its maps, and what
    its made-up units said about the code. A metric of which nothing else is
    left in the file is one the file has none of.
    """
    loaded = {
        _key(source)
        for part in parts
        for source in _sources(part) - part.named.standing_in
    }
    found = []
    for part in parts:
        gone = {name for name in part.named.standing_in if _key(name) in loaded}
        units = {
            name: {key: hits for key, hits in held.items() if _source(key) not in gone}
            for name, held in part.units.items()
        }
        emptied = {name for name in units if part.units[name] and not units[name]}
        maps = {
            key: digest for key, digest in part.named.maps.items() if key[0] not in gone
        }
        named = replace(part.named, maps=maps, standing_in=set())
        found.append(replace(part, units=units, none=part.none | emptied, named=named))
    return found


def _left_out(parts: Sequence[Held], form: str) -> tuple[set[MetricName], bool]:
    """Return the metrics the files hold and cannot join, and whether that is all.

    Args:
        parts: What each file holds.
        form: The format of the files.

    Returns:
        The metrics that are left out, and whether no metric is left to join.
    """
    # A file that looked for a metric and found none holds it too: what another
    # file did not measure is then left out, and not something no tool reports.
    held = {
        name
        for part in parts
        for name in MetricName
        if part.units.get(name)
        or figures.measured(part.said.get(name))
        or name in part.none
    }
    lost: set[MetricName] = set()
    if form in BY_LINES:
        lost = held - {MetricName.LINES}
    elif form not in BY_MAPS:
        lost = set(held)
    maps: dict[tuple[str, MetricName], str] = {}
    for part in parts:
        if part.measures is not None:
            lost |= held - {*part.measures}  # this file does not measure it
        lost |= {name for name in part.said if name not in part.units}  # only counts
        for (source, name), digest in part.named.maps.items():
            if maps.setdefault((_key(source), name), digest) != digest:
                lost.add(name)  # two files map one source file differently
    full = [part.none for part in parts if part.size or part.said]
    none = set.intersection(*full or [set()])  # none in every file is none
    lost = (lost & held) - none
    return lost, bool(lost) and held <= lost | none


def _tool(parts: Sequence[Held]) -> tuple[Tool | None, str]:
    """Return the tool of all files, and a sentence when its versions differ."""
    tools = {part.tool for part in parts if part.tool}
    names = {tool.name for tool in tools}
    if len(tools) < 2 or len(names) > 1:
        return (next(iter(tools)) if len(tools) == 1 else None), ""
    name = next(iter(names))
    versions = " and ".join(sorted(tool.version or "unknown" for tool in tools))
    return Tool(name=name), f"The files are of {name} {versions}."


def _outside(parts: Sequence[Held]) -> int:
    """Return how many source files outside the workspace not every file names.

    Only the same text in every file says that such a file is the same. A file
    that names no source file at all can count none twice.
    """
    names = [{_key(source) for source in _sources(part)} for part in parts]
    names = [named for named in names if named] or [set()]
    apart = set.union(*names) - set.intersection(*names)
    return sum(coverage_paths.place(name) is None for name in apart)


def _units(parts: Sequence[Held], lost: set[MetricName]) -> Held:
    """Return the units of every metric that is joined, by the place of their file."""
    merged = Held()
    for part in parts:
        for name in {*part.units} - lost:
            for key, hits in part.units[name].items():
                place = (_key(_source(key)), *key[1:])
                merged.hit(name, place, hits, part.weights.get(key, 1))
    full = [part.none for part in parts if part.size or part.said]
    merged.none = set.intersection(*full or [set()]) - lost - {*merged.units}
    return merged


def joined(parts: Sequence[Held], form: str) -> tuple[Held, set[MetricName], str]:
    """Join the files of shards unit by unit.

    Args:
        parts: What each file holds.
        form: The format of the files.

    Returns:
        What all files hold together, the metrics that are left out, and what
        the report says about the join.
    """
    start = f"{len(parts)} {form} files cannot be merged: "
    apart = next((part.named.apart for part in parts if part.named.apart), "")
    if apart:
        raise Unreadable(f"{start}{apart}", OWN_DATA)
    # A file that was only listed still says that its shard knows the file.
    odd = _outside(parts)
    if odd:
        raise Unreadable(
            f"{start}{figures.number(odd, 'source file')} outside the "
            "workspace, not named by every file, could count twice",
            "Measure only files of the workspace, or merge the tool's own data "
            "and hand in one report.",
        )
    parts = _loaded(parts)
    lost, nothing = _left_out(parts, form)
    advice = ADVICE.get(form, OWN_DATA)
    if nothing:
        raise Unreadable(start + WHY.format(f"their {_listed(lost)}"), advice)
    merged = _units(parts, lost)
    merged.tool, versions = _tool(parts)
    left = (
        f"{_listed(lost).capitalize()} of {len(parts)} {form} files "
        f"{'is' if lost == {MetricName.LINES_AND_BRANCHES} else 'are'} left out "
        f"and not judged: {WHY.format('them')}. {advice}"
        if lost
        else ""
    )
    return merged, lost, " ".join(filter(None, (left, versions)))


def coverage(parts: Sequence[Held], form: str) -> Coverage:
    """Return the coverage part of a record from the files of one run.

    Args:
        parts: What each file holds: one file, or one per shard.
        form: The format of the files.

    Returns:
        The figures, or that there was nothing to measure.
    """
    held, lost, said = parts[0], set[MetricName](), ""
    if len(parts) > 1:
        held, lost, said = joined(parts, form)
    found = {
        name: held.said.get(name) or held.count(name)
        for name in MetricName
        if name in held.said or name in held.units
    }
    measured = {
        name.value: metric for name, metric in found.items() if figures.measured(metric)
    }
    none = {name.value: Metric(covered=0, total=0) for name in held.none - {*ALWAYS}}
    if not measured:
        state = CoverageState.NOTHING_TO_MEASURE
        return Coverage(state=state, format=form, tool=held.tool)
    return Coverage(
        state=CoverageState.MEASURED,
        reason=said or None,
        format=form,
        tool=held.tool,
        metrics=Metrics(**{**none, **measured}),
        left_out=tuple(name for name in MetricName if name in lost),
    )
