# SPDX-License-Identifier: MIT
"""The reader of the JSON report of Jest and Vitest (#2123)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
import report_samples as samples
from assertpy import assert_that
from report import declare

Change = Callable[[dict[str, Any]], object]


def _jest(change: Change) -> Any:
    """Read the mixed Jest report after one change."""
    return samples.changed("jest", "failed/jest-report.json", change)


def test_jest_time_runs_from_the_start_to_the_last_file() -> None:
    """Neither Jest nor Vitest writes an end; without a file there is no time."""
    timing = samples.read(samples.RUNNERS / "jest/failed/jest-report.json").timing
    assert_that(timing.started).is_equal_to("2026-12-30T07:47:03.805000Z")
    assert_that(timing.duration_ms).is_equal_to(559)
    assert_that(timing.finished).is_none()


def test_jest_takes_the_line_of_a_test_from_its_location() -> None:
    """``--testLocationInResults`` places a test that has no stack."""

    def locate(data: dict[str, Any]) -> None:
        """Give the skipped test its place."""
        tests = data["testResults"][0]["assertionResults"]
        tests[3]["location"] = {"line": 15, "column": 1}

    skipped = _jest(locate).tests.skipped.tests
    assert_that((skipped[0].line, skipped[1].line)).is_equal_to((15, None))
    assert_that(skipped[1].reason).is_equal_to("todo")


def test_an_interrupted_jest_run_is_partial() -> None:
    """What was counted until then stays."""
    tests = _jest(lambda data: data.update(wasInterrupted=True)).tests
    assert_that(tests.state).is_equal_to(declare.TestsState.PARTIAL)
    assert_that(tests.counts.failed).is_equal_to(1)


def test_a_file_that_failed_without_a_failed_test_is_an_error() -> None:
    """Vitest marks only the file when a hook outside a test fails."""
    errors = samples.read(samples.FOLDER / "vitest.json", "/work/js").tests.errors
    ids = [error.id for error in errors.tests]
    assert_that(ids).is_equal_to(["vitest/broken.test.js", "vitest/hook.test.js"])
    jest = samples.read(samples.FOLDER / "jest.json", "/work/js").tests.errors
    assert_that(jest.tests[0].message).starts_with("    Must use import to load ES")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda d: d.update(numTotalTests=9), "numTotalTests=9"),
        (lambda d: d.update(numPassedTests=3), "numPassedTests=3"),
        (lambda d: d.pop("testResults"), "testResults is missing"),
    ],
)
def test_a_report_that_contradicts_itself_is_refused(
    change: Change, reason: str
) -> None:
    """The reason names the file and the total that does not fit."""
    tests = _jest(change).tests
    assert_that(tests.state).is_equal_to(declare.TestsState.UNREADABLE)
    assert_that(tests.reason).starts_with("made-up: ").contains(reason)


def test_a_start_before_1970_is_no_time() -> None:
    """The time between it and the end of a file would be made up."""
    timing = _jest(lambda data: data.update(startTime=-5)).timing
    assert_that(timing).is_none()


@pytest.mark.parametrize(
    ("exit_code", "state"), [(1, "counted"), (0, "partial"), (None, "partial")]
)
def test_the_exit_code_explains_a_failure_of_the_tool_itself(
    exit_code: int | None, state: str
) -> None:
    """After a missed threshold every test was counted; Jest ended with 1."""
    path = samples.FOLDER / "jest-threshold.json"
    tests = samples.read(path, exit_code=exit_code).tests
    assert_that(str(tests.state)).is_equal_to(state)
    assert_that(tests.counts.passed).is_equal_to(1)
    reason = "the tool reports a failure that the file does not explain"
    assert_that(tests.reason).is_equal_to(None if exit_code else reason)


def test_the_line_of_an_error_outside_a_test_in_a_real_file() -> None:
    """Jest names the file relative to its own root: ``after-ok.test.js:2:24``."""
    errors = samples.read(samples.FOLDER / "jest-hooks.json").tests.errors
    (error,) = errors.tests
    assert_that(error.file).ends_with("after-ok.test.js")
    assert_that((error.line, error.message)).is_equal_to((2, "    after boom"))


def _broken(name: str, trace: str) -> dict[str, Any]:
    """Return a file with a hook that broke outside its tests."""
    test = {"status": "passed", "title": "fine", "fullName": "fine"}
    message = f"  ● Test suite failed to run\n\n    boom\n\n      at {trace}\n"
    return {
        "name": name,
        "status": "failed",
        "message": message,
        "assertionResults": [test],
    }


@pytest.mark.parametrize(
    ("trace", "line"),
    [
        ("Object.<anonymous> (/work/a/x.test.js:3:24)", 3),
        ("file:///work/a/x.test.js:4:1", 4),
        ("Object.<anonymous> (a/x.test.js:5:1)", 5),
        # The longest ending counts, also when a shorter one stands before it.
        ("one (x.test.js:9:9)\n      at two (a/x.test.js:6:1)", 6),
        # Both files could be meant.
        ("Object.<anonymous> (x.test.js:7:1)", None),
        # The other file, and files whose name only ends alike.
        ("Object.<anonymous> (b/x.test.js:8:1)", None),
        ("Object.<anonymous> (/other/work/a/x.test.js:8:1)", None),
        ("Object.<anonymous> (old-a/x.test.js:8:1)", None),
        ("Object.<anonymous> (no place)", None),
    ],
    ids=[
        *("whole", "address", "relative", "longest", "either", "other"),
        *("deeper", "alike", "none"),
    ],
)
def test_two_files_of_one_name_never_swap_their_lines(
    trace: str, line: int | None
) -> None:
    """No line is better than a wrong one."""
    files = [_broken("/work/a/x.test.js", trace), _broken("/work/b/x.test.js", "z")]
    totals = {"numTotalTests": 2, "numPassedTests": 2, "numFailedTests": 0}
    totals |= {"numPendingTests": 0, "numTodoTests": 0, "numTotalTestSuites": 2}
    totals |= {"numFailedTestSuites": 2, "numRuntimeErrorTestSuites": 2}
    data = {**totals, "success": False, "testResults": files}
    errors = samples.text("jest-json", data, "/work").tests.errors
    found = {error.file: error.line for error in errors.tests}
    assert_that(found).is_equal_to({"a/x.test.js": line, "b/x.test.js": None})


@pytest.mark.parametrize("path", ["src/a.test.ts", "../src/a.test.ts"])
@pytest.mark.parametrize(("total", "read"), [(4, True), (3, False)])
def test_vitest_names_the_file_of_a_type_test_as_its_first_group(
    total: int, read: bool, path: str
) -> None:
    """With ``typecheck`` a file runs twice, and is no group of itself."""
    ran = {"ancestorTitles": ["catalog"], "title": "fits", "status": "passed"}
    checked = ran | {"ancestorTitles": [path, "catalog"]}
    alone = ran | {"ancestorTitles": [path], "title": "alone"}
    files = [
        {"name": "/work/src/a.test.ts", "assertionResults": tests}
        for tests in ([ran], [checked, alone])
    ]
    data = {"numTotalTests": 3, "numPassedTests": 3, "numFailedTests": 0}
    data |= {"numTotalTestSuites": total, "numFailedTestSuites": 0}
    found = samples.text("jest-json", data | {"testResults": files}, "/work")
    counts = found.tests.counts
    assert_that(counts.passed if counts else None).is_equal_to(3 if read else None)


@pytest.mark.parametrize(
    ("beside", "total", "passed", "waiting", "read"),
    [
        (True, 2, 2, 0, True),
        (True, 1, 1, 0, False),  # a test without a group: the file was run
        (False, 1, 2, 0, False),  # more groups passed than there are
        (False, 1, 1, 1, False),
        (False, 2, 1, 1, True),
    ],
)
def test_a_group_with_the_name_of_its_file_is_a_group(
    beside: bool, total: int, passed: int, waiting: int, read: bool
) -> None:
    """Only when every test of a file has it, it is Vitest's name of a type test."""
    test = {"ancestorTitles": ["a.test.ts"], "title": "fits", "status": "passed"}
    tests = [test, test | {"ancestorTitles": []}] if beside else [test]
    data = {"numTotalTests": len(tests), "numPassedTests": len(tests)}
    data |= {"numTotalTestSuites": total, "numPassedTestSuites": passed}
    data |= {"numFailedTests": 0, "numFailedTestSuites": 0}
    data |= {"numPendingTestSuites": waiting}
    files = [{"name": "/work/src/a.test.ts", "assertionResults": tests}]
    found = samples.text("jest-json", data | {"testResults": files}, "/work")
    counts = found.tests.counts
    assert_that(counts.passed if counts else None).is_equal_to(
        len(tests) if read else None
    )


