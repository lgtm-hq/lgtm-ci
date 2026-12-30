# SPDX-License-Identifier: MIT
"""results.v1 from results.v2 equals what today's scripts write (#2123).

Each case gives a tool's own files to the real shell functions and compares
their results.json with the one derived from the results.v2 of the same run.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import codec, declare, measured, model, v1

PLAYWRIGHT = sample.ROOT / "tests/fixtures/playwright/reports"
SCRIPT = """
set -euo pipefail
source "$LIB/testing.sh"
"""
Counts = model.Counts


@dataclass
class Case:
    """One run: its files, the shell call and the same run as results.v2."""

    call: str
    document: Any
    files: dict[str, str] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)


def run(case: Case, folder: Path) -> str:
    """Return the results.json that today's scripts write."""
    for name, content in case.files.items():
        (folder / name).write_text(content, "utf-8")
    env = {"PATH": os.environ["PATH"], "HOME": str(folder), "LIB": str(sample.LIB)}
    env |= {"RESULTS_SOURCE_VERSION": "abc", "LANG": "C.UTF-8"}
    env |= {"PLAYWRIGHT": str(PLAYWRIGHT)}
    done = subprocess.run(
        ["bash", "-c", SCRIPT + case.call],
        cwd=folder,
        env=env | case.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(0)
    return done.stdout


def made(runner: str, tool: str, tests: Any, **more: Any) -> Any:
    """Return a document written by one of today's runners."""
    source = model.Source(runner=runner, version="abc")
    return sample.document(tests, source=source, tool=measured.Tool(name=tool), **more)


def names(*tests: Any, omitted: int = 0) -> Any:
    """Return a list of named tests."""
    return model.Named(tests=tests, omitted=omitted)


def pytest_report(exit_code: int = 0, **summary: int) -> dict[str, str]:
    """Return the files of a pytest run with one expected failure and one pass."""
    tests = [
        {
            "nodeid": "t.py::test_x",
            "outcome": "xfailed",
            "call": {
                "outcome": "skipped",
                "crash": {"message": "assert 1 == 2\n + where"},
            },
        },
        {"nodeid": "t.py::test_" + "y" * 600, "outcome": "xpassed"},
    ]
    summary["total"] = sum(summary.values())
    report = {"summary": summary, "duration": 5.2504, "tests": tests}
    return {"report.json": json.dumps(report | {"exitcode": exit_code})}


COVERAGE_PY = {
    "covered_lines": 4,
    "num_statements": 6,
    "percent_covered": 62.5,
    "num_branches": 3,
    "covered_branches": 1,
}
LCOV = "SF:a\nLF:3\nLH:2\nFNF:7\nFNH:1\nend_of_record\n"
JUNIT = (
    '<testsuites time="1.2345"><testsuite name="s" tests="4" failures="1" '
    'errors="1" skipped="1"><testcase name="a"/><testcase name="b"><failure/>'
    '</testcase><testcase name="c"><error/></testcase><testcase name="d">'
    "<skipped/></testcase></testsuite></testsuites>\n"
)
VITEST = {
    "numTotalTests": 4,
    "numPassedTests": 3,
    "numFailedTests": 0,
    "numPendingTests": 1,
    "startTime": 1000,
    "endTime": 1750,
}
ISTANBUL = {
    "lines": {"total": 3, "covered": 2, "skipped": 0, "pct": 66.66},
    "statements": {"total": 3, "covered": 2, "skipped": 0, "pct": 66.66},
    "functions": {"total": 1, "covered": 1, "skipped": 0, "pct": 100},
    "branches": {"total": 0, "covered": 0, "skipped": 0, "pct": 100},
}


def figure(covered: int, total: int, percent: str | None = None) -> Any:
    """Return one coverage figure."""
    return measured.Metric(covered=covered, total=total, percent=percent)


CASES = {
    "pytest": Case(
        "pytest_results_v1 report.json coverage.json",
        made(
            "run-pytest",
            "pytest",
            model.Tests(
                state=declare.TestsState.COUNTED,
                counts=Counts(
                    passed=5,
                    failed=1,
                    skipped=2,
                    expected_failures=1,
                    unexpected_passes=1,
                ),
                errors=model.Errors(tests=(), omitted=2, counted=2),
                expected_failures=names(
                    model.Test(id="t.py::test_x", message="assert 1 == 2\n + where")
                ),
                unexpected_passes=names(model.Test(id="t.py::test_" + "y" * 600)),
            ),
            leg=model.Leg(leg_id="3.13", key="python-version"),
            timing=model.Timing(duration_ms=5250),
            exit_code=1,
            coverage=sample.coverage(
                form="coverage.py",
                lines=figure(4, 6),
                lines_and_branches=figure(5, 8, "62.5"),
                branches=figure(1, 3),
            ),
            artifacts=(
                model.Artifact(kind="report", path="report.json", name="up"),
                model.Artifact(kind="coverage", path="coverage.json"),
            ),
        ),
        pytest_report(1, passed=5, failed=1, error=2, skipped=2, xfailed=1, xpassed=1)
        | {"coverage.json": json.dumps({"totals": COVERAGE_PY})},
        {
            "EXIT_CODE": "1",
            "MATRIX_KEY": "python-version",
            "MATRIX_VALUE": "3.13",
            "RESULTS_ARTIFACTS": "report=report.json\ncoverage=coverage.json",
        },
    ),
    "pytest-no-report": Case(
        "pytest_results_v1 report.json",
        made("run-pytest", "pytest", sample.without_counts("missing"), exit_code=137),
        env={"EXIT_CODE": "137"},
    ),
    "pytest-stopped-after-passing": Case(
        "pytest_results_v1 report.json",
        made(
            "run-pytest",
            "pytest",
            sample.counted(2, expected_failures=0, unexpected_passes=0),
            exit_code=3,
            timing=model.Timing(duration_ms=5250),
        ),
        pytest_report(3, passed=2),
        {"EXIT_CODE": "3"},
    ),
    "nextest": Case(
        "junit_results_v1 junit.xml lcov.info",
        made(
            "run-rust-nextest",
            "cargo-nextest",
            replace(
                sample.counted(1, 1, 1),
                errors=model.Errors(tests=(), omitted=1, counted=1),
            ),
            timing=model.Timing(duration_ms=1235),
            exit_code=100,
            coverage=sample.coverage(lines=figure(2, 3), functions=figure(1, 7)),
        ),
        {"junit.xml": JUNIT, "lcov.info": LCOV},
        {
            "RESULTS_TOOL": "cargo-nextest",
            "RESULTS_RUNNER": "run-rust-nextest",
            "EXIT_CODE": "100",
        },
    ),
    "junit-unreadable": Case(
        "junit_results_v1 junit.xml",
        made("run-junit", "junit", sample.without_counts("unreadable")),
        {"junit.xml": "no xml"},
    ),
    "lcov-without-lines": Case(
        "junit_results_v1 junit.xml lcov.info",
        made(
            "run-junit",
            "junit",
            replace(
                sample.counted(1, 1, 1),
                errors=model.Errors(tests=(), omitted=1, counted=1),
            ),
            timing=model.Timing(duration_ms=1235),
            coverage=measured.Coverage(
                state=declare.CoverageState.NOTHING_TO_MEASURE,
                format="lcov",
                metrics=measured.Metrics(lines=figure(0, 0)),
            ),
        ),
        {"junit.xml": JUNIT, "lcov.info": "SF:a\nLF:0\nLH:0\nend_of_record\n"},
    ),
    "vitest": Case(
        "vitest_results_v1 report.json summary.json",
        made(
            "run-vitest",
            "vitest",
            sample.counted(3, 0, 1),
            timing=model.Timing(duration_ms=750),
            exit_code=0,
            coverage=sample.coverage(
                form="istanbul",
                lines=figure(2, 3, "66.66"),
                statements=figure(2, 3, "66.66"),
                functions=figure(1, 1, "100"),
                branches=figure(0, 0, "100"),
            ),
        ),
        {
            "report.json": json.dumps(VITEST),
            "summary.json": json.dumps({"total": ISTANBUL}),
        },
        {"EXIT_CODE": "0"},
    ),
    "vitest-no-tests": Case(
        "vitest_results_v1 report.json",
        made(
            "run-vitest",
            "vitest",
            sample.without_counts("none-found", None),
            exit_code=0,
        ),
        {"report.json": json.dumps({"numTotalTests": 0})},
        {"EXIT_CODE": "0"},
    ),
    "playwright": Case(
        'playwright_results_v1 "$PLAYWRIGHT/json-passing.json"',
        made(
            "run-playwright-tests",
            "playwright",
            sample.counted(1, 0, 1),
            timing=model.Timing(duration_ms=532),
            exit_code=0,
        ),
        env={"EXIT_CODE": "0"},
    ),
    "playwright-expected-failures": Case(
        'playwright_results_v1 "$PLAYWRIGHT/json-expected-failures.json"',
        made(
            "run-playwright-tests",
            "playwright",
            sample.counted(1, 1, 1, expected_failures=2),
            timing=model.Timing(duration_ms=1000),
            exit_code=1,
        ),
        env={"EXIT_CODE": "1"},
    ),
    "playwright-broken": Case(
        'playwright_results_v1 "$PLAYWRIGHT/json-malformed.json"',
        made(
            "run-playwright-tests",
            "playwright",
            sample.without_counts("unreadable"),
            exit_code=1,
        ),
        env={"EXIT_CODE": "1"},
    ),
    "bats-shards-incomplete": Case(
        "tap_results_v1 a.tap b.tap",
        made(
            "run-bats-tests",
            "bats",
            replace(
                sample.counted(2, 1, 1),
                state=declare.TestsState.PARTIAL,
                reason="shard 3 did not finish",
                plan=model.Plan(planned=5, reported=4),
            ),
            timing=model.Timing(duration_ms=12),
        ),
        {
            "a.tap": "1..3\nok 1 a\nnot ok 2 b\n",
            "b.tap": "1..2\nok 1 c\nok 2 d # skip x\n",
        },
        {"RESULTS_INCOMPLETE": "shard 3 did not finish", "TESTS_DURATION_MS": "12"},
    ),
    "gate-failed": Case(
        "tap_results_v1 a.tap >doc.json; results_v1_set_coverage doc.json 67;"
        " results_v1_set_status doc.json failed; cat doc.json",
        made(
            "run-bats-tests",
            "bats",
            replace(sample.counted(1), plan=model.Plan(planned=1, reported=1)),
            coverage=sample.coverage("80", form="kcov", lines=figure(2, 3)),
        ),
        {"a.tap": "1..1\nok 1 a\n"},
    ),
    "coverage-unreadable": Case(
        "tap_results_v1 a.tap >doc.json; "
        "results_v1_set_coverage doc.json invalid 2>/dev/null; cat doc.json",
        made(
            "run-bats-tests",
            "bats",
            sample.counted(1),
            coverage=measured.Coverage(
                state=declare.CoverageState.UNREADABLE, reason="no number"
            ),
        ),
        {"a.tap": "1..1\nok 1 a\n"},
    ),
    "coverage-job": Case(
        "RESULTS_STATUS=passed results_v1_build",
        made(
            "collect-coverage",
            "coverage",
            sample.without_counts("not-a-test-job", None),
            coverage=sample.coverage(
                "50", form="cobertura", lines=measured.Metric(percent="83.33")
            ),
        ),
        env={
            "RESULTS_TOOL": "coverage",
            "RESULTS_RUNNER": "collect-coverage",
            "COVERAGE_LINES": "83.33",
        },
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_v1_equals_what_the_scripts_write(name: str, tmp_path: Path) -> None:
    """Every field is equal, and the digits of a percentage are too."""
    case = CASES[name]
    today = run(case, tmp_path)
    derived = v1.to_v1(case.document)
    digits: dict[str, Any] = {"parse_float": str}
    assert_that(json.loads(derived, **digits)).is_equal_to(json.loads(today, **digits))


FLAKY = Case(
    'playwright_results_v1 "$PLAYWRIGHT/json-mixed.json"',
    made(
        "run-playwright-tests",
        "playwright",
        sample.counted(1, 1, 1, flaky=1),
        timing=model.Timing(duration_ms=2375),
        exit_code=1,
    ),
    env={"EXIT_CODE": "1"},
)


def test_a_flaky_test_is_the_one_count_that_differs(tmp_path: Path) -> None:
    """Today Playwright's flaky test is a failed one; here it passed in the end."""
    today = json.loads(run(FLAKY, tmp_path))
    derived = json.loads(v1.to_v1(FLAKY.document))
    assert_that(today["counts"]).is_equal_to(
        {"passed": 1, "failed": 2, "skipped": 1, "total": 4}
    )
    assert_that(derived["counts"]).is_equal_to(
        {"passed": 2, "failed": 1, "skipped": 1, "total": 4}
    )
    assert_that(derived | {"counts": 0}).is_equal_to(today | {"counts": 0})


def script(name: str, folder: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run one of today's readers of results.json."""
    return subprocess.run(
        ["bash", str(sample.ROOT / "scripts/ci/actions" / name)],
        env={
            "PATH": os.environ["PATH"],
            "LANG": "C.UTF-8",
            "RESULTS_DIR": str(folder),
            "GITHUB_OUTPUT": str(folder / "output"),
        }
        | env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("exit_code", "status", "passed"), [(0, "passed", "true"), (1, "failed", "false")]
)
def test_the_gate_and_the_aggregate_follow_the_tool_on_a_flaky_test(
    exit_code: int, status: str, passed: str, tmp_path: Path
) -> None:
    """Green stays green, and a tool told to fail on flaky tests stays red."""
    document = sample.document(sample.counted(4, flaky=1), exit_code=exit_code)
    (tmp_path / "leg").mkdir()
    (tmp_path / "leg" / "results.json").write_text(v1.to_v1(document), "utf-8")
    gate = script("assert-required-check.sh", tmp_path, UPSTREAM_RESULT="success")
    assert_that(gate.returncode).described_as(gate.stdout).is_equal_to(exit_code)
    (tmp_path / "output").unlink()
    merged = script("aggregate-results.sh", tmp_path)
    assert_that(merged.returncode).described_as(merged.stderr).is_equal_to(0)
    lines = (tmp_path / "output").read_text("utf-8").splitlines()
    assert_that(lines).contains(
        "tests-passed=5", "tests-failed=0", f"status={status}", f"passed={passed}"
    )


@pytest.mark.parametrize("name", CASES)
def test_v1_survives_the_way_through_v2(name: str) -> None:
    """from_v1 loses only the counts of an error, and its document is valid."""
    before = json.loads(v1.to_v1(CASES[name].document))
    if name == "coverage-unreadable":
        before["counts"] = {"passed": 0, "failed": 0, "skipped": 0, "total": 0}
    document: Any = v1.from_v1(json.dumps(before))
    assert_that(codec.loads(codec.dumps(document))).is_equal_to(document)
    after = json.loads(v1.to_v1(document))
    assert_that(after).is_equal_to(before)


def old(**changes: Any) -> dict[str, Any]:
    """Return a small results.v1 document with some fields changed."""
    return {
        "tool": "pytest",
        "status": "passed",
        "counts": {"passed": 3, "failed": 0, "skipped": 1, "total": 5},
        "duration_ms": 0,
        "artifacts": [{"kind": "coverage", "path": "coverage.json"}],
        "source": {"runner": "run-pytest", "version": "abc"},
        "coverage": {"lines": 62.5, "branches": 50},
    } | changes


def test_v2_from_v1_names_what_v1_leaves_open() -> None:
    """The rest of the total, the unknown time and the unnamed failures."""
    given = old(
        status="failed", counts={"passed": 1, "failed": 2, "skipped": 0, "total": 4}
    )
    document: Any = v1.from_v1(json.dumps(given))
    assert_that(document.tests.counts.other).is_equal_to(1)
    assert_that(document.tests.failed).is_none()
    assert_that(document.timing).is_none()
    assert_that(document.run).is_none()


@pytest.mark.parametrize(
    ("changes", "metric"),
    [
        ({}, "lines_and_branches"),
        ({"artifacts": [{"kind": "coverage", "path": "c.xml"}]}, "lines"),
        ({"coverage": {"lines": 62.5}}, "lines"),
        ({"tool": "vitest"}, "lines"),
        ({"artifacts": []}, None),
        ({"source": {"runner": "aggregate-results", "version": "a"}}, None),
    ],
)
def test_pythons_lines_get_their_true_name(
    changes: dict[str, Any], metric: str | None
) -> None:
    """A figure whose meaning is unknown is left out with a reason."""
    coverage: Any = v1.from_v1(json.dumps(old(**changes))).coverage
    if metric is None:
        assert_that(coverage.metrics).is_none()
        assert_that(coverage.reason).is_not_empty()
    else:
        assert_that(getattr(coverage.metrics, metric).percent).is_equal_to("62.5")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"tool": "osv-scanner"}, "an audit holds findings"),
        ({"status": "fine"}, "'fine' is no results.v1 status"),
        ({"status": "no-tests"}, "no-tests contradicts the counts"),
        ({"counts": {"passed": 1}}, "$.failed: expected a whole number"),
        ({"counts": None}, "$.passed: expected a whole number"),
        (
            {"counts": {"passed": 3, "failed": 0, "skipped": 0, "total": 2}},
            "more than their total",
        ),
        (
            {"counts": {"passed": 3, "failed": 1, "skipped": 0, "total": 4}},
            "passed contradicts the counts",
        ),
        ({"duration_ms": -1}, "$.duration_ms"),
        ({"coverage": {"lines": 101}}, "$.coverage.metrics.lines.percent: must match"),
        ({"coverage": {"lines": "x"}}, "$.coverage.lines: expected a number"),
        ({"coverage": {"lines": True}}, "$.coverage.lines: expected a number"),
        ({"source": None}, "$.source: expected an object"),
        ({"matrix": {"key": "a"}}, "$.leg.leg_id: expected text, got null"),
        ({"expected_failures": {"tests": [{"id": "a"}]}}, "$.tests.expected_failures"),
    ],
)
def test_a_wrong_v1_document_is_refused(changes: dict[str, Any], message: str) -> None:
    """The error says what is wrong."""
    with pytest.raises(codec.DocumentError) as caught:
        v1.from_v1(json.dumps(old(**changes)))
    assert_that(str(caught.value)).contains(message)


def test_v1_that_is_no_object_is_refused() -> None:
    """A list is no document."""
    with pytest.raises(codec.DocumentError, match="expected an object"):
        v1.from_v1("[]")


def test_a_failure_v1_does_not_explain_keeps_the_run_red() -> None:
    """A gate failed after the tests passed; v1 has no field for it."""
    document: Any = v1.from_v1(json.dumps(old(status="failed")))
    assert_that(document.failed_step.name).is_equal_to("a later check")
    assert_that(json.loads(v1.to_v1(document))["status"]).is_equal_to("failed")
