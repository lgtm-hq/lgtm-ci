# SPDX-License-Identifier: MIT
"""The publisher's real steps, as each facade calls them (#1787).

``publisher_run`` evaluates a facade's comment job and runs the publisher's
steps in order: the results and coverage downloads (simulated from what the
producer's own upload steps name), the rich coverage table, the test summary
renderer and the composer. These tests cover:

- E2E: valid exact-run documents keep their counts; a failed, cancelled or
  never-started producer keeps its status with no counts; a producer that
  passed without its document fails by artifact, run and commit.
- Python: a single-runtime call through the real preparation scripts, and
  the two-version fixture preparation rejects for a comment.
- Node with a rich coverage table: a failed or cancelled producer is shown
  above a passing table; missing, malformed or partial results fail closed
  even though the table is available; a failed threshold stays visible.
- Coverage: a job that failed or was cancelled before collecting coverage
  gets the totals summary instead of a rich-input validation failure.
- Custom Node and site quality: no invented zero counts, while measured
  counts (zero included) are kept.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that
from publisher_run import (
    FIXTURES,
    POST_FILE,
    POST_TABLE,
    RUN_ID,
    SHA,
    Run,
    facade_context,
    job_outputs,
    run_publisher,
    run_script_step,
    upload_name,
)

RESULTS = FIXTURES / "results"
IDENTITY = f"run {RUN_ID} (attempt 1) at commit {SHA}"
NODE = "reusable-test-node.yml"
NODE_CUSTOM = "reusable-test-node-custom.yml"
PYTHON = "reusable-test-python.yml"
E2E = "reusable-test-e2e-playwright.yml"
COVERAGE = "reusable-coverage.yml"
SITE = "reusable-site-quality.yml"
GENERATE_ID = "generate-test-summary"
NO_INVENTED_COUNTS = ("| **Total** |", "No tests ran", "Tests unknown", "PASSED")


def _ran(run: Run | None) -> Run:
    """Return ``run``, failing the test when the comment job was not admitted."""
    if run is None:
        pytest.fail("the comment job's if: did not admit this state")
    return run


def _results(fixture: str) -> dict[str, Path]:
    """One results.v1 artifact's files."""
    return {"results.json": RESULTS / fixture}


def _istanbul(tmp_path: Path, percent: int) -> Path:
    """Write an Istanbul coverage summary at ``percent`` on every metric."""
    covered = {"total": 10, "covered": percent // 10, "skipped": 0, "pct": percent}
    path = tmp_path / f"istanbul-{percent}.json"
    metrics = ("lines", "statements", "functions", "branches")
    path.write_text(
        json.dumps({"total": dict.fromkeys(metrics, covered)}), encoding="utf-8"
    )
    return path


def _assert_no_post(run: Run, *errors: str) -> None:
    """The job failed with ``errors`` in its log and posted nothing."""
    assert_that(run.failed).described_as(run.stderr).is_true()
    assert_that(run.stderr).contains(*errors)
    assert_that(run.posted_by).is_empty()


# E2E Playwright: one exact artifact, the producer's own result.

E2E_INPUTS = {"inputs.report-artifact-name": "ui"}


@pytest.mark.parametrize(
    ("needs", "fixture", "expected"),
    [
        pytest.param(
            {"needs.test.result": "success", "needs.test.outputs.passed": "true"},
            "valid-minimal.json",
            ("Status: ✅ PASSED", "| **Total** | **3** |", "| Passed | 3 |"),
            id="passed",
        ),
        pytest.param(
            {"needs.test.result": "failure", "needs.test.outputs.passed": "false"},
            "valid-full.json",
            ("Status: ❌ FAILED", "| **Total** | **13** |", "| Failed | 2 |"),
            id="tests-failed",
        ),
        pytest.param(
            {"needs.test.result": "failure", "needs.test.outputs.passed": "false"},
            "valid-error-no-tests.json",
            ("Status: ❌ FAILED", "Test counts unavailable"),
            id="failed-before-tests",
        ),
        pytest.param(
            {"needs.test.result": "failure"},
            None,
            ("Status: ❌ FAILED", "Test results unavailable", "the test job failed"),
            id="failed-before-upload",
        ),
        pytest.param(
            {"needs.test.result": "cancelled"},
            None,
            ("Status: ⏭️ CANCELLED", "Test results unavailable", "was cancelled"),
            id="cancelled",
        ),
        pytest.param(
            {"needs.test.result": "skipped"},
            None,
            ("Status: ⏭️ SKIPPED", "Test results unavailable", "did not run"),
            id="not-started",
        ),
    ],
)
def test_e2e_posts_the_exact_artifact_or_the_producer_status(
    tmp_path: Path,
    needs: dict[str, str],
    fixture: str | None,
    expected: tuple[str, ...],
) -> None:
    """The producer's upload name reaches the publisher's download and render."""
    context = facade_context(E2E, E2E_INPUTS | needs)
    name = upload_name(E2E, "test", "Upload results", context)
    assert_that(name).is_equal_to("ui-results")
    # A sibling call's document in the same run is never read.
    artifacts = {"other-results": _results("valid-full.json")}
    if fixture is not None:
        artifacts[name] = _results(fixture)
    run = _ran(run_publisher(tmp_path, E2E, context, artifacts))
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.posted_by).is_equal_to(POST_FILE)
    assert_that(run.comment).contains(*expected)
    if fixture != "valid-minimal.json":
        assert_that(run.comment).does_not_contain("PASSED")
    if fixture is None:
        assert_that(run.comment).does_not_contain("| **Total** |")
        assert_that(run.stderr).contains(
            f"{IDENTITY} has no artifact matching ui-results"
        )


