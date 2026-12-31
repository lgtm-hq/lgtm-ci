# SPDX-License-Identifier: MIT
"""The coverage in a report: one row for each metric that was measured (#2123)."""

from __future__ import annotations

from . import figures
from .declare import MetricName, Unmeasured, Verdict
from .markup import (
    LEFT,
    NOTHING,
    RIGHT,
    SQUARES,
    Safe,
    bold,
    cell_code,
    fold,
    joined,
    rest,
    section,
    squares,
    tables,
    text,
    unbroken,
)
from .measured import Coverage, Metric, Scope, Threshold
from .model import Record
from .view import Room, View

BLUE = "🟦"
WHY = {
    Unmeasured.UNSEEN: "No test ran it, and kcov cannot see it. With "
    "`#!/usr/bin/env bash` as its first line it counts",
    Unmeasured.OTHER_SHELL: "It is not written for Bash, and kcov follows only Bash",
    Unmeasured.SH: "It is written for `sh`, and none of its lines ran in Bash. kcov "
    "follows it only when Bash sources it or runs `bash <file>`. Its lines count as "
    "not run",
}
MOST_NOT_MEASURED = 50
JUDGED = {Verdict.MET: ("🟩", "✅ met"), Verdict.MISSED: ("🟥", "❌ missed")}


def coverage(view: View, room: Room) -> Safe:
    """Return the table of coverage."""
    judged = any(record.coverage.thresholds for record in view.records)
    rows = []
    for record in view.records:
        for row in _rows(record.coverage, judged=judged):
            if view.several and record.leg:
                if "bar" in row:
                    row["bar"] = unbroken(row["bar"])
                row["name"] = bold(text(view.label(record.leg.leg_id)))
            rows.append(row)
    columns = {
        "name": (view.kind.capitalize(), LEFT),
        "metric": ("Metric", LEFT),
        "percentage": ("Coverage", RIGHT),
        "bar": ("", LEFT),
        "covered": ("Covered", RIGHT),
        "files": ("Files", LEFT),
        "threshold": ("Threshold", LEFT),
    }
    shown = rows[: room.coverage]
    left = rest(len(shown), len(rows), "figure", view.log())
    table = tables(columns, shown, one=view.several)
    folds = [_not_measured(view, record, room) for record in view.records]
    return section("📈 Coverage", joined([table, left, *folds], "\n\n"))


def _missing(scope: Scope) -> str:
    """Say how many files are not measured."""
    number = len(scope.not_measured)
    return f"{number} {'file' if number == 1 else 'files'} not measured"


def _not_measured(view: View, record: Record, room: Room) -> Safe:
    """Name the files the figures say nothing true about, each with the reason."""
    scope = record.coverage.scope
    if scope is None or not scope.not_measured:
        return NOTHING
    shown = scope.not_measured[: min(room.coverage, MOST_NOT_MEASURED)]
    rows = [{"file": cell_code(one.file), "why": Safe(WHY[one.why])} for one in shown]
    title = Safe(_missing(scope))
    if view.several and record.leg:
        title = Safe(f"{text(view.label(record.leg.leg_id))}: {title}")
    left = rest(len(shown), len(scope.not_measured), "file", view.log())
    table = tables({"file": ("File", LEFT), "why": ("Why", LEFT)}, rows)
    return fold(title, joined([table, left], "\n\n"))


def _rows(found: Coverage, *, judged: bool) -> list[dict[str, Safe]]:
    """Return one row for each metric with a figure, in the order of every report."""
    thresholds = {threshold.metric: threshold for threshold in found.thresholds}
    rows = []
    for name in MetricName:
        metric = found.figure(name)
        percentage = figures.percentage(metric)
        if found.none_of(name) and name in thresholds:
            rows.append(_none(name, thresholds[name]))
        if metric is None or percentage is None:
            continue
        row = _row(name, metric, percentage, thresholds.get(name))
        if judged and "threshold" not in row:
            row["threshold"] = Safe("not set")
        rows.append(row)
    if rows and found.scope and found.scope.not_measured:
        missing = bold(Safe(f"{len(found.scope.not_measured)} not measured"))
        rows[0]["files"] = Safe(f"{found.scope.files}, {missing}")
    return rows


def _none(name: MetricName, threshold: Threshold) -> dict[str, Safe]:
    """Return the row of a threshold on what the code has none of."""
    said = JUDGED[threshold.verdict][1]
    return {
        "metric": bold(Safe(name.value.capitalize())),
        "covered": Safe(f"no {name.value} in this code"),
        "threshold": Safe(f"{said} ({figures.limit(threshold.minimum)})"),
    }


def _row(
    name: MetricName, metric: Metric, percentage: str, threshold: Threshold | None
) -> dict[str, Safe]:
    """Return the row of one metric; only a threshold colours its bar."""
    square, said = JUDGED[threshold.verdict] if threshold else (BLUE, "")
    # Ten squares are full only at 100 %: a tenth counts when it is complete.
    full = int(figures.exact(metric) * SQUARES // 100)
    row = {
        "metric": bold(Safe(name.value.replace("_", " ").capitalize())),
        "percentage": bold(Safe(percentage)),
        "bar": squares(full, square),
    }
    if metric.total is not None:
        row["covered"] = Safe(f"{metric.covered} / {metric.total}")
    if threshold:
        row["threshold"] = Safe(f"{said} ({figures.limit(threshold.minimum)})")
    return row
