# SPDX-License-Identifier: MIT
"""The run-pytest action and the Python reusable read the run's JUnit report (#1833).

``run-pytest.sh``'s run step writes the report it added, or the caller's
own, as its ``junit-file`` output; the parse step must receive it as
``JUNIT_FILE`` for expected failures to show their marker reasons.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ACTION = PROJECT_ROOT / ".github/actions/run-pytest/action.yml"
WORKFLOW = PROJECT_ROOT / ".github/workflows/reusable-test-python.yml"
JUNIT_OUTPUT = "${{ steps.run.outputs.junit-file }}"


def _action_steps() -> list[dict[str, Any]]:
    """Return the composite action's steps."""
    document = yaml.safe_load(ACTION.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = document["runs"]["steps"]
    return steps


def _workflow_steps() -> list[dict[str, Any]]:
    """Return the steps of the reusable's test job."""
    document = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = document["jobs"]["test"]["steps"]
    return steps


def _text(step: dict[str, Any]) -> str:
    """Return the step as YAML text, each value on one line."""
    return str(yaml.safe_dump(step, width=1000))


def _step(steps: list[dict[str, Any]], step_id: str) -> dict[str, Any]:
    """Return the one step with ``id: step_id``."""
    matches = [step for step in steps if step.get("id") == step_id]
    assert_that(matches).is_length(1)
    return matches[0]


@pytest.mark.parametrize(
    "steps",
    [_action_steps, _workflow_steps],
    ids=["action", "reusable"],
)
def test_parse_step_reads_the_run_steps_junit_report(steps: Any) -> None:
    """The parse step's JUNIT_FILE is the run step's junit-file output."""
    loaded = steps()
    run = _step(loaded, "run")
    parse = _step(loaded, "parse")
    assert_that(run["env"]["STEP"]).is_equal_to("run")
    assert_that(run["run"]).contains("/scripts/ci/actions/run-pytest.sh")
    assert_that(parse["env"]["STEP"]).is_equal_to("parse")
    assert_that(parse["env"]["JUNIT_FILE"]).is_equal_to(JUNIT_OUTPUT)


@pytest.mark.parametrize(
    ("steps", "wanted"),
    [(_action_steps, ["parse"]), (_workflow_steps, ["parse", "record"])],
    ids=["action", "reusable"],
)
def test_only_the_parse_step_reads_the_report(steps: Any, wanted: list[str]) -> None:
    """No other step takes the report, so it is not uploaded or published.

    The record of the preview (#2123) takes the same from it as the parse step: the
    reasons of the expected failures.
    """
    readers = [step.get("id") for step in steps() if JUNIT_OUTPUT in _text(step)]
    assert_that(readers).is_equal_to(wanted)


def _inputs(path: Path) -> dict[str, Any]:
    """Return the inputs of the action or of the reusable's workflow_call."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if path == ACTION:
        inputs: dict[str, Any] = document["inputs"]
    else:
        # PyYAML reads the bare key "on" as True.
        inputs = document[True]["workflow_call"]["inputs"]
    return inputs


@pytest.mark.parametrize(
    ("path", "steps", "default"),
    [(ACTION, _action_steps, "true"), (WORKFLOW, _workflow_steps, True)],
    ids=["action", "reusable"],
)
def test_junit_reasons_input_defaults_on_and_reaches_the_run_step(
    path: Path,
    steps: Any,
    default: Any,
) -> None:
    """junit-reasons is optional, on by default, and only the run step reads it."""
    junit_reasons = _inputs(path)["junit-reasons"]
    assert_that(junit_reasons["required"]).is_false()
    assert_that(junit_reasons["default"]).is_equal_to(default)
    run = _step(steps(), "run")
    expression = "${{ inputs.junit-reasons }}"
    assert_that(run["env"]["JUNIT_REASONS"]).is_equal_to(expression)
    readers = [step.get("id") for step in steps() if expression in _text(step)]
    assert_that(readers).is_equal_to(["run"])