def test_e2e_success_without_its_artifact_fails_by_identity(tmp_path: Path) -> None:
    """A producer that passed but uploaded under another name fails the publisher."""
    context = facade_context(
        E2E,
        E2E_INPUTS
        | {"needs.test.result": "success", "needs.test.outputs.passed": "true"},
    )
    run = _ran(
        run_publisher(
            tmp_path, E2E, context, {"ui-results-old": _results("valid-minimal.json")}
        )
    )
    _assert_no_post(
        run,
        "::error title=test results missing::",
        f"{IDENTITY} has no artifact matching ui-results",
    )


# Python: the real preparation decides what the comment may expect.


def _python_prepare(tmp_path: Path, versions: str) -> tuple[int, dict[str, str], str]:
    """Run the prepare job's contract and matrix steps; return the job's outputs."""
    context = facade_context(
        PYTHON,
        {
            "inputs.python-version": "3.12",
            "inputs.python-versions": versions,
            "inputs.publish-test-summary": True,
            "inputs.artifact-prefix": "py",
        },
    )
    code, _, log = run_script_step(
        tmp_path / "prepare",
        PYTHON,
        "prepare",
        "Validate compat/coverage contract",
        context,
    )
    _, matrix, _ = run_script_step(
        tmp_path / "prepare", PYTHON, "prepare", "Generate Python matrix", context
    )
    steps = {f"steps.matrix.outputs.{key}": value for key, value in matrix.items()}
    return code, job_outputs(PYTHON, "prepare", context | steps), log


def _python_context(
    tmp_path: Path, test: str, aggregate: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A single-runtime Python call through preparation, with its test results."""
    code, prepare, log = _python_prepare(tmp_path, "")
    assert_that(code).described_as(log).is_equal_to(0)
    base = facade_context(
        PYTHON,
        {
            "inputs.python-version": "3.12",
            "inputs.publish-test-summary": True,
            "inputs.artifact-prefix": "py",
            "needs.prepare.result": "success",
            "needs.prepare.outputs.pipeline-skip": "false",
            "needs.test.result": test,
            "needs.aggregate.result": aggregate,
        }
        | prepare,
    )
    verdict = {
        "job.status": aggregate,
        "steps.aggregate.outputs.passed": "true" if test == "success" else "false",
    }
    context = base | job_outputs(PYTHON, "aggregate", base | verdict)
    return context, json.loads(prepare["needs.prepare.outputs.matrix"])


@pytest.mark.parametrize(
    ("test", "fixture", "expected"),
    [
        pytest.param(
            "success",
            "valid-minimal.json",
            ("Status: ✅ PASSED", "| **Total** | **3** |"),
            id="passed",
        ),
        pytest.param(
            "failure",
            "valid-full.json",
            ("Status: ❌ FAILED", "| Failed | 2 |"),
            id="tests-failed",
        ),
        pytest.param(
            "failure",
            "valid-error-no-tests.json",
            ("Status: ❌ FAILED", "Test counts unavailable"),
            id="failed-before-tests",
        ),
    ],
)
def test_python_single_runtime_through_preparation(
    tmp_path: Path,
    test: str,
    fixture: str,
    expected: tuple[str, ...],
) -> None:
    """Preparation's matrix names the one leg the comment downloads and counts."""
    context, matrix = _python_context(
        tmp_path, test, "success" if test == "success" else "failure"
    )
    assert_that(context["needs.prepare.outputs.matrix-count"]).is_equal_to("1")
    artifacts = {
        upload_name(
            PYTHON,
            "test",
            "Upload matrix test summary",
            context | {"matrix.python-version": leg["python-version"]},
        ): _results(fixture)
        for leg in matrix["include"]
    }
    assert_that(list(artifacts)).is_equal_to(["py-results-3.12"])
    run = _ran(run_publisher(tmp_path / "publish", PYTHON, context, artifacts))
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.comment).contains(*expected)


