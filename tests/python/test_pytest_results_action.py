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

import pytest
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


def _driver_env(step: str, script: str) -> dict[str, str]:
    """Return the assignments the driver makes for one step, STEP excluded."""
    text = DRIVER.read_text(encoding="utf-8")
    pattern = rf"STEP={step} (.*?)bash \"\$\{{actions\}}/{re.escape(script)}\""
    match = re.search(pattern, text, re.DOTALL)
    if match is None:
        pytest.fail(f"the driver has no STEP={step} call of {script}")
    return dict(ASSIGNMENT.findall(match.group(1).replace("\\\n", " ")))


def test_steps_stage_check_parse_and_verify_in_order() -> None:
    """Four bash steps: stage, check, parse and verify; then the preview."""
    steps = _steps()
    assert_that([step.get("name") for step in steps]).is_equal_to(
        [
            "Stage tooling from the action's own repository",
            "Check the report",
            "Write results",
            "Verify results",
            "Preview the new report",
        ],
    )
    assert_that([step["run"] for step in steps]).is_equal_to(
        [STAGE_RUN, CHECK_RUN, PARSE_RUN, CHECK_RUN, PREVIEW_RUN],
    )
    assert_that({step.get("shell") for step in steps}).is_equal_to({"bash"})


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


def test_parse_step_is_run_pytest_parse_with_its_own_runner_id() -> None:
    """The parse step feeds run-pytest.sh the inputs and names this action."""
    parse = _steps()[2]
    assert_that(parse["id"]).is_equal_to("parse")
    assert_that(parse["env"]).is_equal_to(
        {
            "STEP": "parse",
            "RESULTS_FILE": "${{ steps.check.outputs.report }}",
            "COVERAGE_FILE": "${{ steps.check.outputs.coverage }}",
            "JUNIT_FILE": "${{ steps.check.outputs.junit }}",
            "EXIT_CODE": "${{ steps.check.outputs.exit-code }}",
            "MATRIX_KEY": "${{ inputs.matrix-key }}",
            "MATRIX_VALUE": "${{ inputs.matrix-value }}",
            "RESULTS_RUNNER": "pytest-results",
        },
    )


def test_parse_step_records_the_exit_code_the_check_step_resolves() -> None:
    """The check step has the id the parse step reads its exit code from.

    The check step passes the exit-code input through, or falls back to the
    report's own exitcode, so a collection error is not recorded as no-tests.
    """
    check = _steps()[1]
    assert_that(check["id"]).is_equal_to("check")
    assert_that(check["env"]["EXIT_CODE"]).is_equal_to("${{ inputs.exit-code }}")
    assert_that(_steps()[2]["env"]["EXIT_CODE"]).is_equal_to(
        "${{ steps.check.outputs.exit-code }}",
    )


def test_inputs_are_the_report_and_its_optional_companions() -> None:
    """Only report is required; every other input defaults to empty."""
    inputs = _load(ACTION)["inputs"]
    assert_that(sorted(inputs)).is_equal_to(
        ["coverage", "exit-code", "junit", "matrix-key", "matrix-value", "report"],
    )
    assert_that(inputs["report"]["required"]).is_true()
    optional = {name: spec for name, spec in inputs.items() if name != "report"}
    assert_that({spec["required"] for spec in optional.values()}).is_equal_to({False})
    assert_that({spec["default"] for spec in optional.values()}).is_equal_to({""})


def test_outputs_are_read_from_the_parse_step() -> None:
    """Every output is the parse step's output of the same name."""
    outputs = _load(ACTION)["outputs"]
    assert_that(sorted(outputs)).is_equal_to(
        sorted(
            [
                "results-json",
                "status",
                "tests-passed",
                "tests-failed",
                "tests-skipped",
                "tests-total",
                "tests-xfailed",
                "tests-xpassed",
                "coverage-percent",
            ],
        ),
    )
    for name, spec in outputs.items():
        assert_that(spec["value"]).is_equal_to(f"${{{{ steps.parse.outputs.{name} }}}}")


@pytest.mark.parametrize(
    ("index", "step", "script"),
    [
        (1, "check", "pytest-results.sh"),
        (2, "parse", "run-pytest.sh"),
        (3, "verify", "pytest-results.sh"),
    ],
    ids=["check", "parse", "verify"],
)
def test_driver_passes_the_actions_environment(
    index: int, step: str, script: str
) -> None:
    """The bats driver gives each script step exactly the action's env."""
    env = dict(_steps()[index]["env"])
    assert_that(env.pop("STEP")).is_equal_to(step)
    expected = {name: _driver_value(str(value)) for name, value in env.items()}
    driver = _driver_env(step, script)
    if step in {"check", "parse"}:
        # The driver keeps each step's outputs apart; the runner does too.
        assert_that(driver.pop("GITHUB_OUTPUT")).is_equal_to(f'"${step}_output"')
    assert_that(driver).is_equal_to(expected)