@pytest.mark.parametrize(
    ("version", "statuses", "given", "read"),
    [
        (1, ("passed", "passed"), {}, True),
        (1, ("skipped", "passed"), {}, True),
        (1, ("pending", "passed"), {}, True),
        (1, ("todo", "passed"), {"numTodoTests": 1}, True),
        (1, ("failed", "passed"), {"numPassedTests": 1, "numFailedTests": 1}, True),
        (1, ("failed", "passed"), {}, False),
        (1, ("passed", "passed"), {"numPassedTests": 1}, False),
        (2, ("pending", "passed"), {"numPassedTests": 1}, True),
        (2, ("skipped", "passed"), {"numPassedTests": 1}, False),
        (2, ("passed", "pending"), {"numPassedTests": 2}, False),
        # A group that the project gave no name, with Vitest 2 or later.
        (3, ("passed", "skipped"), {"numPassedTests": 1, "numPendingTests": 1}, True),
        (3, ("passed", "skipped"), {}, False),
    ],
)
def test_the_older_ways_of_vitest_to_count(
    version: int, statuses: tuple[str, ...], given: dict[str, int], read: bool
) -> None:
    """As Vitest 1.6.1 and 2.1.9 write them; what contradicts itself is refused."""
    groups: dict[int, list[list[str]]]
    groups = {1: [["", "g"], [""]], 2: [["g"], []], 3: [[""], [""]]}
    tests = [
        {"ancestorTitles": titles, "title": "t", "status": status}
        for titles, status in zip(groups[version], statuses, strict=True)
    ]
    data = {"numTotalTests": 2, "numPassedTests": 2, "numFailedTests": 0}
    data |= {"numPendingTests": 0, "numTodoTests": 0, "numTotalTestSuites": 2}
    data |= {"numFailedTestSuites": 0, "numPassedTestSuites": 2} | given
    later = {"snapshot": {"added": 0}} if version == 3 else {}
    status = "failed" if "failed" in statuses else "passed"
    file = {"name": "/work/a.test.ts", "status": status, "assertionResults": tests}
    found = samples.text(
        "jest-json", data | later | {"testResults": [file]}, "/work"
    ).tests
    counts = found.counts and (found.counts.passed, found.counts.failed)
    right = (statuses.count("passed"), statuses.count("failed"))
    assert_that(counts).is_equal_to(right if read else None)


