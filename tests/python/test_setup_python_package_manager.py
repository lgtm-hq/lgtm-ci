# SPDX-License-Identifier: MIT
"""setup-python and run-pytest package managers: uv parity, Pipenv, Poetry (#1982).

The golden file was captured from both actions before the package-manager
inputs existed. Each scenario evaluates every step's ``if:`` the way the
runner does and records the steps that run, verbatim, so any change to the
default uv path (a new input default, a reworded uv-v3 cache key, a dropped
step) fails here. The only additions allowed on the uv path are listed in
``UV_ADDITIONS``: the validation step and the selector and interpreter
variables the Pipenv path needs, which the uv scripts ignore (their own golden
render pins that). The steps that count the tests and judge the run were captured
again when they began to write one record (#2123).
"""

from __future__ import annotations

import itertools
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import action_eval  # pylint: disable=import-error
import gha_expr  # pylint: disable=import-error
import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
SETUP = ROOT / ".github/actions/setup-python/action.yml"
PYTEST = ROOT / ".github/actions/run-pytest/action.yml"
GOLDEN = ROOT / "tests/fixtures/python-pm/uv-actions-golden.json"
SCRIPT = ROOT / "scripts/ci/actions/setup-python.sh"
SELECTOR = "${{ inputs.package-manager }}"
# The uv cache and prune steps run only when validation chose uv.
UV_GUARD = "steps.validate.outputs.package-manager == 'uv'"
PLATFORM_GUARD = "steps.py.outputs.platform != ''"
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
# work adds to it, and the names it sets so that no variable of the caller's job
# reaches it (#2207). Anything else that differs from the golden file fails.
UV_ADDITIONS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "uv-version": (frozenset({"LGTM_CI_PYTHON_PACKAGE_MANAGER"}), frozenset()),
    "python-install": (
        frozenset({"LGTM_CI_PYTHON_PACKAGE_MANAGER", "LGTM_CI_OS_RELEASE_FILE"}),
        frozenset(),
    ),
    "prune": (frozenset({"LGTM_CI_PYTHON_PACKAGE_MANAGER"}), frozenset()),
    "python-version": (
        frozenset({"PYTHON_PACKAGE_MANAGER", "PYTHON_VERSION"}),
        frozenset(),
    ),
    "deps": (
        frozenset({"PYTHON_PACKAGE_MANAGER", "PYTHON_VERSION"}),
        frozenset({"id"}),
    ),
    "setup": (
        frozenset({"PYTHON_PACKAGE_MANAGER", "LGTM_CI_WORKING_DIRECTORY"}),
        frozenset(),
    ),
    "run": (
        frozenset(
            {
                "PYTHON_PACKAGE_MANAGER",
                "LGTM_CI_COVERAGE_SOURCE",
                "LGTM_CI_WORKING_DIRECTORY",
            }
        ),
        frozenset(),
    ),
}
# run-pytest's deps step read a hard-coded empty EXTRAS when the golden file
# was captured and reads its install-extras input now (#2004). The value is
# rendered with the scenario's inputs before the comparison, so the golden
# file still pins what the step receives by default: the empty string.
PYTEST_RENDERED: dict[str, frozenset[str]] = {"deps": frozenset({"EXTRAS"})}
EXTRAS_INPUT = "${{ inputs.install-extras }}"
PIPENV_STEP_IDS = ("pm-cache", "pm-restore", "default-branch-push")


def load_action(path: Path) -> dict[str, Any]:
    """Read an action as strings only, as the runner sees its scalars."""
    action: dict[str, Any] = action_eval.load_action(path)
    return action


