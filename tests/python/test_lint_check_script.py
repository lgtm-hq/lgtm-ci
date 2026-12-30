# SPDX-License-Identifier: MIT
"""Tests for ``lint-check.sh``, the local lint entry point (#1424)."""

from __future__ import annotations

from pathlib import Path

import pytest
from assertpy import assert_that
from bash_script import BashScript

BASH_UNDER_TEST = "scripts/ci/quality/lint-check.sh"


@pytest.fixture(name="script")
def fixture_script(tmp_path: Path) -> BashScript:
    """Return the script with a ``uv`` that prints its arguments."""
    script = BashScript(BASH_UNDER_TEST, tmp_path)
    script.stub("uv", 'echo "uv $*"\nexit "${UV_EXIT:-0}"')
    return script


@pytest.mark.parametrize(("step", "command"), [("check", "chk"), ("format", "fmt")])
@pytest.mark.parametrize(
    ("tools", "option"), [("", ""), ("ruff,mypy", " --tools ruff,mypy")]
)
def test_steps_run_lintro_with_the_tools_asked_for(
    script: BashScript,
    step: str,
    command: str,
    tools: str,
    option: str,
) -> None:
    """Each step runs its lintro command, limited to tools only when given."""
    result = script.run(STEP=step, TOOLS=tools)
    assert_that(result.returncode).is_equal_to(0)
    expected = f"uv run lintro {command}{option}"
    assert_that(result.stdout.splitlines()).is_equal_to([expected])


@pytest.mark.parametrize(
    ("lintro", "fail", "code", "status"),
    [
        ("0", "true", 0, "passed"),
        ("3", "true", 3, "failed"),
        ("3", "false", 0, "failed"),
    ],
)
def test_check_passes_on_lintros_exit_code(
    script: BashScript,
    lintro: str,
    fail: str,
    code: int,
    status: str,
) -> None:
    """Failures keep their code unless told not to fail; outputs always tell."""
    result = script.run(STEP="check", UV_EXIT=lintro, FAIL_ON_ERROR=fail)
    assert_that(result.returncode).is_equal_to(code)
    expected = [f"exit-code={lintro}", f"status={status}"]
    assert_that(script.lines("GITHUB_OUTPUT")).is_equal_to(expected)


def test_format_fails_with_lintros_exit_code(script: BashScript) -> None:
    """A failed format run keeps lintro's exit code."""
    result = script.run(STEP="format", UV_EXIT="3")
    assert_that(result.returncode).is_equal_to(3)


def test_unknown_step_fails(script: BashScript) -> None:
    """A step the script does not know fails and is named."""
    result = script.run(STEP="nope")
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).contains("Unknown step: nope")
