# SPDX-License-Identifier: MIT
"""npm and pnpm split dependency cache in the Node reusables (#1982).

``reusable-test-node`` (and its generated variants) and both install jobs of
``reusable-site-quality`` restore the npm download cache or the pnpm store on
every event and save it only on a default-branch push, while Bun keeps its
existing cache steps and keys.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import action_eval  # pylint: disable=import-error
import gha_expr  # pylint: disable=import-error
import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
SITE = WORKFLOWS / "reusable-site-quality.yml"
JOBS = [
    ("reusable-test-node.yml", "test-vitest"),
    ("reusable-test-node-run.yml", "test-vitest"),
    ("reusable-test-node-custom.yml", "test"),
    ("reusable-site-quality.yml", "site-build-link"),
    ("reusable-site-quality.yml", "site-test"),
]
CACHE_STEPS = {
    "pm-cache",
    "pm-restore",
    "default-branch-push",
    "Install dependencies",
    "Prune pnpm store",
    "Save dependency cache",
}
SITE_BUN_CACHE = {
    "path": "${{ steps.bun-cache.outputs.dir }}\n"
    "${{ inputs.site-working-directory }}/node_modules\n",
    "key": "bun-${{ runner.os }}-${{ inputs.node-version }}-${{"
    " hashFiles(inputs.cache-dependency-path != '' && inputs.cache-dependency-path"
    " || format('{0}/bun.lock', inputs.site-working-directory)) }}",
    "restore-keys": "bun-${{ runner.os }}-${{ inputs.node-version }}-\n"
    "bun-${{ runner.os }}-\n",
}


def job_steps(name: str, job: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load a job's dependency setup, from setup-node to the cache save.

    Only that slice is evaluated: earlier steps (egress, tooling checkout)
    use expressions the evaluator does not model and set nothing it reads.
    """
    workflow = action_eval.load_action(WORKFLOWS / name)
    steps: list[dict[str, Any]] = workflow["jobs"][job]["steps"]
    names = [step.get("name") for step in steps]
    first = next(
        index
        for index, step in enumerate(steps)
        if step.get("uses", "").startswith("actions/setup-node@")
    )
    return workflow, steps[first : names.index("Save dependency cache") + 1]


def cache_run(
    name: str,
    job: str,
    inputs: dict[str, gha_expr.Value],
    outputs: dict[str, str],
) -> list[str]:
    """Name the dependency-cache steps that run, by id or name, in order."""
    workflow, steps = job_steps(name, job)
    context = action_eval.bind_workflow_inputs(workflow, inputs)
    context.update(outputs)
    ran = []
    for step, _ in action_eval.running_steps({"runs": {"steps": steps}}, context):
        label = step.get("id") if step.get("id") in CACHE_STEPS else step["name"]
        if label in CACHE_STEPS:
            ran.append(label)
    return ran


KEYED = {
    "steps.pm-cache.outputs.key": "pm-key",
    "steps.default-branch-push.outputs.default-branch-push": "true",
}
WRITE = ["pm-cache", "pm-restore", "default-branch-push", "Install dependencies"]


@pytest.mark.parametrize(("name", "job"), JOBS)
@pytest.mark.parametrize("manager", ["npm", "pnpm"])
def test_default_branch_push_saves_and_pnpm_prunes_first(
    name: str,
    job: str,
    manager: str,
) -> None:
    """A default-branch push without an exact hit prunes (pnpm) then saves."""
    prune = ["Prune pnpm store"] if manager == "pnpm" else []
    expected = [*WRITE, *prune, "Save dependency cache"]
    ran = cache_run(name, job, {"package-manager": manager}, KEYED)
    assert_that(ran).is_equal_to(expected)