def context_for(
    action: dict[str, Any],
    overrides: dict[str, str],
) -> dict[str, gha_expr.Value]:
    """Bind inputs and step outputs, with the selector validation writes back."""
    given = dict(overrides)
    platform = given.pop("platform", PLATFORMS[0])
    context: dict[str, gha_expr.Value] = action_eval.bind_inputs(
        action, given, STEP_OUTPUTS
    )
    # The validate step writes the selector back, an empty one as uv.
    selector = context["inputs.package-manager"] or "uv"
    context["steps.validate.outputs.package-manager"] = selector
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
    context = context_for(load_action(path), overrides)
    view = []
    for step in steps[1:]:
        name = step.get("env", {}).get("STEP", "")
        env_keys, step_keys = UV_ADDITIONS.get(name, (frozenset(), frozenset()))
        rendered = PYTEST_RENDERED.get(name, frozenset()) if path == PYTEST else ()
        trimmed = {k: v for k, v in step.items() if k not in step_keys}
        if "env" in trimmed:
            trimmed["env"] = {
                k: (gha_expr.render(v, context) or "") if k in rendered else v
                for k, v in trimmed["env"].items()
                if k not in env_keys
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
    needs = {"validate", "python-version", "pm-cache", "deps", "setup", "run"}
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
    manager: str = "pipenv",
) -> list[str]:
    """Name the setup-python steps that run under MANAGER, given step outputs."""
    action = load_action(SETUP)
    context = context_for(action, {"package-manager": manager, **overrides})
    context.update(
        {
            "steps.pm-cache.outputs.key": "pipenv-v1-key",
            "steps.pm-cache.outputs.save": "true",
            "steps.default-branch-push.outputs.default-branch-push": "true",
            "steps.pm-restore.outputs.cache-hit": "false",
            **(outputs or {}),
        }
    )
    return [
        step.get("id") or step["name"]
        for step, _ in action_eval.running_steps(action, context)
    ]


# No uv cache or prune step under pipenv.
BASE = ["validate", "Install uv", "uv-version", "py", "python-version"]
PIPENV_KEYED = [*BASE, *PIPENV_STEP_IDS, "deps", "Save Pipenv or Poetry cache"]


@pytest.mark.parametrize(
    ("outputs", "expected"),
    [
        ({}, PIPENV_KEYED),
        (
            {"steps.default-branch-push.outputs.default-branch-push": "false"},
            [*BASE, *PIPENV_STEP_IDS, "deps"],
        ),
        (
            {"steps.pm-restore.outputs.cache-hit": "true"},
            [*BASE, *PIPENV_STEP_IDS, "deps"],
        ),
        (
            {"steps.pm-cache.outputs.save": "false"},
            [*BASE, "pm-cache", "pm-restore", "deps"],
        ),
        (
            {
                "steps.pm-cache.outputs.key": "",
                "steps.pm-cache.outputs.save": "",
            },
            [*BASE, "pm-cache", "deps"],
        ),
    ],
    ids=["default-branch", "pull-request", "exact-hit", "restore-only", "no-key"],
)
@pytest.mark.parametrize("manager", ["pipenv", "poetry"])
def test_pipenv_cache_saves_only_new_default_branch_entries(
    outputs: dict[str, str],
    expected: list[str],
    manager: str,
) -> None:
    """Pull requests, exact hits, restore-only and an empty key never save."""
    assert_that(pipenv_names({}, outputs, manager)).is_equal_to(expected)


def test_pipenv_cache_steps_read_only_the_resolved_key() -> None:
    """Restore and save use the script's runner-owned path and key, nothing else."""
    steps = {
        step.get("id") or step["name"]: step
        for step in load_action(SETUP)["runs"]["steps"]
    }
    resolve = steps["pm-cache"]
    assert_that(resolve["env"]).contains_entry(
        {"STEP": "pm-cache"},
        {"CACHE": "${{ inputs.cache }}"},
        {"CACHE_MODE": "${{ inputs.cache-mode }}"},
        {"INSTALL_DEPENDENCIES": "${{ inputs.install-dependencies }}"},
        {"PLATFORM": "${{ steps.py.outputs.platform }}"},
    )
    assert_that(resolve["working-directory"]).is_equal_to(
        "${{ inputs.working-directory }}"
    )
    for name in ("pm-restore", "Save Pipenv or Poetry cache"):
        assert_that(steps[name]["with"]["path"]).is_equal_to(
            "${{ steps.pm-cache.outputs.path }}"
        )
        assert_that(steps[name]["with"]["key"]).is_equal_to(
            "${{ steps.pm-cache.outputs.key }}"
        )
        assert_that(steps[name]["continue-on-error"]).is_equal_to("true")
    assert_that(steps["pm-restore"]["with"]["restore-keys"]).is_equal_to(
        "${{ steps.pm-cache.outputs.restore-keys }}",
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
        (
            {"package-manager": "poetry"},
            {
                "package-manager": "poetry",
                "package-manager-version": "2025.0.4",
                "run-prefix": "",
                "venv-path": "/venvs/project",
                "cache-hit": "false",
            },
        ),
    ],
    ids=["pipenv", "uv", "poetry"],
)
def test_package_manager_outputs(
    overrides: dict[str, str], expected: dict[str, str]
) -> None:
    """The four manager outputs and cache-hit describe the selected manager."""
    action = load_action(SETUP)
    context = context_for(action, overrides)
    manager = overrides["package-manager"]
    context["steps.validate.outputs.package-manager"] = manager
    if manager != "uv":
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


