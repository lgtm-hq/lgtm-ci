# SPDX-License-Identifier: MIT
"""The preview of the new report changes nothing without its variable (#2123).

The conditions and values of the two workflows are evaluated as the runner does, and
their real commands run on the files of a real pytest run.
"""

from __future__ import annotations

import json
import os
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
import yaml
from assertpy import assert_that

PYTHON, NODE = "reusable-test-python.yml", "reusable-test-node.yml"
CUSTOM = "reusable-test-node-custom.yml"
RUST, SHELL = "reusable-rust-test.yml", "reusable-test-shell.yml"
COVERAGE, SITE = "reusable-coverage.yml", "reusable-site-quality.yml"
E2E, E2E_MATRIX = "reusable-test-e2e-playwright.yml", "reusable-test-e2e-matrix.yml"
VARIABLE = "vars.LGTM_CI_REPORT_SHADOW"
RUNNERS = {
    PYTHON: "test",
    NODE: "test-vitest",
    "reusable-test-node-run.yml": "test-vitest",
    SHELL: "test",
    "reusable-test-shell-run.yml": "test",
    E2E: "test",
    COVERAGE: "coverage",
    SITE: "site-test",
    CUSTOM: "test",
    RUST: "test",
    "reusable-rust-test-run.yml": "test",
}
JOBS = (
    *RUNNERS.items(),
    (SHELL, "test-sharded"),
    (E2E_MATRIX, "test"),
    (E2E_MATRIX, "merge"),
    ("reusable-test-shell-run.yml", "test-sharded"),
    (publisher.PUBLISHER, "publish-test-summary"),
)
OURS = ("results_report.py", "-report-", "test record-")
CASE = report_run.samples.RUNNERS / "pytest" / "failed"


@dataclass(frozen=True)
class Matrix:
    """The matrix of a workflow: its key and the one value of these runs."""

    key: str = ""
    version: str = ""
    #: The job every call has once, whose number is the id of the call.
    first: str = "prepare"


@dataclass(frozen=True)
class Language:
    """How one workflow runs its tests, and a real run for it."""

    workflow: str
    matrix: Matrix
    prefix: str
    case: Path
    #: Where the workflow's tool leaves each file of the case.
    files: dict[str, str]
    #: What stands in the report of this run and nowhere in today's comment.
    said: tuple[str, ...]

    @property
    def results(self) -> str:
        """Return the name of today's artifact."""
        if self.workflow == E2E:
            return f"playwright-results-{publisher.RUN_ID}"
        if self.workflow == COVERAGE:
            return "coverage-report-results"
        return "-".join(filter(None, (self.prefix, "results", self.matrix.version)))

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
        Matrix("python-version", "3.13"),
        "python",
        CASE,
        {"pytest-report.json": "pytest-results.json", "coverage.json": "coverage.json"},
        ("test_add_wrong", "Lines and branches", "/job/99", "pytest · uv"),
    ),
    "node": Language(
        NODE,
        Matrix("node-version", "22"),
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
        Matrix("rust-toolchain", "stable"),
        "rust",
        report_run.samples.RUNNERS / "nextest" / "failed",
        {"junit.xml": "target/nextest/ci/junit.xml"},
        ("adds_wrongly", "/job/99", "cargo-nextest · Rust 1.92.0", "were skipped"),
    ),
    "shell": Language(
        SHELL,
        Matrix(first="test"),
        "shell",
        report_run.samples.RUNNERS / "bats" / "failed",
        {"results.tap": "bats-report.tap"},
        ("adds wrongly", "tests/mixed.bats:15", "/job/99", "bats"),
    ),
    "playwright": Language(
        E2E,
        Matrix(first="test"),
        "playwright",
        report_run.samples.RUNNERS / "playwright" / "failed",
        {"playwright-report.json": "playwright-results.json"},
        (
            "adds wrongly",
            "1 test passed on a retry, which does not count as a failure here",
            "/job/99",
            "playwright",
        ),
    ),
    "coverage": Language(
        COVERAGE,
        Matrix(first="coverage"),
        "coverage",
        report_run.samples.RUNNERS / "pytest" / "passed",
        {"coverage.json": "coverage.json"},
        ("Line and branch coverage 70.00% is below the threshold of 80%", "/job/99"),
    ),
    "site": Language(
        SITE,
        Matrix(first="site-test"),
        "site",
        report_run.samples.RUNNERS / "vitest" / "failed",
        {"vitest-report.json": "vitest-results.json"},
        ("adds wrongly", "mixed.test.js:13", "/job/99", "Node.js v22.21.0"),
    ),
    "custom": Language(
        CUSTOM,
        Matrix("node-version", "22"),
        "node_custom",
        report_run.samples.RUNNERS / "jest" / "failed",
        {
            "junit.xml": "reports/junit.xml",
            "coverage/coverage-summary.json": "coverage/coverage-summary.json",
        },
        ("<b>1. adds wrongly</b>", "Statements", "/job/99", "jest · Node.js v22.21.0"),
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
        and step.get("name") != "Upload Playwright report"
    ]


