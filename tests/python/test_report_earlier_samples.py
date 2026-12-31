# SPDX-License-Identifier: MIT
"""Files of real tools that an earlier mistake was about (#1080, #1685, #1832, #2123).

Each was once counted wrongly by a parser this repository no longer has. The counts
are those of the tool's own terminal output, with a test that passed on a retry and an
error outside a test told apart.
"""

from __future__ import annotations

from dataclasses import astuple

import publisher_run as base
import pytest
import report_samples as samples
from assertpy import assert_that

#: Passed, failed, skipped, flaky, expected failures, unexpected passes, and errors
#: outside a test.
COUNTS = {
    "pytest/json-report-passing-pair.json": (3, 0, 0, 0, 0, 0, 0),
    "pytest/json-report-xpass.json": (1, 1, 0, 0, 1, 5, 0),
    "pytest/json-report-rerun.json": (1, 0, 0, 1, 0, 0, 0),
    "pytest/json-report-deselected-errors.json": (1, 2, 1, 0, 1, 1, 3),
    "pytest/json-report-partial-collection.json": (1, 0, 0, 0, 0, 0, 1),
    "pytest/junit-pair.json": (1, 2, 1, 0, 3, 1, 1),
    "junit/pytest-passing-pair.xml": (3, 0, 0, 0, 0, 0, 0),
    "junit/pytest-xfail.xml": (2, 1, 0, 0, 4, 0, 0),
    "junit/pytest-xpass.xml": (6, 1, 0, 0, 1, 0, 0),
    "junit/pytest-mixed.xml": (2, 2, 1, 0, 3, 0, 1),
    "junit/pytest-mixed-empty-reason.xml": (2, 2, 1, 0, 3, 0, 1),
    "junit/reader/pytest-teardown-xfail.xml": (0, 0, 0, 0, 2, 0, 0),
    "junit/reader/pytest-teardown-xfail-mixed.xml": (1, 3, 1, 0, 3, 0, 1),
    "playwright/reports/json-passing.json": (1, 0, 1, 0, 0, 0, 0),
    "playwright/reports/json-mixed.json": (1, 1, 1, 1, 0, 0, 0),
    "playwright/reports/json-merged.json": (1, 1, 1, 1, 0, 0, 0),
    "playwright/reports/json-shard-1of2.json": (0, 1, 0, 1, 0, 0, 0),
    "playwright/reports/json-shard-2of2.json": (1, 0, 1, 0, 0, 0, 0),
    "playwright/reports/json-expected-failures.json": (1, 1, 1, 0, 2, 0, 0),
    "playwright/reports/junit-mixed.xml": (2, 1, 1, 0, 0, 0, 0),
}
#: Why the numbers of a file are not used, or not all of them.
REASONS = {
    "pytest/json-report-no-tests.json": ("none-found", ""),
    "pytest/json-report-all-deselected.json": ("none-found", ""),
    "pytest/json-report-collection-error.json": ("partial", "1 of 1 collected"),
    "pytest/json-report-collection-error-summary.json": ("partial", "1 of 1 collected"),
    # Without an exit code nobody knows whether finding none was meant.
    "playwright/reports/json-empty.json": ("partial", "No tests found"),
    "playwright/reports/json-malformed.json": ("unreadable", "not readable JSON"),
    **{
        f"junit/reader/pytest-teardown-skip{name}.xml": ("unreadable", "pytest.skip()")
        for name in ("", "-all", "-fail", "-mixed", "-pass", "-xfail")
    },
}


def _read(name: str) -> samples.Any:
    """Return what the reader of this kind of file finds."""
    forms = {"pytest": "pytest-json", "playwright": "playwright-json"}
    form = "junit" if name.endswith(".xml") else forms[name.partition("/")[0]]
    path = base.FIXTURES / name
    kind = samples.readers.Format(form)
    return samples.readers.read(kind, [(path.name, path.read_bytes())]).tests


@pytest.mark.parametrize("name", COUNTS)
def test_the_counts_of_an_earlier_sample(name: str) -> None:
    """Every test has one result, and an error outside a test is none of them."""
    tests = _read(name)
    counts = tuple(number or 0 for number in astuple(tests.counts)[:6])
    outside = len(tests.errors.tests) if tests.errors else 0
    assert_that((*counts, outside)).described_as(tests.reason).is_equal_to(COUNTS[name])


@pytest.mark.parametrize("name", REASONS)
def test_an_earlier_sample_without_a_result(name: str) -> None:
    """No number is made up, and the reason says what to look for."""
    state, words = REASONS[name]
    tests = _read(name)
    assert_that(tests.state.value).is_equal_to(state)
    assert_that(tests.reason or "").contains(words)
