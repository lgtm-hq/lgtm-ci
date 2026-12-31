# SPDX-License-Identifier: MIT
"""The workflow that posts, called by somebody with results of their own (#2123)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import publisher_run as base
import pytest
import report_scenes as scenes
from assertpy import assert_that
from workflow_run import Done, Scene

PYTEST = scenes.RUNNERS / "pytest"
RESULTS = ("success", "failure", "cancelled", "skipped")


@pytest.fixture(name="scene")
def _scene(tmp_path: Path) -> Scene:
    """Return a workflow run whose own jobs ran the tests."""
    return Scene(tmp_path, "reusable-test-e2e.yml")


def post(scene: Scene, **inputs: Any) -> Done:
    """Call the workflow with inputs of the caller."""
    given = {name.replace("_", "-"): value for name, value in inputs.items()}
    given = {"test-suite-name": "Unit", "comment-marker": "unit"} | given
    return scene.post(base.publisher_inputs({"with": given}, {}))


def artifact(scene: Scene, name: str, *files: tuple[Path, str]) -> None:
    """Upload files as one artifact."""
    folder = scene.root / "uploads" / name
    for source, target in files:
        (folder / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, folder / target)
    scene.store[name] = folder


def junit(case: str) -> Path:
    """Return the JUnit file of a real run."""
    path: Path = PYTEST / case / "junit.xml"
    return path


@pytest.mark.parametrize("result", RESULTS)
def test_no_record_arrived(scene: Scene, result: str) -> None:
    """The comment says so with the job's own end; after a success it is an error."""
    done = post(scene, results_artifact_pattern="unit-results-*", job_result=result)
    assert_that(done.result).is_equal_to(
        "failure" if result == "success" else "success"
    )
    assert_that(scene.comment).contains("## 🧪 Unit")
    assert_that(scene.comment).matches(r"(?i)no test report|was cancelled|was skipped")
    assert_that(scene.comment).does_not_contain("| 0 |")


def test_a_record_in_the_checkout_is_never_read(scene: Scene) -> None:
    """Only what this run uploaded counts, whatever is committed."""
    played = scenes.play(scene.root / "other", "python", "passed")
    record = next((scene.root / "other").rglob("results.v2.json"))
    assert_that(played.scene.store).is_not_empty()

    def lay(workspace: Path) -> None:
        """Commit a record at every place somebody could look."""
        for place in ("test-records", "lgtm-ci-records", "."):
            (workspace / place).mkdir(exist_ok=True)
            shutil.copy(record, workspace / place / "results.v2.json")

    given = {"results-artifact-pattern": "unit-results-*", "job-result": "failure"}
    given |= {"test-suite-name": "Unit", "comment-marker": "unit"}
    scene.post(base.publisher_inputs({"with": given}, {}), before=lay)
    assert_that(scene.comment).contains("There is no test report")


def test_each_junit_artifact_is_named_after_itself(scene: Scene) -> None:
    """Also a single one, whose files the download lays down without a folder."""
    artifact(scene, "reports-a", (junit("passed"), "a/junit.xml"))
    done = post(scene, junit_artifact="reports-*", job_result="success")
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    assert_that(scene.comment).contains("All tests passed")
    artifact(scene, "reports-b", (junit("failed"), "junit.xml"))
    post(scene, junit_artifact="reports-*", job_result="failure")
    assert_that(scene.comment).contains("**reports-a** | ✅", "**reports-b** | ❌")


def test_a_junit_artifact_that_is_missing(scene: Scene) -> None:
    """A wrong name and a number that is too small are both named."""
    done = post(scene, junit_artifact="wrong-*", job_result="success")
    assert_that(done.result).is_equal_to("failure")
    assert_that(scene.comment).contains("No artifact is called", "wrong-")
    artifact(scene, "reports-a", (junit("passed"), "junit.xml"))
    given = {"junit_artifact": "reports-*", "results_expected_count": "2"}
    done = post(scene, **given, job_result="success")
    assert_that(done.result).is_equal_to("failure")
    assert_that(scene.comment).contains("artifact 2** | ⚠️ No report")


