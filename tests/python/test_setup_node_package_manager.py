# SPDX-License-Identifier: MIT
"""setup-node package-manager contract: Bun golden parity, npm and pnpm (#1835, #1982).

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

import action_eval  # pylint: disable=import-error
import gha_expr  # pylint: disable=import-error
import pytest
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
    action: dict[str, Any] = action_eval.load_action(ACTION)
    return action


def context_for(
    action: dict[str, Any],
    overrides: dict[str, str],
) -> dict[str, gha_expr.Value]:
    """Bind every input to its default unless overridden, plus step outputs."""
    context: dict[str, gha_expr.Value] = action_eval.bind_inputs(
        action, overrides, STEP_OUTPUTS
    )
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


MANAGERS = ("npm", "pnpm")
INSTALL = "Install dependencies with npm or pnpm"
RESTORE = "Restore dependency cache"
SAVE = "Save dependency cache"
PRUNE = "Prune pnpm store"
CHECK = "Check dependency cache directory"
RECHECK = "Check restored dependency cache"
VERIFY = "Verify pnpm version"
BRANCH = "Check for a default-branch push"
RESOLVE_KEY = "Resolve dependency cache key"
SETUP = {
    "npm": ["Setup Node.js for npm or pnpm", "Get Node.js version"],
    "pnpm": [
        "Setup Node.js for npm or pnpm",
        "Get Node.js version",
        "Setup pnpm",
        VERIFY,
    ],
}


def pm_steps(
    manager: str,
    overrides: dict[str, str],
    outputs: dict[str, str] | None = None,
) -> list[str]:
    """Name the steps that run for an npm or pnpm call, with rendered restore keys."""
    action = load_action()
    context = context_for(action, {"package-manager": manager, **overrides})
    context.update(
        {
            "steps.pm-cache.outputs.key": f"{manager}-v1-key",
            "steps.pm-cache.outputs.prefix": f"{manager}-v1-",
            "steps.default-branch-push.outputs.default-branch-push": "true",
            **(outputs or {}),
        }
    )
    names = []
    for step, seen in action_eval.running_steps(action, context):
        names.append(step["name"])
        if step["name"] == RESTORE:
            restore_keys = gha_expr.render(step["with"]["restore-keys"], seen)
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
            "WORKING_DIRECTORY": "${{ inputs.working-directory }}",
        }
    )


@pytest.mark.parametrize("manager", MANAGERS)
def test_npm_and_pnpm_skip_bun_and_the_implicit_cache(manager: str) -> None:
    """npm and pnpm never install Bun and turn off actions/setup-node's cache."""
    action = load_action()
    context = context_for(action, {"package-manager": manager})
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
    if manager == "npm":
        assert_that(uses).does_not_contain("pnpm/action-setup")
    else:
        assert_that(uses).contains("pnpm/action-setup")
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
    assert_that(install["env"]).contains_entry(
        {"PACKAGE_MANAGER": "${{ inputs.package-manager }}"},
    )
    assert_that(install).does_not_contain_key("working-directory")


def test_pnpm_comes_from_the_pinned_action_and_packagemanager() -> None:
    """pnpm/action-setup is SHA-pinned, reads packageManager and caches nothing."""
    steps = load_action()["runs"]["steps"]
    (setup,) = [step for step in steps if step["name"] == "Setup pnpm"]
    assert_that(setup["uses"]).matches(r"^pnpm/action-setup@[0-9a-f]{40}$")
    assert_that(setup["with"]).is_equal_to(
        {
            "cache": "false",
            "package_json_file": (
                "${{ format('{0}/package.json', inputs.working-directory) }}"
            ),
        },
    )


def _keyed(manager: str) -> list[str]:
    return [VALIDATE_NAME, *SETUP[manager], RESOLVE_KEY, RESTORE]


VALIDATE_NAME = "Validate package-manager inputs"


@pytest.mark.parametrize("manager", MANAGERS)
@pytest.mark.parametrize(
    ("overrides", "tail"),
    [
        (
            {},
            ["restore-keys={prefix}", RECHECK, BRANCH, INSTALL, "{prune}", CHECK, SAVE],
        ),
        ({"cache-mode": "restore-only"}, ["restore-keys=", RECHECK, INSTALL]),
        ({"install-dependencies": "false"}, ["restore-keys={prefix}", RECHECK, BRANCH]),
    ],
    ids=json.dumps,
)
def test_pm_cache_mode(
    manager: str, overrides: dict[str, str], tail: list[str]
) -> None:
    """read-write saves (pnpm prunes first), restore-only reads one exact key."""
    expected = _keyed(manager) + [
        item.format(prefix=f"{manager}-v1-", prune=PRUNE)
        for item in tail
        if item != "{prune}" or manager == "pnpm"
    ]
    assert_that(pm_steps(manager, overrides)).is_equal_to(expected)


@pytest.mark.parametrize("manager", MANAGERS)
@pytest.mark.parametrize("overrides", [{"cache-mode": "off"}, {"cache": "false"}])
def test_pm_cache_off_skips_every_cache_step(
    manager: str,
    overrides: dict[str, str],
) -> None:
    """cache-mode off and cache false run only setup and the install."""
    expected = [VALIDATE_NAME, *SETUP[manager], INSTALL]
    assert_that(pm_steps(manager, overrides)).is_equal_to(expected)


