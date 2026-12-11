# SPDX-License-Identifier: MIT
"""Contract tests for the reserved tooling path check (#1830).

A repository that tracks anything under ``.lgtm-ci-tooling`` fails, by name,
before the tooling checkout would replace those files. These tests pin where
``refuse-reserved-tooling-path.sh`` runs and run each step's real text:

- ``prepare`` and ``version-pr`` of ``reusable-release-version-pr.yml`` check
  the triggering commit right after their first repository checkout, before
  the tooling checkout; ``checkout-release-base.sh`` checks the release base
  before it checks it out (its own bats file runs that);
- ``version-update-hook`` checks its checkout (the release base) before the
  tooling is downloaded and extracted;
- ``checkout-and-harden`` checks the caller's commit with the script next to
  it, from its bootstrap checkout, before its own tooling checkout.
"""

from __future__ import annotations

import os
import subprocess
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "reusable-release-version-pr.yml"
ACTION = ROOT / ".github" / "actions" / "checkout-and-harden" / "action.yml"
BASE_SCRIPT = ROOT / "scripts" / "ci" / "release" / "checkout-release-base.sh"
CHECK_SCRIPT = ".github/actions/checkout-and-harden/refuse-reserved-tooling-path.sh"
CHECK = "Refuse files under the reserved tooling path"
CHECKOUT = "actions/checkout@"
TOOLING_CHECKOUT = "Checkout lgtm-ci tooling"
RESOLVE = "Resolve release base"
BASE_CHECKOUT = "Check out release base"
HOOK_DOWNLOAD = "Download lgtm-ci tooling"
HOOK_EXTRACT = "Verify and extract lgtm-ci tooling"
MARKER = "# lgtm-ci-inline:begin refuse-reserved-tooling-path"
TRIGGER = "${{ github.sha }}"
BASE = "${{ steps.base.outputs.base-sha }}"


@cache
def _steps(job: str) -> list[dict[str, Any]]:
    """Return the steps of one job of the version-PR reusable."""
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = data["jobs"][job]["steps"]
    return steps


