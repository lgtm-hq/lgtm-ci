# SPDX-License-Identifier: MIT
"""The composite actions about results, by their own steps (#2123)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import report_scenes as scenes
from assertpy import assert_that
from workflow_run import Scene, Stand

Change = Callable[[dict[str, Any]], object]


@pytest.fixture(name="scene")
def _scene(tmp_path: Path) -> Scene:
    """Return a workflow run in which a caller uses an action."""
    return Scene(tmp_path, "reusable-test-e2e.yml", package_manager="npm")


# --- run-pytest, run-vitest, run-playwright, run-tests --------------------------------
RUNS = {
    "run-pytest": ("Run pytest", "python", {}),
    "run-vitest": ("Run vitest", "node", {"package_manager": "npm"}),
}


@pytest.mark.parametrize("action", RUNS)
@pytest.mark.parametrize("case", ["passed", "failed"])
def test_an_action_that_runs_tests(scene: Scene, action: str, case: str) -> None:
    """Its outputs, its report and its own result agree."""
    step, language, inputs = RUNS[action]
    stand = scenes.ran(scenes.LANGUAGES[language], case)
    if action == "run-tests":
        outputs = {**stand.outputs, "runner": "pytest"}
        stand = Stand(stand.outcome, outputs, stand.does)
    done = scene.action(action, {step: stand}, **inputs)
    green = case == "passed"
    assert_that(done.result).is_equal_to("success" if green else "failure")
    assert_that(done.outputs["passed"]).is_equal_to(str(green).lower())
    assert_that(int(done.outputs["tests-passed"])).is_greater_than(0)
    assert_that("[!CAUTION]" in done.page).is_equal_to(not green)
    silent = scene.action(action, {step: stand}, **inputs, job_summary="false")
    assert_that(silent.page).is_empty()
