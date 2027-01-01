# SPDX-License-Identifier: MIT
"""An action starts our files from its own folder, never from the caller's (#2222).

A step of a composite action runs in the workspace of the caller. Our own repository has
the scripts there too, so a path into it works only for us.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
ACTIONS = sorted(ROOT.glob(".github/actions/*/action.yml"))
#: The two ways into our own repository, and the file behind them.
OWN = re.compile(
    r"\$\{?(GITHUB_ACTION_PATH\}?/\.\./\.\./\.\./|SCRIPTS_DIR\}?/)([\w./-]+)"
)
#: A path that names a folder of ours, or starts a file of the folder the step runs in.
FOLDER = re.compile(r"(?<![\w./-])(?:\./[\w.-]|(?:\./)?(?:scripts|schemas|\.github)/)")
#: The same folders, by the full path of the caller's workspace.
WORKSPACE = re.compile(
    r"(?:GITHUB_WORKSPACE\}?|github\.workspace\s*\}\})/(?:scripts|schemas|\.github)/"
)
STAGES = "stage-action-tooling.sh"
SETS_DIR = ("export-action-scripts-dir.sh", "resolve-scripts-dir.sh", STAGES)
#: The folder that stage-action-tooling.sh fills from the action's own repository.
STAGED = "./.lgtm-ci-tooling/"


def faults(steps: list[dict[str, Any]], root: Path = ROOT) -> Iterator[str]:
    """Yield what would fail in a workspace that is not ours."""
    done = ""
    for step in steps:
        name, run = step.get("name"), str(step.get("run", ""))
        uses = str(step.get("uses", ""))
        if uses.startswith("./") and not (uses.startswith(STAGED) and STAGES in done):
            yield f"{name}: uses {uses} of the caller"
        for start, file in OWN.findall(run):
            own = root if start.startswith("GITHUB") else root / "scripts"
            if not (own / file).is_file():
                yield f"{name}: there is no {file}"
            if start.startswith("SCRIPTS") and not any(one in done for one in SETS_DIR):
                yield f"{name}: nothing has set SCRIPTS_DIR"
        rest = OWN.sub("", run)
        rest += "\n" + str(step.get("working-directory", ""))
        if FOLDER.search(rest) or WORKSPACE.search(rest):
            yield f"{name}: starts a file of the caller's folder"
        done += run


@pytest.mark.parametrize("path", ACTIONS, ids=lambda path: path.parent.name)
def test_an_action_starts_only_its_own_files(path: Path) -> None:
    """Every step of every action."""
    runs = yaml.safe_load(path.read_text("utf-8"))["runs"]
    assert_that(list(faults(runs.get("steps", [])))).is_empty()


@pytest.mark.parametrize(
    ("step", "says"),
    [
        ({"run": "./scripts/ci/actions/docker-login.sh"}, "caller's folder"),
        ({"run": "bash scripts/ci/actions/docker-login.sh"}, "caller's folder"),
        ({"run": "python3 -I './scripts/x.py'"}, "caller's folder"),
        ({"run": "./tool.sh", "name": "x"}, "caller's folder"),
        ({"run": "true", "working-directory": "scripts/ci"}, "caller's folder"),
        ({"run": 'bash "$GITHUB_WORKSPACE/scripts/ci/x.sh"'}, "caller's folder"),
        ({"run": 'bash "${GITHUB_WORKSPACE}/scripts/ci/x.sh"'}, "caller's folder"),
        ({"run": "bash ${{ github.workspace }}/scripts/x.sh"}, "caller's folder"),
        ({"run": '"$SCRIPTS_DIR/ci/actions/docker-login.sh"'}, "set SCRIPTS_DIR"),
        (
            {"run": 'bash "$GITHUB_ACTION_PATH/../../../scripts/gone.sh"'},
            "no scripts/gone",
        ),
        ({"uses": "./.github/actions/setup-python"}, "of the caller"),
        ({"uses": "./.lgtm-ci-tooling/.github/actions/setup-python"}, "of the caller"),
    ],
)
def test_the_check_sees_each_way_into_the_callers_folder(
    step: dict[str, Any], says: str
) -> None:
    """Each of them works in our own repository."""
    assert_that("; ".join(faults([step]))).contains(says)


@pytest.mark.parametrize(
    "run",
    [
        'bash "${GITHUB_ACTION_PATH}/../../../scripts/ci/actions/docker-login.sh"',
        "echo https://example.com/scripts/x ../scripts/x",
        "git diff --no-index a/scripts/x b/scripts/x",
    ],
)
def test_the_check_leaves_other_paths_alone(run: str) -> None:
    """A word with a slash is not yet a file of ours."""
    assert_that(list(faults([{"run": run}]))).is_empty()


@pytest.mark.parametrize(("registry", "code"), [("ghcr.io", 0), ("quay.io", 1)])
def test_docker_login_validates_in_a_foreign_workspace(
    tmp_path: Path, registry: str, code: int
) -> None:
    """The step as the runner starts it, in a folder without any file of ours."""
    action = ROOT / ".github/actions/docker-login"
    runs = yaml.safe_load((action / "action.yml").read_text("utf-8"))["runs"]
    ran = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", runs["steps"][0]["run"]],
        cwd=tmp_path,
        env={
            "PATH": os.environ["PATH"],
            "GITHUB_ACTION_PATH": str(action),
            "STEP": "validate",
            "REGISTRY": registry,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(ran.returncode).described_as(ran.stderr).is_equal_to(code)
    assert_that(ran.stderr).contains(registry)