def _context(
    variable: str | None = "true", language: str = "python", **more: Any
) -> dict[str, Any]:
    """Return a finished test job of one version, as the expressions see it."""
    own = LANGUAGES[language]
    found: dict[str, Any] = publisher.facade_context(
        own.workflow, {"inputs.coverage": bool(own.coverage)}
    )
    matrix = json.dumps({"include": [{own.matrix.key: own.matrix.version}]})
    if own.matrix.key:
        found |= {
            f"matrix.{own.matrix.key}": own.matrix.version,
            f"inputs.{own.matrix.key}": own.matrix.version,
        }
    return found | {
        VARIABLE: variable,
        "job.check_run_id": 99.0,
        "job.status": "success",
        "job.workflow_sha": "abc",
        f"needs.{own.matrix.first}.outputs.call-id": "7" if own.matrix.key else "99",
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
        "steps.coverage-run.outcome": "skipped",
        "needs.shard-setup.result": "skipped",
        "inputs.threshold": 80.0,
        "steps.collect.outcome": "success",
        "steps.collect.outputs.merged-coverage-file": "coverage.json",
        "inputs.vitest-json-path": "vitest-results.json",
        "inputs.publish-test-summary": True,
        "steps.test-run.outcome": "failure",
        "needs.site-test.outputs.tests-passed": "2",
        "needs.site-test.outputs.tests-failed": "1",
        "needs.site-test.outputs.tests-total": "3",
        "inputs.test-report-path": "reports/junit.xml",
        "inputs.test-tool": "jest",
        "steps.custom-run.outcome": "failure",
        "steps.test.outcome": "failure",
        "steps.test.outputs.exit-code": "1",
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
    own = LANGUAGES[language]
    jobs = (
        (own.matrix.first, "shard-setup")
        if own.workflow == SHELL
        else (own.matrix.first,)
    )
    for job, (variable, wanted) in product(
        jobs, ((None, ""), ("false", ""), ("true", "99"))
    ):
        context = _context(variable, language)
        outputs = publisher.job_outputs(own.workflow, job, context)
        assert_that(outputs[f"needs.{job}.outputs.call-id"]).is_equal_to(wanted)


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


def _write(root: Path, workflow: str, job: str, context: dict[str, Any]) -> Path:
    """Run the step that writes the record and return what the next one uploads."""
    context = context | {"runner.temp": str(root / "job-temp")}
    step = publisher.step(workflow, job, "Write test record")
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
        | publisher.github_environment(root / "job", root / "write.out")
        | {"RESULTS_OUTPUT": str(root / "results.json")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(done.returncode).described_as(done.stdout).is_equal_to(0)
    upload = publisher.step(workflow, job, "Upload test record")
    return Path(publisher.string(publisher.render(upload["with"]["path"], context)))


def _written(root: Path, context: dict[str, Any], language: str = "python") -> Path:
    """Put the files of a real run in place and write their record."""
    own = LANGUAGES[language]
    (root / "job-temp").mkdir(parents=True)
    for source, target in own.files.items():
        (root / "job" / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(own.case / source, root / "job" / target)
    return _write(root, own.workflow, own.job, context)


def _artifacts(root: Path, own: Language) -> dict[str, dict[str, Path]]:
    """Return what the test job uploads today."""
    found = {own.results: {"results.json": root / "results.json"}}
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
    assert_that(report).starts_with("## 🧪")
    if any("results" in path for path in LANGUAGES[language].files.values()):
        assert_that(report).contains("1 test failed")
    assert_that(report).contains(*LANGUAGES[language].said)
    assert_that(report).does_not_contain("incomplete")
    assert_that([name for name in after.ran if name not in before.ran]).is_equal_to(
        ["Download test records", "Preview the new report"]
    )


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_broken_preview_leaves_the_posting_job_as_it_was(
    tmp_path: Path, language: str
) -> None:
    """The step fails, today's comment is posted, and the job has its result."""
    own = LANGUAGES[language]
    wrong = {"needs.prepare.outputs.matrix": "{"}, "MATRIX_JSON is not JSON"
    if not own.matrix.key:
        wrong = {f"needs.{own.job}.result": "odd"}, "JOB_RESULT must be one of"
    context = _context("true", language)
    before, _ = _published(tmp_path / "good", context, language)
    after = publisher.run_caller(
        tmp_path / "broken",
        publisher.publisher_job(own.workflow),
        context | wrong[0],
        _artifacts(tmp_path / "good", own),
    )
    assert_that(after.log).contains(wrong[1])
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


def _matrix(root: Path, env: dict[str, str]) -> str:
    """Return the matrix the workflow's own script makes."""
    subprocess.run(
        ["bash", str(report_run.ACTIONS / "generate-matrix.sh")],
        env=env
        | {"GITHUB_OUTPUT": str(root / "matrix.out"), "PATH": os.environ["PATH"]},
        capture_output=True,
        check=True,
    )
    matrix: str = publisher.read_outputs(root / "matrix.out")["matrix"]
    return matrix


def sharded(root: Path, variable: str | None = "true") -> dict[str, Any]:
    """Run two shell shards and the publisher; return the run, summary and artifacts.

    The tests are two real runs. kcov wrote its file for the first one; it stands for
    both, as if both had run the same lines.
    """
    bats = report_run.samples.RUNNERS / "bats"
    root.mkdir(parents=True)
    context = _context(variable, "shell") | {
        "inputs.coverage": True,
        "inputs.coverage-shards": 2.0,
        "inputs.coverage-threshold": 60.0,
        "needs.test.result": "skipped",
        "needs.test.outputs.call-id": "",
        "needs.shard-setup.result": "success",
        "needs.shard-setup.outputs.call-id": "7",
        "needs.shard-setup.outputs.matrix": _matrix(
            root, {"STEP": "coverage-shards", "SHARD_TOTAL": "2"}
        ),
        "needs.test-sharded.result": "failure",
    }
    artifacts: dict[str, dict[str, Path]] = {}
    for index, name in enumerate(("passed", "failed")):
        job = root / f"shard-{index}"
        (job / "job-temp").mkdir(parents=True)
        (job / "job" / "coverage-report" / "bats.1").mkdir(parents=True)
        shutil.copy(bats / name / "results.tap", job / "job" / "bats-report.tap")
        (job / "job" / "bats-output.tap").write_text("the console")
        shutil.copy(
            bats / "passed" / "cobertura.xml",
            job / "job" / "coverage-report" / "bats.1",
        )
        own = context | {
            VARIABLE: "true",
            "matrix.shard": float(index),
            "steps.coverage-run.outcome": "success" if name == "passed" else "failure",
            "steps.coverage-run.outputs.exit-code": "0" if name == "passed" else "1",
        }
        folder = _write(job, SHELL, "test-sharded", own)
        upload = publisher.upload_name(SHELL, "test-sharded", "Upload test record", own)
        artifacts[upload] = {
            path.relative_to(folder).as_posix(): path
            for path in folder.rglob("*")
            if path.is_file()
        }
    today = root / "results.json"
    today.write_text((root / "shard-1" / "results.json").read_text("utf-8"))
    artifacts["shell-results"] = {"results.json": today}
    run = publisher.run_publisher(root / "publisher", SHELL, context, artifacts)
    summary = root / "publisher" / "preview-summary.md"
    text = summary.read_text("utf-8") if summary.is_file() else ""
    return {"run": run, "summary": text, "artifacts": artifacts}


def test_shell_shards_are_one_report(tmp_path: Path) -> None:
    """Counts are added, kcov's files are merged, and all are judged together."""
    found = sharded(tmp_path / "on")
    assert_that(found["artifacts"]).contains_key("shell-report-7-0", "shell-report-7-1")
    report = found["summary"]
    assert_that(report).contains("line coverage 57.14% is below the threshold of 60%")
    assert_that(report).contains("4 / 7", "adds wrongly", "| 4 | **1** | 1 | 6 |")
    before = sharded(tmp_path / "off", None)
    assert_that(before["summary"]).is_empty()
    assert_that(_dated(found["run"].comment)).is_equal_to(_dated(before["run"].comment))
    assert_that(found["run"].failed).is_equal_to(before["run"].failed)


@pytest.mark.parametrize(
    ("code", "interrupted", "stopped"),
    [
        ("0", "", False),
        ("1", "", False),
        ("124", "", True),
        ("1", "true", True),
        ("", "", True),
    ],
)
def test_a_kcov_run_that_was_stopped_is_not_complete(
    code: str, interrupted: str, stopped: bool
) -> None:
    """The record follows the rule of the completion manifest (#1531)."""
    context = _context("true", "shell") | {
        "steps.coverage-run.outcome": "failure",
        "steps.coverage-run.outputs.exit-code": code,
        "steps.coverage-run.outputs.interrupted": interrupted,
    }
    for job in ("test", "test-sharded"):
        env = publisher.step(SHELL, job, "Write test record")["env"]
        found = publisher.string(publisher.render(env["INTERRUPTED"], context))
        assert_that(found).is_equal_to(str(stopped).lower())


def _e2e_matrix(root: Path) -> str:
    """Return the matrix the workflow's own script makes."""
    env = {"STEP": "e2e-matrix", "SUITES": "smoke", "BROWSERS": "chromium,firefox"}
    return _matrix(root, env | {"SHARDS": "2"})


def _merge_job(root: Path, context: dict[str, Any]) -> str:
    """Run the preview step of the merge job; return the summary, empty without it."""
    step = publisher.step(E2E_MATRIX, "merge", "Preview the new report")
    if not publisher.admitted(step["if"], context):
        return ""
    env = {
        key: publisher.string(publisher.render(value, context))
        for key, value in step["env"].items()
    }
    summary = root / "summary.md"
    subprocess.run(
        [sys.executable, "-I", str(report_run.ACTIONS / "results_report.py"), "report"],
        env=env
        | publisher.github_environment(root, root / "report.out")
        | {"GITHUB_STEP_SUMMARY": str(summary)},
        capture_output=True,
        check=True,
    )
    return summary.read_text("utf-8")


def e2e_matrix(root: Path, variable: str | None = "true") -> tuple[str, list[str]]:
    """Run three of four Playwright jobs and the merge job's preview."""
    root.mkdir(parents=True)
    playwright = report_run.samples.RUNNERS / "playwright"
    setup = {
        VARIABLE: variable,
        "inputs.artifact-prefix": "playwright",
        "inputs.working-directory": ".",
        "inputs.package-manager": "npm",
        "needs.setup.outputs.call-id": "7",
        "needs.setup.outputs.json-results": "true",
        "needs.setup.outputs.matrix": _e2e_matrix(root),
        "needs.test.result": "failure",
        "job.check_run_id": 99.0,
        "job.status": "success",
        "steps.egress.outcome": "success",
        "steps.tests-start.outputs.started-at": "1",
    }
    jobs = (
        ("chromium", "1", "failed"),
        ("chromium", "2", "flaky"),
        ("firefox", "1", "flaky"),
    )
    names = []
    for index, (browser, shard, state) in enumerate(jobs):
        job = root / str(index)
        (job / "job-temp").mkdir(parents=True)
        (job / "job").mkdir()
        report = job / "job" / "playwright-results.json"
        shutil.copy(playwright / state / "playwright-report.json", report)
        own = setup | {
            VARIABLE: "true",
            "matrix.suite": "smoke",
            "matrix.browser": browser,
            "matrix.shard": shard,
            "strategy.job-index": float(index),
            "steps.test.outcome": "failure" if state == "failed" else "success",
            "steps.test.outputs.exit-code": "1" if state == "failed" else "0",
        }
        record = _write(job, E2E_MATRIX, "test", own)
        names.append(
            publisher.upload_name(E2E_MATRIX, "test", "Upload test record", own)
        )
        (root / "job-temp" / "lgtm-ci-records" / names[-1]).mkdir(parents=True)
        shutil.copy(record, root / "job-temp" / "lgtm-ci-records" / names[-1])
    setup |= {"steps.records.outcome": "success", "runner.temp": str(root / "job-temp")}
    return _merge_job(root, setup), names


def test_the_playwright_matrix_has_its_report_in_the_summary(tmp_path: Path) -> None:
    """Each job has its row, also the one that did not report."""
    report, names = e2e_matrix(tmp_path / "on")
    assert_that(report).starts_with("**Preview of the new test report")
    for name in ("chromium / shard 1", "chromium / shard 2", "firefox / shard 1"):
        assert_that(report).contains(f"**{name}**")
    assert_that(report).contains("**firefox / shard 2** | ⚠️ No report", "adds wrongly")
    assert_that(names).is_length(len(set(names)))
    assert_that(e2e_matrix(tmp_path / "off", None)[0]).is_empty()


def test_the_merge_job_never_takes_a_record_for_a_report() -> None:
    """It downloads what begins with the caller's prefix, which holds no space."""
    script = report_run.ACTIONS / "validate-artifact-prefix.sh"
    for prefix, code in (("playwright", 0), ("test record", 1)):
        env = {"ARTIFACT_PREFIX": prefix, "PATH": os.environ["PATH"]}
        done = subprocess.run(
            ["bash", str(script)], env=env, capture_output=True, check=False
        )
        assert_that(done.returncode == 0).is_equal_to(code == 0)
    pattern = publisher.step(E2E_MATRIX, "merge", "Download all reports")["with"][
        "pattern"
    ]
    assert_that(pattern).is_equal_to("${{ inputs.artifact-prefix }}-*")


def action_preview(root: Path, variable: str | None = "true") -> str:
    """Run the last step of the pytest-results action; return the job's summary."""
    (root / "work").mkdir(parents=True)
    for name in ("pytest-report.json", "junit.xml", "coverage.json"):
        shutil.copy(CASE / name, root / "work" / name)
    action = publisher.PROJECT_ROOT / ".github/actions/pytest-results/action.yml"
    step = yaml.safe_load(action.read_text("utf-8"))["runs"]["steps"][-1]
    context = {
        "env.LGTM_CI_REPORT_SHADOW": variable,
        "env.SCRIPTS_DIR": str(report_run.ACTIONS.parents[1]),
        "github.action_ref": "abc",
        "inputs.report": "pytest-report.json",
        "inputs.junit": "junit.xml",
        "inputs.coverage": "coverage.json",
        "inputs.exit-code": "",
        "inputs.matrix-value": "3.13",
        "job.check_run_id": 99.0,
        "job.status": "failure",
        "runner.temp": str(root / "temp"),
        "steps.check.outputs.exit-code": "1",
    }
    assert_that(step["continue-on-error"]).is_true()
    if not publisher.admitted(step["if"], context):
        return ""
    env = {
        key: publisher.string(publisher.render(value, context))
        for key, value in step["env"].items()
    }
    fixed = publisher.github_environment(root / "work", root / "out")
    event = Path(fixed["GITHUB_EVENT_PATH"])
    os.utime(event, (event.stat().st_atime, event.stat().st_mtime - 60))
    subprocess.run(
        ["bash", "-c", step["run"]],
        env=env
        | fixed
        | {
            "GITHUB_STEP_SUMMARY": str(root / "summary.md"),
            "PATH": os.environ["PATH"],
            "SCRIPTS_DIR": str(context["env.SCRIPTS_DIR"]),
        },
        capture_output=True,
        check=True,
    )
    return (root / "summary.md").read_text("utf-8")


def test_the_action_previews_only_when_the_job_says_so(tmp_path: Path) -> None:
    """An action cannot read repository variables; the job passes this one on."""
    for number, variable in enumerate((None, "", "false")):
        assert_that(action_preview(tmp_path / str(number), variable)).is_empty()
    report = action_preview(tmp_path / "on")
    assert_that(report).starts_with("**Preview of the new test report")
    assert_that(report).contains("Pytest \\(3.13\\)" if "\\(" in report else "(3.13)")
    assert_that(report).contains("1 test failed", "known rounding bug", "/job/99")


def test_without_a_matrix_there_is_no_preview() -> None:
    """When preparing the matrix failed, the comment stays today's alone."""
    context = _context("true", "node") | {"needs.prepare.outputs.matrix": ""}
    given = publisher.publisher_inputs(publisher.publisher_job(NODE), context)
    assert_that(given["inputs.report-call"]).is_empty()


def test_a_custom_command_without_a_report_has_no_preview() -> None:
    """It says so today, and nothing is made up for it."""
    context = _context("true", "custom") | {"inputs.test-report-path": ""}
    given = publisher.publisher_inputs(publisher.publisher_job(CUSTOM), context)
    assert_that(given["inputs.report-call"]).is_empty()
    step = publisher.step(CUSTOM, "test", "Write test record")
    assert_that(publisher.admitted(step["if"], context)).is_false()
