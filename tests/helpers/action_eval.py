# SPDX-License-Identifier: MIT
"""Evaluate a composite action's steps the way the runner does, for tests.

The package-manager tests of setup-node and setup-python both read an action
as the runner sees it (every scalar a string), bind its inputs to their
defaults, and walk the steps whose ``if:`` holds. This module holds that
shared part so the two suites do not carry copies of it.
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


def running_steps(
    action: dict[str, Any],
    context: dict[str, gha_expr.Value],
) -> Iterator[tuple[dict[str, Any], dict[str, gha_expr.Value]]]:
    """Yield each step whose ``if:`` holds, with the context it sees.

    A skipped step sets no outputs, so its outputs leave the context for
    every later step.

    Args:
        action: Parsed action (see load_action).
        context: Expression context (see bind_inputs).

    Yields:
        Each step that runs and the context its expressions read.
    """
    for step in action["runs"]["steps"]:
        if not gha_expr.evaluate(step.get("if", "true"), context):
            prefix = f"steps.{step.get('id')}.outputs."
            context = {k: v for k, v in context.items() if not k.startswith(prefix)}
            continue
        yield step, context