@cache
def _action_steps() -> list[dict[str, Any]]:
    """Return the steps of the checkout-and-harden composite."""
    data = yaml.safe_load(ACTION.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = data["runs"]["steps"]
    return steps


def _index(steps: list[dict[str, Any]], name: str) -> int:
    """Return the position of the one step with this name."""
    found = [i for i, step in enumerate(steps) if step.get("name") == name]
    assert_that(found).described_as(name).is_length(1)
    return found[0]


def _first_checkout(steps: list[dict[str, Any]]) -> int:
    """Return the position of the job's first repository checkout."""
    return next(
        i
        for i, step in enumerate(steps)
        if str(step.get("uses", "")).startswith(CHECKOUT)
        if step.get("name") != TOOLING_CHECKOUT
    )


def _repo(tmp_path: Path, tracked: bool) -> tuple[Path, str]:
    """Return a git repository and its HEAD, with or without a reserved file."""
    repo = tmp_path / "repo"
    (repo / ".lgtm-ci-tooling").mkdir(parents=True)
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    if tracked:
        (repo / ".lgtm-ci-tooling" / "kept.txt").write_text("x\n", encoding="utf-8")
    git = ["git", "-C", str(repo)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run(
        [
            *git,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "-m",
            "one",
        ],
        check=True,
    )
    head = subprocess.run(
        [*git, "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return repo, head


def _run(
    step: dict[str, Any],
    repo: Path,
    commit: str,
) -> subprocess.CompletedProcess[str]:
    """Run a step's run: text in the repository, as the runner would."""
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(repo.parent),
        "RUNNER_TEMP": str(repo.parent),
    }
    if "COMMIT" in step.get("env", {}):
        env["COMMIT"] = commit
    env["GITHUB_ACTION_PATH"] = str(ACTION.parent)
    return subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=repo,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("job", ["prepare", "version-pr"])
def test_trigger_check_runs_before_the_tooling_checkout(job: str) -> None:
    """The triggering commit is checked after the first checkout, before the tooling."""
    steps = _steps(job)
    check = _index(steps, CHECK)
    assert_that(check).is_equal_to(_first_checkout(steps) + 1)
    assert_that(check).is_less_than(_index(steps, TOOLING_CHECKOUT))
    assert_that(steps[check]["env"]).is_equal_to({"COMMIT": TRIGGER})
    assert_that(steps[check]["run"]).contains(MARKER)
    assert_that(steps[check]).does_not_contain_key("if")


def test_base_checkout_runs_the_check_before_it_checks_out() -> None:
    """checkout-release-base.sh refuses the base before its git checkout."""
    text = BASE_SCRIPT.read_text(encoding="utf-8")
    call = f'rs_local_env COMMIT="$BASE_SHA" bash "$SCRIPT_DIR/../../../{CHECK_SCRIPT}"'
    assert_that(text).contains(call)
    assert_that(text.index(call)).is_less_than(text.index("checkout --quiet --detach"))
    for job in ("prepare", "version-pr"):
        steps = _steps(job)
        check = _index(steps, BASE_CHECKOUT)
        assert_that(check).is_equal_to(_index(steps, RESOLVE) + 1)
        assert_that(steps[check]["run"]).is_equal_to(
            ".lgtm-ci-tooling/scripts/ci/release/checkout-release-base.sh",
        )
        assert_that(steps[check]["env"]).is_equal_to({"BASE_SHA": BASE})


def test_hook_check_runs_before_the_tooling_is_extracted() -> None:
    """The hook job checks its checkout before the tooling reaches the path."""
    steps = _steps("version-update-hook")
    check = _index(steps, CHECK)
    assert_that(check).is_equal_to(_first_checkout(steps) + 1)
    assert_that(check).is_less_than(_index(steps, HOOK_DOWNLOAD))
    assert_that(check).is_less_than(_index(steps, HOOK_EXTRACT))
    assert_that(steps[check]).does_not_contain_key("env")
    assert_that(steps[check]["run"]).contains(MARKER)


def test_action_check_runs_from_the_bootstrap_checkout() -> None:
    """checkout-and-harden checks the caller's commit before its tooling checkout."""
    steps = _action_steps()
    check = _index(steps, CHECK)
    assert_that(check).is_less_than(_index(steps, TOOLING_CHECKOUT))
    assert_that(steps[check]["run"].strip()).is_equal_to(
        'bash "${GITHUB_ACTION_PATH}/refuse-reserved-tooling-path.sh"',
    )
    assert_that(steps[check]).does_not_contain_key("if")
    assert_that(steps[check]).does_not_contain_key("env")


def _all_checks() -> list[tuple[str, dict[str, Any]]]:
    """Return every check step, labelled by job."""
    checks = [
        (job, step)
        for job in ("prepare", "version-update-hook", "version-pr")
        for step in _steps(job)
        if step.get("name") == CHECK
    ]
    action = [step for step in _action_steps() if step.get("name") == CHECK]
    checks += [("checkout-and-harden", step) for step in action]
    return checks


@pytest.mark.parametrize(("label", "step"), _all_checks())
def test_each_step_fails_on_a_tracked_file(
    label: str,
    step: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Every step's real text names a tracked file and fails."""
    repo, head = _repo(tmp_path, tracked=True)
    result = _run(step, repo, head)
    assert_that(result.returncode).described_as(label).is_equal_to(1)
    assert_that(result.stdout).contains(
        "::error title=reserved tooling path::",
        ".lgtm-ci-tooling/kept.txt",
    )


@pytest.mark.parametrize(("label", "step"), _all_checks())
def test_each_step_passes_a_clean_commit(
    label: str,
    step: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Every step's real text passes a commit that tracks nothing there."""
    repo, head = _repo(tmp_path, tracked=False)
    result = _run(step, repo, head)
    assert_that(result.returncode).described_as(label).is_equal_to(0)
    assert_that(result.stdout).contains("tracks nothing under .lgtm-ci-tooling")
