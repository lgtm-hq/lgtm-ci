# SPDX-License-Identifier: MIT
"""setup-python and run-pytest package managers: uv golden parity, Pipenv (#1982).

The golden file was captured from both actions before the package-manager
inputs existed. Each scenario evaluates every step's ``if:`` the way the
runner does and records the steps that run, verbatim, so any change to the
default uv path (a new input default, a reworded uv-v3 cache key, a dropped
step) fails here. The only additions allowed on the uv path are listed in
``UV_ADDITIONS``: the validation step and the selector and interpreter
variables the Pipenv path needs, which the uv scripts ignore (their own golden
render pins that).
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
SETUP = ROOT / ".github/actions/setup-python/action.yml"
PYTEST = ROOT / ".github/actions/run-pytest/action.yml"
GOLDEN = ROOT / "tests/fixtures/python-pm/uv-actions-golden.json"
SELECTOR = "${{ inputs.package-manager }}"
# Sentinel step outputs, so rendered action outputs show which step they read.
STEP_OUTPUTS = {
    "steps.uv-version.outputs.version": "0.14.0",
    "steps.python-version.outputs.version": "3.12.9",
    "steps.cache.outputs.cache-hit": "true",
    "steps.run.outputs.exit-code": "1",
    "steps.run.outputs.coverage-file": "coverage.json",
}
PLATFORMS = ("Linux-X64-ubuntu24", "")
SETUP_SCENARIOS = [
    {"cache": c, "install-dependencies": i, "install-extras": e, "platform": p}
    for (c, i), e, p in itertools.product(
        itertools.product(("true", "false"), repeat=2),
        ("", "dev"),
        PLATFORMS,
    )
]
PYTEST_SCENARIOS = [
    {"coverage": c, "platform": p} for c in ("true", "false") for p in PLATFORMS
]
# Step (by its STEP variable) -> env keys and step keys the package-manager
# work adds to it. Anything else that differs from the golden file fails.
UV_ADDITIONS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "python-version": (
        frozenset({"PYTHON_PACKAGE_MANAGER", "PYTHON_VERSION"}),
        frozenset(),
    ),
    "deps": (
        frozenset({"PYTHON_PACKAGE_MANAGER", "PYTHON_VERSION"}),
        frozenset({"id"}),
    ),
    "setup": (frozenset({"PYTHON_PACKAGE_MANAGER"}), frozenset()),
    "run": (frozenset({"PYTHON_PACKAGE_MANAGER"}), frozenset()),
}
PIPENV_STEP_IDS = ("pipenv-cache", "pipenv-restore", "default-branch-push")


def load_action(path: Path) -> dict[str, Any]:
    """Read an action as strings only, as the runner sees its scalars."""
    loader = yaml.BaseLoader(path.read_text(encoding="utf-8"))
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
    given = dict(overrides)
    platform = given.pop("platform", PLATFORMS[0])
    inputs = {name: spec.get("default", "") for name, spec in action["inputs"].items()}
    inputs.update(given)
    context: dict[str, gha_expr.Value] = {f"inputs.{k}": v for k, v in inputs.items()}
    context.update({"runner.os": "Linux", **STEP_OUTPUTS})
    context["steps.py.outputs.platform"] = platform
    return context


def active_steps(
    action: dict[str, Any],
    context: dict[str, gha_expr.Value],
) -> list[dict[str, Any]]:
    """Return the steps whose ``if:`` holds in CONTEXT, in order."""
    return [
        step
        for step in action["runs"]["steps"]
        if gha_expr.evaluate(step.get("if", "true"), context)
    ]


def snapshot(path: Path, overrides: dict[str, str]) -> dict[str, Any]:
    """Record the steps that run and the rendered outputs for one scenario."""
    action = load_action(path)
    context = context_for(action, overrides)
    steps = [
        {key: value for key, value in step.items() if key != "if"}
        for step in active_steps(action, context)
    ]
    outputs = {
        name: gha_expr.render(spec["value"], context)
        for name, spec in action["outputs"].items()
    }
    return {"steps": steps, "outputs": outputs}


def uv_view(path: Path, overrides: dict[str, str]) -> dict[str, Any]:
    """Drop the validation step and the listed additions from a uv snapshot."""
    current = snapshot(path, overrides)
    steps = current["steps"]
    assert_that(steps[0].get("id")).is_equal_to("validate")
    view = []
    for step in steps[1:]:
        env_keys, step_keys = UV_ADDITIONS.get(
            step.get("env", {}).get("STEP", ""),
            (frozenset(), frozenset()),
        )
        trimmed = {k: v for k, v in step.items() if k not in step_keys}
        if "env" in trimmed:
            trimmed["env"] = {
                k: v for k, v in trimmed["env"].items() if k not in env_keys
            }
        view.append(trimmed)
    golden_outputs = json.loads(GOLDEN.read_text(encoding="utf-8"))[path.parent.name][
        "outputs"
    ]
    outputs = {k: v for k, v in current["outputs"].items() if k in golden_outputs}
    return {"steps": view, "outputs": outputs}


def scenarios_for(path: Path) -> list[dict[str, str]]:
    """Return the golden scenarios of one action."""
    return SETUP_SCENARIOS if path == SETUP else PYTEST_SCENARIOS


@pytest.mark.parametrize(
    ("path", "overrides"),
    [(p, s) for p in (SETUP, PYTEST) for s in scenarios_for(p)],
    ids=lambda v: v.parent.name if isinstance(v, Path) else json.dumps(v),
)
def test_default_uv_path_matches_golden(path: Path, overrides: dict[str, str]) -> None:
    """With no new input set, every uv step, key and output is unchanged."""
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))[path.parent.name]
    key = json.dumps(overrides, sort_keys=True)
    assert_that(uv_view(path, overrides)).is_equal_to(golden["scenarios"][key])


@pytest.mark.parametrize("path", [SETUP, PYTEST], ids=lambda p: p.parent.name)
@pytest.mark.parametrize("manager", ["uv", ""])
def test_explicit_uv_matches_default(path: Path, manager: str) -> None:
    """Naming uv, or passing an empty selector, is the same as naming nothing."""
    for overrides in scenarios_for(path):
        explicit = {**overrides, "package-manager": manager}
        assert_that(snapshot(path, explicit)).is_equal_to(snapshot(path, overrides))


@pytest.mark.parametrize("path", [SETUP, PYTEST], ids=lambda p: p.parent.name)
def test_validation_runs_first(path: Path) -> None:
    """The selector is checked in the first step, before uv, cache or install."""
    first = load_action(path)["runs"]["steps"][0]
    assert_that(first).does_not_contain_key("if", "uses")
    assert_that(first["id"]).is_equal_to("validate")
    assert_that(first["env"]["STEP"]).is_equal_to("validate")
    assert_that(first["env"]["PYTHON_PACKAGE_MANAGER"]).is_equal_to(SELECTOR)
    assert_that(first["run"]).ends_with('/scripts/ci/actions/setup-python.sh"')


@pytest.mark.parametrize("path", [SETUP, PYTEST], ids=lambda p: p.parent.name)
def test_selector_reaches_every_python_step_and_never_package_manager(
    path: Path,
) -> None:
    """Python steps read PYTHON_PACKAGE_MANAGER, never PACKAGE_MANAGER."""
    action = load_action(path)
    assert_that(action["inputs"]["package-manager"]["default"]).is_equal_to("uv")
    needs = {"validate", "python-version", "pipenv-cache", "deps", "setup", "run"}
    seen = set()
    for step in action["runs"]["steps"]:
        env = step.get("env", {})
        assert_that(env).does_not_contain_key("PACKAGE_MANAGER")
        name = env.get("STEP") or step.get("id", "")
        if name in needs:
            assert_that(env).contains_entry({"PYTHON_PACKAGE_MANAGER": SELECTOR})
            seen.add(name)
    expected = needs if path == PYTEST else needs - {"setup", "run"}
    assert_that(seen).is_equal_to(expected)


@pytest.mark.parametrize("path", [SETUP, PYTEST], ids=lambda p: p.parent.name)
def test_python_version_reaches_the_steps_pipenv_resolves_with(path: Path) -> None:
    """python-version and deps resolve the interpreter python-install installs."""
    by_step = {
        step.get("env", {}).get("STEP"): step
        for step in load_action(path)["runs"]["steps"]
    }
    for name in ("python-install", "python-version", "deps"):
        assert_that(by_step[name]["env"]).contains_entry(
            {"PYTHON_VERSION": "${{ inputs.python-version }}"},
        )


def pipenv_names(
    overrides: dict[str, str],
    outputs: dict[str, str] | None = None,
) -> list[str]:
    """Name the setup-python steps that run under pipenv, given step outputs."""
    action = load_action(SETUP)
    context = context_for(action, {"package-manager": "pipenv", **overrides})
    context.update(
        {
            "steps.pipenv-cache.outputs.key": "pipenv-v1-key",
            "steps.pipenv-cache.outputs.save": "true",
            "steps.default-branch-push.outputs.default-branch-push": "true",
            "steps.pipenv-restore.outputs.cache-hit": "false",
            **(outputs or {}),
        }
    )
    names = []
    for step in action["runs"]["steps"]:
        if not gha_expr.evaluate(step.get("if", "true"), context):
            prefix = f"steps.{step.get('id')}.outputs."
            context = {k: v for k, v in context.items() if not k.startswith(prefix)}
            continue
        names.append(step.get("id") or step["name"])
    return names


BASE = ["validate", "Install uv", "uv-version", "py", "python-version", "cache"]
PIPENV_KEYED = [*BASE, *PIPENV_STEP_IDS, "deps", "Save Pipenv cache"]


@pytest.mark.parametrize(
    ("outputs", "expected"),
    [
        ({}, [*PIPENV_KEYED, "Prune uv cache"]),
        (
            {"steps.default-branch-push.outputs.default-branch-push": "false"},
            [*BASE, *PIPENV_STEP_IDS, "deps", "Prune uv cache"],
        ),
        (
            {"steps.pipenv-restore.outputs.cache-hit": "true"},
            [*BASE, *PIPENV_STEP_IDS, "deps", "Prune uv cache"],
        ),
        (
            {"steps.pipenv-cache.outputs.save": "false"},
            [*BASE, "pipenv-cache", "pipenv-restore", "deps", "Prune uv cache"],
        ),
        (
            {
                "steps.pipenv-cache.outputs.key": "",
                "steps.pipenv-cache.outputs.save": "",
            },
            [*BASE, "pipenv-cache", "deps", "Prune uv cache"],
        ),
    ],
    ids=["default-branch", "pull-request", "exact-hit", "restore-only", "no-key"],
)
def test_pipenv_cache_saves_only_new_default_branch_entries(
    outputs: dict[str, str],
    expected: list[str],
) -> None:
    """Pull requests, exact hits, restore-only and an empty key never save."""
    assert_that(pipenv_names({}, outputs)).is_equal_to(expected)


def test_pipenv_cache_steps_read_only_the_resolved_key() -> None:
    """Restore and save use the script's runner-owned path and key, nothing else."""
    steps = {
        step.get("id") or step["name"]: step
        for step in load_action(SETUP)["runs"]["steps"]
    }
    resolve = steps["pipenv-cache"]
    assert_that(resolve["env"]).contains_entry(
        {"STEP": "pipenv-cache"},
        {"CACHE": "${{ inputs.cache }}"},
        {"CACHE_MODE": "${{ inputs.cache-mode }}"},
        {"INSTALL_DEPENDENCIES": "${{ inputs.install-dependencies }}"},
        {"PLATFORM": "${{ steps.py.outputs.platform }}"},
    )
    assert_that(resolve["working-directory"]).is_equal_to(
        "${{ inputs.working-directory }}"
    )
    for name in ("pipenv-restore", "Save Pipenv cache"):
        assert_that(steps[name]["with"]["path"]).is_equal_to(
            "${{ steps.pipenv-cache.outputs.path }}"
        )
        assert_that(steps[name]["with"]["key"]).is_equal_to(
            "${{ steps.pipenv-cache.outputs.key }}"
        )
        assert_that(steps[name]["continue-on-error"]).is_equal_to("true")
    assert_that(steps["pipenv-restore"]["with"]["restore-keys"]).is_equal_to(
        "${{ steps.pipenv-cache.outputs.restore-keys }}",
    )
    assert_that(steps["deps"]["id"]).is_equal_to("deps")


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        (
            {"package-manager": "pipenv"},
            {
                "package-manager": "pipenv",
                "package-manager-version": "2025.0.4",
                "run-prefix": "",
                "venv-path": "/venvs/project",
                "cache-hit": "false",
            },
        ),
        (
            {"package-manager": "uv"},
            {
                "package-manager": "uv",
                "package-manager-version": "0.14.0",
                "run-prefix": "uv run --frozen",
                "venv-path": "",
                "cache-hit": "true",
            },
        ),
    ],
    ids=["pipenv", "uv"],
)
def test_package_manager_outputs(
    overrides: dict[str, str], expected: dict[str, str]
) -> None:
    """The four manager outputs and cache-hit describe the selected manager."""
    action = load_action(SETUP)
    context = context_for(action, overrides)
    manager = overrides["package-manager"]
    context["steps.validate.outputs.package-manager"] = manager
    if manager == "pipenv":
        context.update(
            {
                "steps.deps.outputs.package-manager-version": "2025.0.4",
                "steps.deps.outputs.run-prefix": "",
                "steps.deps.outputs.venv-path": "/venvs/project",
            }
        )
    # The runner renders a null output as an empty string.
    rendered = {
        name: gha_expr.render(action["outputs"][name]["value"], context) or ""
        for name in expected
    }
    assert_that(rendered).is_equal_to(expected)


def test_pipenv_cache_hit_is_false_when_the_cache_is_skipped() -> None:
    """Under pipenv cache-hit never reports the uv cache."""
    action = load_action(SETUP)
    context = context_for(action, {"package-manager": "pipenv"})
    rendered = gha_expr.render(action["outputs"]["cache-hit"]["value"], context)
    assert_that(rendered).is_equal_to("false")


def capture() -> dict[str, Any]:
    """Build the golden document from the actions as they are (maintenance aid)."""
    return {
        path.parent.name: {
            "outputs": snapshot(path, {})["outputs"],
            "scenarios": {
                json.dumps(s, sort_keys=True): snapshot(path, s)
                for s in scenarios_for(path)
            },
        }
        for path in (SETUP, PYTEST)
    }
