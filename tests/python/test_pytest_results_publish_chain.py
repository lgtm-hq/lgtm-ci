# SPDX-License-Identifier: MIT
"""The example ``pytest-pipenv.yml``: from the action to the comment (#1834).

The caller runs pytest itself, hands the report to the action ``pytest-results``,
uploads the record and calls the workflow that posts. Names, patterns and inputs are
those of the example, so a reader who copies it gets what is proved here.
"""

from __future__ import annotations

import fnmatch
import json
from pathlib import Path
from typing import Any

import publisher_run as base
import pytest
import report_scenes as scenes
import yaml
from assertpy import assert_that
from workflow_run import STAMPED, Scene

EXAMPLE = base.PROJECT_ROOT / "examples/pytest-pipenv.yml"
ACTION = "lgtm-hq/lgtm-ci/.github/actions/pytest-results@"
GUARD = "${{ !cancelled() && github.event_name == 'pull_request' }}"


@pytest.fixture(name="jobs", scope="module")
def _jobs() -> dict[str, Any]:
    """Return the jobs of the example."""
    jobs: dict[str, Any] = yaml.safe_load(EXAMPLE.read_text("utf-8"))["jobs"]
    return jobs


def _step(jobs: dict[str, Any], start: str) -> dict[str, Any]:
    """Return the last step of the test job that uses an action."""
    steps: list[dict[str, Any]] = jobs["test"]["steps"]
    found: dict[str, Any] = next(
        step for step in reversed(steps) if str(step.get("uses", "")).startswith(start)
    )
    return found


def _play(root: Path, jobs: dict[str, Any], case: str, result: str) -> Scene:
    """Run the action on a real report and post what it left; "" has no report."""
    scene = Scene(root, "reusable-test-e2e.yml")
    given = _step(jobs, ACTION)["with"]

    def lay(workspace: Path) -> None:
        """Leave the files where the example's pytest writes them."""
        for name in ("report", "junit"):
            (workspace / given[name]).parent.mkdir(parents=True, exist_ok=True)
        folder = scenes.RUNNERS / "pytest" / case
        data = json.loads((folder / "pytest-report.json").read_text("utf-8"))
        data["created"] = STAMPED + 60.5
        (workspace / given["report"]).write_text(json.dumps(data))
        junit = (folder / "junit.xml").read_text("utf-8")
        junit = junit.replace('timestamp="2026', 'timestamp="2099')
        (workspace / given["junit"]).write_text(junit)

    texts = {key.replace("-", "_"): str(value) for key, value in given.items()}
    texts = {key: value for key, value in texts.items() if "${{" not in value}
    done = scene.action("pytest-results", before=lay if case else None, **texts)
    if done.result == "success":
        name = _step(jobs, "actions/upload-artifact@")["with"]["name"]
        record = done.workspace / done.outputs["results-json"]
        scene.store[name] = record.parent
    context = {"needs.test.result": result}
    scene.post(base.publisher_inputs(jobs["test-summary"], context))
    return scene


def test_the_pattern_of_the_comment_finds_the_upload(jobs: dict[str, Any]) -> None:
    """The name is a literal, and the comment is posted for a failed job too."""
    upload, posting = _step(jobs, "actions/upload-artifact@"), jobs["test-summary"]
    name = upload["with"]["name"]
    assert_that(name).does_not_contain("${{")
    pattern = posting["with"]["results-artifact-pattern"]
    assert_that(fnmatch.fnmatchcase(name, pattern)).is_true()
    assert_that(posting["with"]["job-result"]).is_equal_to("${{ needs.test.result }}")
    assert_that(posting["if"]).is_equal_to(GUARD)


@pytest.mark.parametrize(
    ("case", "result", "words"),
    [
        ("passed", "success", ("All tests passed",)),
        ("failed", "failure", ("1 test failed", "known rounding bug")),
        ("", "failure", ("There is no test report",)),
    ],
    ids=["passed", "failed", "set-up failed"],
)
def test_the_comment_of_the_example(
    tmp_path: Path, jobs: dict[str, Any], case: str, result: str, words: tuple[str, ...]
) -> None:
    """Counts and reasons when there is a report, and no counts without one."""
    scene = _play(tmp_path, jobs, case, result)
    assert_that(scene.comment).contains(*words)
    assert_that("| ✅ Passed |" in (scene.comment or "")).is_equal_to(bool(case))
