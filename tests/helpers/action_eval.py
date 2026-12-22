# SPDX-License-Identifier: MIT
"""Evaluate a composite action's or a workflow job's steps the way the runner does.

The package-manager tests of setup-node, setup-python and the Python reusable
read an action or workflow as the runner sees it (every scalar a string),
bind its inputs to their defaults, and walk the steps whose ``if:`` holds.
This module holds that shared part so the suites do not carry copies of it.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import gha_expr
import yaml


def load_action(
    path: Path,
) -> dict[str, Any]:
    """Read an action as strings only, as the runner sees its scalars.

    Args:
        path: Path to the action.yml.

    Returns:
        The parsed action, with every scalar a string.
    """
    loader = yaml.BaseLoader(path.read_text(encoding="utf-8"))
    try:
        action: dict[str, Any] = loader.get_single_data()
        return action
    finally:
        loader.dispose()


def bind_inputs(
    action: dict[str, Any],
    overrides: Mapping[str, str],
    step_outputs: Mapping[str, str],
) -> dict[str, gha_expr.Value]:
    """Bind every input to its default unless overridden, plus step outputs.

    Args:
        action: Parsed action (see load_action).
        overrides: Input values that replace the defaults.
        step_outputs: Expression paths, such as ``steps.x.outputs.y``, and
            the values they read.

    Returns:
        The expression context, on a Linux runner.
    """
    inputs = {name: spec.get("default", "") for name, spec in action["inputs"].items()}
    inputs.update(overrides)
    context: dict[str, gha_expr.Value] = {f"inputs.{k}": v for k, v in inputs.items()}
    context.update({"runner.os": "Linux", **step_outputs})
    return context


def bind_workflow_inputs(
    workflow: dict[str, Any],
    overrides: Mapping[str, gha_expr.Value],
) -> dict[str, gha_expr.Value]:
    """Bind a reusable workflow's inputs to their typed defaults unless overridden.

    A ``workflow_call`` boolean or number input reaches expressions as that
    type, not as the string the YAML text holds.

    Args:
        workflow: Parsed workflow (see load_action).
        overrides: Input values that replace the defaults.

    Returns:
        The ``inputs.*`` part of an expression context.
    """
    context: dict[str, gha_expr.Value] = {}
    for name, spec in workflow["on"]["workflow_call"]["inputs"].items():
        value: gha_expr.Value = spec.get("default", "")
        if spec.get("type") == "boolean":
            value = value == "true"
        elif spec.get("type") == "number":
            value = float(value or 0)
        context[f"inputs.{name}"] = value
    context.update({f"inputs.{k}": v for k, v in overrides.items()})
    return context


def running_steps(
    action: dict[str, Any],
    context: dict[str, gha_expr.Value],
) -> Iterator[tuple[dict[str, Any], dict[str, gha_expr.Value]]]:
    """Yield each step whose ``if:`` holds, with the context it sees.

    A skipped step sets no outputs, so its outputs leave the context for
    every later step, and its outcome reads ``skipped``; a step that runs
    reads ``success`` unless the context already says otherwise.

    Args:
        action: Parsed action (see load_action), or ``{"runs": {"steps":
            job_steps}}`` for a workflow job.
        context: Expression context (see bind_inputs).

    Yields:
        Each step that runs and the context its expressions read.
    """
    context = dict(context)
    for step in action["runs"]["steps"]:
        outcome = f"steps.{step.get('id')}.outcome"
        if not gha_expr.evaluate(step.get("if", "true"), context):
            prefix = f"steps.{step.get('id')}.outputs."
            context = {k: v for k, v in context.items() if not k.startswith(prefix)}
            if "id" in step:
                context[outcome] = "skipped"
            continue
        if "id" in step:
            context.setdefault(outcome, "success")
        yield step, context


def stub_hash_files(
    expression: str,
    present: set[str],
) -> str:
    """Replace each ``hashFiles(...)`` call with the hash the runner would give.

    The stub hashes by file name: a call naming at least one of ``present``
    becomes ``'hash:<names>'`` and any other call ``''``, as the runner
    returns an empty string when no file matches.

    Args:
        expression: Expression text, without the ``${{ }}`` wrapper.
        present: Lockfile names that exist in the working directory.

    Returns:
        The expression with every call replaced by a string literal.
    """
    out, start = [], 0
    while (begin := expression.find("hashFiles(", start)) >= 0:
        depth, end = 0, begin + len("hashFiles")
        while True:
            depth += {"(": 1, ")": -1}.get(expression[end], 0)
            if depth == 0:
                break
            end += 1
        call = expression[begin : end + 1]
        names = sorted(name for name in present if f"/{name}'" in call)
        out.append(expression[start:begin])
        out.append(f"'hash:{','.join(names)}'" if names else "''")
        start = end + 1
    return "".join(out) + expression[start:]
