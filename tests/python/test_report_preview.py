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
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path
from typing import Any

import publisher_run as publisher
import pytest
import report_run
from assertpy import assert_that

PYTHON, NODE = "reusable-test-python.yml", "reusable-test-node.yml"
RUST = "reusable-rust-test.yml"
VARIABLE = "vars.LGTM_CI_REPORT_SHADOW"
RUNNERS = {
    PYTHON: "test",
    NODE: "test-vitest",
    "reusable-test-node-run.yml": "test-vitest",
    RUST: "test",
    "reusable-rust-test-run.yml": "test",
}
JOBS = (*RUNNERS.items(), (publisher.PUBLISHER, "publish-test-summary"))
OURS = ("results_report.py", "-report-")
CASE = report_run.samples.RUNNERS / "pytest" / "failed"


@dataclass(frozen=True)
class Language:
    """How one workflow runs its tests, and a real run for it."""

    workflow: str
    key: str
    version: str
    prefix: str
    case: Path
    #: Where the workflow's tool leaves each file of the case.
    files: dict[str, str]
    #: What stands in the report of this run and nowhere in today's comment.
    said: tuple[str, ...]

    @property
    def job(self) -> str:
        """Return the job that runs the tests."""
        return RUNNERS[self.workflow]

    @property
    def coverage(self) -> str:
        """Return where the coverage lies."""
        return next((path for path in self.files.values() if "coverage" in path), "")


LANGUAGES = {
    "python": Language(
        PYTHON,
        "python-version",
        "3.13",
        "python",
        CASE,
        {"pytest-report.json": "pytest-results.json", "coverage.json": "coverage.json"},
        ("test_add_wrong", "Lines and branches", "/job/99", "pytest · uv"),
    ),
    "node": Language(
        NODE,
        "node-version",
        "22",
        "node",
        report_run.samples.RUNNERS / "vitest" / "failed",
        {
            "vitest-report.json": "vitest-results.json",
            "coverage/coverage-summary.json": "coverage/coverage-summary.json",
        },
        ("adds wrongly", "Statements", "/job/99", "vitest · Node.js v22.21.0 · npm"),
    ),
    "rust": Language(
        RUST,
        "rust-toolchain",
        "stable",
        "rust",
        report_run.samples.RUNNERS / "nextest" / "failed",
        {"junit.xml": "target/nextest/ci/junit.xml"},
        ("adds_wrongly", "/job/99", "cargo-nextest · Rust 1.92.0", "were skipped"),
    ),
}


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


