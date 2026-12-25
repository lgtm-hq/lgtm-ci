# SPDX-License-Identifier: MIT
"""What may reach any App token mint through the environment (#1630).

Covers ``app_mint_ambient.py`` on copies of the real workflows: each App mint
that is not the generated tooling one is widened in every way the rule names,
and each must be refused.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that
from tooling_app_tree import ROOT, VALIDATOR

WORKFLOWS = ROOT / ".github" / "workflows"
MINT = "actions/create-github-app-token@"
WIDENED = {"INPUT_PERMISSION-ADMINISTRATION": "write"}
Workflow = dict[str, Any]


def read(name: str) -> Workflow:
    """Parse one real workflow, with its ``on`` key as text."""
    loaded = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    # PyYAML reads the bare `on` key as the boolean True.
    return {"on" if key is True else key: value for key, value in loaded.items()}


def app_mints() -> list[tuple[str, str]]:
    """Return the file and job of every App mint but the tooling ones."""
    found = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        if MINT not in path.read_text(encoding="utf-8"):
            continue
        for name, job in read(path.name)["jobs"].items():
            for step in job.get("steps") or []:
                other = step.get("id") != "tooling-app-token"
                if other and str(step.get("uses", "")).startswith(MINT):
                    found.append((path.name, name))
    return found


MINTS = app_mints()
Check = Callable[[str, Workflow], str]


def mint_index(job: Workflow) -> int:
    """Return the position of a job's App mint that is not the tooling one."""
    return next(
        index
        for index, step in enumerate(job["steps"])
        if str(step.get("uses", "")).startswith(MINT)
        and step.get("id") != "tooling-app-token"
    )


@pytest.fixture(name="check")
def fixture_check(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
) -> Check:
    """Return a function that writes a workflow and returns its violations."""
    validator = load_script(VALIDATOR)

    def run(name: str, document: Workflow) -> str:
        path = tmp_path / name
        path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
        checked = validator.WorkflowCheck(path)
        validator.app_mints.check_app_mints(checked)
        return "\n".join(finding.render() for finding in checked.findings)

    return run


def set_workflow_env(document: Workflow, job: Workflow) -> None:
    """Widen the mint from the workflow ``env:``."""
    del job
    document.setdefault("env", {}).update(WIDENED)


def set_job_env(document: Workflow, job: Workflow) -> None:
    """Widen the mint from the job ``env:``."""
    del document
    job.setdefault("env", {}).update(WIDENED)


def set_mint_env(document: Workflow, job: Workflow) -> None:
    """Widen the mint from its own ``env:``."""
    del document
    job["steps"][mint_index(job)]["env"] = dict(WIDENED)


def set_container(document: Workflow, job: Workflow) -> None:
    """Widen the mint from a job container."""
    del document
    job["container"] = {"image": "example.invalid/image", "env": dict(WIDENED)}


def set_defaults(document: Workflow, job: Workflow) -> None:
    """Change the shell of the steps before the mint."""
    del job
    document["defaults"] = {"run": {"shell": "bash startup.sh {0}"}}


def set_github_env(document: Workflow, job: Workflow) -> None:
    """Widen the mint from an earlier step."""
    del document
    run = 'echo "INPUT_PERMISSION-ADMINISTRATION=write" >> "$GITHUB_ENV"\n'
    job["steps"].insert(mint_index(job), {"name": "Early", "run": run})


@pytest.mark.parametrize(("name", "job"), MINTS)
@pytest.mark.parametrize(
    ("widen", "expected"),
    [
        (set_workflow_env, "workflow `env:` may not set `INPUT_PERMISSION-"),
        (set_job_env, "env may not set `INPUT_PERMISSION-"),
        (set_mint_env, "runs up to an App token mint: it sets `env`"),
        (set_container, "may not run in a `container:`"),
        (set_defaults, "the workflow sets `defaults.run`"),
        (set_github_env, "step `Early` runs up to an App token mint: its `run:`"),
    ],
    ids=["workflow-env", "job-env", "mint-env", "container", "defaults", "github-env"],
)
def test_widened_mint_is_refused(
    check: Check,
    name: str,
    job: str,
    widen: Callable[[Workflow, Workflow], None],
    expected: str,
) -> None:
    """Every App mint passes as shipped and is refused once widened."""
    document = read(name)
    assert_that(check(name, document)).is_empty()

    widen(document, document["jobs"][job])

    assert_that(check(name, document)).contains(expected)


GOVERNOR = "runner-governor.yml"
REUSABLE = "reusable-ai-review.yml"
TOOLING = ".lgtm-ci-tooling/scripts/ci/actions/run-ai-review.sh"
OWN = "bash scripts/ci/actions/run-ai-review.sh"
NOT_KNOWN = "its `run:` is not a generated block"


@pytest.mark.parametrize(
    ("name", "step", "expected"),
    [
        (GOVERNOR, {"run": OWN}, ""),
        (REUSABLE, {"run": TOOLING, "env": {"INPUT_NAME": "x"}}, ""),
        (REUSABLE, {"run": OWN}, NOT_KNOWN),
        (GOVERNOR, {"run": f"{OWN} && ./more.sh"}, NOT_KNOWN),
        (GOVERNOR, {"run": "bash scripts/ci/absent.sh"}, NOT_KNOWN),
        (GOVERNOR, {"run": "# lgtm-ci-inline:begin evil\n"}, NOT_KNOWN),
        (GOVERNOR, {"run": "bash scripts/ci/lib/github/output.sh"}, "GITHUB_ENV"),
        (GOVERNOR, {"run": OWN, "env": {"BASH_ENV": "x"}}, "`env:` sets `BASH_ENV`"),
        (GOVERNOR, {"run": OWN, "env": "${{ x }}"}, "is not a plain mapping"),
        (GOVERNOR, {"run": OWN, "shell": "python"}, "`shell:` is not `bash`"),
        (GOVERNOR, {"run": OWN, "working-directory": "x"}, "`working-directory`"),
        (GOVERNOR, {"uses": "./.github/actions/x"}, "which is not listed in"),
        (GOVERNOR, {"uses": "Actions/Create-GitHub-App-Token@v1"}, ""),
    ],
)
def test_step_before_a_mint(
    check: Check,
    name: str,
    step: Workflow,
    expected: str,
) -> None:
    """Only a known step that cannot write ``GITHUB_ENV`` runs before a mint."""
    document = read(name)
    job = next(job for file, job in MINTS if file == name)
    steps = document["jobs"][job]["steps"]
    steps.insert(mint_index(document["jobs"][job]), {"name": "Early", **step})

    found = check(name, document)

    if expected:
        assert_that(found).contains("[app-mint] step `Early`", expected)
    else:
        assert_that(found).is_empty()


def test_validator_covers_a_workflow_that_cannot_be_called(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
) -> None:
    """The entry point applies the rule to a workflow without ``workflow_call``."""
    document = read(GOVERNOR)
    document["env"].update(WIDENED)
    path = tmp_path / GOVERNOR
    path.write_text(yaml.safe_dump(document), encoding="utf-8")

    findings, _ = load_script(VALIDATOR).validate(
        workflows_dir=tmp_path,
        actions_dir=ROOT / ".github" / "actions",
    )

    assert_that([finding.file for finding in findings]).is_equal_to([GOVERNOR])
    assert_that(findings[0].message).contains("may not set `INPUT_PERMISSION-")