@pytest.mark.parametrize(
    ("fixture", "error"),
    [
        pytest.param(
            None, "::error title=test results missing::", id="missing-after-success"
        ),
        pytest.param(
            "invalid-missing-required.json",
            "$.counts: missing required property total",
            id="malformed",
        ),
    ],
)
def test_python_single_runtime_fails_closed(
    tmp_path: Path, fixture: str | None, error: str
) -> None:
    """A passed single-runtime call without a valid document posts nothing."""
    context, _ = _python_context(tmp_path, "success", "success")
    artifacts = {} if fixture is None else {"py-results-3.12": _results(fixture)}
    _assert_no_post(
        _ran(run_publisher(tmp_path / "publish", PYTHON, context, artifacts)), error
    )


def test_python_two_versions_cannot_publish(tmp_path: Path) -> None:
    """Preparation rejects a comment for a version matrix, before any test runs."""
    code, _, log = _python_prepare(tmp_path, "3.12,3.13")
    assert_that(code).is_equal_to(1)
    assert_that(log).contains("cannot be combined with publish-test-summary: true")


@pytest.mark.parametrize(
    ("legs", "error"),
    [
        pytest.param(
            {"3.12": "valid-minimal.json"}, "expected 2 results.json legs", id="partial"
        ),
        pytest.param(
            {"3.12": "valid-minimal.json", "3.13": "invalid-missing-required.json"},
            "$.counts: missing required property total",
            id="malformed-leg",
        ),
    ],
)
def test_python_two_version_fixture_fails_closed(
    tmp_path: Path, legs: dict[str, str], error: str
) -> None:
    """The publisher alone, given two expected legs: partial or malformed fails."""
    context = facade_context(
        PYTHON,
        {
            "inputs.python-versions": "3.12,3.13",
            "inputs.publish-test-summary": True,
            "inputs.artifact-prefix": "py",
            "needs.prepare.result": "success",
            "needs.prepare.outputs.pipeline-skip": "false",
            "needs.prepare.outputs.matrix-count": "2",
            "needs.test.result": "failure",
            "needs.aggregate.result": "failure",
        },
    )
    artifacts = {
        f"py-results-{version}": _results(fixture) for version, fixture in legs.items()
    }
    _assert_no_post(_ran(run_publisher(tmp_path, PYTHON, context, artifacts)), error)


# Node with a rich coverage table (single version, coverage on).


def _node_context(test: str, aggregate: str, passed: bool) -> dict[str, Any]:
    """A single-version Node call with coverage and a threshold of 80."""
    base = facade_context(
        NODE,
        {
            "inputs.coverage": True,
            "inputs.coverage-threshold": 80.0,
            "inputs.publish-test-summary": True,
            "inputs.artifact-prefix": "web",
            "needs.prepare.result": "success",
            "needs.prepare.outputs.matrix-count": "1",
            "needs.test-vitest.result": test,
            "needs.aggregate-tests.result": aggregate,
        },
    )
    verdict = {"steps.aggregate.outputs.passed": "true" if passed else "false"}
    context: dict[str, Any] = base | job_outputs(
        NODE, "aggregate-tests", base | verdict
    )
    return context


