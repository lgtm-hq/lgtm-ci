# SPDX-License-Identifier: MIT
"""Tests for the staged-copy rule of the inline-shell check (#2048).

A copy listed in ``STAGED_COPIES`` is a script call only in the composite
action that owns it, after the step that makes it, and from the directory that
step made.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that
from inline_shell_support import (
    HEADER,
    ROOT,
    SCRIPT_PATH,
    categories,
    make_repo,
    problems,
    step,
    write_workflow,
)

SBOM = "generate-sbom"
HARDEN = "checkout-and-harden"
STAGE = "${{ steps.tooling.outputs.stage }}"
RESTORE = 'bash "${SBOM_TOOLING_STAGE}/move-sbom-tooling.sh"'
PUBLISH = 'python3 -I "${SBOM_TOOLING_STAGE}/sbom_output.py" publish'
GUARD = 'bash "${RUNNER_TEMP}/check-tooling-ref-divergence.sh"'
MOVE = "$SCRIPTS_DIR/ci/actions/move-sbom-tooling.sh"
STAGER = 'bash "${GITHUB_ACTION_PATH}/stage-tooling-ref-guard.sh"'
NO_PRODUCER = "no single earlier run: step has the id tooling"
WRONG_PRODUCER = (
    "step tooling does not call scripts/ci/actions/move-sbom-tooling.sh alone"
)
WRONG_VALUE = f"must set SBOM_TOOLING_STAGE to {STAGE}"
WRONG_MODE = "step tooling must set STEP to hide"


@pytest.fixture(name="check")
def fixture_check(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the validator."""
    return load_script(SCRIPT_PATH)


@pytest.fixture(name="repo")
def fixture_repo(tmp_path: Path) -> Path:
    """Return a scratch repository with the scripts the staged copies name."""
    repo: Path = make_repo(tmp_path)
    for path in (
        "scripts/ci/actions/move-sbom-tooling.sh",
        "scripts/ci/actions/sbom_output.py",
        f".github/actions/{HARDEN}/stage-tooling-ref-guard.sh",
        f".github/actions/{HARDEN}/check-tooling-ref-divergence.sh",
    ):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    return repo


def write_steps(repo: Path, action: str, *steps: str) -> None:
    """Write a composite action whose steps are ``steps``."""
    path = repo / ".github" / "actions" / action / "action.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "runs:\n  using: composite\n  steps:\n"
    path.write_text(head + "".join(steps), encoding="utf-8")


def producer(
    run: str = MOVE,
    step_id: str = "tooling",
    mode: str | None = "hide",
) -> str:
    """Return the step that makes the staged copy, with ``STEP`` set to ``mode``."""
    env = None if mode is None else {"STEP": mode}
    text: str = step(run, name="Stage", env=env, extra=f"id: {step_id}")
    return text


def consumer(value: str = STAGE, run: str = RESTORE) -> str:
    """Return a step that runs a staged copy from ``value``."""
    env = {"SBOM_TOOLING_STAGE": f'"{value}"'}
    text: str = step(run, name="Consume", env=env)
    return text


@pytest.mark.parametrize(
    ("action", "steps"),
    [
        pytest.param(SBOM, (producer(), consumer()), id="sbom-restore"),
        pytest.param(SBOM, (producer(), consumer(run=PUBLISH)), id="sbom-publish"),
        pytest.param(
            HARDEN,
            (producer(STAGER, "stage-guard"), step(GUARD)),
            id="tooling-ref-guard",
        ),
    ],
)
def test_staged_copy_passes_in_its_own_action(
    check: ModuleType,
    repo: Path,
    action: str,
    steps: tuple[str, ...],
) -> None:
    """The owning action may run the copy after the step that makes it."""
    write_steps(repo, action, *steps)

    assert_that(problems(check, repo)).is_empty()
    assert_that(categories(check, repo)).is_equal_to(["script-call"] * 2)