@pytest.mark.parametrize(("name", "job"), JOBS)
@pytest.mark.parametrize(
    "outputs",
    [
        {**KEYED, "steps.default-branch-push.outputs.default-branch-push": "false"},
        {**KEYED, "steps.pm-restore.outputs.cache-hit": "true"},
    ],
    ids=["pull-request", "exact-hit"],
)
def test_pull_requests_and_exact_hits_never_save(
    name: str,
    job: str,
    outputs: dict[str, str],
) -> None:
    """Pull requests restore only; an exact hit has nothing new to save."""
    ran = cache_run(name, job, {"package-manager": "pnpm"}, outputs)
    assert_that(ran).is_equal_to(WRITE)


@pytest.mark.parametrize(("name", "job"), JOBS)
@pytest.mark.parametrize("manager", ["bun", "yarn"])
def test_other_managers_run_no_split_cache_step(
    name: str,
    job: str,
    manager: str,
) -> None:
    """Bun keeps its own cache; an unknown manager fails at the install."""
    ran = cache_run(name, job, {"package-manager": manager}, KEYED)
    assert_that(ran).is_equal_to(["Install dependencies"])


@pytest.mark.parametrize(("name", "job"), JOBS[:3])
@pytest.mark.parametrize("mode", ["restore-only", "off"])
def test_test_node_cache_modes_never_save(name: str, job: str, mode: str) -> None:
    """restore-only restores one exact key and off skips every cache step."""
    ran = cache_run(name, job, {"package-manager": "npm", "cache-mode": mode}, KEYED)
    expected = ["Install dependencies"]
    if mode == "restore-only":
        expected = ["pm-cache", "pm-restore", "Install dependencies"]
    assert_that(ran).is_equal_to(expected)


@pytest.mark.parametrize(("name", "job"), JOBS)
@pytest.mark.parametrize(
    ("manager", "present", "expected"),
    [
        ("npm", {"package-lock.json", "pnpm-lock.yaml"}, "hash:package-lock.json"),
        ("pnpm", {"pnpm-lock.yaml"}, "hash:pnpm-lock.yaml"),
        ("pnpm", {"package-lock.json", "npm-shrinkwrap.json"}, ""),
    ],
)
def test_key_hashes_only_the_selected_lockfiles(
    name: str,
    job: str,
    manager: str,
    present: set[str],
    expected: str,
) -> None:
    """The key tracks the selected manager's lockfile; none means no cache."""
    workflow, steps = job_steps(name, job)
    (resolve,) = [step for step in steps if step.get("id") == "pm-cache"]
    template = action_eval.stub_hash_files(
        resolve["env"]["CACHE_DEPENDENCY_HASH"], present
    )
    context = action_eval.bind_workflow_inputs(workflow, {"package-manager": manager})
    assert_that(gha_expr.render(template, context)).is_equal_to(expected)
    assert_that(resolve["env"]).contains_entry(
        {"STEP": "${{ inputs.package-manager }}-cache"},
        {"OMIT_DEV": "false"},
        {"IGNORE_SCRIPTS": "false"},
    )
    (install,) = [step for step in steps if step["name"] == "Install dependencies"]
    path = "${{ steps.pm-cache.outputs.path }}"
    assert_that(install["env"]).contains_entry(
        {"NPM_CACHE_DIR": path},
        {"PNPM_STORE_DIR": path},
    )


@pytest.mark.parametrize("job", ["site-build-link", "site-test"])
def test_site_quality_keeps_the_bun_cache_and_disables_setup_node_for_others(
    job: str,
) -> None:
    """The Bun cache key is unchanged; only Bun keeps setup-node's own cache."""
    workflow, steps = job_steps(SITE.name, job)
    (bun,) = [step for step in steps if step["name"] == "Cache bun dependencies"]
    assert_that(bun["with"]).is_equal_to(SITE_BUN_CACHE)
    (node,) = [
        step for step in steps if step.get("uses", "").startswith("actions/setup-node@")
    ]
    for manager, enabled in (("bun", True), ("npm", False), ("pnpm", False)):
        context = action_eval.bind_workflow_inputs(
            workflow, {"package-manager": manager}
        )
        rendered = gha_expr.render(node["with"]["package-manager-cache"], context)
        assert_that(rendered).is_equal_to(enabled)
