# SPDX-License-Identifier: MIT
"""Read Istanbul's two JSON reports, as Jest, Vitest and nyc write them (#2123).

``coverage-summary.json`` holds figures: covered, total and Istanbul's own
percentage for lines, branches, functions and statements under ``total``. They
are kept as written, and summaries of several shards cannot be merged.

``coverage-final.json`` holds every statement, function and branch of each file
with its hits, so it can be counted and merged. A line is Istanbul's own notion
there, as its ``getLineCoverage`` has it: a line on which a statement starts,
covered when one of these statements ran.

The hits are numbered, and only the maps of the same file say what a number
stands for. Shards are joined number by number, so a metric is joined only
where its map of a source file is the same in every shard.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any

from ..declare import MetricName
from .coverage_paths import shown
from .coverage_units import Held, digits, whole
from .values import Unreadable, may, need

LINES, BRANCHES, FUNCTIONS, STATEMENTS = FOUR = (
    MetricName.LINES,
    MetricName.BRANCHES,
    MetricName.FUNCTIONS,
    MetricName.STATEMENTS,
)
#: The hits of a full report, and the map that names the same things.
MAPS = {"s": "statementMap", "f": "fnMap", "b": "branchMap"}
#: The hits each metric is counted from: a line is where a statement starts.
MAPPED = {LINES: "s", STATEMENTS: "s", FUNCTIONS: "f", BRANCHES: "b"}


def is_summary(data: dict[str, Any]) -> bool:
    """Tell whether a JSON object is a summary: it has figures under ``total``."""
    total = data.get("total")
    return isinstance(total, dict) and isinstance(total.get("lines"), dict)


def is_final(data: dict[str, Any]) -> bool:
    """Tell whether a JSON object holds the hits of at least one file."""
    entries = list(data.values())
    return bool(entries) and all(
        isinstance(entry, dict) and "statementMap" in entry for entry in entries
    )


def summary(data: dict[str, Any]) -> Held:
    """Return the figures of a summary, exactly as Istanbul wrote them.

    ``total`` is the sum of the files beside it, and is compared with them.
    """
    held, total = Held(), need(data, "total", dict)
    files = [(shown(path), entry) for path, entry in data.items() if path != "total"]
    for metric in FOUR:
        covered = whole_of = 0
        for path, entry in files:
            if not isinstance(entry, dict):
                raise Unreadable(f"{path} is not an object")
            part = _figure(entry, metric, path) or (0, 0, None)
            covered, whole_of = covered + part[0], whole_of + part[1]
        figure = _figure(total, metric, "total")
        if figure:
            held.say(metric, *figure, "total")
        elif whole_of:
            raise Unreadable(f"the files have {metric}, and the total has none")
        if figure and files:
            held.say(metric, covered, whole_of, None, "the sum of the files")
    return held


def _figure(
    item: dict[str, Any], metric: MetricName, where: str
) -> tuple[int, int, str | None] | None:
    """Return covered, total and percentage of one metric, or None without it."""
    figure = may(item, metric.value, dict)
    if figure is None:
        return None
    name = f"{metric} of {where}"
    covered = whole(figure.get("covered"), f"covered of {name}")
    total = whole(figure.get("total"), f"total of {name}")
    percent = figure.get("pct")
    if percent == "Unknown" and not total:  # Istanbul's word for 0 of 0
        percent = None
    elif percent is not None:
        percent = need(figure, "pct", Decimal)
    found = (covered, total, digits(percent, f"pct of {name}"))
    Held().say(metric, *found, where)  # the percentage must fit also in a file
    return found


def final(data: dict[str, Any]) -> Held:
    """Return every statement, function, branch and line of the files.

    A file names each statement, function and branch twice: in a map with its
    place, and with its hits. Both must name the same ones.
    """
    held = Held()
    for path, entry in data.items():
        if not isinstance(entry, dict):
            raise Unreadable(f"{shown(path)} is not an object")
        maps = {hit: need(entry, mapped, dict) for hit, mapped in MAPS.items()}
        hits = {hit: need(entry, hit, dict) for hit in MAPS}
        for hit, mapped in MAPS.items():
            if maps[hit].keys() != hits[hit].keys():
                why = f"{shown(path)}: {mapped} and {hit} do not name the same"
                raise Unreadable(why)
        held.named.maps.update(
            {(path, metric): _digest(maps[hit]) for metric, hit in MAPPED.items()}
        )
        if entry.get("all") is True:  # c8 --all: listed, and never loaded
            held.named.standing_in.add(path)
        for name, ran in hits["s"].items():
            held.hit(STATEMENTS, (path, name), _hits(ran))
            line = _start(maps["s"][name])
            if line is not None:
                held.hit(LINES, (path, line), _hits(ran))
        for name, ran in hits["f"].items():
            held.hit(FUNCTIONS, (path, name), _hits(ran))
        for name, arms in hits["b"].items():
            places = maps["b"][name]
            places = places.get("locations") if isinstance(places, dict) else None
            if not isinstance(arms, list) or (
                isinstance(places, list) and len(places) != len(arms)
            ):
                why = f"branch {name[:40]} of {shown(path)} does not fit its map"
                raise Unreadable(why)
            for index, ran in enumerate(arms):
                held.hit(BRANCHES, (path, name, index), _hits(ran))
    # The maps name every one, so an empty one says that there is none.
    held.none = {STATEMENTS, FUNCTIONS, BRANCHES} - {*held.units}
    return held


def _digest(mapped: dict[str, Any]) -> str:
    """Return one map of a file in short: where each counter is in the source."""
    written = json.dumps(mapped, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(written.encode("utf-8")).hexdigest()


def _hits(value: Any) -> int:
    """Return how often something ran."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise Unreadable("a hit count is not a whole number from 0 on")
    return value


def _start(place: Any) -> int | None:
    """Return the line on which a statement starts, if the report says it."""
    start = place.get("start") if isinstance(place, dict) else None
    line = start.get("line") if isinstance(start, dict) else None
    return line if isinstance(line, int) and not isinstance(line, bool) else None
