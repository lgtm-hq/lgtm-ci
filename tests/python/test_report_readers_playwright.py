# SPDX-License-Identifier: MIT
"""The reader of Playwright's JSON report (#2123)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
import report_samples as samples
from assertpy import assert_that
from report import declare

Change = Callable[[dict[str, Any]], object]
PLAYWRIGHT = samples.FIXTURES / "playwright" / "reports"


def _old(name: str, root: str | None = None) -> Any:
    """Read one of the Playwright reports that today's reader is tested with."""
    return samples.text("playwright-json", (PLAYWRIGHT / name).read_text("utf-8"), root)


def _playwright(change: Change) -> Any:
    """Read the mixed Playwright report after one change."""
    return samples.changed("playwright", "failed/playwright-report.json", change)


def test_playwright_ids_are_the_ones_it_prints() -> None:
    """The project is the variant, colours are no part of the message."""
    got = _old("json-mixed.json", "/work/consumer")
    test = got.tests.failed.tests[0]
    assert_that(test.id).is_equal_to("tests/failing.spec.js:3:5 › fails on purpose")
    assert_that((test.variant, test.attempts)).is_equal_to(("chromium", 2))
    assert_that((got.tool.name, got.tool.version)).is_equal_to(("Playwright", "1.63.0"))
    real = samples.read(samples.RUNNERS / "playwright/failed/playwright-report.json")
    assert_that(real.tests.failed.tests[0].message).is_equal_to(
        "Error: expect(received).toBe(expected) // Object.is equality"
    )


def test_playwright_expected_failures_and_unexpected_passes() -> None:
    """Failed as declared is expected; passed against it fails the run."""
    tests = _old("json-expected-failures.json").tests
    counts = tests.counts
    assert_that((counts.passed, counts.failed)).is_equal_to((1, 1))
    assert_that(counts.expected_failures).is_equal_to(2)
    assert_that(tests.failed.tests[0].reason).is_equal_to("known bug")
    assert_that(tests.expected_failures.tests[0].reason).is_equal_to("known bug")


def test_playwright_tests_that_did_not_run_are_not_skipped() -> None:
    """After ``maxFailures`` a test is ``skipped`` that nobody wanted to skip."""

    def stop(data: dict[str, Any]) -> None:
        """Make the skipped test one that Playwright never started."""
        test = data["suites"][0]["specs"][3]["tests"][0]
        test.update(expectedStatus="passed", results=[])

    counts = _playwright(stop).tests.counts
    assert_that((counts.skipped, counts.other)).is_equal_to((0, 1))


def test_playwright_errors_outside_a_test_and_no_tests() -> None:
    """A broken file is an error; finding no tests is a state of its own."""
    error = {
        "message": "SyntaxError: x",
        "location": {"file": "/work/tests/b.spec.js", "line": 2, "column": 1},
    }
    errors = _playwright(lambda data: data["errors"].append(error)).tests.errors
    found = errors.tests[0]
    assert_that((found.id, found.line)).is_equal_to(("tests/b.spec.js", 2))
    assert_that(errors.counted).is_zero()
    none = samples.read(samples.RUNNERS / "playwright/no-tests/playwright-report.json")
    assert_that(none.tests.state).is_equal_to(declare.TestsState.NONE_FOUND)
    assert_that(none.tests.reason).is_equal_to("Error: No tests found.")


def test_playwright_titles_of_nested_suites_are_part_of_the_id() -> None:
    """Suites are read in the order of the file, however deep they are."""

    def nest(data: dict[str, Any]) -> None:
        """Move the specs into a suite in a suite."""
        file = data["suites"][0]
        file["suites"] = [{"title": "a", "suites": [{"title": "b"}]}]
        file["suites"][0]["suites"][0]["specs"] = file.pop("specs")

    test = _playwright(nest).tests.failed.tests[0]
    assert_that(test.id).is_equal_to("tests/mixed.spec.js:7:1 › a › b › adds wrongly")
    assert_that(test.suite).is_equal_to("a › b")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda d: d["stats"].update(flaky=0), "stats.flaky=0"),
        (lambda d: d.pop("config"), "config is missing"),
        (lambda d: d.update(suites={}), "suites is not a list"),
    ],
)
def test_a_report_that_contradicts_itself_is_refused(
    change: Change, reason: str
) -> None:
    """The reason names the file and the total that does not fit."""
    tests = _playwright(change).tests
    assert_that(tests.state).is_equal_to(declare.TestsState.UNREADABLE)
    assert_that(tests.reason).starts_with("made-up: ").contains(reason)


def test_a_spec_that_is_not_ok_needs_a_failed_test() -> None:
    """Else the test that failed is not in the file."""

    def doubt(data: dict[str, Any]) -> None:
        """Say that the spec of the passed test is not ok."""
        data["suites"][0]["specs"][0]["ok"] = False

    tests = _playwright(doubt).tests
    assert_that(tests.state).is_equal_to(declare.TestsState.PARTIAL)
    assert_that(tests.reason).contains("adds is not ok, and no test of it failed")
