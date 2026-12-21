# SPDX-License-Identifier: MIT
"""setup-python.sh under package-manager: pipenv with the real Pipenv (#1972).

The Bats suites drive scripts/ci/lib/python/pm.sh against stubs. These tests
run the deps step for real: uv installs the hash-locked Pipenv from
scripts/ci/python-tools/pipenv/requirements.txt and Pipenv syncs a project
with an empty lock (tests/fixtures/python-pm/pipenv-empty). Pipenv follows
a ``.venv`` file in the project even with ``PIPENV_VENV_IN_PROJECT=0``, so a
checkout must not be able to choose where the environment goes or what the
job puts on its PATH.

They need uv, a uv-managed Python and PyPI, and skip without them.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest
from assertpy import assert_that

REPO_ROOT = Path(__file__).resolve().parents[2]
SETUP = REPO_ROOT / "scripts" / "ci" / "actions" / "setup-python.sh"
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "python-pm" / "pipenv-empty"


def _pypi_reachable() -> bool:
    """Report whether PyPI's file host answers on 443.

    Returns:
        True when a TCP connection opens within five seconds.
    """
    try:
        with socket.create_connection(("files.pythonhosted.org", 443), timeout=5):
            return True
    except OSError:
        return False


@pytest.fixture(name="python_version", scope="module")
def fixture_python_version() -> str:
    """The major.minor of a uv-managed Python, the one setup-python installs.

    Returns:
        A version such as ``3.12``.
    """
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    found = subprocess.run(
        [uv, "python", "find", "--system", "--managed-python", "--no-config"],
        capture_output=True,
        text=True,
        check=False,
        cwd="/",
    )
    if found.returncode != 0:
        pytest.skip("no uv-managed Python is installed")
    if not _pypi_reachable():
        pytest.skip("PyPI is not reachable")
    version = subprocess.run(
        [
            found.stdout.strip(),
            "-I",
            "-c",
            "import sys; print('%d.%d' % sys.version_info[:2])",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return version.stdout.strip()


def _deps(
    project: Path, runner_temp: Path, python_version: str
) -> subprocess.CompletedProcess[str]:
    """Run setup-python.sh's deps step for PROJECT under package-manager: pipenv.

    Args:
        project: The checkout directory holding Pipfile and Pipfile.lock.
        runner_temp: A fresh RUNNER_TEMP for the job.
        python_version: The PYTHON_VERSION input.

    Returns:
        The finished process, output captured.
    """
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("PIPENV_", "GITHUB_", "LGTM_CI_", "UV_PROJECT"))
    }
    env.update(
        {
            "STEP": "deps",
            "PYTHON_PACKAGE_MANAGER": "pipenv",
            "PYTHON_VERSION": python_version,
            "RUNNER_TEMP": str(runner_temp),
            "GITHUB_OUTPUT": str(runner_temp.parent / "output"),
            "GITHUB_ENV": str(runner_temp.parent / "env"),
            "GITHUB_PATH": str(runner_temp.parent / "path"),
        },
    )
    for name in ("output", "env", "path"):
        (runner_temp.parent / name).write_text("", encoding="utf-8")
    return subprocess.run(
        ["bash", str(SETUP)],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )


@pytest.fixture(name="job")
def fixture_job(tmp_path: Path) -> tuple[Path, Path]:
    """A project copied from the fixture and an empty RUNNER_TEMP.

    Args:
        tmp_path: pytest's per-test directory.

    Returns:
        The project directory and RUNNER_TEMP, both physical paths.
    """
    root = tmp_path.resolve()
    project = root / "project"
    shutil.copytree(FIXTURE, project)
    runner_temp = root / "runner-temp"
    runner_temp.mkdir()
    return project, runner_temp


def test_deps_syncs_into_the_private_job_directory(
    job: tuple[Path, Path], python_version: str
) -> None:
    """The venv and every exported path sit in the job's private directory."""
    project, runner_temp = job
    result = _deps(project, runner_temp, python_version)
    assert_that(result.returncode).described_as(
        result.stdout + result.stderr
    ).is_equal_to(0)
    homes = list(runner_temp.glob("lgtm-ci-python-pm.*"))
    assert_that(homes).is_length(1)
    venvs = homes[0] / "venvs"
    path_lines = (runner_temp.parent / "path").read_text(encoding="utf-8").splitlines()
    assert_that(path_lines).is_length(1)
    venv = Path(path_lines[0]).parent
    assert_that(venv.parent).is_equal_to(venvs)
    env_lines = (runner_temp.parent / "env").read_text(encoding="utf-8").splitlines()
    assert_that(env_lines).contains(
        f"LGTM_CI_PYTHON_PM_HOME={homes[0]}", f"VIRTUAL_ENV={venv}"
    )
    assert_that(list(project.iterdir())).extracting("name").contains_only(
        "Pipfile", "Pipfile.lock"
    )


@pytest.mark.parametrize("pointer", ["local/myenv", "shared-name"])
def test_a_venv_pointer_file_cannot_place_the_environment(
    job: tuple[Path, Path],
    python_version: str,
    pointer: str,
) -> None:
    """A .venv file naming a path or a name fails before Pipenv creates anything."""
    project, runner_temp = job
    (project / ".venv").write_text(f"{pointer}\n", encoding="utf-8")
    result = _deps(project, runner_temp, python_version)
    assert_that(result.returncode).described_as(
        result.stdout + result.stderr
    ).is_equal_to(2)
    assert_that(result.stderr).contains(".venv is a file or symlink")
    assert_that(str(project / "local")).does_not_exist()
    assert_that(list(runner_temp.rglob("shared-name"))).is_empty()
    for name in ("output", "env", "path"):
        assert_that((runner_temp.parent / name).read_text(encoding="utf-8")).is_empty()