def _node_artifacts(
    tmp_path: Path,
    context: dict[str, Any],
    results: str | None,
    percent: int,
) -> dict[str, dict[str, Path]]:
    """What the Node test job uploaded: its results document and its coverage."""
    leg = context | {"matrix.node-version": "22"}
    artifacts = {
        upload_name(NODE, "test-vitest", "Upload coverage for test summary", leg): {
            "coverage/coverage-summary.json": _istanbul(tmp_path, percent),
        },
    }
    if results is not None:
        artifacts[
            upload_name(NODE, "test-vitest", "Upload matrix test summary", leg)
        ] = _results(results)
    return artifacts


@pytest.mark.parametrize(
    ("result", "status"),
    [("failure", "Status: ❌ FAILED"), ("cancelled", "Status: ⏭️ CANCELLED")],
)
def test_node_passing_coverage_never_hides_the_producer(
    tmp_path: Path, result: str, status: str
) -> None:
    """No results after a failed or cancelled test job: status above the table."""
    context = _node_context(result, "failure", passed=False)
    run = _ran(
        run_publisher(
            tmp_path, NODE, context, _node_artifacts(tmp_path, context, None, 100)
        )
    )
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.output("compose", "mode")).is_equal_to("combined")
    assert_that(run.posted_by).is_equal_to(POST_FILE)
    comment = run.comment
    assert_that(comment).contains(
        status,
        "Test results unavailable",
        # The comment escapes the glob's markdown.
        f"{IDENTITY} has no artifact matching web-results-\\*",
        "### 📊 Coverage status: ✅ PASSED",
        "| **Lines** | 🟢 100% | 80% |",
    )
    assert_that(comment).does_not_contain(
        "### 📊 Status: ✅ PASSED", "| **Total** |", "**Line Coverage**"
    )
    assert_that(comment.index(status)).is_less_than(
        comment.index("### 📊 Coverage Details")
    )
    assert_that(run.stderr).contains(
        f"{IDENTITY} has no artifact matching web-results-*"
    )


def test_node_failed_threshold_stays_visible_below_the_counts(tmp_path: Path) -> None:
    """Failed tests and a missed threshold: counts first, the table's verdict kept."""
    context = _node_context("failure", "failure", passed=False)
    run = _ran(
        run_publisher(
            tmp_path,
            NODE,
            context,
            _node_artifacts(tmp_path, context, "valid-full.json", 50),
        )
    )
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.comment).contains(
        "Status: ❌ FAILED",
        "| Failed | 2 |",
        "### 📊 Coverage status: ⚠️ BELOW TARGET",
        "| **Lines** | 🔴 50% | 80% |",
    )
    assert_that(run.comment.index("| Failed | 2 |")).is_less_than(
        run.comment.index("BELOW TARGET")
    )


def test_node_success_with_results_posts_the_table_alone(tmp_path: Path) -> None:
    """A passed producer with real counts keeps the rich table as its comment."""
    context = _node_context("success", "success", passed=True)
    run = _ran(
        run_publisher(
            tmp_path,
            NODE,
            context,
            _node_artifacts(tmp_path, context, "valid-minimal.json", 100),
        )
    )
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.output("compose", "mode")).is_equal_to("coverage")
    assert_that(run.posted_by).is_equal_to(POST_TABLE)
    assert_that(run.comment).starts_with("## 📊 Code Coverage Report")
    # The results were still checked beside the table.
    assert_that(run.ran).contains(
        "Download results documents", "Generate test run summary"
    )
    assert_that(run.ran.index("Validate rich coverage inputs")).is_less_than(
        run.ran.index("Generate rich coverage summary"),
    )


@pytest.mark.parametrize(
    ("fixture", "error"),
    [
        pytest.param(
            None, "::error title=test results missing::", id="missing-after-success"
        ),
        pytest.param(
            "invalid-missing-required.json",
            "$.counts: missing required property total",
            id="malformed",
        ),
    ],
)
def test_node_table_does_not_stand_in_for_results(
    tmp_path: Path, fixture: str | None, error: str
) -> None:
    """A usable coverage table never lets missing or malformed results through."""
    context = _node_context("success", "success", passed=True)
    run = _ran(
        run_publisher(
            tmp_path, NODE, context, _node_artifacts(tmp_path, context, fixture, 100)
        )
    )
    _assert_no_post(run, error)
    assert_that(run.ran).contains("Generate rich coverage summary")


