# SPDX-License-Identifier: MIT
"""Every state the tests and the coverage of a job can be in (#2123).

Each count has its own number, so a test can tell from a sentence which fact a
number came from.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import report_build as sample
from report_build import declare, measured, tested

HALF: dict[str, Any] = {"lines": measured.Metric(covered=1, total=2)}
OTHER: dict[str, Any] = {
    "lines": measured.Metric(covered=0, total=0),
    "branches": HALF["lines"],
}
ERROR = tested.Errors(tests=(tested.Entry(id="a.py"),), omitted=0, counted=0)
FLAKY = sample.counted(31, flaky=7)
PARTIAL = declare.TestsState.PARTIAL
TESTS: dict[str, Any] = {
    "passed": sample.counted(31, 0, 11),
    "mixed": sample.counted(31, unexpected_passes=13, expected_failures=17),
    "interrupted": sample.counted(31, other=19),
    "flaky": FLAKY,
    "flaky-allowed": sample.flaky_rule(FLAKY, "pass"),
    "flaky-blocks": sample.flaky_rule(FLAKY, "fail"),
    "retries-unknown": sample.flaky_rule(sample.counted(31), "fail"),
    "failed": sample.counted(31, 5),
    "failed-and-flaky": sample.flaky_rule(sample.counted(31, 5, flaky=7), "fail"),
    "error": replace(sample.without_counts("none-found", None), errors=ERROR),
    "all-skipped": sample.counted(skipped=11),
    "only-expected": sample.counted(expected_failures=17),
    "none-found": sample.without_counts("none-found", None),
    "not-a-test-job": sample.without_counts("not-a-test-job", None),
    "partial": sample.without_counts("partial"),
    "partial-failed": replace(sample.counted(31, 5), state=PARTIAL, reason="why"),
    "missing": sample.without_counts("missing"),
    "unreadable": sample.without_counts("unreadable"),
}
RED = ("failed", "failed-and-flaky", "error", "partial-failed", "flaky-blocks")
GREEN = (
    "passed",
    "mixed",
    "interrupted",
    "flaky",
    "flaky-allowed",
    "retries-unknown",
)


def no_figure(state: str, on_empty: str | None = None, *, judged: bool = False) -> Any:
    """Return coverage without a figure."""
    found = measured.Coverage(
        state=declare.CoverageState(state),
        reason="why",
        on_empty=declare.OnEmpty(on_empty) if on_empty else None,
    )
    return found.judged({declare.MetricName.LINES: "80"}) if judged else found


COVERAGE: dict[str, Any] = {
    "off": sample.NO_COVERAGE,
    "measured": sample.coverage(**HALF),
    "met": sample.coverage("50", **HALF),
    "missed": sample.coverage("50.001", **HALF),
    "unjudged": sample.coverage("50", **OTHER),
    "unreadable": no_figure("unreadable"),
    "unreadable-judged": no_figure("unreadable", judged=True),
    "missing": no_figure("missing"),
    "missing-judged": no_figure("missing", judged=True),
    "nothing": no_figure("nothing-to-measure"),
    "nothing-judged": no_figure("nothing-to-measure", "fail", judged=True),
    "nothing-skipped": no_figure("nothing-to-measure", "not-applicable", judged=True),
}
UNMET = ("missed", "unjudged", "unreadable-judged", "missing-judged", "nothing-judged")


def made(tests: str, coverage: str = "off", **more: Any) -> Any:
    """Return a record, or None for the one that cannot exist."""
    if (tests, coverage) == ("not-a-test-job", "off"):
        return None
    return sample.record(TESTS[tests], coverage=COVERAGE[coverage], **more)


# What one shard can bring to a run.
PARTS: dict[str, Any] = {
    "passed": sample.counted(3),
    "no-retries": sample.counted(3, flaky=0),
    "flaky": sample.counted(3, flaky=2),
    "failed": sample.counted(3, 1),
    "all-skipped": sample.counted(skipped=2),
} | {
    name: TESTS[name]
    for name in (
        "error",
        "none-found",
        "partial",
        "partial-failed",
        "missing",
        "unreadable",
    )
}


def part(name: str, tests: Any, **more: Any) -> Any:
    """Return one of two shards."""
    return sample.leg(name, ("1", "2"), tests, group="shards", **more)
