# SPDX-License-Identifier: MIT
"""Missing results artifacts on ``reusable-publish-test-summary.yml`` (#1787).

When ``results-artifact-pattern`` matches no artifact, the producer's result
decides: a failed, cancelled or never-started test job gets a comment that
keeps that result and shows no counts; a test job that did not fail fails the
publisher, naming the expected artifact, the run and the commit. Valid
documents keep their counts, and malformed or miscounted ones still fail
whatever the result. The workflow hands the renderer the artifact identity.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, NamedTuple

import pytest
import yaml
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RENDER = PROJECT_ROOT / "scripts/ci/actions/render-test-summary.sh"
WORKFLOW = PROJECT_ROOT / ".github/workflows/reusable-publish-test-summary.yml"
RESULTS = PROJECT_ROOT / "tests/fixtures/results"
PATTERN = "ui-results-*"
RUN_ID = "1234567890"
SHA = "0123456789abcdef0123456789abcdef01234567"
IDENTITY = (
    f"run {RUN_ID} (attempt 2) at commit {SHA} has no artifact matching {PATTERN}"
)
GENERATE = "Generate test run summary"
RESULTS_DOWNLOAD = "Download results documents"
RESULTS_DIR_EXPRESSION = (
    "${{ inputs.results-artifact-pattern != '' && 'results-download' || '' }}"
)


class Rendered(NamedTuple):
    """What one renderer run left: its exit code, its log and its comment."""

    returncode: int
    stderr: str
    comment: str


def _publisher_environment(tmp_path: Path, job_result: str) -> dict[str, str]:
    """Return the render step's environment as the workflow sets it."""
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "TEST_SUITE_NAME": "UI Tests",
        "COMMENT_OUTPUT": str(tmp_path / "comment.md"),
        "GITHUB_OUTPUT": str(tmp_path / "github-output"),
        "RESULTS_DIR": str(tmp_path / "results-download"),
        "RESULTS_ARTIFACT_PATTERN": PATTERN,
        "GITHUB_RUN_ID": RUN_ID,
        "GITHUB_RUN_ATTEMPT": "2",
        "GITHUB_SHA": SHA,
        "JOB_RESULT": job_result,
        # The caller's simple inputs must never stand in for missing results.
        "TESTS_PASSED": "319",
        "TESTS_TOTAL": "319",
        "COVERAGE_ENABLED": "true",
        "COVERAGE_PERCENT": "91.5",
    }


def _render(tmp_path: Path, job_result: str, **overrides: str) -> Rendered:
    """Run render-test-summary.sh for ``job_result`` with ``overrides``."""
    environment = _publisher_environment(tmp_path, job_result) | overrides
    process = subprocess.run(
        ["bash", str(RENDER)],
        check=False,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=environment,
    )
    written = tmp_path / "comment.md"
    body = written.read_text(encoding="utf-8") if written.is_file() else ""
    return Rendered(process.returncode, process.stderr, body)


def _legs(tmp_path: Path, *fixtures: str) -> None:
    """Lay out one downloaded artifact per fixture, as download-artifact does."""
    for index, fixture in enumerate(fixtures, start=1):
        leg = tmp_path / "results-download" / f"ui-results-{index}"
        leg.mkdir(parents=True)
        shutil.copy(RESULTS / fixture, leg / "results.json")


@pytest.mark.parametrize(
    ("job_result", "status", "history"),
    [
        ("failure", "Status: ❌ FAILED", "the test job failed"),
        ("cancelled", "Status: ⏭️ CANCELLED", "the test job was cancelled"),
        ("skipped", "Status: ⏭️ SKIPPED", "the test job did not run"),
    ],
)
@pytest.mark.parametrize("layout", ["no-download", "empty-download"])
def test_unsuccessful_producer_keeps_its_result(
    tmp_path: Path,
    job_result: str,
    status: str,
    history: str,
    layout: str,
) -> None:
    """No artifact after a failed, cancelled or skipped job: its result, no counts."""
    if layout == "empty-download":
        (tmp_path / "results-download").mkdir()
    rendered = _render(tmp_path, job_result)
    assert_that(rendered.returncode).described_as(rendered.stderr).is_equal_to(0)
    assert_that(rendered.stderr).contains(
        f"::warning title=test results unavailable::{history} and {IDENTITY};",
    )
    assert_that(rendered.comment).contains(
        status,
        "**Build:** ⚠️ Test results unavailable",
        f"No test results are available: {history} and run {RUN_ID}",
        "No counts are shown",
        "**Line Coverage** | unavailable",
    )
    assert_that(rendered.comment).does_not_contain(
        "| **Total Tests**",
        "319",
        "91.5",
        "PASSED",
    )
    output = (tmp_path / "github-output").read_text(encoding="utf-8")
    assert_that(output).contains("results unavailable")


@pytest.mark.parametrize("job_result", ["success", "unknown", "", "neutral"])
def test_producer_that_did_not_fail_without_evidence_fails(
    tmp_path: Path,
    job_result: str,
) -> None:
    """A job that did not fail must have published results: fail by identity."""
    rendered = _render(tmp_path, job_result)
    assert_that(rendered.returncode).is_equal_to(1)
    assert_that(rendered.stderr).contains(
        "::error title=test results missing::the test job's result is ",
        IDENTITY,
        "no summary is posted",
    )
    assert_that(rendered.comment).is_empty()


def test_identity_is_escaped_and_falls_back(tmp_path: Path) -> None:
    """A hostile pattern cannot start a workflow command; bad ids read unknown."""
    rendered = _render(
        tmp_path,
        "success",
        RESULTS_ARTIFACT_PATTERN="x%0A::error::y\nz",
        GITHUB_RUN_ID="12;3",
        GITHUB_SHA="not-a-sha",
    )
    assert_that(rendered.returncode).is_equal_to(1)
    assert_that(rendered.stderr.splitlines()).is_length(1)
    assert_that(rendered.stderr).contains(
        "run unknown (attempt 2) at commit unknown",
        "has no artifact matching x?0A??error??y?z",
    )


