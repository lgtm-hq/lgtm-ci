# SPDX-License-Identifier: MIT
"""What a rich coverage table may hide, through the publisher's real steps (#1787).

Round 3 of the #1787 review, each case run through ``publisher_run``:

- A green job whose tests failed: results.json, a JUnit report and direct
  counts each keep the failed test summary above the labelled coverage table.
  Only a successful job whose counts are real and passing posts the table
  alone.
- JUnit reports are read from a new directory under the runner's temporary
  directory: a junit-download directory in the checkout never stands in for a
  missing upload or completes a partial one.
- Omitted count inputs are no counts, not zeroes: a coverage-only caller keeps
  the producer's status and an unavailable note above the table, with no total
  and no zero-count history; given zeroes still render as measured.
- ``test-counts-unavailable`` after success keeps its notice above the table.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that
from publisher_run import (
    FIXTURES,
    POST_FILE,
    POST_TABLE,
    Run,
    assert_no_post,
    facade_context,
    istanbul_summary,
    job_outputs,
    run_direct,
    run_publisher,
)

COVERAGE_FILE = "coverage/coverage-summary.json"
GENERATE_ID = "generate-test-summary"
TABLE_PASSED = "### 📊 Coverage status: ✅ PASSED"
FAILED_JUNIT = (
    '<testsuite name="s" tests="3" failures="1">'
    '<testcase classname="c" name="a"/><testcase classname="c" name="b"/>'
    '<testcase classname="c" name="d"><failure message="boom"/></testcase>'
    "</testsuite>\n"
)
PASSED_JUNIT = (
    '<testsuite name="s" tests="1"><testcase classname="c" name="a"/></testsuite>\n'
)


def _rich(**given: Any) -> dict[str, Any]:
    """A direct caller's with: for a rich coverage comment, threshold 80."""
    return {
        "test-suite-name": "UI Tests",
        "comment-marker": "ui-tests",
        "rich-coverage-comment": True,
        "coverage-enabled": True,
        "coverage-artifact-name": "ui-coverage",
        "coverage-file": COVERAGE_FILE,
        "coverage-format": "istanbul",
        "coverage-threshold": "80",
    } | given


def _coverage(tmp_path: Path) -> dict[str, dict[str, Path]]:
    """The coverage artifact: a 100% Istanbul summary."""
    return {"ui-coverage": {COVERAGE_FILE: istanbul_summary(tmp_path, 100)}}


def _xml(tmp_path: Path, name: str, body: str) -> Path:
    """Write a JUnit report and return its path."""
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def _assert_failed_above_table(run: Run, *counts: str) -> None:
    """The failed test summary heads the comment; the table follows, labelled."""
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.output("compose", "mode")).is_equal_to("combined")
    assert_that(run.posted_by).is_equal_to(POST_FILE)
    comment = run.comment
    assert_that(comment).contains("### 📊 Status: ❌ FAILED", *counts, TABLE_PASSED)
    assert_that(comment).does_not_contain("### 📊 Status: ✅ PASSED")
    assert_that(comment.index("❌ FAILED")).is_less_than(comment.index(TABLE_PASSED))


def test_results_document_with_failures_behind_a_green_job(tmp_path: Path) -> None:
    """results.json with 2 failed of 13 and job-result success: not the table alone."""
    artifacts = _coverage(tmp_path) | {
        "ui-results": {"results.json": FIXTURES / "results" / "valid-full.json"}
    }
    given = _rich(
        **{
            "results-artifact-pattern": "ui-results",
            "results-expected-count": "1",
            "job-result": "success",
        }
    )
    run = run_direct(tmp_path / "run", given, artifacts)
    _assert_failed_above_table(run, "| Failed | 2 |", "| **Total** | **13** |")


def test_junit_report_with_a_failure_behind_a_green_job(tmp_path: Path) -> None:
    """A JUnit report with a failed case on a green job: not the table alone."""
    report = _xml(tmp_path, "failed.xml", FAILED_JUNIT)
    artifacts = _coverage(tmp_path) | {"reports": {"report.xml": report}}
    given = _rich(**{"junit-artifact": "reports", "job-result": "success"})
    run = run_direct(tmp_path / "run", given, artifacts)
    _assert_failed_above_table(run, "| Failed | 1 |", "| **Total** | **3** |")


def test_direct_counts_with_a_failure_behind_a_green_job(tmp_path: Path) -> None:
    """Direct counts 2 passed, 1 failed, 3 total on a green job: not the table alone."""
    given = _rich(
        **{
            "tests-passed": "2",
            "tests-failed": "1",
            "tests-total": "3",
            "job-result": "success",
        }
    )
    run = run_direct(tmp_path / "run", given, _coverage(tmp_path))
    _assert_failed_above_table(run, "| Failed | 1 |", "| **Total** | **3** |")


@pytest.mark.parametrize(
    ("given", "artifacts"),
    [
        pytest.param(
            {"tests-passed": "3", "tests-failed": "0", "tests-total": "3"},
            {},
            id="direct-counts",
        ),
        pytest.param(
            {"results-artifact-pattern": "ui-results", "results-expected-count": "1"},
            {
                "ui-results": {
                    "results.json": FIXTURES / "results" / "valid-minimal.json"
                }
            },
            id="results-document",
        ),
    ],
)
def test_passing_counts_after_success_keep_the_table_alone(
    tmp_path: Path,
    given: dict[str, str],
    artifacts: dict[str, dict[str, Path]],
) -> None:
    """Only real, passing counts on a green job leave the table as the comment."""
    run = run_direct(
        tmp_path / "run",
        _rich(**given, **{"job-result": "success"}),
        _coverage(tmp_path) | artifacts,
    )
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.output("compose", "mode")).is_equal_to("coverage")
    assert_that(run.posted_by).is_equal_to(POST_TABLE)


