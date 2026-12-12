# SPDX-License-Identifier: MIT
"""The JUnit report run-pytest adds changes nothing else about the run (#1833).

run-pytest adds ``--junitxml=<file> -o junit_family=xunit1`` (see
``test_run_pytest.bats``). These tests run this environment's real pytest on
``tests/fixtures/pytest-junit-family`` three ways: as the run was before
(no report), with the report in pytest's default family (xunit2), and with
the options run-pytest adds. ``record_property`` warns under xunit2 once a
report is on, which changes the JSON report's warnings and fails a run under
``-W error``; under xunit1 it does not. The JUnit reader and the reason
lookup read the xunit1 report as they read xunit2.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SUITE = PROJECT_ROOT / "tests/fixtures/pytest-junit-family"
#: What run-pytest.sh adds for its own report, after --junitxml=<file>.
ADDED_FAMILY = ("-o", "junit_family=xunit1")
WARNING = "record_property is incompatible with junit_family"
#: The suite's record_property tests: they pass, or fail as expected.
RECORD_PROPERTY = ("-k", "test_passes or test_marker")


def _pytest(*args: str) -> subprocess.CompletedProcess[str]:
    """Run pytest on the fixture suite with ``args``, isolated from the repo."""
    env = {k: v for k, v in os.environ.items() if k not in {"PYTEST_ADDOPTS"}}
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "--rootdir",
            str(SUITE),
            "-c",
            os.devnull,
            "-rw",
            "pkg",
            *args,
        ],
        cwd=SUITE,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _ways(tmp_path: Path) -> dict[str, tuple[str, ...]]:
    """Return the arguments of each way to run the suite."""
    return {
        "before": (),
        "xunit2": (f"--junitxml={tmp_path / 'x2.xml'}",),
        "added": (f"--junitxml={tmp_path / 'x1.xml'}", *ADDED_FAMILY),
    }


@pytest.mark.parametrize("strict", [False, True], ids=["warnings", "W-error"])
def test_added_report_keeps_the_exit_status_and_warnings(
    tmp_path: Path,
    strict: bool,
) -> None:
    """With the added options the run matches the run without a report."""
    extra = (*RECORD_PROPERTY, "-W", "error") if strict else RECORD_PROPERTY
    results = {}
    for way, args in _ways(tmp_path).items():
        results[way] = _pytest(*args, *extra)
    before, xunit2, added = results["before"], results["xunit2"], results["added"]
    assert_that(before.returncode).is_equal_to(0)
    assert_that(added.returncode).is_equal_to(before.returncode)
    assert_that(WARNING in added.stdout).is_equal_to(WARNING in before.stdout)
    assert_that(before.stdout).does_not_contain(WARNING)
    # The default family is what the options avoid.
    if strict:
        assert_that(xunit2.returncode).is_not_equal_to(before.returncode)
    else:
        assert_that(xunit2.stdout).contains(WARNING)


def _bash(function: str, *args: str) -> str:
    """Run a parse.sh function and return its standard output."""
    script = f'source scripts/ci/lib/testing/parse.sh && {function} "$@"'
    completed = subprocess.run(
        ["bash", "-c", script, "bash", *args],
        cwd=PROJECT_ROOT,
        env={**os.environ, "RESULTS_SOURCE_VERSION": "t"},
        capture_output=True,
        text=True,
        check=True,
    )
    return completed.stdout


def _reports(tmp_path: Path) -> dict[str, Path]:
    """Write the suite's JUnit report in both families and return them."""
    reports = {}
    for family in ("xunit1", "xunit2"):
        path = tmp_path / f"{family}.xml"
        _pytest(f"--junitxml={path}", "-o", f"junit_family={family}")
        reports[family] = path
    return reports


def test_reasons_are_the_same_in_both_families(tmp_path: Path) -> None:
    """The reason lookup reads every expected-failure shape from xunit1."""
    reports = _reports(tmp_path)
    reasons = {
        family: json.loads(_bash("junit_xfail_reasons", str(path)))
        for family, path in reports.items()
    }
    assert_that(reasons["xunit1"]).is_equal_to(reasons["xunit2"])
    # Whether the failed call's teardown entry is listed depends on the
    # pytest version; it is the same in both families either way.
    assert_that(reasons["xunit1"]).contains_entry(
        {"pkg.test_family::test_marker": "marker reason"},
        {"pkg.test_family::test_not_run": "[NOTRUN] not run"},
        {"pkg.test_family::test_imperative": "imperative reason"},
        {"pkg.test_family::test_teardown": "teardown reason"},
        {"pkg.test_family.TestClass::test_param[1]": "param reason"},
        {"pkg.test_family.TestClass::test_param[2]": "param reason"},
    )


def test_counts_are_the_same_in_both_families(tmp_path: Path) -> None:
    """The JUnit reader accepts the xunit1 report, teardown shapes included."""
    documents: dict[str, Any] = {
        family: json.loads(_bash("junit_results_v1", str(path)))
        for family, path in _reports(tmp_path).items()
    }
    assert_that(documents["xunit1"]["counts"]).is_equal_to(
        documents["xunit2"]["counts"],
    )
    assert_that(documents["xunit1"]["counts"]).is_equal_to(
        {"passed": 3, "failed": 1, "skipped": 0, "total": 11, "xfailed": 7},
    )
