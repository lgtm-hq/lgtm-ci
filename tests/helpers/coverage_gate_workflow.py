# SPDX-License-Identifier: MIT
"""Run coverage workflow steps as the workflows wire them (#1775).

Tests of the coverage gate and its comment use this to run what a workflow
runs instead of matching the words it holds: a step's ``if:`` is evaluated and
its ``with:`` and ``env:`` are rendered from the workflow file by ``gha_expr``,
then the real action script runs on the result with a fresh ``GITHUB_OUTPUT``.

It also models the test-summary publisher's coverage download. An artifact is
a directory: an upload replaces it (``overwrite: true``) unless nothing was
staged (``if-no-files-found: ignore``), and a download extracts it over
whatever the download path already holds, deleting nothing, with an empty
path meaning the checkout, as ``actions/download-artifact`` does.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import gha_expr
import yaml
from assertpy import assert_that
from deploy_trigger_workflow import rendered
from workflow_fixtures import workflow_document

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
ACTIONS = ROOT / ".github" / "actions"
SCRIPTS = ROOT / "scripts" / "ci" / "actions"
FIXTURES = ROOT / "tests" / "fixtures"
PUBLISHER = "reusable-publish-test-summary.yml"
#: The variables a script run keeps from the caller's environment.
KEPT_ENV = ("PATH", "HOME", "TMPDIR", "SYSTEMROOT")
#: The script each composite action runs.
ACTION_SCRIPTS = {
    "check-coverage-threshold": "check-coverage-threshold.sh",
    "generate-coverage-comment": "generate-coverage-comment.sh",
}
INDEXED = re.compile(r"inputs\['([A-Za-z0-9_-]+)'\]")

Context = dict[str, gha_expr.Value]


def load_workflow(workflow: str) -> dict[Any, Any]:
    """Return a workflow file as YAML (``on`` reads as ``True``)."""
    document: dict[Any, Any] = workflow_document(
        (WORKFLOWS / workflow).read_text(encoding="utf-8"),
    )
    return document


def find_step(document: dict[Any, Any], name: str) -> dict[str, Any]:
    """Return the one step called ``name`` in any job of a workflow."""
    found = [
        step
        for job in document["jobs"].values()
        for step in job.get("steps", [])
        if step.get("name") == name
    ]
    assert_that(found).described_as(name).is_length(1)
    step: dict[str, Any] = found[0]
    return step


def render_mapping(mapping: dict[str, Any], context: Context) -> dict[str, str]:
    """Render a step's ``with:`` or ``env:`` mapping in a context.

    A YAML boolean or number is first written as the workflow file writes it.
    """

    def written(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return INDEXED.sub(r"inputs.\1", value)
        return json.dumps(value)

    return {key: rendered(written(value), context) for key, value in mapping.items()}


def step_runs(step: dict[str, Any], context: Context, *, failed: bool = False) -> bool:
    """Tell whether a step's ``if:`` admits it; ``failed`` is the job's status."""
    scenario = {**context, "job.status": "failure" if failed else "success"}
    return bool(gha_expr.evaluate(str(step.get("if", "success()")), scenario))


def typed_value(value: Any) -> gha_expr.Value:
    """Return a YAML or Python value as the evaluator types it (numbers are floats)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    typed: gha_expr.Value = value
    return typed


def input_defaults(inputs: dict[str, Any]) -> Context:
    """Return a workflow's or an action's inputs at their defaults."""
    return {
        f"inputs.{name}": typed_value(spec.get("default"))
        for name, spec in inputs.items()
    }


def workflow_inputs(workflow: str, **given: Any) -> Context:
    """Return a reusable workflow's input context, defaults plus ``given``."""
    context = input_defaults(load_workflow(workflow)[True]["workflow_call"]["inputs"])
    context.update(
        {f"inputs.{key.replace('_', '-')}": typed_value(v) for key, v in given.items()},
    )
    return context


def run_script(
    name: str, env: dict[str, str], cwd: Path
) -> subprocess.CompletedProcess[str]:
    """Run an action script with a fresh ``GITHUB_OUTPUT`` under ``cwd``."""
    outputs = cwd / f"{name}.output"
    outputs.write_text("", encoding="utf-8")
    full = {key: os.environ[key] for key in KEPT_ENV if key in os.environ}
    full.update(env)
    full["GITHUB_OUTPUT"] = str(outputs)
    return subprocess.run(
        ["bash", str(SCRIPTS / name)],
        cwd=cwd,
        env=full,
        capture_output=True,
        text=True,
        check=False,
    )


def script_outputs(name: str, cwd: Path) -> dict[str, str]:
    """Return the single-line outputs a script wrote."""
    lines = (cwd / f"{name}.output").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if re.match(r"^[a-z-]+=", line))


def run_action(
    action: str,
    given: dict[str, str],
    cwd: Path,
) -> subprocess.CompletedProcess[str]:
    """Run a composite action's script with the action's own ``env:`` mapping."""
    document = yaml.safe_load(
        (ACTIONS / action / "action.yml").read_text(encoding="utf-8"),
    )
    context = input_defaults(document["inputs"])
    context.update({f"inputs.{key}": value for key, value in given.items()})
    script = ACTION_SCRIPTS[action]
    step = next(s for s in document["runs"]["steps"] if script in str(s.get("run", "")))
    return run_script(script, render_mapping(step["env"], context), cwd)