def test_valid_documents_keep_their_counts(tmp_path: Path) -> None:
    """Downloaded documents render their own counts, not the caller's inputs."""
    _legs(tmp_path, "valid-full.json")
    rendered = _render(tmp_path, "failure", EXPECTED_COUNT="1")
    assert_that(rendered.returncode).described_as(rendered.stderr).is_equal_to(0)
    assert_that(rendered.comment).contains(
        "| **Total Tests** | 13 |",
        "| **Passed** | 10 ✅ |",
        "| **Failed** | 2 ❌ |",
        "Status: ❌ FAILED",
        "85.5%",
    )
    assert_that(rendered.comment).does_not_contain("unavailable")


@pytest.mark.parametrize("job_result", ["failure", "success"])
def test_malformed_document_fails_whatever_the_result(
    tmp_path: Path,
    job_result: str,
) -> None:
    """A document that breaks the schema fails, even after a failed job."""
    _legs(tmp_path, "invalid-missing-required.json")
    rendered = _render(tmp_path, job_result)
    assert_that(rendered.returncode).is_not_equal_to(0)
    assert_that(rendered.stderr).contains("$.counts: missing required property total")
    assert_that(rendered.comment).is_empty()


@pytest.mark.parametrize("job_result", ["failure", "cancelled", "success"])
def test_partial_evidence_fails_whatever_the_result(
    tmp_path: Path,
    job_result: str,
) -> None:
    """One leg of two is a miscount, not missing results: it still fails."""
    _legs(tmp_path, "valid-minimal.json")
    rendered = _render(tmp_path, job_result, EXPECTED_COUNT="2")
    assert_that(rendered.returncode).is_equal_to(1)
    assert_that(rendered.stderr).contains("expected 2 results.json legs")
    assert_that(rendered.comment).is_empty()


def test_artifact_without_a_document_fails(tmp_path: Path) -> None:
    """An artifact that holds no results.json is malformed, not missing."""
    leg = tmp_path / "results-download" / "ui-results-1"
    leg.mkdir(parents=True)
    (leg / "report.xml").write_text("<testsuite/>", encoding="utf-8")
    rendered = _render(tmp_path, "failure", EXPECTED_COUNT="1")
    assert_that(rendered.returncode).is_equal_to(1)
    assert_that(rendered.stderr).contains("expected 1 results.json legs")
    assert_that(rendered.comment).is_empty()


def test_missing_junit_artifact_still_fails_by_name(tmp_path: Path) -> None:
    """The JUnit source keeps its own missing-artifact failure (#1686)."""
    rendered = _render(
        tmp_path,
        "failure",
        RESULTS_DIR="",
        JUNIT_DIR=str(tmp_path / "junit-download"),
    )
    assert_that(rendered.returncode).is_equal_to(1)
    assert_that(rendered.stderr).contains("::error title=JUnit artifact missing::")
    assert_that(rendered.comment).is_empty()


@pytest.fixture(name="workflow", scope="module")
def fixture_workflow() -> dict[Any, Any]:
    """Return the parsed summary workflow."""
    document: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return document


def _step(workflow: dict[Any, Any], name: str) -> dict[str, Any]:
    """Return the step called ``name`` of the workflow's one job."""
    steps: list[dict[str, Any]] = workflow["jobs"]["publish-test-summary"]["steps"]
    return next(step for step in steps if step.get("name") == name)


def test_renderer_receives_the_artifact_identity(workflow: dict[Any, Any]) -> None:
    """The render step gets the pattern, the result, the run and the commit."""
    env = _step(workflow, GENERATE)["env"]
    assert_that(env).contains_entry(
        {"RESULTS_DIR": RESULTS_DIR_EXPRESSION},
        {"RESULTS_ARTIFACT_PATTERN": "${{ inputs.results-artifact-pattern }}"},
        {"JOB_RESULT": "${{ inputs.job-result }}"},
        {"GITHUB_RUN_ID": "${{ github.run_id }}"},
        {"GITHUB_RUN_ATTEMPT": "${{ github.run_attempt }}"},
        {"GITHUB_SHA": "${{ github.sha }}"},
    )


def test_download_feeds_the_renderer_and_stays_strict(workflow: dict[Any, Any]) -> None:
    """The download writes where the renderer reads and never hides its own failure."""
    download = _step(workflow, RESULTS_DOWNLOAD)
    assert_that(download["with"]).is_equal_to(
        {
            "pattern": "${{ inputs.results-artifact-pattern }}",
            "path": "results-download",
            "merge-multiple": False,
        },
    )
    assert_that(download).does_not_contain_key("continue-on-error")
    generate = _step(workflow, GENERATE)
    assert_that(generate).does_not_contain_key("continue-on-error")
    assert_that(generate["run"]).contains("scripts/ci/actions/render-test-summary.sh")


def test_inputs_state_the_contract(workflow: dict[Any, Any]) -> None:
    """The inputs say what a run without results posts and when it posts nothing."""
    # PyYAML reads the bare key "on" as True.
    inputs = workflow[True]["workflow_call"]["inputs"]
    assert_that(inputs["results-artifact-pattern"]["description"]).contains(
        "failure, cancelled or skipped",
        "fails the job, naming the pattern, the run and the commit",
    )
    assert_that(inputs["job-result"]["description"]).contains(
        "success, failure, cancelled or skipped",
        "a cancelled run may post no comment at all",
    )