def test_node_partial_matrix_fails_beside_the_table(tmp_path: Path) -> None:
    """Two expected legs and one document: the table cannot rescue the miscount."""
    context = _node_context("failure", "failure", passed=False) | {
        "needs.prepare.outputs.matrix-count": "2"
    }
    run = _ran(
        run_publisher(
            tmp_path,
            NODE,
            context,
            _node_artifacts(tmp_path, context, "valid-full.json", 100),
        )
    )
    _assert_no_post(run, "expected 2 results.json legs")


# Coverage: no merged report means no rich table, not a validation failure.


def _coverage_context(result: str, merged: str) -> dict[str, Any]:
    """A reusable-coverage call whose coverage job ended with ``result``."""
    base = facade_context(
        COVERAGE, {"inputs.publish-test-summary": True, "needs.coverage.result": result}
    )
    steps = {
        "steps.collect.outputs.merged-coverage-file": merged,
        "steps.threshold.outputs.passed": "false",
    }
    context: dict[str, Any] = base | job_outputs(COVERAGE, "coverage", base | steps)
    return context


@pytest.mark.parametrize(
    ("result", "status"),
    [("failure", "Status: ❌ FAILED"), ("cancelled", "Status: ⏭️ CANCELLED")],
)
def test_coverage_stopped_before_collection_posts_the_totals_summary(
    tmp_path: Path,
    result: str,
    status: str,
) -> None:
    """No merged path: results pattern and producer status decide, no input error."""
    context = _coverage_context(result, "")
    run = _ran(run_publisher(tmp_path, COVERAGE, context, {}))
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.ran).does_not_contain("Validate rich coverage inputs")
    assert_that(run.comment).contains(
        status,
        "Test results unavailable",
        "has no artifact matching coverage-report-results",
    )
    assert_that(run.stderr).does_not_contain(
        "rich-coverage-comment requires coverage-file"
    )


def test_coverage_failure_after_collection_keeps_status_above_the_table(
    tmp_path: Path,
) -> None:
    """With a merged report the table is shown, below the producer's failure."""
    context = _coverage_context("failure", "coverage/coverage-summary.json")
    artifacts = {
        "coverage-report": {"coverage/coverage-summary.json": _istanbul(tmp_path, 100)},
        "coverage-report-results": _results("valid-full.json"),
    }
    run = _ran(run_publisher(tmp_path, COVERAGE, context, artifacts))
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.ran.index("Validate rich coverage inputs")).is_less_than(
        run.ran.index("Generate test run summary")
    )
    assert_that(run.comment).contains(
        "Status: ❌ FAILED", "| Failed | 2 |", "### 📊 Coverage status:"
    )


# Custom Node and site quality: counts only when measured.


@pytest.mark.parametrize(
    ("test", "aggregate", "status"),
    [
        ("failure", "failure", "Status: ❌ FAILED"),
        ("cancelled", "failure", "Status: ⏭️ CANCELLED"),
        ("skipped", "failure", "Status: ⏭️ SKIPPED"),
        ("success", "success", "Status: ⚠️ NO COUNTS"),
    ],
)
def test_custom_node_never_invents_counts(
    tmp_path: Path, test: str, aggregate: str, status: str
) -> None:
    """A custom command reports no counts: its status, and no zero totals or history."""
    base = facade_context(
        NODE_CUSTOM,
        {
            "inputs.publish-test-summary": True,
            "needs.prepare.result": "success",
            "needs.test.result": test,
            "needs.aggregate-tests.result": aggregate,
        },
    )
    verdict = {
        "steps.aggregate.outputs.passed": "true" if test == "success" else "false"
    }
    context = base | job_outputs(NODE_CUSTOM, "aggregate-tests", base | verdict)
    run = _ran(run_publisher(tmp_path, NODE_CUSTOM, context, {}))
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.comment).contains(status, "reported no test counts")
    assert_that(run.comment).does_not_contain(*NO_INVENTED_COUNTS)
    assert_that(run.output(GENERATE_ID, "history-summary")).is_equal_to(
        "results unavailable"
    )


