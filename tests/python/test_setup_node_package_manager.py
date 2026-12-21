# SPDX-License-Identifier: MIT
"""setup-node package-manager contract: Bun golden parity and the npm path (#1835).

The golden file was captured from the action before npm support existed. Each
scenario evaluates every step's ``if:`` the way the runner does and records the
steps that run, verbatim, so any change to the default Bun path (a new input
default, a reworded cache key, an extra flag) fails here.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import gha_expr  # pylint: disable=import-error
import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
ACTION = ROOT / ".github/actions/setup-node/action.yml"
GOLDEN = ROOT / "tests/fixtures/setup-node/bun-golden.json"
# The one step the npm work adds to the default path: input validation, which
# must run before any download, cache restore or install.
VALIDATE_ID = "validate"
# Sentinel step outputs, so rendered action outputs show which step they read.
STEP_OUTPUTS = {
    "steps.node-version.outputs.version": "22.0.0",
    "steps.bun-version.outputs.version": "1.4.5",
    "steps.bun-cache.outputs.dir": "/bun-cache",
    "steps.bun-cache.outputs.hash": "bun-hash",
    "steps.cache.outputs.cache-hit": "true",
}
SCENARIOS = [
    {"cache": cache, "install-dependencies": install, "frozen-lockfile": frozen}
    for cache, install, frozen in itertools.product(("true", "false"), repeat=3)
]


def load_action() -> dict[str, Any]:
    """Read the action as strings only, as the runner sees its scalars."""
    loader = yaml.BaseLoader(ACTION.read_text(encoding="utf-8"))
    try:
        action: dict[str, Any] = loader.get_single_data()
        return action
    finally:
        loader.dispose()


def context_for(
    action: dict[str, Any],
    overrides: dict[str, str],
) -> dict[str, gha_expr.Value]:
    """Bind every input to its default unless overridden, plus step outputs."""
    inputs = {name: spec.get("default", "") for name, spec in action["inputs"].items()}
    inputs.update(overrides)
    context: dict[str, gha_expr.Value] = {f"inputs.{k}": v for k, v in inputs.items()}
    context.update({"runner.os": "Linux", **STEP_OUTPUTS})
    return context


def snapshot(overrides: dict[str, str]) -> dict[str, Any]:
    """Record the steps that run and the rendered outputs for one scenario."""
    action = load_action()
    context = context_for(action, overrides)
    steps = [
        {key: value for key, value in step.items() if key != "if"}
        for step in action["runs"]["steps"]
        if gha_expr.evaluate(step.get("if", "true"), context)
    ]
    outputs = {
        name: gha_expr.render(spec["value"], context)
        for name, spec in action["outputs"].items()
    }
    return {"steps": steps, "outputs": outputs}


def bun_snapshot(overrides: dict[str, str]) -> dict[str, Any]:
    """Drop the validation step and the outputs the npm work added."""
    current = snapshot(overrides)
    steps = current["steps"]
    assert_that(steps[0].get("id")).is_equal_to(VALIDATE_ID)
    golden_outputs = json.loads(GOLDEN.read_text(encoding="utf-8"))["outputs"]
    outputs = {k: v for k, v in current["outputs"].items() if k in golden_outputs}
    return {"steps": steps[1:], "outputs": outputs}


@pytest.mark.parametrize("overrides", SCENARIOS, ids=json.dumps)
def test_default_bun_path_matches_golden(overrides: dict[str, str]) -> None:
    """With no new input set, every Bun step and output is unchanged."""
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    key = json.dumps(overrides, sort_keys=True)
    assert_that(bun_snapshot(overrides)).is_equal_to(golden["scenarios"][key])


@pytest.mark.parametrize("overrides", SCENARIOS, ids=json.dumps)
def test_explicit_bun_matches_default(overrides: dict[str, str]) -> None:
    """Naming bun and the default options is the same as naming nothing."""
    explicit = {
        **overrides,
        "package-manager": "bun",
        "omit-dev": "false",
        "ignore-scripts": "false",
        "cache-mode": "read-write",
    }
    assert_that(snapshot(explicit)).is_equal_to(snapshot(overrides))


def npm_steps(
    overrides: dict[str, str],
    outputs: dict[str, str] | None = None,
) -> list[str]:
    """Name the steps that run for an npm call, with rendered restore keys."""
    action = load_action()
    context = context_for(action, {"package-manager": "npm", **overrides})
    context.update(
        {
            "steps.npm-cache.outputs.key": "npm-v1-key",
            "steps.npm-cache.outputs.prefix": "npm-v1-",
            "steps.default-branch-push.outputs.default-branch-push": "true",
            **(outputs or {}),
        }
    )
    names = []
    for step in action["runs"]["steps"]:
        if not gha_expr.evaluate(step.get("if", "true"), context):
            # A skipped step sets no outputs.
            prefix = f"steps.{step.get('id')}.outputs."
            context = {k: v for k, v in context.items() if not k.startswith(prefix)}
            continue
        names.append(step["name"])
        if step["name"] == RESTORE:
            restore_keys = gha_expr.render(step["with"]["restore-keys"], context)
            names.append(f"restore-keys={restore_keys}")
    return names


def test_validation_runs_before_any_download() -> None:
    """Unknown values fail in the first step, before setup, cache or install."""
    steps = load_action()["runs"]["steps"]
    assert_that(steps[0]["id"]).is_equal_to(VALIDATE_ID)
    assert_that(steps[0]).does_not_contain_key("if")
    assert_that(steps[0]["env"]).is_equal_to(
        {
            "STEP": "validate",
            "PACKAGE_MANAGER": "${{ inputs.package-manager }}",
            "OMIT_DEV": "${{ inputs.omit-dev }}",
            "IGNORE_SCRIPTS": "${{ inputs.ignore-scripts }}",
            "CACHE_MODE": "${{ inputs.cache-mode }}",
        }
    )


def test_npm_skips_bun_and_the_implicit_npm_cache() -> None:
    """npm never installs Bun and turns off actions/setup-node's own cache."""
    action = load_action()
    context = context_for(action, {"package-manager": "npm"})
    active = [
        step
        for step in action["runs"]["steps"]
        if gha_expr.evaluate(step.get("if", "true"), context)
    ]
    uses = [step.get("uses", "").split("@")[0] for step in active]
    assert_that(uses).does_not_contain("oven-sh/setup-bun")
    assert_that([step.get("id") for step in active]).does_not_contain(
        "bun-version",
        "bun-cache",
        "cache",
    )
    (node,) = [
        step for step in active if uses[active.index(step)] == "actions/setup-node"
    ]
    assert_that(node["with"]).is_equal_to(
        {
            "node-version": "${{ inputs.node-version }}",
            "package-manager-cache": "false",
        },
    )
    (install,) = [step for step in active if step["name"] == INSTALL]
    assert_that(install["run"]).ends_with(
        '/scripts/ci/actions/setup-package-manager.sh"'
    )
    assert_that(install["env"]).contains_entry({"PACKAGE_MANAGER": "npm"})
    assert_that(install).does_not_contain_key("working-directory")


