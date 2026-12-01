# SPDX-License-Identifier: MIT
"""Contract tests for cache-mode (#1778) and the Bun version inputs (#1779).

The Node test facade ``reusable-test-node.yml`` and the variants generated
from it (``reusable-test-node-run.yml``, ``reusable-test-node-custom.yml``)
take ``cache-mode`` (read-write, restore-only, off), ``bun-version`` and
``bun-version-file``. These tests evaluate the real ``if:`` and ``with:``
expressions of each file (``gha_expr``) for every mode and package manager:

- ``off``: no cache step runs, setup-node's npm cache and setup-bun's
  executable cache are off;
- ``restore-only``: every cache step that runs is ``actions/cache/restore``
  without restore-keys (exact key, never saves), and setup-node's and
  setup-bun's own caches (which save in their post steps) are off;
- ``read-write`` (the default): the steps that run, and the inputs the setup
  actions get, are those before #1778/#1779 (golden lists below), where an
  input added since only states the action's own default;
- validation runs in ``prepare``, which every test job needs, and the test
  job's setup-bun gets prepare's resolved version, never a range or a file.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Any

import gha_expr
import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
FACADES = (
    "reusable-test-node.yml",
    "reusable-test-node-run.yml",
    "reusable-test-node-custom.yml",
)
MODES = ("read-write", "restore-only", "off")
MANAGERS = ("npm", "bun", "pnpm")
SETUP_NODE = "actions/setup-node@"
SETUP_BUN = "oven-sh/setup-bun@"
SETUP_PNPM = "pnpm/action-setup@"
CACHE = "actions/cache@"
CACHE_RESTORE = "actions/cache/restore@"
CACHE_ACTIONS = ("actions/cache@", "actions/cache/restore@", "actions/cache/save@")
FIRST, LAST = "Setup Node.js", "Install dependencies"
# The steps from Setup Node.js to Install dependencies that ran before
# #1778/#1779, per package manager (origin/main at 0c7211cb).
GOLDEN_STEPS = {
    "npm": ["Setup Node.js", "Install dependencies"],
    "bun": [
        "Setup Node.js",
        "Setup Bun",
        "Get bun cache directory",
        "Cache bun dependencies",
        "Install dependencies",
    ],
    "pnpm": ["Setup Node.js", "Setup pnpm", "Install dependencies"],
}
# The defaults of the inputs #1778 adds to the setup actions, from their
# action.yml at the pinned commits (setup-node 949feb24, setup-bun 0c5077e5).
ACTION_DEFAULTS = {"package-manager-cache": "true", "no-cache": "false"}
RENDERED = ("package-manager-cache", "no-cache", "bun-version")
EXACT = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


@cache
def _workflow(name: str) -> dict[str, Any]:
    document: dict[Any, Any] = yaml.safe_load(
        (WORKFLOWS / name).read_text(encoding="utf-8"),
    )
    if True in document:  # an unquoted `on:` key
        document["on"] = document.pop(True)
    return document


def _test_job(name: str) -> dict[str, Any]:
    """The matrix test job: the one that sets up Node.js."""
    jobs: list[dict[str, Any]] = [
        job
        for job in _workflow(name)["jobs"].values()
        if _by_uses(job.get("steps") or [], SETUP_NODE)
    ]
    assert_that(jobs).described_as(name).is_length(1)
    return jobs[0]


def _region(name: str) -> list[dict[str, Any]]:
    """The test job's steps from Setup Node.js to Install dependencies."""
    steps: list[dict[str, Any]] = _test_job(name)["steps"]
    names = [step.get("name") for step in steps]
    return steps[names.index(FIRST) : names.index(LAST) + 1]


def _context(name: str, **inputs: Any) -> dict[str, Any]:
    declared = _workflow(name)["on"]["workflow_call"]["inputs"]
    context = {f"inputs.{k}": spec.get("default") for k, spec in declared.items()}
    context.update({f"inputs.{k}": v for k, v in inputs.items()})
    context["needs.prepare.outputs.bun-version"] = "1.3.5"
    return context


def _runs(step: dict[str, Any], context: dict[str, Any]) -> bool:
    return "if" not in step or gha_expr.evaluate(str(step["if"]), context)


def _with(step: dict[str, Any], context: dict[str, Any]) -> dict[str, str]:
    """The step's with: values #1778/#1779 set, as the action receives them."""
    rendered = {}
    for key, value in (step.get("with") or {}).items():
        if key not in RENDERED:
            continue  # unchanged values (gha_expr has no format())
        result = gha_expr.render(str(value), context)
        rendered[key] = str(result).lower() if isinstance(result, bool) else result
    return rendered


def _running(name: str, context: dict[str, Any]) -> list[dict[str, Any]]:
    return [step for step in _region(name) if _runs(step, context)]