def test_jest_retries_a_test_declared_to_fail() -> None:
    """Jest 30 writes both fields when test.failing succeeds on a retry."""
    case = {"status": "passed", "failing": True, "invocations": 2, "title": "twice"}
    suite = {"name": "a.test.js", "assertionResults": [case]}
    data = {"numTotalTests": 1, "testResults": [suite]}
    tests = samples.text("jest-json", data).tests
    assert_that(tests.counts.flaky).is_equal_to(1)
    assert_that(tests.counts.total).is_equal_to(1)
    retry = tests.flaky.tests[0]
    assert_that((retry.id, retry.attempts, retry.reason)).is_equal_to(
        ("twice", 2, "failing: true")
    )


@pytest.mark.parametrize("code", [None, 0])
def test_an_empty_vitest_report_can_still_say_it_failed(code: int | None) -> None:
    """A green or absent exit code cannot explain success: false."""
    path = samples.RUNNERS / "vitest/no-tests/vitest-report.json"
    tests = samples.read(path, exit_code=code).tests
    assert_that(tests.state).is_equal_to(declare.TestsState.PARTIAL)
    assert_that(tests.reason).contains("reports a failure")
    assert_that(samples.read(path, exit_code=1).tests.state).is_equal_to(
        declare.TestsState.NONE_FOUND
    )
