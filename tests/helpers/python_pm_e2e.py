# SPDX-License-Identifier: MIT
"""Run the action scripts for real under a Python package manager (#1972).

``tests/python/test_pipenv_setup_e2e.py`` and
``tests/python/test_poetry_setup_e2e.py`` drive setup-python.sh and
run-pytest.sh with the real Pipenv and Poetry. They share what is not about
either manager: finding a uv-managed Python and PyPI (skipping without
them), copying a fixture project into a fresh job, running one step of an
action script with a clean environment, and checking the exit status, the
job's state directory and its GitHub output files.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
from assertpy import assert_that

REPO_ROOT = Path(__file__).resolve().parents[2]
ACTIONS = REPO_ROOT / "scripts" / "ci" / "actions"
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "python-pm"
GITHUB_FILES = ("output", "env", "path")
# Job variables that would point a step at another environment, another
# manager's settings or a real GitHub job.
SCRUBBED = ("PIPENV_", "POETRY_", "VIRTUAL_ENV", "GITHUB_", "LGTM_CI_", "UV_PROJECT")


class Job(NamedTuple):
    """A copied project and its job's RUNNER_TEMP, both physical paths."""

    project: Path
    runner_temp: Path

    def github_file(self, name: str) -> Path:
        """Return the GITHUB_OUTPUT, GITHUB_ENV or GITHUB_PATH file.

        Args:
            name: ``output``, ``env`` or ``path``.

        Returns:
            The file beside RUNNER_TEMP.
        """
        return self.runner_temp.parent / name

    def github_lines(self, name: str) -> list[str]:
        """Return the lines a step wrote to a GitHub file.

        Args:
            name: ``output``, ``env`` or ``path``.

        Returns:
            The file's lines.
        """
        return self.github_file(name).read_text(encoding="utf-8").splitlines()


def pypi_reachable() -> bool:
    """Report whether PyPI's file host answers on 443.

    Returns:
        True when a TCP connection opens within five seconds.
    """
    try:
        with socket.create_connection(("files.pythonhosted.org", 443), timeout=5):
            return True
    except OSError:
        return False


def managed_python_version(version_request: str | None = None) -> str:
    """Return the major.minor of a uv-managed Python, or skip the test.

    Args:
        version_request: A version request such as ``>=3.12``; any version when None.

    Returns:
        A version such as ``3.12``.
    """
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    command = [uv, "python", "find", "--system", "--managed-python", "--no-config"]
    found = subprocess.run(
        [*command, *([version_request] if version_request else [])],
        capture_output=True,
        text=True,
        check=False,
        cwd="/",
    )
    if found.returncode != 0:
        pytest.skip(
            f"no uv-managed Python {version_request or ''} is installed".strip()
        )
    if not pypi_reachable():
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


def prepare_job(tmp_path: Path, fixture: str) -> Job:
    """Copy a fixture project into a fresh job with empty GitHub files.

    Args:
        tmp_path: pytest's per-test directory.
        fixture: The directory name under ``tests/fixtures/python-pm``.

    Returns:
        The job.
    """
    root = tmp_path.resolve()
    job = Job(project=root / "project", runner_temp=root / "runner-temp")
    shutil.copytree(FIXTURES / fixture, job.project)
    job.runner_temp.mkdir()
    for name in GITHUB_FILES:
        job.github_file(name).write_text("", encoding="utf-8")
    return job


def run_action(
    job: Job,
    manager: str,
    script: str,
    step: str,
    extra: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    """Run one step of an action script for the job's project.

    Args:
        job: The job to run in.
        manager: The PYTHON_PACKAGE_MANAGER input.
        script: setup-python.sh or run-pytest.sh.
        step: The STEP to run.
        extra: Further environment variables, such as PYTHON_VERSION.

    Returns:
        The finished process, output captured.
    """
    env = {
        key: value for key, value in os.environ.items() if not key.startswith(SCRUBBED)
    }
    env.update(
        {
            "STEP": step,
            "PYTHON_PACKAGE_MANAGER": manager,
            "RUNNER_TEMP": str(job.runner_temp),
            "GITHUB_OUTPUT": str(job.github_file("output")),
            "GITHUB_ENV": str(job.github_file("env")),
            "GITHUB_PATH": str(job.github_file("path")),
            **extra,
        },
    )
    return subprocess.run(
        ["bash", str(ACTIONS / script)],
        cwd=job.project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=900,
    )


def assert_exit(result: subprocess.CompletedProcess[str], code: int) -> None:
    """Assert a step's exit status, showing its output when it differs.

    Args:
        result: The finished step.
        code: The expected exit status.
    """
    assert_that(result.returncode).described_as(
        result.stdout + result.stderr,
    ).is_equal_to(code)


def assert_nothing_exported(job: Job) -> None:
    """Assert the step wrote no output, environment variable or PATH entry.

    Args:
        job: The job the step ran in.
    """
    for name in GITHUB_FILES:
        assert_that(job.github_file(name).read_text(encoding="utf-8")).is_empty()


def exported_venv(job: Job) -> tuple[Path, Path]:
    """Return the job's state directory and the environment the step exported.

    It asserts there is one state directory, one PATH entry, and that the
    entry's environment sits directly under the state directory's venvs/.

    Args:
        job: The job the step ran in.

    Returns:
        The state directory (LGTM_CI_PYTHON_PM_HOME) and the environment.
    """
    homes = list(job.runner_temp.glob("lgtm-ci-python-pm.*"))
    assert_that(homes).is_length(1)
    path_lines = job.github_lines("path")
    assert_that(path_lines).is_length(1)
    venv = Path(path_lines[0]).parent
    assert_that(venv.parent).is_equal_to(homes[0] / "venvs")
    return homes[0], venv
