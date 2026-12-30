# SPDX-License-Identifier: MIT
"""The preview of the new report changes nothing without its variable (#2123).

The conditions and values of the two workflows are evaluated as the runner does, and
their real commands run on the files of a real pytest run.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from itertools import product
from pathlib import Path
from typing import Any

import publisher_run as publisher
import pytest
import report_run
from assertpy import assert_that

PYTHON = "reusable-test-python.yml"
VARIABLE = "vars.LGTM_CI_REPORT_SHADOW"
JOBS = ((PYTHON, "test"), (publisher.PUBLISHER, "publish-test-summary"))
OURS = ("results_report.py", "-report-")
MATRIX = json.dumps({"include": [{"python-version": "3.13"}]})
CASE = report_run.samples.RUNNERS / "pytest" / "failed"


def _steps(name: str, job: str) -> list[dict[str, Any]]:
    """Return the steps of a job."""
    steps: list[dict[str, Any]] = publisher.load(name)["jobs"][job]["steps"]
    return steps


def _preview(name: str, job: str) -> list[dict[str, Any]]:
    """Return the steps that belong to the preview, by what they do."""
    return [
        step
        for step in _steps(name, job)
        if any(word in f"{step.get('run')} {step.get('with')}" for word in OURS)
    ]


def _context(variable: str | None = "true", **more: Any) -> dict[str, Any]:
    """Return a finished test job of one version, as the expressions see it."""
    found: dict[str, Any] = publisher.facade_context(PYTHON, {"inputs.coverage": True})
    return found | {
        VARIABLE: variable,
        "job.check_run_id": 99.0,
        "job.status": "success",
        "job.workflow_sha": "abc",
        "matrix.python-version": "3.13",
        "needs.prepare.outputs.call-id": "7",
        "needs.prepare.outputs.matrix": MATRIX,
        "needs.prepare.outputs.matrix-count": "1",
        "needs.prepare.outputs.package-manager": "uv",
        "needs.prepare.outputs.pipeline-skip": "false",
        "needs.prepare.result": "success",
        "needs.test.result": "failure",
        "needs.aggregate.result": "failure",
        "steps.egress.outcome": "success",
        "steps.tests-start.outputs.started-at": "1",
        "steps.run.outcome": "failure",
        "steps.run.outputs.exit-code": "1",
        "steps.run.outputs.coverage-file": "coverage.json",
        **more,
    }


def test_no_step_of_the_preview_runs_without_the_variable() -> None:
    """Whatever the job did, every step of the preview is skipped."""
    for (name, job), variable, status in product(
        JOBS, (None, "", "false", "1"), ("success", "failure", "cancelled")
    ):
        steps = _preview(name, job)
        assert_that(len(steps)).is_greater_than_or_equal_to(2)
        context = _context(variable) | {
            "job.status": status,
            "inputs.report-call": "python",
            "steps.record.outcome": "success",
            "steps.records.outcome": "success",
        }
        for step in steps:
            ran = publisher.admitted(step.get("if"), context)
            assert_that(ran).described_as(f"{step['name']}, {variable}").is_false()


def test_the_only_output_of_the_preview_is_empty_without_the_variable() -> None:
    """An empty output is not set, so the job has the outputs it had."""
    for variable, wanted in ((None, ""), ("false", ""), ("true", "99")):
        outputs = publisher.job_outputs(PYTHON, "prepare", _context(variable))
        assert_that(outputs["needs.prepare.outputs.call-id"]).is_equal_to(wanted)


def test_a_mistake_in_the_preview_changes_no_result() -> None:
    """Its steps may fail and end in time, and nothing else reads what they leave."""
    for name, job in JOBS:
        ours = _preview(name, job)
        for step in ours:
            assert_that(step["continue-on-error"]).is_true()
            assert_that(step["timeout-minutes"]).is_between(1, 5)
        others = [step for step in _steps(name, job) if step not in ours]
        outputs = publisher.load(name)["jobs"][job].get("outputs", {})
        for step in ours:
            read = f"steps.{step.get('id', 'none')}."
            assert_that(json.dumps([others, outputs])).does_not_contain(read)


def test_the_preview_needs_no_permission() -> None:
    """The jobs have the permissions they had."""
    jobs = {job: publisher.load(name)["jobs"][job] for name, job in JOBS}
    assert_that(jobs["test"]["permissions"]).is_equal_to({"contents": "read"})
    assert_that(jobs["publish-test-summary"]["permissions"]).is_equal_to(
        {"contents": "read", "pull-requests": "write"}
    )


def _written(root: Path, context: dict[str, Any]) -> Path:
    """Run the step that writes the record and return the file it uploads."""
    checkout, temp = root / "job", root / "job-temp"
    checkout.mkdir(parents=True)
    temp.mkdir()
    shutil.copy(CASE / "pytest-report.json", checkout / "pytest-results.json")
    shutil.copy(CASE / "coverage.json", checkout / "coverage.json")
    context = context | {"runner.temp": str(temp)}
    step = publisher.step(PYTHON, "test", "Write test record")
    if not publisher.admitted(step["if"], context):
        raise AssertionError("the step is skipped with the variable")
    env = {
        k: publisher.string(publisher.render(v, context))
        for k, v in step["env"].items()
    }
    script = report_run.ACTIONS / "results_report.py"
    done = subprocess.run(
        [sys.executable, "-I", str(script), "write"],
        env=env
        | publisher.github_environment(checkout, root / "write.out")
        | {"RESULTS_OUTPUT": str(root / "results.json")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(done.returncode).described_as(done.stdout).is_equal_to(0)
    upload = publisher.step(PYTHON, "test", "Upload test record")
    return Path(publisher.string(publisher.render(upload["with"]["path"], context)))


def _published(root: Path, context: dict[str, Any]) -> tuple[publisher.Run, str]:
    """Run the publisher after a test job; return what it did and its summary."""
    root.mkdir()
    record = _written(root, context | {VARIABLE: "true"})
    today = root / "results.json"
    name = publisher.upload_name(PYTHON, "test", "Upload test record", context)
    artifacts = {
        "python-results-3.13": {"results.json": today},
        "python-coverage": {"coverage.json": CASE / "coverage.json"},
        name: {"results.v2.json": record},
    }
    context = context | {"inputs.python-version": "3.13"}
    run = publisher.run_publisher(root / "publisher", PYTHON, context, artifacts)
    if run is None:
        raise AssertionError("the publisher does not run")
    summary = root / "publisher" / "preview-summary.md"
    return run, summary.read_text("utf-8") if summary.is_file() else ""


def _dated(comment: str) -> str:
    """Return a comment without the day it was made."""
    return re.sub(r"\d{4}-\d\d-\d\d", "(date)", comment)


def test_the_report_goes_to_the_summary_and_the_comment_stays(tmp_path: Path) -> None:
    """With the variable there is one comment, today's, and a marked preview."""
    before, nothing = _published(tmp_path / "off", _context(None))
    after, summary = _published(tmp_path / "on", _context("true"))
    assert_that(nothing).is_empty()
    assert_that(_dated(after.comment)).is_not_empty().is_equal_to(
        _dated(before.comment)
    )
    assert_that((after.failed, after.posted_by)).is_equal_to(
        (before.failed, before.posted_by)
    )
    first, _, report = summary.partition("\n\n")
    assert_that(first).starts_with("**Preview of the new test report")
    assert_that(report).starts_with("## 🧪").contains("1 test failed", "test_add_wrong")
    assert_that(report).contains("Lines and branches", "/job/99")
    assert_that([name for name in after.ran if name not in before.ran]).is_equal_to(
        ["Download test records", "Preview the new report"]
    )


@pytest.mark.parametrize("broken", [{"needs.prepare.outputs.matrix": "{"}])
def test_a_broken_preview_leaves_the_posting_job_as_it_was(
    tmp_path: Path, broken: dict[str, Any]
) -> None:
    """The step fails, today's comment is posted, and the job has its result."""
    context = _context("true")
    before, _ = _published(tmp_path / "good", context)
    caller = publisher.publisher_job(PYTHON)
    results = tmp_path / "good" / "results.json"
    after = publisher.run_caller(
        tmp_path / "broken",
        caller,
        context | broken | {"inputs.python-version": "3.13"},
        {
            "python-results-3.13": {"results.json": results},
            "python-coverage": {"coverage.json": CASE / "coverage.json"},
        },
    )
    assert_that(after.log).contains("MATRIX_JSON is not JSON")
    assert_that(after.failed).is_equal_to(before.failed)
    assert_that(_dated(after.comment)).is_equal_to(_dated(before.comment))
