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
        "Error: expect(received).toBe(expected) // Object.is equality\n\n"
        "Expected: 5\nReceived: 4"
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


def test_playwright_does_not_discard_an_error_that_starts_like_its_own() -> None:
    """A message about a missing database entry is a separate error."""
    message = "Error: No tests found in database"
    data = {"config": {}, "suites": [], "stats": {}, "errors": [{"message": message}]}
    tests = samples.text("playwright-json", data).tests
    assert_that(tests.errors.tests[0].message).is_equal_to(message)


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


def test_the_line_is_where_the_test_failed_even_in_a_helper() -> None:
    """The stack names the line of the test; without it the test's start is left."""

    def helper(data: dict[str, Any]) -> None:
        """Move the place of the error into another file."""
        for result in data["suites"][0]["specs"][1]["tests"][0]["results"]:
            for error in (result["error"], *result["errors"]):
                error["location"] = {"file": "/work/helper.js", "line": 3, "column": 1}
            calls = ("/work/helper.js:3:1", "/work/tests/mixed.spec.js:8:3")
            stack = "\n at ".join(("Error: x", *calls))
            result["error"]["stack"] = stack

    def bare(data: dict[str, Any]) -> None:
        """Leave no place at all."""
        for result in data["suites"][0]["specs"][1]["tests"][0]["results"]:
            result["error"], result["errors"] = {}, [{"message": "Error: x"}]

    for change, line in ((helper, 8), (bare, 7)):
        test = _playwright(change).tests.failed.tests[0]
        assert_that((test.file, test.line)).is_equal_to(("tests/mixed.spec.js", line))


@pytest.mark.parametrize(("status", "line"), [("unexpected", 9), ("flaky", 8)])
def test_the_line_belongs_to_the_attempt_that_is_shown(status: str, line: int) -> None:
    """A failed test shows its last failure, a flaky one its first."""

    def differ(data: dict[str, Any]) -> None:
        """Let the second attempt fail one line further down."""
        test = data["suites"][0]["specs"][1]["tests"][0]
        test["results"][1]["errors"][0]["location"]["line"] = 9
        test["status"] = status
        data["suites"][0]["specs"][1]["ok"] = status == "flaky"
        data["stats"].update(unexpected=int(status != "flaky"))
        data["stats"].update(flaky=1 + int(status == "flaky"))

    tests = _playwright(differ).tests
    named = (tests.flaky if status == "flaky" else tests.failed).tests[0]
    assert_that((named.name, named.line)).is_equal_to(("adds wrongly", line))


def test_a_thrown_value_that_is_no_error_is_the_message() -> None:
    """``throw "no server"`` has a value and no message, in a test and outside."""

    def throw(data: dict[str, Any]) -> None:
        """Let the test and the global set-up throw a text."""
        for result in data["suites"][0]["specs"][1]["tests"][0]["results"]:
            result["errors"] = [{"value": "'no server'"}]
        data["errors"] = [{"value": "'no set-up'"}]

    tests = _playwright(throw).tests
    assert_that(tests.failed.tests[0].message).is_equal_to("'no server'")
    assert_that(tests.errors.tests[0].message).is_equal_to("'no set-up'")


@pytest.mark.parametrize("code", [None, 0])
def test_playwrights_no_tests_error_is_not_a_clean_empty_run(code: int | None) -> None:
    """The errors list says the run failed, even when no test ran."""
    path = samples.RUNNERS / "playwright/no-tests/playwright-report.json"
    tests = samples.read(path, exit_code=code).tests
    assert_that(tests.state).is_equal_to(declare.TestsState.PARTIAL)
    assert_that(tests.reason).is_equal_to("Error: No tests found.")
