# SPDX-License-Identifier: MIT
"""Numbers in reports: exact, cut and never rounded up (#2123)."""

from __future__ import annotations

import random
from decimal import Decimal

import pytest
import report_build as sample
from assertpy import assert_that
from report import declare, figures, measured


def shown(covered: int, total: int) -> Decimal:
    """Return the percentage a reader sees as a number."""
    text = figures.percentage(measured.Metric(covered=covered, total=total))
    return Decimal((text or "").removesuffix("%"))


@pytest.mark.parametrize(
    ("covered", "total", "text"),
    [
        (996, 1000, "99.60%"),
        (99_999, 100_000, "99.99%"),
        (2, 3, "66.66%"),
        (0, 5, "0.00%"),
        (5, 5, "100.00%"),
        (0, 0, None),
    ],
)
def test_a_percentage_is_cut_to_two_decimals(
    covered: int, total: int, text: str | None
) -> None:
    """Nothing is rounded up, and a total of 0 has no percentage."""
    metric = measured.Metric(covered=covered, total=total)
    assert_that(figures.percentage(metric)).is_equal_to(text)


@pytest.mark.parametrize(
    ("given", "text"),
    [("93.599999", "93.59%"), ("93.6", "93.6%"), ("82", "82%"), ("100.0", "100.0%")],
)
def test_a_percentage_without_counts_is_shown_as_given(given: str, text: str) -> None:
    """The tool's own figure keeps its decimals, at most two."""
    assert_that(figures.percentage(measured.Metric(percent=given))).is_equal_to(text)


def test_no_metric_has_no_percentage() -> None:
    """What was not measured is not shown."""
    assert_that(figures.percentage(None)).is_none()


def test_a_missed_threshold_never_looks_met() -> None:
    """For any counts the shown figure is at most the exact one and close to it."""
    dice = random.Random(2123)
    for _ in range(5000):
        total = dice.randint(1, 10 ** dice.randint(1, 9) - 1)
        covered = dice.randint(max(0, total - dice.randint(0, 50)), total)
        minimum = f"{dice.randint(0, 99)}.{dice.randint(0, 999):03d}"
        metric = measured.Metric(covered=covered, total=total)
        exact = Decimal(covered) * 100 / Decimal(total)
        seen = shown(covered, total)
        assert_that(seen <= exact < seen + Decimal("0.01")).is_true()
        met = covered * 100_000 >= int(minimum.replace(".", "")) * total
        verdict = figures.judge(metric, minimum)
        assert_that(verdict is declare.Verdict.MET).is_equal_to(met)
        if not met:
            assert_that(seen).is_less_than(Decimal(minimum))


def test_the_verdict_uses_the_exact_value() -> None:
    """84.999% misses 85, and 85% exactly meets it."""
    judge = figures.judge
    missed = judge(measured.Metric(covered=84_999, total=100_000), "85")
    assert_that(missed).is_equal_to(declare.Verdict.MISSED)
    met = judge(measured.Metric(covered=17, total=20), "85.0")
    assert_that(met).is_equal_to(declare.Verdict.MET)
    given = judge(measured.Metric(percent="84.999"), "85")
    assert_that(given).is_equal_to(declare.Verdict.MISSED)


@pytest.mark.parametrize("metric", [None, measured.Metric(covered=0, total=0)])
def test_a_metric_that_was_not_measured_is_never_met(
    metric: measured.Metric | None,
) -> None:
    """Not even by a threshold of 0."""
    verdict = figures.judge(metric, "0")
    assert_that(verdict).is_equal_to(declare.Verdict.NOT_MEASURED)


@pytest.mark.parametrize(
    ("percent", "fits"),
    [
        ("66.66", True),
        ("66.67", True),
        ("67", True),
        ("66.66666666666667", True),
        ("66.6", True),
        ("66.65", False),
        ("66", True),
        ("68", False),
    ],
)
def test_the_tools_rounding_is_no_disagreement(percent: str, fits: bool) -> None:
    """Two of three: cut or rounded fits, another number does not."""
    metric = measured.Metric(covered=2, total=3, percent=percent)
    assert_that(figures.agrees(metric)).is_equal_to(fits)


@pytest.mark.parametrize(
    ("milliseconds", "words"),
    [
        (0, "0 ms"),
        (999, "999 ms"),
        (5290, "5.2 s"),
        (59_999, "59.9 s"),
        (437_900, "7 min 17 s"),
        (3_599_999, "59 min 59 s"),
        (3_720_000, "1 h 2 min"),
    ],
)
def test_durations_in_words(milliseconds: int, words: str) -> None:
    """A duration is cut to its two largest units."""
    assert_that(figures.duration(milliseconds)).is_equal_to(words)


def test_counts_in_words() -> None:
    """Only what happened is mentioned, one test is singular."""
    counts = sample.counted(5, 1, 0, flaky=2, unexpected_passes=0).counts
    assert_that(figures.tally(counts)).is_equal_to(
        "5 passed, 1 failed, 2 passed on a retry"
    )
    assert_that(figures.number(1, "test")).is_equal_to("1 test")
    assert_that(figures.number(0, "test")).is_equal_to("0 tests")


def test_a_figure_beside_the_half_does_not_agree() -> None:
    """49.49% rounds to 49, so a tool that wrote 50 meant something else."""
    metric = measured.Metric(covered=4949, total=10_000, percent="50")
    assert_that(figures.agrees(metric)).is_false()
    half = measured.Metric(covered=4950, total=10_000, percent="50")
    assert_that(figures.agrees(half)).is_true()


def test_nothing_measured_has_no_exact_value() -> None:
    """Some tools write 100 for 0 of 0; that is no figure."""
    metric = measured.Metric(covered=0, total=0, percent="100")
    assert_that(figures.percentage(metric)).is_none()
    with pytest.raises(ValueError, match="has no percentage"):
        figures.exact(metric)


@pytest.mark.parametrize(
    ("choice", "flaky", "verdict"),
    [
        ("pass", 2, "met"),
        ("pass", None, "met"),
        ("fail", 0, "met"),
        ("fail", 2, "missed"),
        ("fail", None, "not-measured"),
    ],
)
def test_flaky_tests_are_judged_by_the_callers_choice(
    choice: str, flaky: int | None, verdict: str
) -> None:
    """A tool that reports no retries can never prove there were none."""
    judged = figures.judge_flaky(declare.FlakyTests(choice), flaky)
    assert_that(str(judged)).is_equal_to(verdict)
