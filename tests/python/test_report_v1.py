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
from itertools import product
from pathlib import Path
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import codec, declare, measured, merge, model, results, table, tested, v1
from report_states import COVERAGE, PARTS, TESTS, part
from report_states import made as made_of

PLAYWRIGHT = sample.ROOT / "tests/fixtures/playwright/reports"
SCRIPT = """
set -euo pipefail
source "$LIB/testing.sh"
"""
Counts = tested.Counts
COUNT = len(sample.pythons())


@dataclass
class Case:
    """One run: its files, the shell call and the same run as results.v2."""

    call: str
    record: Any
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
    """Return a record written by one of today's runners."""
    source = model.Source(runner=runner, version="abc")
    return sample.record(tests, source=source, tool=measured.Tool(name=tool), **more)


def names(*tests: Any, omitted: int = 0) -> Any:
    """Return a list of named tests."""
    return tested.Named(tests=tests, omitted=omitted)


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
    "branches": {"total": 4, "covered": 1, "skipped": 0, "pct": 25},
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
            tested.Tests(
                state=declare.TestsState.COUNTED,
                counts=Counts(
                    passed=5,
                    failed=1,
                    skipped=2,
                    expected_failures=1,
                    unexpected_passes=1,
                ),
                errors=tested.Errors(tests=(), omitted=2, counted=2),
                expected_failures=names(
                    tested.Test(id="t.py::test_x", reason="assert 1 == 2\n + where")
                ),
                unexpected_passes=names(tested.Test(id="t.py::test_" + "y" * 600)),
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
                errors=tested.Errors(tests=(), omitted=1, counted=1),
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
                errors=tested.Errors(tests=(), omitted=1, counted=1),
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
                branches=figure(1, 4, "25"),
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
                plan=tested.Plan(planned=5, reported=4),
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
            replace(sample.counted(1), plan=tested.Plan(planned=1, reported=1)),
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
    derived = v1.to_v1(case.record)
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
    derived = json.loads(v1.to_v1(FLAKY.record))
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
    ("choice", "exit_code", "status", "passed"),
    [
        ("pass", 0, "passed", "true"),
        ("fail", 0, "failed", "false"),
        ("pass", 1, "failed", "false"),
    ],
)
def test_the_gate_and_the_aggregate_follow_the_callers_choice(
    choice: str, exit_code: int, status: str, passed: str, tmp_path: Path
) -> None:
    """A flaky test blocks when the caller chose so, and else it does not."""
    tests = sample.flaky_rule(sample.counted(4, flaky=1), choice)
    record = sample.record(tests, exit_code=exit_code)
    (tmp_path / "leg").mkdir()
    (tmp_path / "leg" / "results.json").write_text(v1.to_v1(record), "utf-8")
    gate = script("assert-required-check.sh", tmp_path, UPSTREAM_RESULT="success")
    red = status == "failed"
    assert_that(gate.returncode).described_as(gate.stdout).is_equal_to(int(red))
    (tmp_path / "output").unlink()
    merged = script("aggregate-results.sh", tmp_path)
    assert_that(merged.returncode).described_as(merged.stderr).is_equal_to(0)
    lines = (tmp_path / "output").read_text("utf-8").splitlines()
    assert_that(lines).contains(
        "tests-passed=5", "tests-failed=0", f"status={status}", f"passed={passed}"
    )


def status_of(record: Any) -> str:
    """Return the v1 status of a record."""
    return str(json.loads(v1.to_v1(record))["status"])


@pytest.mark.parametrize("state", ["counted", "none-found"])
def test_an_error_the_tool_does_not_count_makes_v1_failed(state: str) -> None:
    """A broken import is no test, but the run is not fine."""
    error = tested.Entry(id="tests/a.py", message="no module")
    errors = tested.Errors(tests=(error,), omitted=0, counted=0)
    tests = sample.counted(3) if state == "counted" else None
    tests = tests or sample.without_counts(state, None)
    record = sample.record(replace(tests, errors=errors))
    assert_that(status_of(record)).is_equal_to("failed")
    assert_that(json.loads(v1.to_v1(record))["counts"]["failed"]).is_equal_to(0)


def test_the_exact_verdict_replaces_todays_rounded_one(tmp_path: Path) -> None:
    """89.6 % of a shell run is shown as 90 and passed 90 until now."""
    rounded = Case(
        "tap_results_v1 a.tap >doc.json;"
        " results_v1_set_coverage doc.json 90; cat doc.json",
        None,
        {"a.tap": "1..1\nok 1 a\n"},
    )
    today = json.loads(run(rounded, tmp_path))
    coverage = sample.coverage("90", form="kcov", lines=figure(896, 1000, "89.6"))
    derived = json.loads(v1.to_v1(sample.record(sample.counted(1), coverage=coverage)))
    assert_that(derived["coverage"]).is_equal_to(today["coverage"])
    assert_that((today["status"], derived["status"])).is_equal_to(("passed", "failed"))


@pytest.mark.parametrize(
    ("covered", "total", "percent", "lines"),
    [
        (1, 200, "0.5", 0),  # one job: printf "%.0f" takes the even neighbour
        (1, 200, None, 1),  # merged shards: rounded half up
        (3, 200, "1.5", 2),
        (199, 200, None, 100),
    ],
)
def test_shell_coverage_is_rounded_as_today(
    covered: int, total: int, percent: str | None, lines: int
) -> None:
    """The two paths of today treat an exact half differently."""
    coverage = sample.coverage(form="kcov", lines=figure(covered, total, percent))
    value = json.loads(v1.to_v1(sample.record(coverage=coverage)))
    assert_that(value["coverage"]["lines"]).is_equal_to(lines)


