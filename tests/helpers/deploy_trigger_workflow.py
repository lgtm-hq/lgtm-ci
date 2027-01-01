#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the deploy trigger check of the bundled-site deployer on an event fixture.

`reusable-deploy-site-with-reports.yml` refuses an untrusted trigger before
its caller checkout (#1739). This helper reads the workflow as shipped and
tests what it does, not which words it holds:

    deploy_trigger_workflow.py placement WORKFLOW
    deploy_trigger_workflow.py run WORKFLOW FIXTURE

`placement` checks where the step sits in each job and prints one line per
job. `run` renders the step's `env:` from a fixture the way the runner
renders it from the `github` and `inputs` contexts, executes the step's real
`run:` text under bash, and prints what follows from its verdict: which
steps of the job still run, what the checkout and the bundler are handed,
and whether the deploy job is reached.

A fixture is a JSON object with a `github` object (`event_name`,
`repository`, `repository_id`, `sha` and the `event` payload) and an
optional `inputs` object. Inputs it does not set take the workflow's
defaults.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml
from gha_expr import Value, evaluate, render

TRIGGER_STEP = "Refuse an untrusted deploy trigger"
# The only steps that may run before the trigger check: runner hardening.
HARDENING_STEPS = (
    "Harden runner",
    "Verify harden-runner agent",
    "Fail on unknown egress-preset",
)
# First in a job that waits for no other (#2102): reads no input, no checkout.
STOP_STEP = "Stop on GitHub Enterprise Server"
RUNNER_FILES = (
    "GITHUB_OUTPUT",
    "GITHUB_ENV",
    "GITHUB_PATH",
    "GITHUB_STEP_SUMMARY",
)
STATUS_FUNCTIONS = ("always(", "failure(", "cancelled(", "success(")
USAGE = "usage: deploy_trigger_workflow.py placement WORKFLOW | run WORKFLOW FIXTURE"

Step = dict[str, Any]
Job = dict[str, Any]
Context = dict[str, Value]


def load_workflow(path: Path) -> dict[str, Any]:
    """Parse a workflow file.

    Args:
        path: Workflow file.

    Returns:
        The parsed mapping, with the `on:` key under the name `on`.
    """
    workflow: dict[Any, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    # YAML 1.1 reads a bare `on` key as the boolean true.
    if True in workflow:
        workflow["on"] = workflow.pop(True)
    return workflow


def trigger_index(job_id: str, steps: list[Step]) -> int:
    """Return the position of the job's one trigger check step.

    Args:
        job_id: Job the steps belong to, for the error message.
        steps: The job's steps.

    Returns:
        Index of the trigger check step.

    Raises:
        SystemExit: When the job does not carry exactly one such step.
    """
    found = [i for i, step in enumerate(steps) if step.get("name") == TRIGGER_STEP]
    if len(found) != 1:
        raise SystemExit(
            f"{job_id}: expected one '{TRIGGER_STEP}' step, found {len(found)}"
        )
    return found[0]


def placement(workflow: dict[str, Any]) -> list[str]:
    """Check that each job judges the trigger before anything else it could.

    The step must be unconditional, able to fail the job, and preceded only
    by the server stop and the hardening steps; no checkout and no caller input
    runs before it.

    Args:
        workflow: Parsed workflow.

    Returns:
        One report line per job.

    Raises:
        SystemExit: When a job breaks one of the rules.
    """
    lines: list[str] = []
    for job_id, job in workflow["jobs"].items():
        if "uses" in job:  # the publisher judges the trigger itself (#2203)
            continue
        steps: list[Step] = job["steps"]
        index = trigger_index(job_id, steps)
        step = steps[index]
        for key in ("if", "continue-on-error", "uses"):
            if key in step:
                raise SystemExit(f"{job_id}: the trigger check must not set {key}:")
        if step.get("shell") != "bash":
            raise SystemExit(f"{job_id}: the trigger check must run under bash")
        before = [str(earlier.get("name")) for earlier in steps[:index]]
        first = [] if job.get("needs") else [STOP_STEP]
        if before != [*first, *HARDENING_STEPS]:
            raise SystemExit(f"{job_id}: steps before the trigger check: {before}")
        after = steps[index + 1 :]
        checkouts = [
            str(later.get("name"))
            for later in after
            if str(later.get("uses", "")).startswith("actions/checkout@")
        ]
        if not checkouts:
            raise SystemExit(f"{job_id}: no checkout follows the trigger check")
        lines.append(
            f"{job_id}: trigger check after {len(HARDENING_STEPS)} hardening steps,"
            f" before {len(after)} steps, first checkout '{checkouts[0]}'",
        )
    return lines


def flatten(prefix: str, value: object, context: Context) -> None:
    """Add a nested fixture value to a flat expression context.

    Args:
        prefix: Dotted path of the value.
        value: A mapping (walked), or a leaf value (bound; null stays unbound).
        context: Context to fill.
    """
    if isinstance(value, dict):
        for key, inner in value.items():
            flatten(f"{prefix}.{key}", inner, context)
    elif isinstance(value, (str, int, float, bool)):
        context[prefix] = value


def fixture_context(workflow: dict[str, Any], fixture: dict[str, Any]) -> Context:
    """Build the expression context a called workflow sees for a fixture.

    Args:
        workflow: Parsed workflow, for the input defaults.
        fixture: Parsed event fixture.

    Returns:
        Flat mapping of dotted context paths to values.
    """
    context: Context = {}
    inputs: dict[str, Any] = workflow["on"]["workflow_call"]["inputs"]
    for name, spec in inputs.items():
        if "default" in spec:
            context[f"inputs.{name}"] = spec["default"]
    flatten("github", fixture["github"], context)
    flatten("inputs", fixture.get("inputs", {}), context)
    return context


def rendered(template: object, context: Context) -> str:
    """Render a workflow value to the string the runner puts in `env:`.

    Args:
        template: Workflow value, usually holding `${{ }}` expressions.
        context: Flat expression context.

    Returns:
        The string value: null is empty, booleans are lower case and an
        integral number has no fraction.
    """
    value = render(str(template), context)
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def run_trigger_step(step: Step, context: Context) -> tuple[int, str, list[str]]:
    """Execute the trigger check as the runner would.

    The environment holds only PATH, the step's rendered `env:` and the
    runner's command files, so nothing of the test's own environment can
    decide the verdict.

    Args:
        step: The trigger check step.
        context: Flat expression context.

    Returns:
        Exit status, combined output, and the runner files the step wrote.
    """
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = {"PATH": os.environ["PATH"]}
        for name in RUNNER_FILES:
            (work / name).write_text("", encoding="utf-8")
            env[name] = str(work / name)
        for name, template in step["env"].items():
            env[name] = rendered(template, context)
        script = work / "step.sh"
        script.write_text(step["run"], encoding="utf-8")
        result = subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", str(script)],
            cwd=work,
            env=env,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        written = [name for name in RUNNER_FILES if (work / name).stat().st_size]
    return result.returncode, result.stdout, written


def runs_after_failure(item: Step | Job, context: Context) -> bool:
    """Tell whether a step or job still runs once something before it failed.

    The runner adds `success() &&` to an `if:` that calls no status function,
    so such a step or job is skipped.

    Args:
        item: A step or a job.
        context: Flat expression context, with the failure in `job.status`.

    Returns:
        Whether it runs.
    """
    condition = str(item.get("if", ""))
    if not any(function in condition for function in STATUS_FUNCTIONS):
        return False
    return bool(evaluate(condition, context))


def step_value(steps: list[Step], name: str, key: str, context: Context) -> str:
    """Render one `with:` value of a named step.

    Args:
        steps: The job's steps.
        name: Step name.
        key: Key under the step's `with:`.
        context: Flat expression context.

    Returns:
        The rendered value.
    """
    step = next(step for step in steps if step.get("name") == name)
    return rendered(step["with"][key], context)


def blocked_by(job: Job, results: dict[str, str], context: Context) -> str:
    """Name the needed job that keeps a job from running, if any.

    Args:
        job: The job.
        results: Result of each job walked so far, by job id.
        context: Flat expression context.

    Returns:
        The id of a needed job that did not succeed when the job is skipped
        for it, else the empty string.
    """
    needs = job.get("needs", [])
    needs = [needs] if isinstance(needs, str) else needs
    failed = [need for need in needs if results[need] != "success"]
    if not failed:
        return ""
    job_context = dict(context, **{"job.status": "failure"})
    for need in needs:
        job_context[f"needs.{need}.result"] = results[need]
    return "" if runs_after_failure(job, job_context) else failed[0]


def run_job(job_id: str, job: Job, context: Context) -> tuple[str, list[str]]:
    """Run one job's trigger check and report what the job goes on to do.

    Args:
        job_id: The job's id.
        job: The job.
        context: Flat expression context.

    Returns:
        The job's result (`success` or `failure`) and its report lines.
    """
    if "uses" in job:
        return "success", [f"{job_id} job: reached"]
    steps: list[Step] = job["steps"]
    index = trigger_index(job_id, steps)
    status, output, written = run_trigger_step(steps[index], context)
    lines = [f"{job_id} trigger check: exit {status}"]
    lines.extend(f"{job_id} trigger check: {line}" for line in output.splitlines())
    lines.append(f"{job_id} runner files written: {', '.join(written) or 'none'}")
    if status != 0:
        failure = {
            "job.status": "failure",
            "steps.verify-harden-runner.outcome": "success",
        }
        still = [
            str(later.get("name"))
            for later in steps[index + 1 :]
            if runs_after_failure(later, dict(context, **failure))
        ]
        lines.append(f"{job_id} steps after the refusal: {', '.join(still) or 'none'}")
        return "failure", lines
    if job_id == "build":
        ref = step_value(steps, "Checkout repository", "ref", context)
        lines.append(f"{job_id} checkout ref: {ref}")
        commit = step_value(steps, "Bundle workflow artifacts", "commit-sha", context)
        lines.append(f"{job_id} bundle commit-sha: {commit}")
    lines.append(f"{job_id} job: reached")
    return "success", lines


def run(workflow: dict[str, Any], fixture: dict[str, Any]) -> list[str]:
    """Walk the workflow for one fixture and report what it does.

    Args:
        workflow: Parsed workflow.
        fixture: Parsed event fixture.

    Returns:
        Report lines: per job the trigger check's status and output, then
        what the job goes on to do.
    """
    context = fixture_context(workflow, fixture)
    lines: list[str] = []
    results: dict[str, str] = {}
    for job_id, job in workflow["jobs"].items():
        blocker = blocked_by(job, results, context)
        if blocker:
            results[job_id] = "skipped"
            lines.append(f"{job_id} job: not reached ({blocker} did not succeed)")
            continue
        results[job_id], report = run_job(job_id, job, context)
        lines.extend(report)
    return lines


def main(argv: list[str]) -> int:
    """Run one command and print its report.

    Args:
        argv: Command, workflow path and, for `run`, the fixture path.

    Returns:
        Exit status: 0, or 2 on a usage error.
    """
    if len(argv) == 2 and argv[0] == "placement":
        print("\n".join(placement(load_workflow(Path(argv[1])))))
        return 0
    if len(argv) == 3 and argv[0] == "run":
        fixture = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
        print("\n".join(run(load_workflow(Path(argv[1])), fixture)))
        return 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
