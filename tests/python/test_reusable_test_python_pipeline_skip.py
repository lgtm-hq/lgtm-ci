# SPDX-License-Identifier: MIT
"""``pipeline-skip`` guarantees of the current ``reusable-test-python.yml`` (#2088).

``proof-python-skip.yml`` runs an old, pinned copy of the workflow. These tests
hold the same guarantees against the workflow in this checkout: they evaluate
its real conditions and outputs and run its real guard steps. They name jobs and
steps of the skip and failure route only, never the reporting steps. They do not
show how GitHub itself names a check or handles an event.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that
from python_skip_workflow import enabled, execute, value
from workflow_fixtures import workflow_document

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = PROJECT_ROOT / ".github/workflows/reusable-test-python.yml"
HELPER = PROJECT_ROOT / "tests/helpers/python_skip_workflow.py"
JOB_NAME = "Required Python Tests"
# Every job that must conclude for the required checks to be reported.
CHECK_JOBS = ("validate-inputs", "prepare", "test", "aggregate", "aggregate-gate")
HARDENING = {
    "Harden runner",
    "Verify harden-runner agent",
    "Recheck harden-runner agent",
}
FULL_ROUTE = ("Checkout repository", "Install dependencies", "Run pytest")
COUNTS = ("tests-passed", "tests-failed", "tests-total", "coverage-percent")
# Steps whose failure must fail their job.
VERDICT_STEP = re.compile(r"(Fail|Validate|Stop|Generate Python matrix)\b")
OUTPUT_READ = re.compile(r"\b(steps|needs|jobs)\.([\w-]+)\.(?:outputs\.([\w-]+))?")
each_version_shape = pytest.mark.parametrize(
    ("inputs", "versions"),
    [
        ({}, ["3.12"]),
        ({"python_versions": "3.12,3.13"}, ["3.12", "3.13"]),
        ({"python_versions": ""}, ["3.12"]),
        ({"python_versions": " , , "}, ["3.12"]),
    ],
    ids=["single", "matrix", "empty", "commas"],
)


@pytest.fixture(name="workflow")
def fixture_workflow() -> dict[Any, Any]:
    """Return the parsed workflow of this checkout."""
    document: dict[Any, Any] = workflow_document(WORKFLOW.read_text(encoding="utf-8"))
    return document


@pytest.fixture(name="work")
def fixture_work(tmp_path: Path) -> Path:
    """Return a private workspace whose tooling checkout is this checkout."""
    tooling = tmp_path / ".lgtm-ci-tooling"
    tooling.symlink_to(PROJECT_ROOT, target_is_directory=True)
    return tmp_path


def call_context(
    workflow: dict[Any, Any],
    *,
    event: str = "pull_request",
    draft: bool = False,
    **inputs: Any,
) -> dict[str, Any]:
    """Return the context of a call with ``pipeline-skip`` on.

    Args:
        workflow: Parsed workflow.
        event: Event that started the caller.
        draft: Whether the pull request is a draft.
        **inputs: Caller inputs, with ``_`` for ``-``.

    Returns:
        A flat expression context, with the ``prepare`` outputs evaluated.
    """
    specs = workflow[True]["workflow_call"]["inputs"]
    given: dict[str, Any] = {"pipeline-skip": True, "job-name": JOB_NAME}
    given |= {name.replace("_", "-"): item for name, item in inputs.items()}
    assert_that(set(given) - set(specs)).is_empty()
    context: dict[str, Any] = {
        "github.event_name": event,
        "github.event.pull_request.draft": draft if event == "pull_request" else None,
        "job.status": "success",
        "runner.os": "Linux",
        "runner.environment": "github-hosted",
        "env.LGTM_CI_EGRESS_PRESETS": workflow["env"]["LGTM_CI_EGRESS_PRESETS"],
        "env.GIT_DEPS_TOKEN_PRESENT": "true",
        "steps.verify-harden-runner.outcome": "success",
        "needs.validate-inputs.result": "success",
        "needs.prepare.result": "success",
        "needs.prepare.outputs.package-manager": "uv",
        "needs.test.result": "success",
    }
    for name, spec in specs.items():
        item = given.get(name, spec.get("default"))
        # The evaluator knows floats only, as the runner does.
        is_integer = isinstance(item, int) and not isinstance(item, bool)
        context[f"inputs.{name}"] = float(item) if is_integer else item
    prepare = workflow["jobs"]["prepare"]
    effective = value(prepare["outputs"]["pipeline-skip"], context)
    context["needs.prepare.outputs.pipeline-skip"] = str(effective).lower()
    return context


def step_named(
    workflow: dict[Any, Any],
    *,
    job: str,
    name: str,
) -> dict[str, Any]:
    """Return the only step ``name`` of ``job``."""
    steps = [s for s in workflow["jobs"][job]["steps"] if s.get("name") == name]
    assert_that(steps).described_as(f"{job}: {name}").is_length(1)
    found: dict[str, Any] = steps[0]
    return found


def running_jobs(workflow: dict[Any, Any], context: dict[str, Any]) -> list[str]:
    """Return the check jobs whose ``if:`` lets them run."""
    return [job for job in CHECK_JOBS if enabled(workflow["jobs"][job], context)]


def matrix_versions(
    workflow: dict[Any, Any],
    context: dict[str, Any],
    *,
    work: Path,
) -> list[str]:
    """Run the matrix generator and return the version of each test leg."""
    generator = step_named(workflow, job="prepare", name="Generate Python matrix")
    assert_that(enabled(generator, context)).is_true()
    result, generated = execute(generator, context, work, work)
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
    context = context | {f"steps.{generator['id']}.outputs.matrix": generated["matrix"]}
    jobs = workflow["jobs"]
    assert_that(jobs["test"]["strategy"]["matrix"]).is_equal_to(
        "${{ fromJson(needs.prepare.outputs.matrix) }}",
    )
    matrix = json.loads(str(value(jobs["prepare"]["outputs"]["matrix"], context)))
    return [leg["python-version"] for leg in matrix["include"]]


def conclude(
    workflow: dict[Any, Any],
    context: dict[str, Any],
    *,
    work: Path,
) -> tuple[str, Any]:
    """Run the guards after the test job and return the caller's view.

    Args:
        workflow: Parsed workflow.
        context: Context with the results of ``prepare`` and ``test``.
        work: Private workspace.

    Returns:
        The result of the required gate job and the workflow's ``passed`` output.
    """
    context = dict(context)
    # Worst case: the collected results claim success.
    context["steps.aggregate.outputs.passed"] = "true"
    jobs = workflow["jobs"]
    guards = [
        step
        for step in jobs["aggregate"]["steps"]
        if str(step.get("name")).startswith("Fail if ")
    ]
    assert_that(guards).is_not_empty()
    for job, steps in (
        ("aggregate", guards),
        ("aggregate-gate", jobs["aggregate-gate"]["steps"]),
    ):
        context["job.status"] = "success"
        for step in steps:
            if enabled(step, context):
                result, _ = execute(step, context, work, work)
                if result.returncode != 0:
                    context["job.status"] = "failure"
        passed = str(value(jobs[job]["outputs"]["passed"], context)).lower()
        for scope in ("needs", "jobs"):
            context[f"{scope}.{job}.result"] = context["job.status"]
            context[f"{scope}.{job}.outputs.passed"] = passed
    exported = workflow[True]["workflow_call"]["outputs"]["passed"]["value"]
    return str(context["jobs.aggregate-gate.result"]), value(exported, context)


@each_version_shape
def test_skip_keeps_every_required_check(
    workflow: dict[Any, Any],
    work: Path,
    inputs: dict[str, Any],
    versions: list[str],
) -> None:
    """A skipped call still starts each named check, one test leg per version."""
    context = call_context(workflow, python_version="3.12", **inputs)
    assert_that(context["needs.prepare.outputs.pipeline-skip"]).is_equal_to("true")
    assert_that(running_jobs(workflow, context)).is_equal_to(list(CHECK_JOBS))
    legs = matrix_versions(workflow, context, work=work)
    assert_that(legs).is_equal_to(versions)
    jobs = workflow["jobs"]
    assert_that(value(jobs["test"]["name"], context)).is_equal_to(JOB_NAME)
    assert_that(jobs["aggregate-gate"]["name"]).is_equal_to("Aggregate Python Results")
    assert_that(conclude(workflow, context, work=work)).is_equal_to(("success", "true"))


@pytest.mark.parametrize("status", ["success", "failure", "cancelled"])
@pytest.mark.parametrize("job", ["test", "aggregate"])
def test_skip_runs_only_the_lightweight_step(
    workflow: dict[Any, Any],
    job: str,
    status: str,
) -> None:
    """No other step runs on a skip, not even an ``always()`` step after a failure."""
    context = call_context(workflow) | {"job.status": status}
    names = {
        step.get("name", step.get("uses"))
        for step in workflow["jobs"][job]["steps"]
        if enabled(step, context)
    }
    lightweight = job == "test" and status == "success"
    expected = {"Pipeline skip"} if lightweight else set()
    assert_that(names - HARDENING).is_equal_to(expected)


@each_version_shape
@pytest.mark.parametrize("event", ["push", "merge_group"])
def test_other_events_run_everything(
    workflow: dict[Any, Any],
    work: Path,
    event: str,
    inputs: dict[str, Any],
    versions: list[str],
) -> None:
    """The source ignores ``pipeline-skip`` outside pull requests."""
    context = call_context(workflow, event=event, python_version="3.12", **inputs)
    legs = matrix_versions(workflow, context, work=work)
    assert_that(legs).is_equal_to(versions)
    assert_that(context["needs.prepare.outputs.pipeline-skip"]).is_equal_to("false")
    assert_that(running_jobs(workflow, context)).is_equal_to(list(CHECK_JOBS))
    for name in FULL_ROUTE:
        step = step_named(workflow, job="test", name=name)
        assert_that(enabled(step, context)).described_as(name).is_true()
    skip = step_named(workflow, job="test", name="Pipeline skip")
    assert_that(enabled(skip, context)).is_false()


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped"])
@pytest.mark.parametrize("upstream", ["prepare", "test"])
@pytest.mark.parametrize("event", ["pull_request", "push", "merge_group"])
def test_unsuccessful_job_fails_the_required_check(
    workflow: dict[Any, Any],
    work: Path,
    event: str,
    upstream: str,
    result: str,
) -> None:
    """A failed or cancelled job fails the gate and never exports a pass."""
    context = call_context(workflow, event=event)
    context[f"needs.{upstream}.result"] = result
    # Without a finished prepare job the skip decision may be missing.
    if upstream == "prepare":
        context["needs.test.result"] = "skipped"
        context["needs.prepare.outputs.pipeline-skip"] = None
    assert_that(conclude(workflow, context, work=work)).is_equal_to(
        ("failure", "false"),
    )


def test_no_verdict_failure_is_tolerated(workflow: dict[Any, Any]) -> None:
    """``continue-on-error`` would turn a failed verdict into a green check."""
    verdicts: list[dict[str, Any]] = []
    for name in CHECK_JOBS:
        job = workflow["jobs"][name]
        steps = [
            step
            for step in job["steps"]
            if name == "aggregate-gate"
            or step.get("name") in HARDENING
            or VERDICT_STEP.match(str(step.get("name")))
        ]
        assert_that(steps).described_as(name).is_not_empty()
        verdicts += [job, *steps]
    tolerated = [item["name"] for item in verdicts if item.get("continue-on-error")]
    assert_that(tolerated).is_empty()


def test_verdicts_read_existing_outputs(workflow: dict[Any, Any]) -> None:
    """A renamed step, job or output must not leave a verdict reading nothing."""
    jobs = workflow["jobs"]
    exported = workflow[True]["workflow_call"]["outputs"]
    readers = {name: jobs[name] for name in CHECK_JOBS} | {"workflow": exported}
    missing = []
    for reader, body in readers.items():
        ids = {step.get("id") for step in body.get("steps", [])}
        needs = body.get("needs", [])
        needed = {needs} if isinstance(needs, str) else set(needs)
        for scope, name, output in OUTPUT_READ.findall(json.dumps(body)):
            known = {"steps": ids, "needs": needed, "jobs": set(jobs)}[scope]
            outputs = jobs.get(name, {}).get("outputs", {})
            if name not in known or (
                scope != "steps" and output and output not in outputs
            ):
                missing.append(f"{reader}: {scope}.{name}.{output}")
    assert_that(missing).is_empty()


@pytest.mark.parametrize("status", ["failure", "cancelled"])
@pytest.mark.parametrize("event", ["pull_request", "push"])
def test_unsuccessful_leg_never_reports_passed(
    workflow: dict[Any, Any],
    event: str,
    status: str,
) -> None:
    """A leg that ends red reports no pass, even after pytest succeeded."""
    context = call_context(workflow, event=event)
    context |= {"job.status": status, "steps.run.outputs.exit-code": "0"}
    passed = value(workflow["jobs"]["test"]["outputs"]["passed"], context)
    assert_that(passed).is_false()


def test_real_pytest_failure_fails_the_leg() -> None:
    """A failing pytest run, executed through the workflow's steps, stays red."""
    result = subprocess.run(
        [sys.executable, str(HELPER), "real-failure", str(PROJECT_ROOT)],
        env=dict(os.environ, PYTEST_PYTHON=sys.executable),
        check=False,
        capture_output=True,
        text=True,
    )
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)


