# SPDX-License-Identifier: MIT
"""How results.v2 shows and judges numbers: one function for each kind (#2123).

A percentage is covered divided by total in whole numbers, cut to two decimals
and never rounded up. The exact values stay in the document; these functions
only make words of them.
"""

from __future__ import annotations

from enum import StrEnum
from fractions import Fraction
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .measured import Metric
    from .model import Counts


class Verdict(StrEnum):
    """What a gate says about a threshold."""

    MET = "met"
    MISSED = "missed"
    NOT_MEASURED = "not-measured"


def measured(metric: Metric | None) -> bool:
    """Tell whether there is a figure: a total of 0 is none."""
    return metric is not None and metric.total != 0


def exact(metric: Metric) -> Fraction:
    """Return the exact percentage: from the counts, else as the tool wrote it."""
    if metric.covered is not None and metric.total:
        return Fraction(metric.covered * 100, metric.total)
    return Fraction(metric.percent or 0)


def percentage(metric: Metric | None) -> str | None:
    """Return the percentage in words, or None when nothing was measured.

    Counts give two decimals. A percentage without counts keeps the decimals
    the tool wrote, at most two.
    """
    if metric is None or not measured(metric):
        return None
    if metric.total is None:
        whole, _, decimals = (metric.percent or "").partition(".")
        return f"{whole}.{decimals[:2]}%" if decimals else f"{whole}%"
    hundredths = (metric.covered or 0) * 10_000 // metric.total
    return f"{hundredths // 100}.{hundredths % 100:02d}%"


def judge(metric: Metric | None, minimum: str) -> Verdict:
    """Judge a metric by its exact value, never by the figure that is shown."""
    if metric is None or not measured(metric):
        return Verdict.NOT_MEASURED
    return Verdict.MET if exact(metric) >= Fraction(minimum) else Verdict.MISSED


def agrees(metric: Metric) -> bool:
    """Tell whether the tool's own percentage fits its counts.

    A tool cuts or rounds to the last decimal it writes; that is no difference.
    """
    if metric.percent is None or not metric.total:
        return True
    unit = Fraction(1, 10 ** min(len(metric.percent.partition(".")[2]), 9))
    rest = exact(metric) - Fraction(metric.percent)
    # A little over half a unit: tools round binary numbers.
    return -unit * Fraction(51, 100) <= rest < unit


def duration(milliseconds: int) -> str:
    """Return a duration in words, cut to its two largest units."""
    seconds = milliseconds // 1000
    if seconds < 1:
        return f"{milliseconds} ms"
    if seconds < 60:
        return f"{seconds}.{milliseconds % 1000 // 100} s"
    if seconds < 3600:
        return f"{seconds // 60} min {seconds % 60} s"
    return f"{seconds // 3600} h {seconds % 3600 // 60} min"


def number(count: int, noun: str) -> str:
    """Return a count with its noun: 1 test, 2 tests."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def tally(counts: Counts) -> str:
    """Return the counts in words; what did not happen is not mentioned."""
    words = (
        (counts.passed, "passed"),
        (counts.failed, "failed"),
        (counts.skipped, "skipped"),
        (counts.flaky, "flaky"),
        (counts.expected_failures, "failed as expected"),
        (counts.unexpected_passes, "passed unexpectedly"),
        (counts.other, "with another outcome"),
    )
    return ", ".join(f"{count} {word}" for count, word in words if count)
