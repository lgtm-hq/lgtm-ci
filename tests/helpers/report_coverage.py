# SPDX-License-Identifier: MIT
"""Made-up coverage files and checks for the tests of the coverage readers (#2123)."""

from __future__ import annotations

from importlib import import_module
from typing import Any

import report_build
from assertpy import assert_that

declare = report_build.declare
coverage_read: Any = import_module("report.readers.coverage_read")
relocate: Any = import_module("report.readers.coverage_relocate")
join: Any = import_module("report.readers.coverage_join")
STATE = declare.CoverageState
#: Covered, total and the tool's own percentage, by metric.
Figures = dict[str, tuple[Any, Any, Any]]


def advice(form: str) -> str:
    """Return what a person can do when files of a format cannot be joined."""
    said: str = join.ADVICE.get(form, join.OWN_DATA)
    return said


def left_out(what: str, form: str, count: int = 2) -> str:
    """Return what a report says about metrics that several files cannot join."""
    return (
        f"{what} of {count} {form} files are left out and not judged: nothing in "
        f"the files says which of them is the same in two files. {advice(form)}"
    )


def nothing_joins(what: str, form: str, count: int = 2) -> str:
    """Return why files are refused together of which no metric can be joined."""
    return (
        f"{count} files: {count} {form} files cannot be merged: nothing in the "
        f"files says which of their {what} is the same in two files. {advice(form)}"
    )


def lines(*written: str) -> str:
    """Return a made-up text file of these lines."""
    return "\n".join(written) + "\n"


def read(text: str, form: Any = None) -> Any:
    """Read one made-up file."""
    return coverage_read.read([("made-up", text.encode())], form)


def sent(raw: bytes, root: str | None) -> bytes:
    """Return a file as the worker sends it whose workspace is ``root``."""
    placed: bytes = relocate.relocated(raw, [root] if root else [])
    return placed


def shards(*texts: str, root: str | None = None) -> Any:
    """Read made-up files as the shards of one run, sent from the workspace ``root``."""
    files = [
        (f"shard-{index}", sent(text.encode(), root))
        for index, text in enumerate(texts, 1)
    ]
    return coverage_read.read(files)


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