def test_draft_runs_nothing_and_exports_nothing(workflow: dict[Any, Any]) -> None:
    """A draft skips every job, so no output may claim a pass or a count."""
    context = call_context(workflow, draft=True)
    draft = {key: item for key, item in context.items() if not key.startswith("needs.")}
    assert_that(running_jobs(workflow, draft)).is_empty()
    for job in ("aggregate", "aggregate-gate"):
        draft[f"jobs.{job}.result"] = "skipped"
    exports = workflow[True]["workflow_call"]["outputs"]
    for name in ("passed", *COUNTS):
        exported = value(exports[name]["value"], draft)
        assert_that(exported or "").described_as(name).is_equal_to("")


@pytest.mark.parametrize("skip", [True, False], ids=["skip", "full"])
def test_draft_override_starts_every_check(
    workflow: dict[Any, Any],
    skip: bool,
) -> None:
    """``draft-pr-skip: false`` starts the checks and leaves the skip decision."""
    context = call_context(
        workflow,
        draft=True,
        draft_pr_skip=False,
        pipeline_skip=skip,
    )
    assert_that(running_jobs(workflow, context)).is_equal_to(list(CHECK_JOBS))
    lightweight = step_named(workflow, job="test", name="Pipeline skip")
    assert_that(enabled(lightweight, context)).is_equal_to(skip)
    run = step_named(workflow, job="test", name="Run pytest")
    assert_that(enabled(run, context)).is_equal_to(not skip)


@pytest.mark.parametrize("job", ["prepare", "test", "aggregate"])
def test_skip_still_rejects_an_unknown_egress_preset(
    workflow: dict[Any, Any],
    work: Path,
    job: str,
) -> None:
    """The preset check runs on a skip and names the rejected preset."""
    guard = step_named(workflow, job=job, name="Fail on unknown egress-preset")
    assert_that(enabled(guard, call_context(workflow))).is_false()
    context = call_context(workflow, egress_preset="no-such-preset")
    assert_that(enabled(guard, context)).is_true()
    result, _ = execute(guard, context, work, work)
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stdout).contains("no-such-preset")