def _by_uses(steps: list[dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
    return [s for s in steps if str(s.get("uses", "")).startswith(prefix)]


# --- inputs ---------------------------------------------------------------------


@pytest.mark.parametrize("name", FACADES)
def test_every_facade_declares_the_inputs(name: str) -> None:
    """Additive string inputs; the defaults keep today's behaviour."""
    declared = _workflow(name)["on"]["workflow_call"]["inputs"]
    for key, default in (
        ("cache-mode", "read-write"),
        ("bun-version", ""),
        ("bun-version-file", ""),
    ):
        assert_that(declared[key]).described_as(key).is_equal_to(
            {
                "description": declared[key]["description"],
                "required": False,
                "type": "string",
                "default": default,
            },
        )


# --- cache-mode ------------------------------------------------------------------


@pytest.mark.parametrize("name", FACADES)
@pytest.mark.parametrize("manager", MANAGERS)
@pytest.mark.parametrize("npm_key", ["", "node-cache-Linux-x64-npm-abc"])
def test_off_runs_no_cache_step(name: str, manager: str, npm_key: str) -> None:
    """off: no restore and no save, by any step or setup action."""
    context = _context(name, **{"cache-mode": "off", "package-manager": manager})
    context["steps.npm-cache.outputs.key"] = npm_key
    running = _running(name, context)
    for prefix in CACHE_ACTIONS:
        assert_that(_by_uses(running, prefix)).described_as(prefix).is_empty()
    ids = [step.get("id") for step in running]
    assert_that(ids).does_not_contain("bun-cache", "npm-cache")
    _assert_setup_caches_off(running, context)


@pytest.mark.parametrize("name", FACADES)
@pytest.mark.parametrize("manager", MANAGERS)
@pytest.mark.parametrize("npm_key", ["", "node-cache-Linux-x64-npm-abc"])
def test_restore_only_restores_exactly_and_never_saves(
    name: str,
    manager: str,
    npm_key: str,
) -> None:
    """restore-only: only actions/cache/restore, exact key, no fallback."""
    context = _context(
        name,
        **{"cache-mode": "restore-only", "package-manager": manager},
    )
    context["steps.npm-cache.outputs.key"] = npm_key
    running = _running(name, context)
    assert_that(_by_uses(running, CACHE)).is_empty()
    assert_that(_by_uses(running, "actions/cache/save@")).is_empty()
    restores = _by_uses(running, CACHE_RESTORE)
    for step in restores:
        assert_that(step["with"]).described_as(step["name"]).does_not_contain_key(
            "restore-keys",
        )
    expected = (["Restore npm cache"] if npm_key else []) + (
        ["Restore bun dependencies"] if manager == "bun" else []
    )
    assert_that([s["name"] for s in restores]).is_equal_to(expected)
    _assert_setup_caches_off(running, context)


def _assert_setup_caches_off(
    running: list[dict[str, Any]],
    context: dict[str, Any],
) -> None:
    """setup-node and setup-bun save in their post steps: both off."""
    for step in _by_uses(running, SETUP_NODE):
        assert_that(_with(step, context)["package-manager-cache"]).is_equal_to("false")
    for step in _by_uses(running, SETUP_BUN):
        assert_that(_with(step, context)["no-cache"]).is_equal_to("true")
    for step in _by_uses(running, SETUP_PNPM):
        # pnpm/action-setup caches only with its cache input (default false).
        assert_that(step.get("with") or {}).does_not_contain_key("cache")


@pytest.mark.parametrize("name", FACADES)
def test_restore_steps_read_the_planned_entries(name: str) -> None:
    """The restore-only steps restore the key the read-write side saves."""
    steps = {step.get("name"): step for step in _region(name)}
    bun_restore = steps["Restore bun dependencies"]["with"]
    bun_cache = steps["Cache bun dependencies"]["with"]
    for key in ("path", "key"):
        assert_that(bun_restore[key]).is_equal_to(bun_cache[key])
        assert_that(bun_cache[key]).is_equal_to(
            f"${{{{ steps.bun-cache.outputs.{key} }}}}",
        )
    assert_that(bun_cache["restore-keys"]).is_equal_to(
        "${{ steps.bun-cache.outputs.restore-keys }}",
    )
    assert_that(steps["Restore npm cache"]["with"]).is_equal_to(
        {
            "path": "${{ steps.npm-cache.outputs.path }}",
            "key": "${{ steps.npm-cache.outputs.key }}",
        },
    )
    assert_that(steps["Resolve setup-node npm cache"]["run"]).is_equal_to(
        "python3 -I .lgtm-ci-tooling/scripts/ci/lib/node/setup_node_npm_cache.py",
    )
    plan = steps["Get bun cache directory"]
    assert_that(plan["env"]).is_equal_to(
        {
            "STEP": "bun-cache-plan",
            "NODE_VERSION": "${{ matrix.node-version }}",
            "WORKING_DIRECTORY": "${{ inputs.working-directory }}",
            "LOCK_HASH": "${{ hashFiles('**/bun.lock', '**/bun.lockb') }}",
        },
    )


# --- defaults: the pre-#1778/#1779 behaviour ------------------------------------


@pytest.mark.parametrize("name", FACADES)
@pytest.mark.parametrize("manager", MANAGERS)
def test_default_runs_the_steps_of_before(name: str, manager: str) -> None:
    """read-write runs exactly the steps it ran before, with the same inputs."""
    context = _context(name, **{"package-manager": manager})
    running = _running(name, context)
    assert_that([s["name"] for s in running]).is_equal_to(GOLDEN_STEPS[manager])
    for step in running:
        rendered = _with(step, context)
        for key, default in ACTION_DEFAULTS.items():
            if key in rendered:
                assert_that(rendered[key]).described_as(key).is_equal_to(default)
    for step in _by_uses(running, CACHE):
        assert_that(set(step["with"])).is_equal_to({"path", "key", "restore-keys"})
    # Before: node-version only, and the literal bun-version only.
    (node,) = _by_uses(running, SETUP_NODE)
    assert_that(node["with"]).is_equal_to(
        {
            "node-version": "${{ matrix.node-version }}",
            "package-manager-cache": "${{ inputs.cache-mode == 'read-write' }}",
        },
    )
    for step in _by_uses(running, SETUP_BUN):
        assert_that(set(step["with"])).is_equal_to({"bun-version", "no-cache"})


@pytest.mark.parametrize("name", FACADES)
def test_explicit_read_write_equals_the_default(name: str) -> None:
    """Passing read-write is the same as passing nothing."""
    for manager in MANAGERS:
        default = _context(name, **{"package-manager": manager})
        explicit = _context(
            name,
            **{"package-manager": manager, "cache-mode": "read-write"},
        )
        steps = _running(name, default)
        assert_that(_running(name, explicit)).is_equal_to(steps)
        for step in steps:
            assert_that(_with(step, explicit)).is_equal_to(_with(step, default))


# --- Bun version -------------------------------------------------------------------


@pytest.mark.parametrize("name", FACADES)
def test_setup_bun_gets_the_resolved_version(name: str) -> None:
    """setup-bun installs prepare's version; never a file, a range or latest."""
    (setup,) = _by_uses(_region(name), SETUP_BUN)
    assert_that(setup["with"]).does_not_contain_key("bun-version-file")
    context = _context(name, **{"package-manager": "bun"})
    assert_that(_with(setup, context)["bun-version"]).is_equal_to("1.3.5")
    context["needs.prepare.outputs.bun-version"] = ""
    # No resolved version would mean "latest" to setup-bun: never that.
    assert_that(_with(setup, context)["bun-version"]).is_equal_to("unresolved-version")


@pytest.mark.parametrize("name", FACADES)
def test_prepare_validates_and_resolves_before_any_test_job(name: str) -> None:
    """Both checks run unconditionally in prepare, after the checkouts."""
    prepare = _workflow(name)["jobs"]["prepare"]
    steps = prepare["steps"]
    names = [step.get("name") for step in steps]
    validate = steps[names.index("Validate cache-mode")]
    resolve = steps[names.index("Resolve Bun version")]
    for step in (validate, resolve):
        assert_that(step).does_not_contain_key("if")
        assert_that(names.index(step["name"])).is_greater_than(
            names.index("Checkout and harden"),
        )
    assert_that(validate["env"]).is_equal_to({"CACHE_MODE": "${{ inputs.cache-mode }}"})
    assert_that(validate["run"]).is_equal_to(
        "bash .lgtm-ci-tooling/scripts/ci/actions/validate-cache-mode.sh",
    )
    assert_that(resolve["id"]).is_equal_to("bun-version")
    assert_that(resolve["run"]).is_equal_to(
        "bash .lgtm-ci-tooling/scripts/ci/actions/resolve-bun-version.sh",
    )
    env = dict(resolve["env"])
    assert_that(EXACT.fullmatch(str(env.pop("DEFAULT_BUN_VERSION")))).is_not_none()
    assert_that(env).is_equal_to(
        {
            "PACKAGE_MANAGER": "${{ inputs.package-manager }}",
            "REQUESTED_VERSION": "${{ inputs.bun-version }}",
            "REQUESTED_VERSION_FILE": "${{ inputs.bun-version-file }}",
        },
    )
    assert_that(prepare["outputs"]["bun-version"]).is_equal_to(
        "${{ steps.bun-version.outputs.version }}",
    )
    for job in _workflow(name)["jobs"].values():
        if _by_uses(job.get("steps") or [], SETUP_BUN):
            assert_that(job["needs"]).contains("prepare")


@pytest.mark.parametrize("name", FACADES)
def test_the_default_bun_version_is_renovate_annotated(name: str) -> None:
    """The pinned default stays where Renovate's YAML manager finds it."""
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    pins = re.findall(
        r"# renovate: datasource=npm depName=bun\n\s*([A-Za-z0-9_-]+): \"([^\"]+)\"",
        text,
    )
    assert_that(pins).is_length(1)
    assert_that(pins[0][0]).is_equal_to("DEFAULT_BUN_VERSION")
    assert_that(text).does_not_contain('bun-version: "')
