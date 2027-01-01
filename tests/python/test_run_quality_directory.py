# SPDX-License-Identifier: MIT
"""run-quality works in its working directory and nowhere beside it (#2207)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import action_eval
import gha_expr
import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
ACTION = ROOT / ".github/actions/run-quality"


def _mounted(project: Path, inputs: dict[str, str], job: dict[str, str]) -> list[str]:
    """Run the lint step with a stand-in for docker; return what it mounts at /code."""
    action = action_eval.load_action(ACTION / "action.yml")
    known = {"github.workspace": str(project), "runner.temp": str(project.parent)}
    context = action_eval.bind_inputs(action, inputs, known)
    step = next(one for one in action["runs"]["steps"] if one.get("id") == "lint")
    calls = project.parent / "calls"
    docker = project.parent / "bin/docker"
    docker.parent.mkdir()
    docker.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >>"{calls}"\n', "utf-8")
    docker.chmod(0o755)
    env = {name: str(gha_expr.render(v, context)) for name, v in step["env"].items()}
    given = {
        "PATH": f"{docker.parent}:{os.environ['PATH']}",
        "GITHUB_ACTION_PATH": str(ACTION),
        "GITHUB_ACTIONS": "true",
        "GITHUB_OUTPUT": str(project.parent / "output"),
    }
    subprocess.run(
        ["bash", "-eo", "pipefail", "-c", step["run"]],
        cwd=project / str(gha_expr.render(step["working-directory"], context)),
        env=job | given | env,
        check=True,
        capture_output=True,
        timeout=60,
    )
    lines = calls.read_text("utf-8").splitlines()
    return [one.removesuffix(":/code") for one in lines if one.endswith(":/code")]


@pytest.mark.parametrize("job", [{}, {"WORKSPACE": "/elsewhere"}], ids=["clean", "job"])
@pytest.mark.parametrize("folder", [".", "src"])
@pytest.mark.parametrize("mode", ["check", "format"])
def test_only_the_working_directory_is_mounted(
    tmp_path: Path, mode: str, folder: str, job: dict[str, str]
) -> None:
    """Else the format mode would rewrite the projects beside it."""
    project = tmp_path.resolve() / "project"
    (project / "src").mkdir(parents=True)
    inputs = {"mode": mode, "working-directory": folder}
    assert_that(_mounted(project, inputs, job)).is_equal_to([str(project / folder)])


def test_a_direct_caller_names_the_folder(tmp_path: Path) -> None:
    """The plain name goes on working where the action is not used."""
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\necho "$@"\n', "utf-8")
    docker.chmod(0o755)
    ran = subprocess.run(
        ["bash", str(ROOT / "scripts/ci/quality/run-lintro-docker.sh")],
        cwd=tmp_path,
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "STEP": "format",
            "LINTRO_IMAGE": "example/image:1",
            "WORKSPACE": "/named",
        },
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert_that(ran.stdout).contains(" -v /named:/code ")
