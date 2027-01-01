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
    (uv_version,) = [step for step in steps if step.get("id") == "uv-version"]
    # An action names the manager, so that no variable of the job does (#2207).
    manager = {"LGTM_CI_PYTHON_PACKAGE_MANAGER": "${{ inputs.package-manager }}"}
    expected = {"STEP": "uv-version"} | ({} if path == WORKFLOW else manager)
    assert_that(uv_version["env"]).is_equal_to(expected)
    assert_that(uv_version["run"]).is_equal_to(install["run"])
    assert_that(uv_version.get("if")).is_equal_to(install.get("if"))
    assert_that(steps.index(uv_version)).is_less_than(steps.index(cache))
    prefix = "uv-v3-${{ steps.py.outputs.platform }}-"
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
    # The uv install; the reusable's Pipenv install is its own step.
    (install,) = [
        step
        for step in steps
        if step.get("env", {}).get("STEP") == "deps"
        and "!= 'uv'" not in step.get("if", "")
    ]
    (prune,) = [step for step in steps if step.get("env", {}).get("STEP") == "prune"]
    assert_that(steps.index(cache)).is_less_than(steps.index(install))
    assert_that(steps.index(install)).is_less_than(steps.index(prune))
    assert_that(prune["run"]).is_equal_to(install["run"])
    platform = "steps.py.outputs.platform != ''"
    # Only a uv job restores, saves or prunes the uv cache; the reusable
    # validates the selector in its prepare job.
    selector = "needs.prepare" if path == WORKFLOW else "steps.validate"
    platform = f"{selector}.outputs.package-manager == 'uv' && " + platform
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
    """Run uv offline with a private cache and no fallback console script on PATH."""
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("uv is not on PATH")
    env = os.environ.copy()
    for name in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "UV_LINK_MODE"):
        env.pop(name, None)
    env.update(
        PATH=str(project),
        UV_CACHE_DIR=str(cache),
        UV_PYTHON=str(Path(sys.executable).resolve()),
        UV_PYTHON_DOWNLOADS="never",
        UV_OFFLINE="1",
    )
    return subprocess.run(
        [uv, *args], cwd=project, env=env, text=True, capture_output=True, check=False
    )


def _write_project(writer: Path) -> None:
    """Keep the local package outside the workspace so uv won't reinstall it on move."""
    package = writer.parent / "probe"
    module = package / "src/probe"
    module.mkdir(parents=True)
    (module / "__init__.py").write_text(
        'def main():\n    print("probe ran")\n', encoding="utf-8"
    )
    (package / "pyproject.toml").write_text(
        '[project]\nname = "probe"\nversion = "0.0.0"\nrequires-python = ">=3.11"\n'
        '[project.scripts]\ncache-probe = "probe:main"\n'
        '[build-system]\nrequires = ["uv_build"]\nbuild-backend = "uv_build"\n',
        encoding="utf-8",
    )
    writer.mkdir()
    (writer / "pyproject.toml").write_text(
        '[project]\nname = "fixture"\nversion = "0.0.0"\nrequires-python = ">=3.11"\n'
        'dependencies = ["probe"]\n[tool.uv.sources]\nprobe = { path = "../probe" }\n',
        encoding="utf-8",
    )


def _check_stale_interpreter(
    *, writer: Path, reader: Path, cache: Path, stderr: str
) -> None:
    """Check the missing interpreter for both kinds of uv console launcher."""
    launcher = reader / ".venv/bin/cache-probe"
    shebang = launcher.read_text(encoding="utf-8").splitlines()[0]
    if shebang.endswith("/python"):
        # A failed direct exec only names the command. Run the interpreter from
        # its shebang explicitly to get the missing path, as the sh wrapper does.
        result = _uv(
            "run",
            "--frozen",
            shebang.removeprefix("#!"),
            str(launcher),
            project=reader,
            cache=cache,
        )
        assert_that(result.returncode).is_not_zero()
        stderr = result.stderr
    assert_that(stderr).contains(str(writer / ".venv/bin/python"))


def _restore_and_run(
    *, paths: list[str], saved: Path, reader: Path, cache: Path
) -> subprocess.CompletedProcess[str]:
    """Restore the selected paths, sync the moved project and run its console script."""
    for path in paths:
        target = cache if path == "~/.cache/uv" else reader / ".venv"
        shutil.copytree(saved / Path(path).name, target, symlinks=True)
    sync = _uv("sync", "--frozen", project=reader, cache=cache)
    assert_that(sync.returncode).described_as(sync.stderr).is_zero()
    return _uv("run", "--frozen", "cache-probe", project=reader, cache=cache)


@pytest.mark.parametrize("directory", ["writer", "w" * 140], ids=["short", "long"])
def test_console_script_after_workspace_rename(tmp_path: Path, directory: str) -> None:
    """Both direct shebangs and shell launchers must use the new interpreter."""
    writer = tmp_path / directory
    _write_project(writer)
    cache = tmp_path / "cache"
    sync = _uv("sync", project=writer, cache=cache)
    assert_that(sync.returncode).described_as(sync.stderr).is_zero()
    saved = tmp_path / "saved"
    saved.mkdir()
    (writer / ".venv").rename(saved / ".venv")
    cache.rename(saved / "uv")
    reader = writer.rename(tmp_path / "renamed")

    legacy = ["~/.cache/uv", "${{ inputs.working-directory }}/.venv"]
    run = _restore_and_run(paths=legacy, saved=saved, reader=reader, cache=cache)
    assert_that(run.returncode).is_not_zero()
    _check_stale_interpreter(
        writer=writer, reader=reader, cache=cache, stderr=run.stderr
    )
    shutil.rmtree(reader / ".venv")
    shutil.rmtree(cache)

    prune = _uv("cache", "prune", "--ci", project=reader, cache=saved / "uv")
    assert_that(prune.returncode).described_as(prune.stderr).is_zero()
    (step,) = [s for s in _steps(WORKFLOW) if s.get("id") == "cache"]
    current = step["with"]["path"].splitlines()
    run = _restore_and_run(paths=current, saved=saved, reader=reader, cache=cache)
    assert_that(run.returncode).described_as(run.stderr).is_zero()
    assert_that(run.stdout.strip()).is_equal_to("probe ran")