# JUnit: a new directory under the runner's temporary directory.

STALE = "junit-download"


def test_missing_junit_upload_ignores_reports_in_the_checkout(tmp_path: Path) -> None:
    """No matching upload and a passing report committed in the checkout: it fails."""
    checkout = {
        f"{STALE}/reports/report.xml": _xml(tmp_path, "stale.xml", PASSED_JUNIT)
    }
    given = _rich(**{"junit-artifact": "reports", "job-result": "success"})
    run = run_direct(tmp_path / "run", given, _coverage(tmp_path), checkout=checkout)
    assert_no_post(run, "::error title=JUnit artifact missing::")
    junit_dir = run.output("junit-dir", "path")
    assert_that(junit_dir).starts_with(str(tmp_path / "run" / "runner-temp") + "/")


def test_partial_junit_download_is_not_completed_from_the_checkout(
    tmp_path: Path,
) -> None:
    """One of two legs uploaded, the other in the checkout: the miscount still fails."""
    checkout = {
        f"{STALE}/reports-2/report.xml": _xml(tmp_path, "stale.xml", PASSED_JUNIT)
    }
    artifacts = _coverage(tmp_path) | {
        "reports-1": {"report.xml": _xml(tmp_path, "one.xml", PASSED_JUNIT)}
    }
    given = _rich(
        **{
            "junit-artifact": "reports-*",
            "results-expected-count": "2",
            "job-result": "success",
        }
    )
    run = run_direct(tmp_path / "run", given, artifacts, checkout=checkout)
    assert_no_post(run, "expected 2 results.json legs")


def test_junit_upload_is_read_from_the_new_directory(tmp_path: Path) -> None:
    """With the upload present, its report is counted, not the checkout's."""
    checkout = {
        f"{STALE}/reports/report.xml": _xml(tmp_path, "stale.xml", FAILED_JUNIT)
    }
    artifacts = _coverage(tmp_path) | {
        "reports": {"report.xml": _xml(tmp_path, "fresh.xml", PASSED_JUNIT)}
    }
    given = _rich(**{"junit-artifact": "reports", "job-result": "success"})
    run = run_direct(tmp_path / "run", given, artifacts, checkout=checkout)
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.posted_by).is_equal_to(POST_TABLE)


# Omitted counts are no counts; given zeroes are measured.


@pytest.mark.parametrize(
    ("job_result", "status"),
    [
        pytest.param(None, "### 📊 Status: ⚠️ NO COUNTS", id="default"),
        pytest.param("success", "### 📊 Status: ⚠️ NO COUNTS", id="success"),
        pytest.param("failure", "### 📊 Status: ❌ FAILED", id="failure"),
        pytest.param("cancelled", "### 📊 Status: ⏭️ CANCELLED", id="cancelled"),
    ],
)
def test_coverage_only_caller_without_counts_invents_none(
    tmp_path: Path,
    job_result: str | None,
    status: str,
) -> None:
    """No source and no count inputs: status and note above the table, no zeroes."""
    given = _rich() if job_result is None else _rich(**{"job-result": job_result})
    run = run_direct(tmp_path / "run", given, _coverage(tmp_path))
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.output("compose", "mode")).is_equal_to("combined")
    assert_that(run.comment).contains(status, "reported no test counts", TABLE_PASSED)
    assert_that(run.comment).does_not_contain(
        "| **Total** |", "No tests ran", "Tests unknown"
    )
    assert_that(run.output(GENERATE_ID, "history-summary")).is_equal_to(
        "results unavailable"
    )


def test_given_zero_counts_stay_measured_zeroes(tmp_path: Path) -> None:
    """tests-* given as 0 render No tests ran and a zero total, above the table."""
    given = _rich(
        **{
            "tests-passed": "0",
            "tests-failed": "0",
            "tests-total": "0",
            "job-result": "success",
        }
    )
    run = run_direct(tmp_path / "run", given, _coverage(tmp_path))
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.output("compose", "mode")).is_equal_to("combined")
    assert_that(run.comment).contains(
        "No tests ran", "| **Total** | **0** |", TABLE_PASSED
    )
    assert_that(run.output(GENERATE_ID, "history-summary")).is_equal_to("0 tests")


def test_custom_node_success_keeps_its_no_counts_notice(tmp_path: Path) -> None:
    """test-counts-unavailable on a green job: the notice stays above the table."""
    facade = "reusable-test-node-custom.yml"
    base = facade_context(
        facade,
        {
            "inputs.coverage": True,
            "inputs.publish-test-summary": True,
            "inputs.artifact-prefix": "web",
            "needs.prepare.result": "success",
            "needs.test.result": "success",
            "needs.aggregate-tests.result": "success",
        },
    )
    context = base | job_outputs(
        facade, "aggregate-tests", base | {"steps.aggregate.outputs.passed": "true"}
    )
    artifacts = {"web-coverage": {COVERAGE_FILE: istanbul_summary(tmp_path, 100)}}
    run = run_publisher(tmp_path / "run", facade, context, artifacts)
    if run is None:
        pytest.fail("the comment job's if: did not admit this state")
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.output("compose", "mode")).is_equal_to("combined")
    assert_that(run.comment).contains(
        "### 📊 Status: ⚠️ NO COUNTS",
        "reported no test counts",
        "### 📊 Coverage status:",
    )
    assert_that(run.output(GENERATE_ID, "history-summary")).is_equal_to(
        "results unavailable"
    )
