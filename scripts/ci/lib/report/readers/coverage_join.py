# SPDX-License-Identifier: MIT
"""From the coverage files of shards to the coverage of one run (#2123).

One file keeps the figures of its tool. Several files are the shards of one run
and are joined unit by unit: the same line in two files is one line, covered
when either file covered it. Totals are never added, because they overlap.

A unit is the same in two files only when both mean the same source file
(``coverage_paths``) and the same thing in it. A line has its number. A branch
or a function often has no more than a counter that the tool made up for that
one file, and a format may give a metric as a total only. Such a metric is not
joined and not judged: the lines are, and one sentence says what to hand in
instead. Where not even the lines can be joined, the files are refused together.

A file that a tool lists although no test loaded it gives way to the same file
from a shard that did load it, as the tool's own merge does.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from .. import figures
from ..declare import CoverageState, MetricName
from ..measured import ALWAYS, Coverage, Metric, Metrics
from . import coverage_paths
from .coverage_units import Held, words
from .values import Unreadable

LINES, BOTH = MetricName.LINES, MetricName.LINES_AND_BRANCHES
OWN_DATA = "Merge the tool's own data and hand in one report."
#: What to hand in instead, where a format has no data of its own to merge.
ADVICE = {
    "lcov": (
        "Hand in the tool's own format instead: coverage-final.json of Istanbul "
        "and c8, the JSON report of coverage.py, or one report that the tool "
        "merged itself."
    ),
    "istanbul": "Hand in coverage-final.json or lcov.info, which can be merged.",
}
#: Formats whose lines are joined when another metric cannot be. JaCoCo is none
#: of them: its report does not say which module a package is in.
BY_LINES = ("lcov", "cobertura", "coverage.py")


@dataclass
class _Places:
    """Where the source files of all shards are, below the workspace."""

    workspaces: list[str]
    found: dict[str, str] = field(default_factory=dict)
    #: Paths that lead out of the workspace: only their own text names them.
    outside: set[str] = field(default_factory=set)

    def of(self, source: str) -> str:
        """Return the place of a source file, or its path when it has none."""
        if source not in self.found:
            place = coverage_paths.place(source, self.workspaces)
            self.found[source] = source if place is None else place
            if place is None:
                self.outside.add(source)
        return self.found[source]


def joined(
    parts: Sequence[Held], form: str, root: str | Sequence[str] | None = None
) -> Held:
    """Join the files of shards unit by unit; one file stays as it is.

    Args:
        parts: What each file holds.
        form: The format of the files.
        root: The workspace of the job, in every form its runner names it.

    Returns:
        What all files hold together.
    """
    if len(parts) == 1:
        return parts[0]
    start = f"{len(parts)} {form} files cannot be merged: "
    lost = _unjoined(parts, form)
    merged = Held(
        measures=parts[0].measures,
        tool=parts[0].tool if len({part.tool for part in parts}) == 1 else None,
        none=set.intersection(*(part.none for part in parts)) - lost,
    )
    places = _Places([root] if isinstance(root, str) else list(root or ()))
    loaded = {
        places.of(source)
        for part in parts
        for source in part.named.numbered
        if source not in part.named.standing_in
    }
    outside = [_taken(merged, part, places, (lost, loaded)) for part in parts]
    for part in parts:
        _same_names(merged, part, places, (start, loaded))
    odd = set.union(*outside) - set.intersection(*outside)
    if odd:
        raise Unreadable(
            f"{start}{figures.number(len(odd), 'source file')} outside the "
            "workspace, not named by every file, could count twice",
            "Hand in the workspace of the job, so that paths can be compared.",
        )
    if lost:
        names = [words(name) for name in MetricName if name in lost - {BOTH}]
        listed = " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))
        merged.named.unjoined = (
            f"{listed.capitalize()} cannot be joined across {len(parts)} {form} "
            "files and are not judged: the files do not say which of them is the "
            f"same in both. {ADVICE.get(form, OWN_DATA)}"
        )
    return merged


def _unjoined(parts: Sequence[Held], form: str) -> set[MetricName]:
    """Return the metrics that these files cannot join; refuse what none can.

    Args:
        parts: What each file holds.
        form: The format of the files.

    Returns:
        The metrics that are left out, because a file only counts them or does
        not prove which of its units is which.
    """
    start = f"{len(parts)} {form} files cannot be merged: "
    lone = {
        name
        for part in parts
        for name, metric in part.said.items()
        if figures.measured(metric) and name not in part.units
    }
    if lone and (LINES in lone or form not in BY_LINES):
        names = ", ".join(words(name) for name in MetricName if name in lone)
        raise Unreadable(
            f"{start}they give {names} only as totals, and the totals of shards "
            "overlap",
            ADVICE.get(form, OWN_DATA),
        )
    apart = next((part.named.apart for part in parts if part.named.apart), "")
    if apart:
        raise Unreadable(f"{start}{apart}", OWN_DATA)
    kinds = {part.measures for part in parts}
    if len(kinds) > 1:
        told = sorted(", ".join(map(words, kind or ())) or "nothing" for kind in kinds)
        raise Unreadable(
            f"{start}they do not measure the same. One measures "
            f"{', another '.join(told)}"
        )
    return lone.union(*(part.named.unproven for part in parts))


def _taken(
    merged: Held,
    part: Held,
    places: _Places,
    left: tuple[set[MetricName], set[str]],
) -> set[str]:
    """Add the units of one shard, each at the place of its source file.

    Args:
        merged: What the shards hold together so far.
        part: What this shard holds.
        places: Where source files are.
        left: The metrics that are not joined, and the source files that a
            shard loaded: a file that was only listed gives way to those.

    Returns:
        The paths of this shard that lead out of the workspace.
    """
    lost, loaded = left
    outside = set()
    for name, units in part.units.items():
        if name in lost:
            continue
        for key, hits in units.items():
            source = str(key[0]) if key else ""
            where = places.of(source)
            if source in part.named.standing_in and where in loaded:
                continue
            if source in places.outside:
                outside.add(source)
            merged.hit(name, (where, *key[1:]), hits, part.weights.get(key, 1))
    return outside


def _same_names(
    merged: Held, part: Held, places: _Places, known: tuple[str, set[str]]
) -> None:
    """Refuse shards that name the units of one source file in two ways.

    LCOV counts functions by line or by name. Istanbul numbers statements,
    functions and branches as it instruments a file: two shards that did not
    instrument it alike give one number to two things, and adding them covers
    what never ran.
    """
    start, loaded = known
    for (metric, source), way in part.named.ways.items():
        try:
            merged.way(metric, places.of(source), way)
        except Unreadable as error:
            raise Unreadable(f"{start}{error}") from None
    for source, digest in part.named.numbered.items():
        name = places.of(source)
        if source in part.named.standing_in and name in loaded:
            continue
        if merged.named.numbered.setdefault(name, digest) != digest:
            shown = "a file outside the workspace" if source in places.outside else name
            raise Unreadable(
                f"{start}{shown[:200]}: the files number its statements, functions "
                "and branches differently, so their counts do not add up",
                "Instrument every shard alike, or merge them with Istanbul's own "
                "tools and hand in one report.",
            )


def coverage(
    parts: Sequence[Held], form: str, root: str | Sequence[str] | None = None
) -> Coverage:
    """Return the coverage part of a record from the files of one run.

    Args:
        parts: What each file holds: one file, or one per shard.
        form: The format of the files.
        root: The workspace of the job, by which the paths of shards are compared.

    Returns:
        The figures, or that there was nothing to measure.
    """
    held = joined(parts, form, root)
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
        reason=held.named.unjoined or None,
        format=form,
        tool=held.tool,
        metrics=Metrics(**{**none, **measured}),
    )
