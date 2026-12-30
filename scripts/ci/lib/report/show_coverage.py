# SPDX-License-Identifier: MIT
"""The coverage in a report: one row for each metric that was measured (#2123)."""

from __future__ import annotations

from . import figures
from .declare import MetricName, Verdict
from .markup import (
    LEFT,
    RIGHT,
    SQUARES,
    Safe,
    bold,
    joined,
    rest,
    section,
    squares,
    tables,
    text,
    unbroken,
)
from .measured import Coverage, Metric, Threshold
from .view import Room, View

BLUE = "🟦"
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
        "threshold": ("Threshold", LEFT),
    }
    shown = rows[: room.coverage]
    left = rest(len(shown), len(rows), "figure", view.log())
    return section(
        "📈 Coverage", joined([tables(columns, shown, one=view.several), left], "\n\n")
    )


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
