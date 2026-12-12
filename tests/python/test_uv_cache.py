# SPDX-License-Identifier: MIT
"""Cache contract for setup-python, run-pytest and the Python reusable (#1826)."""

import os
import shutil
import subprocess
import sys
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
    (install,) = [step for step in steps if step.get("id") == "py"]
    assert_that(install["env"]).contains_entry(
        {"STEP": "python-install"},
        {"CACHE_OS": "${{ runner.os }}"},
        {"CACHE_ARCH": "${{ runner.arch }}"},
    )
    assert_that(steps.index(install)).is_less_than(steps.index(cache))
    prefix = "uv-v3-${{ steps.py.outputs.platform }}-"
    if path != WORKFLOW:
        prefix += "${{ steps.uv-version.outputs.version }}-"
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
    platform = "steps.py.outputs.platform != ''"
    guard = platform
    if path == SETUP:
        guard = "inputs.cache == 'true' && " + guard
    if path == WORKFLOW:
        guard = "needs.prepare.outputs.pipeline-skip != 'true' && " + guard
    assert_that(cache["if"]).is_equal_to(guard)
    if path == SETUP:
        guard = "inputs.cache == 'true' && inputs.install-dependencies == 'true' && "
        guard += platform
    else:
        (plugins,) = [s for s in steps if s.get("env", {}).get("STEP") == "setup"]
        assert_that(steps.index(plugins)).is_less_than(steps.index(prune))
    assert_that(prune["if"]).is_equal_to(guard)
    assert_that(prune["env"]["CACHE_HIT"]).is_equal_to(
        "${{ steps.cache.outputs.cache-hit }}"
    )


def _uv(*args: str, project: Path, cache: Path) -> subprocess.CompletedProcess[str]:
    """Run real uv without the repository's virtualenv or a fallback pytest on PATH."""
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("uv is not on PATH")
    env = os.environ.copy()
    for name in (
        "VIRTUAL_ENV",
        "UV_PROJECT_ENVIRONMENT",
        "PYTEST_ADDOPTS",
        "UV_LINK_MODE",
    ):
        env.pop(name, None)
    env.update(
        PATH=str(project),
        UV_CACHE_DIR=str(cache),
        UV_PYTHON=str(Path(sys.executable).resolve()),
        UV_PYTHON_DOWNLOADS="never",
        UV_HTTP_RETRIES="1",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
    )
    result = subprocess.run(
        [uv, *args], cwd=project, env=env, text=True, capture_output=True, check=False
    )
    if result.returncode and any(
        message in result.stderr.lower()
        for message in (
            "failed to fetch",
            "failed to download",
            "network connectivity",
            "network was disabled",
        )
    ):
        pytest.skip("uv could not reach the package index to install pytest")
    return result


def test_pytest_after_workspace_rename(tmp_path: Path) -> None:
    """A restored launcher points at the deleted writer only with the old layout."""
    writer = tmp_path / "writer"
    writer.mkdir()
    (writer / "pyproject.toml").write_text(
        '[project]\nname = "fixture"\nversion = "0.0.0"\n'
        'requires-python = ">=3.11"\ndependencies = ["pytest"]\n',
        encoding="utf-8",
    )
    (writer / "test_ok.py").write_text(
        'def test_ok():\n    """A passing test."""\n', encoding="utf-8"
    )
    cache = tmp_path / "cache"
    sync = _uv("sync", project=writer, cache=cache)
    assert_that(sync.returncode).described_as(sync.stderr).is_zero()
    saved = tmp_path / "saved"
    saved.mkdir()
    (writer / ".venv").rename(saved / ".venv")
    cache.rename(saved / "uv")
    reader = writer.rename(tmp_path / "renamed")

    (step,) = [s for s in _steps(WORKFLOW) if s.get("id") == "cache"]
    current = step["with"]["path"].splitlines()
    legacy = ["~/.cache/uv", "${{ inputs.working-directory }}/.venv"]
    for old_layout, paths in ((True, legacy), (False, current)):
        for path in paths:
            target = cache if path == "~/.cache/uv" else reader / ".venv"
            shutil.copytree(saved / Path(path).name, target, symlinks=True)
        sync = _uv("sync", "--frozen", project=reader, cache=cache)
        assert_that(sync.returncode).described_as(sync.stderr).is_zero()
        run = _uv("run", "--frozen", "pytest", "-q", project=reader, cache=cache)
        if old_layout:
            assert_that(run.returncode).is_not_zero()
            assert_that(run.stderr).contains("Failed to spawn", "pytest")
            shutil.rmtree(reader / ".venv")
            shutil.rmtree(cache)
            prune = _uv("cache", "prune", "--ci", project=reader, cache=saved / "uv")
            assert_that(prune.returncode).described_as(prune.stderr).is_zero()
        else:
            assert_that(run.returncode).described_as(run.stderr).is_zero()
            assert_that(run.stdout).contains("1 passed")
