# SPDX-License-Identifier: MIT
"""Cache contract for setup-python, run-pytest and the Python reusable (#1826)."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

GITHUB = Path(__file__).resolve().parents[2] / ".github"
SETUP = GITHUB / "actions/setup-python/action.yml"
PYTEST = GITHUB / "actions/run-pytest/action.yml"
WORKFLOW = GITHUB / "workflows/reusable-test-python.yml"


def _steps(path: Path) -> list[dict[str, Any]]:
    """Read the action steps or the reusable's test job."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    job = doc["jobs"]["test"] if path == WORKFLOW else doc["runs"]
    steps: list[dict[str, Any]] = job["steps"]
    return steps


@pytest.mark.parametrize("path", [SETUP, PYTEST, WORKFLOW], ids=["setup", "run", "job"])
def test_uv_cache_uses_only_downloads_and_fresh_keys(path: Path) -> None:
    """All three caches use the same paths and keys at the setup action's defaults."""
    steps = _steps(path)
    (cache,) = [step for step in steps if step.get("id") == "cache"]
    assert_that(cache["uses"]).starts_with("actions/cache@")
    settings = cache["with"].copy()
    if path == SETUP:
        inputs = yaml.safe_load(path.read_text(encoding="utf-8"))["inputs"]
        globs = inputs["cache-dependency-path"]["default"].splitlines()
        settings["key"] = settings["key"].replace(
            "inputs.cache-dependency-path", ", ".join(map(repr, globs))
        )
    version = "matrix" if path == WORKFLOW else "inputs"
    prefix = "uv-v2-${{ runner.os }}-"
    primary = prefix + "${{ " + version + ".python-version }}-"
    digest = (
        "${{ hashFiles('**/pyproject.toml', '**/requirements*.txt', '**/uv.lock') }}"
    )
    assert_that(settings).is_equal_to(
        {
            "path": "~/.cache/uv",
            "key": primary + digest,
            "restore-keys": f"{primary}\n{prefix}\n",
        }
    )


@pytest.mark.parametrize("path", [SETUP, PYTEST, WORKFLOW], ids=["setup", "run", "job"])
def test_uv_prune_follows_install_when_caching(path: Path) -> None:
    """Prune after installation under the cache guard before the post-job save."""
    steps = _steps(path)
    (cache,) = [step for step in steps if step.get("id") == "cache"]
    (install,) = [step for step in steps if step.get("env", {}).get("STEP") == "deps"]
    (prune,) = [step for step in steps if step.get("env", {}).get("STEP") == "prune"]
    assert_that(steps.index(cache)).is_less_than(steps.index(install))
    assert_that(steps.index(install)).is_less_than(steps.index(prune))
    assert_that(prune["run"]).is_equal_to(install["run"])
    assert_that(prune.get("if")).is_equal_to(cache.get("if"))
    assert_that(prune["env"]["CACHE_HIT"]).is_equal_to(
        "${{ steps.cache.outputs.cache-hit }}"
    )
