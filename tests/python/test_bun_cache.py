# SPDX-License-Identifier: MIT
"""Bun cache and install contract for the standalone setup-node action."""

from pathlib import Path

import yaml
from assertpy import assert_that

SETUP = Path(__file__).resolve().parents[2] / ".github/actions/setup-node/action.yml"


def test_bun_cache_default_patterns() -> None:
    """The runner receives both Bun lockfile globs as separate lines."""
    inputs = yaml.safe_load(SETUP.read_text(encoding="utf-8"))["inputs"]
    patterns = inputs["cache-dependency-path"]["default"].splitlines()
    assert_that(patterns).is_equal_to(["**/bun.lock", "**/bun.lockb"])


def test_bun_cache_uses_caller_hash_for_warning_and_key() -> None:
    """Hash the caller's patterns once and pass only the digest through Bash."""
    steps = yaml.safe_load(SETUP.read_text(encoding="utf-8"))["runs"]["steps"]
    (probe,) = [step for step in steps if step.get("id") == "bun-cache"]
    (cache,) = [step for step in steps if step.get("id") == "cache"]
    assert_that(steps.index(probe)).is_less_than(steps.index(cache))
    assert_that(probe["if"]).is_equal_to(
        "inputs.package-manager == 'bun' && inputs.cache == 'true'"
    )
    assert_that(cache["if"]).is_equal_to(probe["if"])
    assert_that(probe["env"]).is_equal_to(
        {
            "STEP": "bun-cache",
            "CACHE_DEPENDENCY_HASH": "${{ hashFiles(inputs.cache-dependency-path) }}",
        }
    )
    assert_that(probe["run"]).does_not_contain("cache-dependency-path")
    os_prefix = "bun-${{ runner.os }}-"
    node_prefix = os_prefix + "${{ inputs.node-version }}-"
    bun_prefix = node_prefix + "${{ inputs.bun-version }}-"
    assert_that(cache["with"]).is_equal_to(
        {
            "path": "${{ steps.bun-cache.outputs.dir }}\n"
            "${{ inputs.working-directory }}/node_modules\n",
            "key": bun_prefix + "${{ steps.bun-cache.outputs.hash }}",
            "restore-keys": f"{bun_prefix}\n{node_prefix}\n{os_prefix}\n",
        }
    )


def test_bun_install_is_independent_of_caching() -> None:
    """Install in the chosen directory and honor both install opt-outs."""
    steps = yaml.safe_load(SETUP.read_text(encoding="utf-8"))["runs"]["steps"]
    (install,) = [step for step in steps if step.get("env", {}).get("STEP") == "deps"]
    assert_that(install["if"]).is_equal_to(
        "inputs.package-manager == 'bun' && inputs.install-dependencies == 'true'"
    )
    assert_that(install["working-directory"]).is_equal_to(
        "${{ inputs.working-directory }}"
    )
    assert_that(install["env"]["FROZEN_LOCKFILE"]).is_equal_to(
        "${{ inputs['frozen-lockfile'] }}"
    )