def test_custom_node_failure_with_coverage_keeps_its_status_above_the_table(
    tmp_path: Path,
) -> None:
    """With coverage on, a failed custom command is not hidden by a passing table."""
    base = facade_context(
        NODE_CUSTOM,
        {
            "inputs.coverage": True,
            "inputs.publish-test-summary": True,
            "inputs.artifact-prefix": "web",
            "needs.prepare.result": "success",
            "needs.test.result": "failure",
            "needs.aggregate-tests.result": "failure",
        },
    )
    context = base | job_outputs(
        NODE_CUSTOM,
        "aggregate-tests",
        base | {"steps.aggregate.outputs.passed": "false"},
    )
    artifacts = {
        "web-coverage": {"coverage/coverage-summary.json": _istanbul(tmp_path, 100)}
    }
    run = _ran(run_publisher(tmp_path, NODE_CUSTOM, context, artifacts))
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.comment).contains(
        "Status: ❌ FAILED", "reported no test counts", "### 📊 Coverage status:"
    )
    assert_that(run.comment.index("reported no test counts")).is_less_than(
        run.comment.index("### 📊 Coverage Details"),
    )
    assert_that(run.comment).does_not_contain("| **Total** |", "No tests ran")


def _site_context(result: str, parsed: dict[str, str]) -> dict[str, Any]:
    """A site quality call whose test job ended with ``result`` after ``parsed``."""
    base = facade_context(
        SITE,
        {
            "inputs.publish-test-summary": True,
            "inputs.vitest-json-path": "vitest.json",
            "needs.site-test.result": result,
        },
    )
    steps = {
        f"steps.vitest-parse.outputs.{key}": value for key, value in parsed.items()
    }
    context: dict[str, Any] = base | job_outputs(SITE, "site-test", base | steps)
    return context


def _parsed(passed: int, failed: int, status: str) -> dict[str, str]:
    """Outputs the Vitest parse step writes for these counts."""
    return {
        "tests-passed": str(passed),
        "tests-failed": str(failed),
        "tests-skipped": "0",
        "tests-total": str(passed + failed),
        "tests-xfailed": "0",
        "tests-xpassed": "0",
        "status": status,
    }


@pytest.mark.parametrize(
    ("result", "parsed", "expected", "history"),
    [
        pytest.param(
            "success",
            _parsed(5, 0, "passed"),
            ("Status: ✅ PASSED", "| Passed | 5 |"),
            "5 passed, 0 failed",
            id="passed",
        ),
        pytest.param(
            "failure",
            _parsed(3, 2, "failed"),
            ("Status: ❌ FAILED", "| Failed | 2 |"),
            "3 passed, 2 failed",
            id="tests-failed",
        ),
        pytest.param(
            "success",
            _parsed(0, 0, "passed"),
            ("Status: ⚠️ NO TESTS", "No tests ran"),
            "0 tests",
            id="measured-zero",
        ),
    ],
)
def test_site_quality_shows_the_counts_it_parsed(
    tmp_path: Path,
    result: str,
    parsed: dict[str, str],
    expected: tuple[str, ...],
    history: str,
) -> None:
    """Measured counts, zero included, reach the comment from the parse step."""
    run = _ran(run_publisher(tmp_path, SITE, _site_context(result, parsed), {}))
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.comment).contains(*expected)
    assert_that(run.output(GENERATE_ID, "history-summary")).is_equal_to(history)


@pytest.mark.parametrize(
    ("result", "parsed", "status"),
    [
        pytest.param("failure", {}, "Status: ❌ FAILED", id="failed-before-parse"),
        pytest.param("cancelled", {}, "Status: ⏭️ CANCELLED", id="cancelled"),
        pytest.param("skipped", {}, "Status: ⏭️ SKIPPED", id="not-started"),
        pytest.param(
            "failure",
            _parsed(0, 0, "error"),
            "Status: ❌ FAILED",
            id="unreadable-report",
        ),
    ],
)
def test_site_quality_without_counts_invents_none(
    tmp_path: Path,
    result: str,
    parsed: dict[str, str],
    status: str,
) -> None:
    """No parsed counts: the job's status and an unavailable note, no zero totals."""
    run = _ran(run_publisher(tmp_path, SITE, _site_context(result, parsed), {}))
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.comment).contains(status, "reported no test counts")
    assert_that(run.comment).does_not_contain(*NO_INVENTED_COUNTS)
    assert_that(run.output(GENERATE_ID, "history-summary")).is_equal_to(
        "results unavailable"
    )
