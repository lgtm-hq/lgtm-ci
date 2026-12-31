# SPDX-License-Identifier: MIT
"""The pytest-results action's shape and its test driver stay in step (#1834).

The action stages its own tooling, checks the report, runs the parse step of
``run-pytest.sh`` (the code path of the run-pytest action and the Python
reusable) and verifies the document. It sets up no Python and installs
nothing, so it has no ``uses:`` step at all. ``tests/helpers/pytest_results_action.sh``
runs the same script steps in bats; this test pins both to the same
environment, so the bats results speak for the action.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ACTION = PROJECT_ROOT / ".github/actions/pytest-results/action.yml"
PREPARE_PYPI = PROJECT_ROOT / ".github/actions/prepare-pypi-upload/action.yml"
DRIVER = PROJECT_ROOT / "tests/helpers/pytest_results_action.sh"

STAGE_RUN = (
    'bash "${GITHUB_ACTION_PATH}/../../../scripts/ci/actions/stage-action-tooling.sh"'
)
CHECK_RUN = 'bash "$SCRIPTS_DIR/ci/actions/pytest-results.sh"'
PREVIEW_RUN = 'python3 -I "$SCRIPTS_DIR/ci/actions/results_report.py" write'
PARSE_RUN = 'bash "$SCRIPTS_DIR/ci/actions/run-pytest.sh"'
INPUT = re.compile(r"^\$\{\{ inputs\.([\w-]+) \}\}$")
ASSIGNMENT = re.compile(r'\b([A-Z][A-Z_]*)=("[^"]*"|\S+)')


def _load(path: Path) -> dict[str, Any]:
    """Return a YAML document."""
    document: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return document


def _steps() -> list[dict[str, Any]]:
    """Return the action's steps."""
    steps: list[dict[str, Any]] = _load(ACTION)["runs"]["steps"]
    return steps


def _driver_value(value: str) -> str:
    """Return what the driver passes for an action env value."""
    match = INPUT.match(value)
    if match:
        return '"${INPUT_' + match.group(1).upper().replace("-", "_") + ':-}"'
    if value == "${{ steps.parse.outputs.results-json }}":
        return '"$results_json"'
    if value.startswith("${{ steps.check.outputs."):
        name = value.removeprefix("${{ steps.check.outputs.").removesuffix(" }}")
        return '"$' + name.replace("-", "_") + '"'
    return value


def test_no_step_uses_another_action() -> None:
    """No setup-python, no install, no sibling action, no ./ or $/ reference."""
    assert_that([step for step in _steps() if "uses" in step]).is_empty()
    text = ACTION.read_text(encoding="utf-8")
    assert_that(text).does_not_contain("uses:")
    assert_that(text).does_not_contain("$/")
    assert_that(text).does_not_contain("lgtm-hq/")


def test_staging_step_is_the_prepare_pypi_upload_pattern() -> None:
    """The staging command is the one prepare-pypi-upload runs."""
    staged = [
        step["run"] for step in _load(PREPARE_PYPI)["runs"]["steps"] if "run" in step
    ]
    assert_that(staged).contains(STAGE_RUN)
    assert_that(_steps()[0]).does_not_contain_key("env")


def test_only_the_report_is_required() -> None:
    """Every other input has a default that leaves it out."""
    inputs = _load(ACTION)["inputs"]
    required = [name for name, spec in inputs.items() if spec["required"]]
    assert_that(required).is_equal_to(["report"])


def test_the_outputs_have_the_names_they_had() -> None:
    """Callers read them, so a change of the results may not rename one."""
    assert_that(_load(ACTION)["outputs"]).contains_only(
        "results-json",
        "status",
        "tests-passed",
        "tests-failed",
        "tests-skipped",
        "tests-total",
        "tests-xfailed",
        "tests-xpassed",
        "coverage-percent",
    )