@pytest.mark.parametrize(
    ("action", "steps", "reason"),
    [
        pytest.param(
            "demo",
            (producer(), consumer()),
            "belongs to .github/actions/generate-sbom",
            id="other-action",
        ),
        pytest.param(
            SBOM,
            (step(GUARD),),
            "belongs to .github/actions/checkout-and-harden",
            id="guard-in-other-action",
        ),
        pytest.param(SBOM, (consumer(),), NO_PRODUCER, id="no-producer"),
        pytest.param(
            SBOM,
            (consumer(), producer()),
            NO_PRODUCER,
            id="producer-after",
        ),
        pytest.param(
            SBOM,
            (producer(), producer(), consumer()),
            NO_PRODUCER,
            id="two-producers",
        ),
        pytest.param(
            SBOM,
            ("      - id: tooling\n        uses: a/b@c\n", consumer()),
            NO_PRODUCER,
            id="uses-producer",
        ),
        pytest.param(
            SBOM,
            (producer("echo x"), consumer()),
            WRONG_PRODUCER,
            id="inline-producer",
        ),
        pytest.param(
            SBOM,
            (producer("bash scripts/ci/actions/example.sh"), consumer()),
            WRONG_PRODUCER,
            id="other-script-producer",
        ),
        pytest.param(
            SBOM,
            (producer(mode="restore"), consumer()),
            WRONG_MODE,
            id="producer-restores",
        ),
        pytest.param(
            SBOM,
            (producer(mode=None), consumer(run=PUBLISH)),
            WRONG_MODE,
            id="producer-without-mode",
        ),
        pytest.param(
            SBOM,
            (producer(), consumer("/tmp")),
            WRONG_VALUE,
            id="literal-directory",
        ),
        pytest.param(
            SBOM,
            (producer(), consumer("${{ steps.tooling.outputs.stage || '/tmp' }}")),
            WRONG_VALUE,
            id="expression-with-fallback",
        ),
        pytest.param(
            SBOM,
            (producer(), step(RESTORE)),
            WRONG_VALUE,
            id="variable-not-set",
        ),
        pytest.param(
            HARDEN,
            (step(GUARD),),
            "no single earlier run: step has the id stage-guard",
            id="guard-without-producer",
        ),
    ],
)
def test_staged_copy_fails_elsewhere(
    check: ModuleType,
    repo: Path,
    action: str,
    steps: tuple[str, ...],
    reason: str,
) -> None:
    """Another action, directory or producer makes the step a violation."""
    write_steps(repo, action, *steps)

    assert_that("\n".join(problems(check, repo))).contains(reason)


@pytest.mark.parametrize(
    ("header", "last"),
    [
        pytest.param(HEADER, consumer(), id="step-env"),
        pytest.param(
            HEADER.replace(
                "    steps:\n",
                f'    env:\n      SBOM_TOOLING_STAGE: "{STAGE}"\n    steps:\n',
            ),
            step(RESTORE),
            id="job-env",
        ),
        pytest.param(
            f'env:\n  SBOM_TOOLING_STAGE: "{STAGE}"\n{HEADER}',
            step(RESTORE),
            id="workflow-env",
        ),
        pytest.param(HEADER, step(GUARD), id="runner-temp"),
    ],
)
def test_staged_copy_fails_in_a_workflow(
    check: ModuleType,
    repo: Path,
    header: str,
    last: str,
) -> None:
    """No workflow may run a staged copy, wherever the variable is set."""
    stage = producer("bash scripts/ci/actions/move-sbom-tooling.sh")
    write_workflow(repo, stage, last, header=header)

    assert_that(categories(check, repo)).is_equal_to(["script-call", "violation"])
    assert_that("\n".join(problems(check, repo))).contains("the staged copy in $")


@pytest.mark.parametrize("value", ["/tmp", '""', "[a]"])
def test_a_runner_variable_must_not_be_set(
    check: ModuleType,
    repo: Path,
    value: str,
) -> None:
    """A step ``env:`` that sets RUNNER_TEMP, even to a list, is refused.

    The deny-list refuses the name first, so this asks the call rule alone.
    """
    relative = f".github/actions/{HARDEN}/action.yml"
    guard = step(GUARD, env={"RUNNER_TEMP": value})
    write_steps(repo, HARDEN, producer(STAGER, "stage-guard"), guard)

    last = check.read_steps((repo / relative).read_text("utf-8"), relative)[-1]
    verdict = check.script_call(last.run, last.context, repo)
    assert_that(verdict.ok).is_false()
    assert_that(verdict.reason).contains("env: sets RUNNER_TEMP")


def test_staged_copies_match_the_repository(check: ModuleType) -> None:
    """Each entry names files that exist and is used by its own action."""
    del check
    rules = importlib.import_module("inline_shell_rules")
    for (name, rest), copy in rules.STAGED_COPIES.items():
        assert_that((ROOT / copy.source).is_file()).is_true()
        assert_that((ROOT / copy.producer).is_file()).is_true()
        action = (ROOT / copy.action_dir / "action.yml").read_text(encoding="utf-8")
        assert_that(action).contains(f"${{{name}}}{rest}", f"id: {copy.producer_id}")