def test_a_tiny_figure_keeps_plain_digits() -> None:
    """Today's readers take a number with an exponent for unreadable."""
    tiny = sample.coverage(form="coverage.py", lines=figure(1, 700_000_000))
    text = v1.to_v1(sample.record(coverage=tiny))
    assert_that(text).contains('"lines": 0.000000142857').does_not_contain("e-")


@pytest.mark.parametrize(
    ("on_empty", "expected"), [("fail", 0), ("not-applicable", None)]
)
def test_no_code_to_measure_follows_the_callers_choice(
    on_empty: str, expected: int | None
) -> None:
    """0 % by default, and no figure when the caller chose so, as today."""
    coverage = measured.Coverage(
        state=declare.CoverageState.NOTHING_TO_MEASURE,
        format="kcov",
        metrics=measured.Metrics(lines=figure(0, 0)),
        on_empty=declare.OnEmpty(on_empty),
    ).judged({declare.MetricName.LINES: "80"})
    value = json.loads(v1.to_v1(sample.record(coverage=coverage)))
    assert_that(value.get("coverage", {}).get("lines")).is_equal_to(expected)
    assert_that(value["status"]).is_equal_to("passed" if expected is None else "failed")


@pytest.mark.parametrize("python", sample.pythons(), ids=["this", "3.10"][:COUNT])
def test_the_whole_package_runs_isolated(python: str, tmp_path: Path) -> None:
    """Merge, decide and convert as a script on a runner does."""
    path = tmp_path / "record.json"
    path.write_text(codec.dumps(sample.leg("1", ("1",), group="shards")), "utf-8")
    code = (
        "from pathlib import Path; from report import codec, merge, results, table, v1;"
        "record = merge.shards([codec.loads(Path(sys.argv[2]).read_bytes())]);"
        "v1.to_v1(record);"
        "print(results.decide([table.Fact(record=record)]).headline)"
    )
    output = sample.isolated(python, code, str(path))
    assert_that(output).is_equal_to("All tests passed\n")


@pytest.mark.parametrize(
    "form", ["istanbul", "cobertura", "coverage.py", "lcov", "kcov"]
)
def test_nothing_measured_is_never_100_in_v1(form: str) -> None:
    """Istanbul and Cobertura write 100 for 0 of 0; v1 must not pass it on."""
    empty = figure(0, 0, "100")
    coverage = measured.Coverage(
        state=declare.CoverageState.NOTHING_TO_MEASURE,
        format=form,
        metrics=measured.Metrics(lines=empty, branches=empty),
    )
    value = json.loads(v1.to_v1(sample.record(coverage=coverage)))
    zero = {"lines": 0} if form in ("lcov", "kcov") else None
    assert_that(value.get("coverage")).is_equal_to(zero)
    some = sample.coverage(form=form, lines=figure(1, 2), branches=empty)
    value = json.loads(v1.to_v1(sample.record(coverage=some)))
    assert_that(list(value["coverage"])).is_equal_to(["lines"])


# A record that says one of these does not let v1 pass.
STOPS = (
    "unreadable",
    "not-finished",
    "no-report",
    "incomplete",
    "coverage-unreadable",
)


def test_v1_never_passes_what_the_record_does_not() -> None:
    """Every state, exit code and error: broken is an error, red is failed."""
    wrong = []
    for tests, coverage in product(TESTS, COVERAGE):
        for code in (None, 0, 3):
            record = made_of(tests, coverage, exit_code=code)
            if record is None:
                continue
            result = results.decide([table.Fact(record=record)])
            broken = record.tests.state in ("partial", "missing", "unreadable")
            broken |= record.coverage.state == "unreadable"
            broken |= tests == "not-a-test-job" and record.coverage.state == "missing"
            red = result.box == "failed"
            want = (
                {"error"} if broken else {"failed"} if red else {"passed", "no-tests"}
            )
            if result.state in STOPS:
                want = {"error"}
            if status_of(record) not in want:
                wrong.append(f"{tests}, {coverage}, {code}: {status_of(record)}")
    assert_that(wrong[:8]).described_as(f"{len(wrong)} wrong").is_empty()


@pytest.mark.parametrize("choice", ["pass", "fail"])
def test_v1_of_joined_shards_is_never_better_than_its_parts(choice: str) -> None:
    """Error is worse than failed, and failed is worse than the rest."""
    rank = {"error": 2, "failed": 1, "passed": 0, "no-tests": 0}
    wrong = []
    for pair in product(PARTS, repeat=2):
        for codes in product((None, 0, 3), repeat=2):
            parts = [
                part(str(i), sample.flaky_rule(PARTS[name], choice), exit_code=code)
                for i, (name, code) in enumerate(zip(pair, codes, strict=True), 1)
            ]
            joined = status_of(merge.shards(parts))
            worst = max((status_of(one) for one in parts), key=rank.__getitem__)
            if rank[joined] < rank[worst]:
                wrong.append(f"{pair}, {codes}: {joined} from {worst}")
    assert_that(wrong[:8]).described_as(f"{len(wrong)} wrong").is_empty()