@pytest.mark.parametrize("manager", MANAGERS)
@pytest.mark.parametrize(
    ("outputs", "keyed"),
    [
        ({"steps.default-branch-push.outputs.default-branch-push": "false"}, True),
        ({"steps.pm-restore.outputs.cache-hit": "true"}, True),
        ({"steps.pm-cache.outputs.key": ""}, False),
    ],
    ids=["pull-request", "exact-hit", "no-lockfile"],
)
def test_pm_cache_saves_only_new_default_branch_entries(
    manager: str,
    outputs: dict[str, str],
    keyed: bool,
) -> None:
    """Pull requests, exact hits and an empty lockfile hash never prune or save."""
    if keyed:
        expected = [
            *_keyed(manager),
            f"restore-keys={manager}-v1-",
            RECHECK,
            BRANCH,
            INSTALL,
        ]
    else:
        expected = [VALIDATE_NAME, *SETUP[manager], RESOLVE_KEY, INSTALL]
    assert_that(pm_steps(manager, {}, outputs)).is_equal_to(expected)


@pytest.mark.parametrize(
    ("manager", "present", "expected"),
    [
        ("npm", {"package-lock.json"}, "hash:package-lock.json"),
        ("npm", {"npm-shrinkwrap.json", "pnpm-lock.yaml"}, "hash:npm-shrinkwrap.json"),
        ("npm", {"pnpm-lock.yaml"}, ""),
        ("pnpm", {"pnpm-lock.yaml", "package-lock.json"}, "hash:pnpm-lock.yaml"),
        ("pnpm", {"package-lock.json", "npm-shrinkwrap.json", "bun.lock"}, ""),
        ("bun", {"package-lock.json", "pnpm-lock.yaml"}, ""),
    ],
)
def test_pm_cache_key_hashes_only_the_selected_lockfiles(
    manager: str,
    present: set[str],
    expected: str,
) -> None:
    """The key tracks only the selected manager's lockfiles; none means no key."""
    action = load_action()
    (resolve,) = [
        step for step in action["runs"]["steps"] if step.get("id") == "pm-cache"
    ]
    template = action_eval.stub_hash_files(
        resolve["env"]["CACHE_DEPENDENCY_HASH"], present
    )
    context = context_for(action, {"package-manager": manager})
    value = gha_expr.render(template, context)
    assert_that(value).is_equal_to(expected)
    assert_that(resolve["env"]).contains_entry(
        {"STEP": "${{ inputs.package-manager }}-cache"},
        {"OMIT_DEV": "${{ inputs.omit-dev }}"},
        {"IGNORE_SCRIPTS": "${{ inputs.ignore-scripts }}"},
        {"PNPM_VERSION": "${{ steps.pnpm-version.outputs.version }}"},
    )


def test_pm_install_prune_and_save_use_the_cached_directory() -> None:
    """The install pins the manager to the restored path; no .npmrc picks it."""
    steps = load_action()["runs"]["steps"]
    (resolve,) = [step for step in steps if step.get("id") == "pm-cache"]
    assert_that(resolve).does_not_contain_key("working-directory")
    path = "${{ steps.pm-cache.outputs.path }}"
    (install,) = [step for step in steps if step["name"] == INSTALL]
    assert_that(install["env"]).contains_entry(
        {"NPM_CACHE_DIR": path},
        {"PNPM_STORE_DIR": path},
    )
    (prune,) = [step for step in steps if step["name"] == PRUNE]
    assert_that(prune["env"]).is_equal_to(
        {"STEP": "pnpm-prune", "PNPM_STORE_DIR": path}
    )
    for name in (RESTORE, SAVE):
        (step,) = [step for step in steps if step["name"] == name]
        assert_that(step["with"]["path"]).is_equal_to(path)


def test_pnpm_version_is_verified_and_the_save_rechecks_the_cache() -> None:
    """pnpm setup is verified; the directory is rechecked just before the save."""
    steps = load_action()["runs"]["steps"]
    names = [step["name"] for step in steps]
    assert_that(names.index(VERIFY)).is_equal_to(names.index("Setup pnpm") + 1)
    (verify,) = [step for step in steps if step["name"] == VERIFY]
    assert_that(verify["env"]).is_equal_to(
        {
            "STEP": "pnpm-version",
            "WORKING_DIRECTORY": "${{ inputs.working-directory }}",
        }
    )
    assert_that(verify["if"]).is_equal_to("inputs.package-manager == 'pnpm'")
    # The key step reads the verified version from this step's output.
    assert_that(verify["id"]).is_equal_to("pnpm-version")
    assert_that(names.index(VERIFY)).is_less_than(names.index(RESOLVE_KEY))
    # Right after the restore, before any install, the restored tree is checked.
    assert_that(names.index(RECHECK)).is_equal_to(names.index(RESTORE) + 1)
    (recheck,) = [step for step in steps if step["name"] == RECHECK]
    assert_that(recheck["env"]).is_equal_to(
        {"STEP": "cache-check", "CACHE_DIR": "${{ steps.pm-cache.outputs.path }}"}
    )
    assert_that(recheck["if"]).is_equal_to("steps.pm-cache.outputs.key != ''")
    assert_that(recheck).does_not_contain_key("continue-on-error")
    assert_that(names.index(CHECK)).is_equal_to(names.index(SAVE) - 1)
    (check,) = [step for step in steps if step["name"] == CHECK]
    (save,) = [step for step in steps if step["name"] == SAVE]
    assert_that(check["env"]).is_equal_to(
        {"STEP": "cache-check", "CACHE_DIR": "${{ steps.pm-cache.outputs.path }}"}
    )
    assert_that(check["if"]).is_equal_to(save["if"])
    for step in (verify, check):
        assert_that(step).does_not_contain_key("continue-on-error")
