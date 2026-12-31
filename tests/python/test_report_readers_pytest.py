# SPDX-License-Identifier: MIT
"""The reader of pytest's JSON report (#2123)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
import report_samples as samples
from assertpy import assert_that
from report import declare

Change = Callable[[dict[str, Any]], object]


def _pytest(change: Change) -> Any:
    """Read the mixed pytest report after one change."""
    return samples.changed("pytest", "failed/pytest-report.json", change)


def test_pytest_says_why_and_with_which_exit_code() -> None:
    """Reasons, messages, the end and the exit code are the file's own."""
    got = samples.read(samples.RUNNERS / "pytest/failed/pytest-report.json")
    tests = got.tests
    assert_that(tests.skipped.tests[0].reason).is_equal_to(
        "Skipped: not on this platform"
    )
    assert_that(tests.failed.tests[0].message).is_equal_to(
        "assert 4 == 5\n +  where 4 = add(2, 2)"
    )
    assert_that(tests.errors.tests[0].message).is_equal_to(
        "RuntimeError: the fixture could not be set up"
    )
    assert_that(got.exit_code).is_equal_to(1)
    assert_that(got.timing.finished).is_equal_to("2026-12-30T08:13:15.860506Z")
    assert_that(got.timing.duration_ms).is_equal_to(110)
    assert_that(got.timing.reported).is_equal_to("0.10962796211242676")


def test_pytest_takes_versions_only_when_they_are_there() -> None:
    """pytest-metadata adds them; without it they are unknown."""
    assert_that(_pytest(lambda data: None).tool).is_none()
    metadata = {"Python": "3.13.1", "Packages": {"pytest": "9.2.0"}}
    got = _pytest(lambda data: data.update(environment=metadata))
    assert_that((got.tool.name, got.tool.version)).is_equal_to(("pytest", "9.2.0"))
    assert_that(got.runtime.version).is_equal_to("3.13.1")


def test_pytest_names_collected_tests_that_did_not_run() -> None:
    """After an import error nothing ran; deselected tests are no gap."""
    tests = samples.read(
        samples.RUNNERS / "pytest/import-error/pytest-report.json"
    ).tests
    assert_that(tests.state).is_equal_to(declare.TestsState.PARTIAL)
    assert_that(tests.reason).is_equal_to("2 of 2 collected tests did not run")
    more = _pytest(lambda data: data["summary"].update(collected=9, deselected=3))
    assert_that(more.tests.state).is_equal_to(declare.TestsState.COUNTED)


def test_pytest_line_is_in_the_tests_own_file() -> None:
    """A crash in a helper names the calling line, one in a package the test."""

    def helper(data: dict[str, Any]) -> None:
        """Move the crash into a helper that the test called."""
        call = data["tests"][2]["call"]
        call["crash"]["path"] = "/work/helpers.py"
        call["crash"]["lineno"] = 3
        call["traceback"].append({"path": "helpers.py", "lineno": 3, "message": ""})

    def package(data: dict[str, Any]) -> None:
        """Leave only a place in an installed package."""
        call = data["tests"][2]["call"]
        call["crash"]["path"] = "/work/.venv/lib/python3.13/site-packages/x.py"
        call["traceback"] = []

    for change, line in ((helper, 25), (package, 23)):
        test = _pytest(change).tests.failed.tests[0]
        assert_that((test.file, test.line)).is_equal_to(("tests/test_mixed.py", line))


def test_pytest_keeps_an_outcome_it_does_not_know() -> None:
    """A plugin's own outcome is counted as another one, never as passed."""

    def rename(data: dict[str, Any]) -> None:
        """Give the first test the outcome of a plugin."""
        data["tests"][0]["outcome"] = "quarantined"
        data["summary"].update(passed=1, quarantined=1)

    counts = _pytest(rename).tests.counts
    assert_that((counts.passed, counts.other)).is_equal_to((1, 1))


def test_a_pytest_error_is_never_lost() -> None:
    """An error whose stage the file does not say is an error all the same."""

    def silent(data: dict[str, Any]) -> None:
        """Take the failed set-up out of the test that has it."""
        data["tests"][5]["setup"] = {"outcome": "passed"}

    errors = _pytest(silent).tests.errors
    assert_that((errors.number, errors.counted)).is_equal_to((1, 1))


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda d: d["tests"].pop(), "summary.total=6"),
        (lambda d: d["summary"].update(failed=2), "summary.failed=2"),
        (lambda d: d.pop("summary"), "summary is missing"),
        (lambda d: d["tests"][0].pop("nodeid"), "nodeid is missing"),
    ],
)
def test_a_report_that_contradicts_itself_is_refused(
    change: Change, reason: str
) -> None:
    """The reason names the file and the total that does not fit."""
    tests = _pytest(change).tests
    assert_that(tests.state).is_equal_to(declare.TestsState.UNREADABLE)
    assert_that(tests.reason).starts_with("made-up: ").contains(reason)


@pytest.mark.parametrize("code", [None, 0])
@pytest.mark.parametrize("failure", [1, 2, 3, 4])
def test_a_second_pytest_file_cannot_hide_a_nonzero_exit(
    code: int | None, failure: int
) -> None:
    """No overall exit code can be inferred from two separate invocations."""
    folder = samples.RUNNERS / "pytest"
    files = [
        (case, (folder / case / "pytest-report.json").read_bytes())
        for case in ("no-tests", "passed")
    ]
    empty = json.loads(files[0][1])
    empty["exitcode"] = failure
    files[0] = ("no-tests", json.dumps(empty).encode())
    got = samples.readers.read(samples.readers.Format.PYTEST, files, exit_code=code)
    assert_that(got.exit_code).is_none()
    assert_that(got.tests.state).is_equal_to(declare.TestsState.PARTIAL)
    assert_that(got.tests.reason).contains(f"exit code {failure}")
    assert_that(got.tests.counts.passed).is_greater_than(0)


@pytest.mark.parametrize(("failed", "errors"), [(1, 0), (0, 1), (0, 0)])
def test_a_summary_without_names_explains_the_exit_code(
    failed: int, errors: int
) -> None:
    """``--json-report-summary`` lists no test; only a code nobody explains is open."""
    raw = (samples.RUNNERS / "pytest/passed/pytest-report.json").read_bytes()
    data = json.loads(raw)
    summary = {"passed": 1, "failed": failed, "error": errors}
    data |= {"summary": summary | {"total": 1 + failed + errors}, "exitcode": 1}
    del data["tests"]
    files = [("a.json", json.dumps(data).encode()), ("b.json", raw)]
    tests = samples.readers.read(samples.readers.Format.PYTEST, files).tests
    state = "counted" if failed or errors else "partial"
    assert_that((str(tests.state), tests.counts.failed)).is_equal_to((state, failed))


@pytest.mark.parametrize("code", [None, 0])
def test_exit_five_with_three_passes_is_not_an_empty_summary(code: int | None) -> None:
    """A second passing file cannot hide a contradictory summary without names."""
    raw = (samples.RUNNERS / "pytest/passed/pytest-report.json").read_bytes()
    summary = {"total": 3, "passed": 3}
    first = json.dumps({"summary": summary, "exitcode": 5}).encode()
    files = [("summary.json", first), ("passed.json", raw)]
    tests = samples.readers.read(
        samples.readers.Format.PYTEST, files, exit_code=code
    ).tests
    assert_that(str(tests.state)).is_equal_to("partial")
    assert_that(tests.reason).contains("exit code 5")
    assert_that(tests.counts.passed).is_equal_to(5)
