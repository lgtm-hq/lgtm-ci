# SPDX-License-Identifier: MIT
"""How results.v2 shows and judges numbers: one function for each kind (#2123).

A percentage is covered divided by total in whole numbers, cut to two decimals
and never rounded up. The exact values stay in the record; these functions only
make words of them, and judge by the exact value.
"""

from __future__ import annotations

from fractions import Fraction
from typing import TYPE_CHECKING

from .declare import FlakyTests, Verdict

if TYPE_CHECKING:
    from .measured import Metric
    from .tested import Counts


def measured(metric: Metric | None) -> bool:
    """Tell whether there is a figure: a total of 0 is none."""
    return metric is not None and metric.total != 0


def exact(metric: Metric) -> Fraction:
    """Return the exact percentage: from the counts, else in the tool's digits."""
    if not measured(metric):
        raise ValueError("a total of 0 has no percentage")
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


def limit(minimum: str) -> str:
    """Return a threshold in words: at most two decimals, cut, never rounded.

    ``…`` stands where digits other than 0 were cut; the verdict is on all of them.
    """
    whole, _, decimals = minimum.partition(".")
    kept = f"{whole}.{decimals[:2]}" if decimals else whole
    return f"{kept}{'…' if decimals[2:].strip('0') else ''}%"


def judge(metric: Metric | None, minimum: str) -> Verdict:
    """Judge a metric by its exact value, never by the figure that is shown."""
    if metric is None or not measured(metric):
        return Verdict.NOT_MEASURED
    return Verdict.MET if exact(metric) >= Fraction(minimum) else Verdict.MISSED


def judge_flaky(choice: FlakyTests, flaky: int | None) -> Verdict:
    """Judge tests that passed on a retry by the caller's choice."""
    if choice is FlakyTests.ALLOW or flaky == 0:
        return Verdict.MET
    return Verdict.NOT_MEASURED if flaky is None else Verdict.MISSED


def agrees(metric: Metric) -> bool:
    """Tell whether the tool's own percentage fits its counts.

    A tool cuts or rounds to the last decimal it writes; that is no difference.
    """
    if metric.percent is None or not metric.total:
        return True
    unit = Fraction(1, 10 ** min(len(metric.percent.partition(".")[2]), 9))
    # Tools round binary numbers, so a half may lie a trace beside the half.
    trace = min(unit / 100, Fraction(1, 100_000))
    rest = exact(metric) - Fraction(metric.percent)
    return -unit / 2 - trace <= rest < unit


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
    expected, surprising = counts.expected_failures or 0, counts.unexpected_passes or 0
    words = (
        (counts.passed, f"{counts.passed} passed"),
        (counts.failed, f"{counts.failed} failed"),
        (counts.skipped, f"{counts.skipped} skipped"),
        (counts.flaky, f"{counts.flaky} passed on a retry"),
        (expected, number(expected, "expected failure")),
        (surprising, f"{number(surprising, 'test')} expected to fail passed"),
        (counts.other, f"{counts.other} with another outcome"),
    )
    return ", ".join(word for count, word in words if count)