@pytest.mark.parametrize("manager", ["pipenv", "poetry"])
def test_pipenv_cache_hit_is_false_when_the_cache_is_skipped(manager: str) -> None:
    """Under pipenv or poetry cache-hit never reports the uv cache."""
    action = load_action(SETUP)
    context = context_for(action, {"package-manager": manager})
    rendered = gha_expr.render(action["outputs"]["cache-hit"]["value"], context)
    assert_that(rendered).is_equal_to("false")


def uv_cache_steps(action: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the steps that restore, save or prune the uv cache."""
    return [
        step
        for step in action["runs"]["steps"]
        if step.get("id") == "cache" or step.get("env", {}).get("STEP") == "prune"
    ]


@pytest.mark.parametrize("path", [SETUP, PYTEST], ids=lambda p: p.parent.name)
def test_uv_cache_and_prune_are_gated_on_the_uv_selector(path: Path) -> None:
    """Both uv cache steps run only when validation chose uv, on a known platform."""
    steps = uv_cache_steps(load_action(path))
    assert_that(steps).is_length(2)
    guard = f"{UV_GUARD} && {PLATFORM_GUARD}"
    for step in steps:
        condition = step["if"]
        if condition != guard:
            assert_that(condition).ends_with(f" && {guard}")
            assert_that(condition).does_not_contain("||")


def pipenv_cache_outputs(
    project: Path,
    runner_temp: Path,
    env: dict[str, str],
) -> dict[str, str]:
    """Run the real pm-cache step and return the outputs it writes."""
    output = runner_temp / "output"
    output.write_text("", encoding="utf-8")
    run_env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"PIP_CACHE_DIR", "PIPENV_CACHE_DIR", "LGTM_CI_PYTHON_PM_HOME"}
    }
    run_env.update(
        {
            "STEP": "pm-cache",
            "PYTHON_PACKAGE_MANAGER": "pipenv",
            "PLATFORM": PLATFORMS[0],
            "RESOLVED_PYTHON_VERSION": STEP_OUTPUTS[
                "steps.python-version.outputs.version"
            ],
            "RUNNER_TEMP": str(runner_temp),
            "GITHUB_OUTPUT": str(output),
            "GITHUB_ENV": str(runner_temp / "env"),
            **env,
        }
    )
    subprocess.run(
        ["bash", str(SCRIPT)], cwd=project, env=run_env, check=True, capture_output=True
    )
    lines = output.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines)


LAYOUTS = {
    "pipfile-only": ("Pipfile", "Pipfile.lock"),
    "dual-lock": ("Pipfile", "Pipfile.lock", "pyproject.toml", "uv.lock"),
}


# run-pytest has no cache-mode input; it always reads and writes.
@pytest.mark.parametrize(
    ("path", "cache_mode"),
    [
        *((SETUP, mode) for mode in ("read-write", "restore-only", "off")),
        (PYTEST, "read-write"),
    ],
    ids=lambda v: v.parent.name if isinstance(v, Path) else v,
)
@pytest.mark.parametrize("layout", sorted(LAYOUTS))
def test_pipenv_never_runs_the_uv_cache_or_prune(
    tmp_path: Path,
    path: Path,
    layout: str,
    cache_mode: str,
) -> None:
    """Pipfile-only and dual-lock Pipenv jobs neither claim nor prune the uv cache."""
    project, runner_temp = tmp_path / "project", tmp_path / "runner-temp"
    project.mkdir()
    runner_temp.mkdir()
    for name in LAYOUTS[layout]:
        (project / name).write_text(f"{name}\n", encoding="utf-8")
    action = load_action(path)
    overrides = {"package-manager": "pipenv"}
    if path == SETUP:
        overrides["cache-mode"] = cache_mode
    context = context_for(action, overrides)
    step_env = next(
        step["env"] for step in action["runs"]["steps"] if step.get("id") == "pm-cache"
    )
    env = {
        name: gha_expr.render(step_env[name], context) or ""
        for name in ("CACHE", "CACHE_MODE", "INSTALL_DEPENDENCIES")
    }
    outputs = pipenv_cache_outputs(project, runner_temp, env)
    if cache_mode == "off":
        assert_that(outputs).is_empty()
    else:
        assert_that(outputs["key"]).starts_with("pipenv-v1-")
    context.update({f"steps.pm-cache.outputs.{k}": v for k, v in outputs.items()})
    ran = [step for step, _ in action_eval.running_steps(action, context)]
    assert_that([s for s in ran if s in uv_cache_steps(action)]).is_empty()
    uses = [s.get("uses", "").split("@", 1)[0] for s in ran]
    assert_that(uses).does_not_contain("actions/cache")
    assert_that(any(s.get("id") == "pm-restore" for s in ran)).is_equal_to(
        cache_mode != "off"
    )


@pytest.mark.parametrize("path", [SETUP, PYTEST], ids=lambda p: p.parent.name)
def test_extras_reach_every_step_that_reads_them(path: Path) -> None:
    """validate, pm-cache and deps read install-extras, never a fixed value (#2004)."""
    action = load_action(path)
    assert_that(action["inputs"]["install-extras"]["default"]).is_equal_to("")
    seen = {
        step["env"]["STEP"]: step["env"]["EXTRAS"]
        for step in action["runs"]["steps"]
        if "EXTRAS" in step.get("env", {})
    }
    assert_that(seen).is_equal_to(
        dict.fromkeys(("validate", "pm-cache", "deps"), EXTRAS_INPUT)
    )


@pytest.mark.parametrize("path", [SETUP, PYTEST], ids=lambda p: p.parent.name)
def test_poetry_cache_key_follows_the_extras_input(tmp_path: Path, path: Path) -> None:
    """The key the action resolves changes with install-extras, not without it."""
    project = tmp_path / "project"
    project.mkdir()
    for name in ("pyproject.toml", "poetry.lock"):
        (project / name).write_text(f"{name}\n", encoding="utf-8")
    action = load_action(path)
    step_env = next(
        step["env"] for step in action["runs"]["steps"] if step.get("id") == "pm-cache"
    )
    names = (
        "EXTRAS",
        "PYTHON_PACKAGE_MANAGER",
        "CACHE",
        "CACHE_MODE",
        "INSTALL_DEPENDENCIES",
    )
    keys: dict[str, str] = {}
    for extras in ("", "ordering", "ordering,other"):
        context = context_for(
            action, {"package-manager": "poetry", "install-extras": extras}
        )
        runner_temp = tmp_path / f"runner-temp-{len(keys)}"
        runner_temp.mkdir()
        env = {name: gha_expr.render(step_env[name], context) or "" for name in names}
        assert_that(env["EXTRAS"]).is_equal_to(extras)
        keys[extras] = pipenv_cache_outputs(project, runner_temp, env)["key"]
    sha = "[0-9a-f]{64}"
    assert_that(keys[""]).matches(rf"^poetry-v1-.+-3\.12\.9-{sha}$")
    assert_that(keys["ordering"]).matches(
        rf"^poetry-v1-.+-3\.12\.9_extras-{sha}-{sha}$"
    )
    assert_that(set(keys.values())).is_length(3)


@pytest.mark.parametrize("path", [SETUP, PYTEST], ids=lambda p: p.parent.name)
def test_uv_still_runs_its_cache_and_prune(path: Path) -> None:
    """With uv, explicit or by default, both uv cache steps still run."""
    action = load_action(path)
    for manager in ("uv", ""):
        context = context_for(action, {"package-manager": manager})
        ran = [step for step, _ in action_eval.running_steps(action, context)]
        assert_that([s for s in uv_cache_steps(action) if s in ran]).is_length(2)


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
