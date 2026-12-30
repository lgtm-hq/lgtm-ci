# SPDX-License-Identifier: MIT
"""Percentages of JSON coverage reports that jq or the report blurs (#1720).

jq prints a number below 0.0001 as ``1e-05`` or ``1E-7``, which no consumer
reads: such a line coverage counts as 0, as a branch coverage already did
(#2110). Two branch percentages in one coverage.py report must agree.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from assertpy import assert_that

pytestmark = pytest.mark.skipif(
    shutil.which("jq") is None,
    reason="the coverage scripts need jq",
)

ROOT = Path(__file__).resolve().parents[2]
TESTING = ROOT / "scripts" / "ci" / "lib" / "testing"
ABSENT = object()
#: One covered line in ten million, as a per-file Istanbul report holds it.
ISTANBUL_MAP = {"a.js": {"lines": {"total": 10**7, "covered": 1, "pct": 0}}}
READ_METRICS = (
    'source "$1/coverage/metrics.sh"; coverage_metrics_read "$2"; '
    'echo "$COVERAGE_METRIC_LINES|$COVERAGE_METRIC_BRANCHES"'
)


def _bash(program: str, tmp_path: Path, report: object) -> str:
    """Run a bash program with the library folder and a report; return its output."""
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    result = subprocess.run(
        ["bash", "-c", program, "bash", str(TESTING), str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _totals(**values: float) -> dict[str, dict[str, float]]:
    """Return a coverage.py report with these totals."""
    return {"totals": {"percent_covered": 90, **values}}


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        pytest.param(_totals(percent_covered=1e-07), "0|n/a", id="coverage-py"),
        pytest.param(_totals(percent_covered=0.0001), "0.0001|n/a", id="smallest-kept"),
        pytest.param({"coverage": 1e-07}, "0|n/a", id="generic-json"),
        pytest.param(ISTANBUL_MAP, "0|n/a", id="istanbul-map"),
    ],
)
def test_a_tiny_line_percentage_reads_as_zero(
    tmp_path: Path,
    report: object,
    expected: str,
) -> None:
    """The gate gets a plain decimal, never scientific notation."""
    assert_that(_bash(READ_METRICS, tmp_path, report)).is_equal_to(expected)


def test_the_pytest_parsers_read_a_tiny_line_percentage_as_zero(tmp_path: Path) -> None:
    """The results document and the older parser get 0 too."""
    program = (
        'source "$1/parse/pytest.sh"; pytest_coverage_metrics "$2"; '
        'echo "$COVERAGE_LINES"; parse_pytest_coverage "$2"; echo "$COVERAGE_PERCENT"'
    )
    lines = _bash(program, tmp_path, _totals(percent_covered=1e-07)).splitlines()
    assert_that(lines).is_equal_to(["0", "0"])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(-5, "invalid", id="negative"),
        pytest.param(-1e-07, "invalid", id="tiny-negative"),
        pytest.param(500, "invalid", id="above-100"),
        pytest.param("oops", "invalid", id="text"),
        pytest.param(None, "invalid", id="null"),
        pytest.param(False, "invalid", id="false"),
        pytest.param(True, "invalid", id="true"),
        pytest.param(ABSENT, "0", id="absent-stays-0"),
    ],
)
def test_the_older_pytest_parser_never_turns_an_invalid_percentage_into_zero(
    tmp_path: Path,
    value: object,
    expected: str,
) -> None:
    """Only totals without the key are 0, as before."""
    program = (
        'source "$1/parse/pytest.sh"; parse_pytest_coverage "$2"; '
        'echo "$COVERAGE_PERCENT"'
    )
    totals = {} if value is ABSENT else {"percent_covered": value}
    assert_that(_bash(program, tmp_path, {"totals": totals})).is_equal_to(expected)


def test_the_older_pytest_parser_refuses_a_report_without_totals(
    tmp_path: Path,
) -> None:
    """A bare null or an empty object holds no measurement."""
    program = (
        'source "$1/parse/pytest.sh"; parse_pytest_coverage "$2"; '
        'echo "$COVERAGE_PERCENT"'
    )
    reports: list[object] = [None, {}]
    for report in reports:
        assert_that(_bash(program, tmp_path, report)).is_equal_to("invalid")


def test_the_shared_reader_keeps_a_negative_number(tmp_path: Path) -> None:
    """It rounds only a tiny number from 0 up, whatever its callers check."""
    program = 'source "$1/coverage/extract.sh"; _json_one_value .value "$2"'
    assert_that(_bash(program, tmp_path, {"value": -5})).is_equal_to("-5")
    assert_that(_bash(program, tmp_path, {"value": 1e-07})).is_equal_to("0")


@pytest.mark.parametrize(
    ("current", "legacy", "expected"),
    [
        pytest.param(66.67, 67, "90|66.67", id="one-is-rounded"),
        pytest.param(70, 70, "90|70", id="equal"),
        pytest.param(90, 10, "90|invalid", id="contradict"),
        pytest.param(67.2, 66.6, "90|invalid", id="just-too-far"),
    ],
)
def test_two_branch_percentages_must_agree(
    tmp_path: Path,
    current: float,
    legacy: float,
    expected: str,
) -> None:
    """Without counts to judge them by, they may differ by rounding only."""
    report = _totals(percent_branches_covered=current, percent_covered_branches=legacy)
    assert_that(_bash(READ_METRICS, tmp_path, report)).is_equal_to(expected)
