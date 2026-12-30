# SPDX-License-Identifier: MIT
"""A file that says that something failed never looks complete and green (#2123).

The generator in ``report_damage.py`` changes every real file in many ways and
looks for failures with a scanner of its own. The cases below it are the ones that
a review found first, each in the smallest form.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import report_damage as damage
import report_samples as samples
from assertpy import assert_that

CHANGES = 500  # for each file; many more by hand, see report_damage.py
FILES = damage.real_files()
IDS = [f"{path.parent.parent.name}/{path.parent.name}/{path.name}" for _, path in FILES]
JEST: dict[str, Any] = {
    "numTotalTests": 1,
    "numPassedTests": 1,
    "testResults": [
        {
            "name": "a.js",
            "status": "passed",
            "assertionResults": [{"title": "t", "status": "passed"}],
        }
    ],
}
FLAKES = (
    '<testsuites tests="1" flakes="1"><testsuite tests="1" flakes="1">'
    '<testcase name="a"><flakyFailure/></testcase></testsuite></testsuites>'
)


def _pytest(outcome: str, summary: dict[str, int], **stages: Any) -> str:
    """Return a report of pytest with one test."""
    test = {"nodeid": "a::t", "outcome": outcome, **stages}
    return json.dumps({"summary": {"total": 1, **summary}, "tests": [test]})


@pytest.mark.parametrize(("form", "path"), FILES, ids=IDS)
def test_no_change_to_a_real_file_hides_a_failure(form: str, path: Path) -> None:
    """The law holds for the file as it is and for each damaged one."""
    broken = damage.violations(form, path, CHANGES)
    assert_that(broken[:5]).described_as(f"{len(broken)} in all").is_empty()


@pytest.mark.parametrize(
    ("form", "raw", "expected"),
    [
        ("tap", "1..1\nnot ok 1 a\n", 1),
        ("junit", '<testsuite><testcase name="a"><error/></testcase></testsuite>', 1),
        ("go-json", '{"Action":"fail","Package":"p","Test":"T"}', 1),
        ("pytest-json", _pytest("failed", {}), 1),
        ("jest-json", json.dumps(JEST).replace('"passed"', '"failed"'), 1),
        ("tap", "1..1\nok 1 a\n", 0),
        ("junit", '<testsuite failures="0"><testcase name="a"/></testsuite>', 0),
    ],
)
def test_the_scanner_sees_failures(form: str, raw: str, expected: int) -> None:
    """A blind scanner would find every reader without a fault."""
    signals = damage.scan(form, raw.encode())
    assert_that(signals.failed if signals else -1).is_equal_to(expected)


@pytest.mark.parametrize(
    ("form", "raw", "reason"),
    [
        (
            "pytest-json",
            _pytest("passed", {"passed": 1, "failed": 1}),
            "summary.failed=1",
        ),
        ("pytest-json", _pytest("rerun", {"rerun": 1}), "does not say how a::t ended"),
        (
            "pytest-json",
            _pytest("rerun", {"rerun": 1}, call={"outcome": "rerun"}),
            "does not say how a::t ended",
        ),
        (
            "pytest-json",
            _pytest("passed", {"passed": 1, "deselected": -1}),
            "deselected is below 0",
        ),
        ("jest-json", json.dumps(JEST | {"success": False}), "does not explain"),
        (
            "jest-json",
            json.dumps(JEST | {"numTotalTestSuites": 2, "numFailedTestSuites": 1}),
            "numTotalTestSuites=2 but the report holds 1",
        ),
        (
            "junit",
            '<testsuite><testcase name="a"><x><failure/></x></testcase></testsuite>',
            "a <failure> where no tool writes one",
        ),
        (
            "jest-json",
            json.dumps(
                JEST | {"numRuntimeErrorTestSuites": 0, "numTotalTestSuites": 2}
            ),
            "numTotalTestSuites=2 but the report holds 1",
        ),
        (
            "junit",
            '<testsuites><testcase name="a"/><!-- tests 1 --><!-- suites 0 -->'
            "<!-- pass 0 --><!-- fail 1 --><!-- cancelled 0 --></testsuites>",
            "fail and cancelled=1 but the report holds 0",
        ),
        (
            "junit",
            '<testsuites><testsuite><testcase name="a"/><!-- fail 1 --></testsuite>'
            "</testsuites>",
            "the totals count a failed test that is not in the file",
        ),
        (
            "junit",
            '<testsuites><testcase name="a"><!-- cancelled 2 --></testcase>'
            "</testsuites>",
            "cancelled=2 but the report holds 0",
        ),
        (
            "junit",
            '<testsuite><testcase name="a"/></testsuite><!-- fail 1 -->',
            "fail=1 but the report holds 0",
        ),
        (
            "junit",
            '<testsuites><testcase name="a"/><!-- skipped 1 --></testsuites>',
            "skipped=1 but the report holds 0",
        ),
        (
            "junit",
            "<testsuites><!-- fail 0 --><testsuite><!-- fail 1 --></testsuite>"
            "</testsuites>",
            "fail is there twice, with two numbers",
        ),
    ],
)
def test_a_hidden_failure_leaves_the_results_open(
    form: str, raw: str, reason: str
) -> None:
    """The result is partial or unreadable, and the reason says why."""
    assert_that(samples.why_open(form, raw)).contains(reason)


@pytest.mark.parametrize(
    ("form", "raw", "failed", "errors"),
    [
        (
            "pytest-json",
            _pytest("rerun", {"rerun": 1}, call={"outcome": "failed"}),
            1,
            0,
        ),
        (
            "pytest-json",
            _pytest("passed", {"passed": 1}, teardown={"outcome": "failed"}),
            0,
            1,
        ),
        (
            "junit",
            '<testsuite><testcase name="a"><rerunFailure message="x"/></testcase>'
            "</testsuite>",
            1,
            0,
        ),
        ("junit", '<testsuite><testcase name="a" status="failed"/></testsuite>', 1, 0),
        (
            "junit",
            '<testsuite name="s" errors="1"><error message="x"/></testsuite>',
            0,
            1,
        ),
        (
            "junit",
            '<testsuite tests="2" failures="1" skipped="1">'
            '<testcase name="a"><failure/></testcase>'
            '<testcase name="a"><skipped/></testcase></testsuite>',
            1,
            0,
        ),
    ],
)
def test_a_failure_in_an_unusual_place_is_named(
    form: str, raw: str, failed: int, errors: int
) -> None:
    """It is a failed test or an error outside one, as the file has it."""
    assert_that(samples.failures(form, raw)).is_equal_to((failed, errors))


def test_unusual_files_that_are_right_are_read() -> None:
    """Totals of a suite and of the file around it are not added up."""
    tests = samples.text("junit", FLAKES).tests
    assert_that(tests.counts.flaky).is_equal_to(1)
    rerun = '<testcase name="a"/><testcase name="a"><skipped/></testcase>'
    suite = (
        f'<testsuite tests="1" failures="0" errors="0" skipped="1">{rerun}</testsuite>'
    )
    counts = samples.text("junit", suite).tests.counts
    assert_that((counts.skipped, counts.failed)).is_equal_to((1, 0))


def test_jest_counts_an_error_that_it_does_not_name() -> None:
    """A file with a failed test and a broken ``afterAll`` names only the test."""
    errors = samples.read(samples.FOLDER / "jest-hooks.json").tests.errors
    assert_that((len(errors.tests), errors.omitted)).is_equal_to((1, 1))


def test_vitest_groups_with_one_name_are_no_difference() -> None:
    """Vitest counts both; the file cannot show that there are two."""
    tests = samples.read(samples.FOLDER / "vitest-names.json", exit_code=0).tests
    assert_that((str(tests.state), tests.counts.passed)).is_equal_to(("counted", 3))


def test_a_large_junit_file_takes_time_in_line_with_its_size() -> None:
    """No text is put together piece by piece."""
    said = "x&lt;" * 80_000
    case = f'<testcase name="a"><failure>{said}</failure></testcase>'
    raw = f"<testsuite>{case}</testsuite>".encode()
    assert_that(damage.broken_law("junit", raw, 1)).is_empty()
