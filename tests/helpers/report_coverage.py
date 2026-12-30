# SPDX-License-Identifier: MIT
"""Made-up coverage files and checks for the tests of the coverage readers (#2123)."""

from __future__ import annotations

from importlib import import_module
from typing import Any

import report_build
from assertpy import assert_that

declare = report_build.declare
coverage_read: Any = import_module("report.readers.coverage_read")
STATE = declare.CoverageState
#: Covered, total and the tool's own percentage, by metric.
Figures = dict[str, tuple[Any, Any, Any]]


def lines(*written: str) -> str:
    """Return a made-up text file of these lines."""
    return "\n".join(written) + "\n"


def read(text: str, form: Any = None) -> Any:
    """Read one made-up file."""
    return coverage_read.read([("made-up", text.encode())], form)


def shards(*texts: str, root: str | None = None) -> Any:
    """Read made-up files as the shards of one run."""
    files = [(f"shard-{index}", text.encode()) for index, text in enumerate(texts, 1)]
    return coverage_read.read(files, root=root)


def figures(coverage: Any) -> Figures:
    """Return covered, total and percentage of every metric with a figure."""
    found = {name.value: coverage.figure(name) for name in declare.MetricName}
    return {
        name: (metric.covered, metric.total, metric.percent)
        for name, metric in found.items()
        if metric and metric.total != 0
    }


def none_of(coverage: Any) -> set[str]:
    """Return the metrics of which a coverage says that the code has none."""
    return {name.value for name in declare.MetricName if coverage.none_of(name)}


def refused(text: str, reason: str) -> None:
    """Check that a file is unreadable, says why and gives no number."""
    coverage = read(text)
    assert_that(coverage.state).is_equal_to(STATE.UNREADABLE)
    assert_that(coverage.reason).starts_with("made-up: ").contains(reason)
    assert_that(coverage.metrics).is_none()


def nothing(text: str, form: str) -> None:
    """Check that a file of no code is nothing to measure, without a figure."""
    coverage = read(text)
    assert_that(coverage.state).is_equal_to(STATE.NOTHING_TO_MEASURE)
    assert_that((coverage.format, coverage.metrics)).is_equal_to((form, None))


def counted(text: str, expected: Figures) -> None:
    """Check the figures of a file that can be read."""
    coverage = read(text)
    assert_that(coverage.reason).is_none()
    assert_that(figures(coverage)).is_equal_to(expected)
