# SPDX-License-Identifier: MIT
"""Read and evaluate ``reusable-release-version-pr.yml`` for the wiring tests.

The #1870 wiring tests (``test_release_window_wiring.py``,
``test_release_publication_wiring.py``) evaluate the workflow's real ``if:``
and env expressions with the repository's expression evaluator. This module
holds what they share: the parsed workflow, step lookup, and the evaluation
of one step's condition or one expression.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

import gha_expr
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "reusable-release-version-pr.yml"
RELEASE = ROOT / "scripts" / "ci" / "release"
TOOLING = ".lgtm-ci-tooling/scripts/ci/release"
# The jobs that compute a version.
COMPUTING_JOBS = ("prepare", "version-pr")
APP_TOKEN = "${{ steps.app-token.outputs.token }}"
# The #1870 inputs as a caller that sets none of them gets them.
OPT_IN_DEFAULTS: dict[str, Any] = {
    "inputs.release-window": "",
    "inputs.urgent-release": False,
    "inputs.urgent-release-actors": "",
    "inputs.bump-change": "refuse",
}


@cache
def workflow() -> dict[str, Any]:
    """Return the parsed workflow.

    Returns:
        The workflow document. PyYAML reads a bare ``on`` key as a boolean;
        the workflow quotes it.
    """
    document: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return document


def steps(job: str) -> list[dict[str, Any]]:
    """Return the steps of one job.

    Args:
        job: Job id.

    Returns:
        The job's steps, in order.
    """
    found: list[dict[str, Any]] = workflow()["jobs"][job]["steps"]
    return found


def step(job: str, name: str) -> dict[str, Any]:
    """Return the one step of a job with a given name.

    Args:
        job: Job id.
        name: Step name.

    Returns:
        The step. Fails the test when the name is missing or not unique.
    """
    matches = [item for item in steps(job) if item.get("name") == name]
    assert_that(matches).described_as(f"{job}: {name}").is_length(1)
    return matches[0]


def index(job: str, name: str) -> int:
    """Return the position of a step in its job.

    Args:
        job: Job id.
        name: Step name.

    Returns:
        The zero-based index of the step.
    """
    return [item.get("name") for item in steps(job)].index(name)


def runs(job: str, name: str, context: dict[str, Any]) -> bool:
    """Evaluate a step's ``if:`` for one context.

    Args:
        job: Job id.
        name: Step name.
        context: Values of the context paths the condition reads.

    Returns:
        Whether the step runs. A step without ``if:`` runs on success.
    """
    condition = str(step(job, name).get("if", "success()"))
    return bool(gha_expr.evaluate(condition, context))


def render(value: str, context: dict[str, Any]) -> str:
    """Render one expression string for a context.

    Args:
        value: Text with ``${{ }}`` expressions.
        context: Values of the context paths it reads.

    Returns:
        The rendered text.
    """
    return str(gha_expr.render(value, context))