def _context(
    variable: str | None = "true", language: str = "python", **more: Any
) -> dict[str, Any]:
    """Return a finished test job of one version, as the expressions see it."""
    own = LANGUAGES[language]
    found: dict[str, Any] = publisher.facade_context(
        own.workflow, {"inputs.coverage": bool(own.coverage)}
    )
    matrix = json.dumps({"include": [{own.key: own.version}]})
    return found | {
        VARIABLE: variable,
        "job.check_run_id": 99.0,
        "job.status": "success",
        "job.workflow_sha": "abc",
        f"matrix.{own.key}": own.version,
        f"inputs.{own.key}": own.version,
        "needs.prepare.outputs.call-id": "7",
        "needs.prepare.outputs.matrix": matrix,
        "needs.prepare.outputs.matrix-count": "1",
        "needs.prepare.outputs.package-manager": "uv",
        "needs.prepare.outputs.pipeline-skip": "false",
        "needs.prepare.result": "success",
        f"needs.{own.job}.result": "failure",
        "needs.aggregate.result": "failure",
        "needs.aggregate-tests.result": "failure",
        "steps.egress.outcome": "success",
        "steps.node-setup.outputs.node-version": "v22.21.0",
        "steps.tests-start.outputs.started-at": "1",
        "steps.rust.outputs.rustc-version": "1.92.0",
        "steps.run-nextest.outcome": "failure",
        "steps.run-coverage.outcome": "skipped",
        "steps.run.outcome": "failure",
        "steps.run.outputs.exit-code": "1",
        "steps.run.outputs.coverage-file": own.coverage,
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


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_only_output_of_the_preview_is_empty_without_the_variable(
    language: str,
) -> None:
    """An empty output is not set, so the job has the outputs it had."""
    name = LANGUAGES[language].workflow
    for variable, wanted in ((None, ""), ("false", ""), ("true", "99")):
        outputs = publisher.job_outputs(name, "prepare", _context(variable, language))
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
    for name, job in JOBS:
        wanted = {"contents": "read"}
        if name == publisher.PUBLISHER:
            wanted |= {"pull-requests": "write"}
        found = publisher.load(name)["jobs"][job]["permissions"]
        assert_that(found).described_as(name).is_equal_to(wanted)


def _written(root: Path, context: dict[str, Any], language: str = "python") -> Path:
    """Run the step that writes the record and return the file it uploads."""
    own, checkout, temp = LANGUAGES[language], root / "job", root / "job-temp"
    temp.mkdir(parents=True)
    for source, target in own.files.items():
        (checkout / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(own.case / source, checkout / target)
    context = context | {"runner.temp": str(temp)}
    step = publisher.step(own.workflow, own.job, "Write test record")
    if not publisher.admitted(step["if"], context):
        raise AssertionError("the step is skipped with the variable")
    env = {
        key: publisher.string(publisher.render(value, context))
        for key, value in step["env"].items()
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
    upload = publisher.step(own.workflow, own.job, "Upload test record")
    return Path(publisher.string(publisher.render(upload["with"]["path"], context)))


def _artifacts(root: Path, own: Language) -> dict[str, dict[str, Path]]:
    """Return what the test job uploads today."""
    found = {
        f"{own.prefix}-results-{own.version}": {"results.json": root / "results.json"}
    }
    for name, path in own.files.items():
        if path == own.coverage:
            found[f"{own.prefix}-coverage"] = {path: own.case / name}
    return found


def _published(
    root: Path, context: dict[str, Any], language: str = "python"
) -> tuple[publisher.Run, str]:
    """Run the publisher after a test job; return what it did and its summary."""
    own = LANGUAGES[language]
    record = _written(root, context | {VARIABLE: "true"}, language)
    name = publisher.upload_name(own.workflow, own.job, "Upload test record", context)
    artifacts = _artifacts(root, own) | {name: {"results.v2.json": record}}
    run = publisher.run_publisher(root / "publisher", own.workflow, context, artifacts)
    if run is None:
        raise AssertionError("the publisher does not run")
    summary = root / "publisher" / "preview-summary.md"
    return run, summary.read_text("utf-8") if summary.is_file() else ""


def _dated(comment: str) -> str:
    """Return a comment without the day it was made."""
    return re.sub(r"\d{4}-\d\d-\d\d", "(date)", comment)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_report_goes_to_the_summary_and_the_comment_stays(
    tmp_path: Path, language: str
) -> None:
    """With the variable there is one comment, today's, and a marked preview."""
    before, nothing = _published(tmp_path / "off", _context(None, language), language)
    after, summary = _published(tmp_path / "on", _context("true", language), language)
    assert_that(nothing).is_empty()
    assert_that(_dated(after.comment)).is_not_empty().is_equal_to(
        _dated(before.comment)
    )
    assert_that((after.failed, after.posted_by)).is_equal_to(
        (before.failed, before.posted_by)
    )
    first, _, report = summary.partition("\n\n")
    assert_that(first).starts_with("**Preview of the new test report")
    assert_that(report).starts_with("## 🧪").contains("1 test failed")
    assert_that(report).contains(*LANGUAGES[language].said)
    assert_that([name for name in after.ran if name not in before.ran]).is_equal_to(
        ["Download test records", "Preview the new report"]
    )


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_broken_preview_leaves_the_posting_job_as_it_was(
    tmp_path: Path, language: str
) -> None:
    """The step fails, today's comment is posted, and the job has its result."""
    own, context = LANGUAGES[language], _context("true", language)
    before, _ = _published(tmp_path / "good", context, language)
    after = publisher.run_caller(
        tmp_path / "broken",
        publisher.publisher_job(own.workflow),
        context | {"needs.prepare.outputs.matrix": "{"},
        _artifacts(tmp_path / "good", own),
    )
    assert_that(after.log).contains("MATRIX_JSON is not JSON")
    assert_that(after.failed).is_equal_to(before.failed)
    assert_that(_dated(after.comment)).is_equal_to(_dated(before.comment))


def test_a_post_test_command_that_failed_is_named(tmp_path: Path) -> None:
    """In Node a command can run after the tests; it is what failed then."""
    passed = {
        "steps.run.outcome": "success",
        "steps.run.outputs.exit-code": "0",
        "steps.post-test.outcome": "failure",
        "job.status": "failure",
    }
    language = LANGUAGES["node"]
    case = language.case.parent / "passed"
    context = _context("true", "node", **passed)
    LANGUAGES["passed"] = replace(language, case=case)
    try:
        _, summary = _published(tmp_path / "run", context, "passed")
    finally:
        del LANGUAGES["passed"]
    assert_that(summary).contains("the step “Run post-test command” failed")


def test_without_a_matrix_there_is_no_preview() -> None:
    """When preparing the matrix failed, the comment stays today's alone."""
    context = _context("true", "node") | {"needs.prepare.outputs.matrix": ""}
    given = publisher.publisher_inputs(publisher.publisher_job(NODE), context)
    assert_that(given["inputs.report-call"]).is_empty()


def test_the_custom_workflow_has_no_preview_yet() -> None:
    """It shares its lines with the Node workflow and gets the preview later."""
    text = (publisher.WORKFLOWS / "reusable-test-node-custom.yml").read_text("utf-8")
    assert_that(text).does_not_contain("LGTM_CI_REPORT_SHADOW")