def render_comment(with_: dict[str, str], cwd: Path) -> tuple[dict[str, str], str]:
    """Render the rich comment as the publisher calls it: outputs and body."""
    result = run_action("generate-coverage-comment", with_, cwd)
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
    text = (cwd / "generate-coverage-comment.sh.output").read_text(encoding="utf-8")
    return script_outputs("generate-coverage-comment.sh", cwd), text


def selected(with_: dict[str, str] | None) -> dict[str, str]:
    """Return the rich comment's inputs, which the scenario must have selected."""
    assert_that(with_).is_not_none()
    return with_ or {}


def upload_artifact(staged: Path, store: Path) -> None:
    """Upload a staged directory as the workflows do: ``overwrite: true`` and
    ``if-no-files-found: ignore``, so nothing staged leaves the artifact an
    earlier attempt stored."""
    if staged.is_dir() and any(path.is_file() for path in staged.rglob("*")):
        shutil.rmtree(store, ignore_errors=True)
        shutil.copytree(staged, store)


def coverage_download(
    steps: dict[str, Any],
    context: Context,
    cwd: Path,
    store: Path,
    directory: str | None,
) -> dict[str, str]:
    """Run the publisher's download directory step and its coverage download.

    The download extracts the stored artifact over whatever its path already
    holds, as ``actions/download-artifact`` does: nothing is deleted first, and
    an empty path is the checkout. The steps' outputs and the download's
    outcome are added to ``context``.

    Returns:
        The runner's environment for the steps that follow.
    """
    # The runner's temporary directory is never inside the checkout.
    temp = cwd.parent / f"{cwd.name}-runner-temp"
    temp.mkdir(exist_ok=True)
    runner = {"RUNNER_TEMP": str(temp), "GITHUB_WORKSPACE": str(cwd)}

    # The wiring test requires the directory step; a publisher without it
    # downloads into its checkout, which is what these tests then show.
    make = steps.get("coverage-dir")
    if directory is not None:
        context["steps.coverage-dir.outputs.path"] = directory
    elif make is not None and step_runs(make, context):
        name = "make-results-download-dir.sh"
        result = run_script(
            name, {**render_mapping(make["env"], context), **runner}, cwd
        )
        assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
        context["steps.coverage-dir.outputs.path"] = script_outputs(name, cwd)["path"]

    outcome = "skipped"
    if step_runs(steps["download-coverage"], context):
        outcome = "success" if store.is_dir() else "failure"
        if store.is_dir():
            target = (
                cwd
                / render_mapping(steps["download-coverage"]["with"], context)["path"]
            )
            shutil.copytree(store, target, dirs_exist_ok=True)
    context["steps.download-coverage.outcome"] = outcome
    # Tolerated: a download that ran always concludes success.
    context["steps.download-coverage.conclusion"] = (
        "skipped" if outcome == "skipped" else "success"
    )
    return runner


def publish(
    call: dict[str, str],
    cwd: Path,
    store: Path,
    *,
    directory: str | None = None,
) -> dict[str, str] | None:
    """Run the publisher's coverage download and its report check for a call.

    The directory helper and the check are the real scripts; the download is
    ``coverage_download``.

    Args:
        call: The publisher call's ``with:``.
        cwd: The publisher's checkout.
        store: The coverage artifact as stored, a directory that may not exist.
        directory: What the download directory step reports instead of running
            it, to model a step that gave no usable directory.

    Returns:
        The rich comment's ``with:``, or ``None`` when the publisher takes the
        totals summary instead.
    """
    document = load_workflow(PUBLISHER)
    context = workflow_inputs(PUBLISHER)
    context.update({f"inputs.{key}": value for key, value in call.items()})
    context["inputs.rich-coverage-comment"] = (
        call.get("rich-coverage-comment") == "true"
    )
    steps = {
        step["id"]: step
        for step in document["jobs"]["publish-test-summary"]["steps"]
        if "id" in step
    }
    runner = coverage_download(steps, context, cwd, store, directory)

    # The wiring test requires the check step; a publisher without it selects
    # by the download alone.
    check = steps.get("coverage-report")
    if check is not None and step_runs(check, context):
        name = "check-rich-coverage-report.sh"
        result = run_script(
            name, {**render_mapping(check["env"], context), **runner}, cwd
        )
        assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
        for key, value in script_outputs(name, cwd).items():
            context[f"steps.coverage-report.outputs.{key}"] = value
    # The test summary always renders (#1787): beside the rich table it checks
    # the results and shows the producer's status when the table may not stand
    # alone (compose-coverage-summary.sh).
    assert_that(step_runs(steps["generate-test-summary"], context)).is_true()
    if not step_runs(steps["rich-coverage"], context):
        return None
    return render_mapping(steps["rich-coverage"]["with"], context)