INSTALL = "Install dependencies with npm"
RESTORE = "Restore npm cache"
SAVE = "Save npm cache"
BRANCH = "Check for a default-branch push"
RESOLVE = [
    "Validate package-manager inputs",
    "Setup Node.js for npm",
    "Get Node.js version",
]
KEYED = [*RESOLVE, "Resolve npm cache key", RESTORE]


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, [*KEYED, "restore-keys=npm-v1-", BRANCH, INSTALL, SAVE]),
        ({"cache-mode": "restore-only"}, [*KEYED, "restore-keys=", INSTALL]),
        ({"cache-mode": "off"}, [*RESOLVE, INSTALL]),
        ({"cache": "false"}, [*RESOLVE, INSTALL]),
        ({"install-dependencies": "false"}, [*KEYED, "restore-keys=npm-v1-", BRANCH]),
    ],
    ids=json.dumps,
)
def test_npm_cache_mode(overrides: dict[str, str], expected: list[str]) -> None:
    """read-write saves, restore-only reads one exact key, off and false skip."""
    assert_that(npm_steps(overrides)).is_equal_to(expected)


@pytest.mark.parametrize(
    ("outputs", "expected"),
    [
        (
            {"steps.default-branch-push.outputs.default-branch-push": "false"},
            [*KEYED, "restore-keys=npm-v1-", BRANCH, INSTALL],
        ),
        (
            {"steps.npm-restore.outputs.cache-hit": "true"},
            [*KEYED, "restore-keys=npm-v1-", BRANCH, INSTALL],
        ),
        (
            {"steps.npm-cache.outputs.key": ""},
            [*RESOLVE, "Resolve npm cache key", INSTALL],
        ),
    ],
    ids=["pull-request", "exact-hit", "no-lockfile"],
)
def test_npm_cache_saves_only_new_default_branch_entries(
    outputs: dict[str, str],
    expected: list[str],
) -> None:
    """Pull requests, exact hits and an empty lockfile hash never save."""
    assert_that(npm_steps({}, outputs)).is_equal_to(expected)


def test_npm_cache_key_hashes_only_npm_lockfiles() -> None:
    """The key tracks the working directory's npm lockfiles and the options."""
    steps = load_action()["runs"]["steps"]
    (resolve,) = [step for step in steps if step.get("id") == "npm-cache"]
    assert_that(" ".join(resolve["env"]["CACHE_DEPENDENCY_HASH"].split())).is_equal_to(
        "${{ hashFiles(format('{0}/package-lock.json', inputs.working-directory),"
        " format('{0}/npm-shrinkwrap.json', inputs.working-directory)) }}",
    )
    assert_that(resolve["env"]).contains_entry(
        {"OMIT_DEV": "${{ inputs.omit-dev }}"},
        {"IGNORE_SCRIPTS": "${{ inputs.ignore-scripts }}"},
    )
    (save,) = [step for step in steps if step["name"] == SAVE]
    assert_that(save["with"]["path"]).is_equal_to("${{ steps.npm-cache.outputs.path }}")


def test_npm_install_uses_the_cached_directory() -> None:
    """The install pins npm to the restored path; no .npmrc lookup picks it."""
    steps = load_action()["runs"]["steps"]
    (resolve,) = [step for step in steps if step.get("id") == "npm-cache"]
    assert_that(resolve).does_not_contain_key("working-directory")
    (install,) = [step for step in steps if step["name"] == INSTALL]
    assert_that(install["env"]).contains_entry(
        {"NPM_CACHE_DIR": "${{ steps.npm-cache.outputs.path }}"},
    )
    for name in (RESTORE, SAVE):
        (step,) = [step for step in steps if step["name"] == name]
        assert_that(step["with"]["path"]).is_equal_to(
            "${{ steps.npm-cache.outputs.path }}",
        )