def test_a_failure_behind_a_green_job_is_shown(scene: Scene) -> None:
    """The counts decide the box, whatever the job says."""
    artifact(scene, "reports-a", (junit("failed"), "junit.xml"))
    post(scene, junit_artifact="reports-a", job_result="success")
    assert_that(scene.comment).contains(
        "1 test failed", "GitHub shows the job as passed"
    )
    post(scene, tests_passed="3", tests_failed="1", job_result="success")
    assert_that(scene.comment).contains(
        "1 test failed", "GitHub shows the job as passed"
    )


def test_one_source_of_results_alone(scene: Scene) -> None:
    """Two would each claim to be all results, so nothing is downloaded."""
    given = {"junit_artifact": "a", "results_artifact_pattern": "b"}
    done = post(scene, **given)
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.log).contains("not both")
    assert_that(done.steps["Collect test records"]).is_equal_to("skipped")
    assert_that(scene.comment).is_none()


def test_numbers_of_a_tool_without_a_file(scene: Scene) -> None:
    """They are shown as given; without any the report says that there are none."""
    counts = {"tests_passed": "4", "tests_failed": "0", "tests_total": "5"}
    post(scene, **counts, job_result="success", coverage_percent="81.5")
    assert_that(scene.comment).contains("| **4** |", "| 5 |", "81.5%")
    done = post(scene, job_result="success")
    assert_that(done.result).is_equal_to("success")
    assert_that(scene.comment).contains("left no report to count")


def test_a_coverage_artifact_of_the_caller(scene: Scene) -> None:
    """Its thresholds are judged here; a file that is not there never meets one."""
    artifact(scene, "cov", (PYTEST / "passed/coverage.xml", "out/coverage.xml"))
    given = {
        "coverage_artifact_name": "cov",
        "coverage_file": "out/coverage.xml",
        "tests_passed": "3",
        "job_result": "success",
    }
    post(scene, **given, coverage_threshold=75.0)
    assert_that(scene.comment).contains("All tests passed", "75.00%", "✅ met")
    post(scene, **given, coverage_threshold_branches="51")
    assert_that(scene.comment).contains("below the threshold of 51%")
    given["coverage_file"] = "gone.xml"
    post(scene, **given, coverage_threshold=1.0)
    assert_that(scene.comment).contains("was not measured")


def test_a_file_the_caller_wrote_is_posted_as_it_is(scene: Scene) -> None:
    """Nothing is downloaded and no report is made."""

    def lay(workspace: Path) -> None:
        """Leave the caller's text."""
        (workspace / "own.md").write_text("my own words")

    given = {"prebuilt-test-summary-file": "own.md", "comment-marker": "x"}
    given |= {"test-suite-name": "Unit"}
    done = scene.post(base.publisher_inputs({"with": given}, {}), before=lay)
    assert_that(scene.comment).is_equal_to("my own words")
    assert_that(done.steps["Write the report"]).is_equal_to("skipped")


def test_the_posting_job_reads_and_writes_only_the_comment() -> None:
    """It reads the code and the list of the artifacts, and no more."""
    job = base.load(base.PUBLISHER)["jobs"]["publish-test-summary"]
    assert_that(job["permissions"]).is_equal_to(
        {"actions": "read", "contents": "read", "pull-requests": "write"}
    )


@pytest.mark.parametrize(("expected", "result"), [("1", "success"), ("2", "failure")])
def test_a_record_that_is_missing(scene: Scene, expected: str, result: str) -> None:
    """The caller says how many there are; what arrived alone would look whole."""
    played = scenes.play(scene.root / "other", "python", "passed")
    scene.store |= played.scene.store
    given = {"results-artifact-pattern": "python-results-*", "job-result": "success"}
    given |= {"test-suite-name": "Unit", "comment-marker": "unit"}
    given |= {"results-expected-count": expected}
    done = scene.post(base.publisher_inputs({"with": given}, {}))
    assert_that(done.result).is_equal_to(result)
    said = "2 results expected, 1 found"
    assert_that(said in (scene.comment or "")).is_equal_to(expected == "2")
