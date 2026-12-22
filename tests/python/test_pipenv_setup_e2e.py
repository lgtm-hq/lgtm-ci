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

import subprocess
from pathlib import Path

import pytest
from assertpy import assert_that
from python_pm_e2e import (
    Job,
    assert_exit,
    assert_nothing_exported,
    exported_venv,
    managed_python_version,
    prepare_job,
    run_action,
)


@pytest.fixture(name="python_version", scope="module")
def fixture_python_version() -> str:
    """The major.minor of a uv-managed Python, the one setup-python installs.

    Returns:
        A version such as ``3.12``.
    """
    version: str = managed_python_version()
    return version


@pytest.fixture(name="job")
def fixture_job(tmp_path: Path) -> Job:
    """A project copied from pipenv-empty and an empty RUNNER_TEMP.

    Args:
        tmp_path: pytest's per-test directory.

    Returns:
        The job.
    """
    return prepare_job(tmp_path, "pipenv-empty")


def _deps(job: Job, python_version: str) -> subprocess.CompletedProcess[str]:
    """Run setup-python.sh's deps step for the job under package-manager: pipenv.

    Args:
        job: The job holding Pipfile and Pipfile.lock.
        python_version: The PYTHON_VERSION input.

    Returns:
        The finished process, output captured.
    """
    deps = {"PYTHON_VERSION": python_version}
    result: subprocess.CompletedProcess[str] = run_action(
        job, "pipenv", "setup-python.sh", "deps", deps
    )
    return result


def test_deps_syncs_into_the_private_job_directory(
    job: Job, python_version: str
) -> None:
    """The venv and every exported path sit in the job's private directory."""
    assert_exit(_deps(job, python_version), 0)
    home, venv = exported_venv(job)
    assert_that(job.github_lines("env")).contains(
        f"LGTM_CI_PYTHON_PM_HOME={home}", f"VIRTUAL_ENV={venv}"
    )
    assert_that(list(job.project.iterdir())).extracting("name").contains_only(
        "Pipfile", "Pipfile.lock"
    )


@pytest.mark.parametrize("pointer", ["local/myenv", "shared-name"])
def test_a_venv_pointer_file_cannot_place_the_environment(
    job: Job,
    python_version: str,
    pointer: str,
) -> None:
    """A .venv file naming a path or a name fails before Pipenv creates anything."""
    (job.project / ".venv").write_text(f"{pointer}\n", encoding="utf-8")
    result = _deps(job, python_version)
    assert_exit(result, 2)
    assert_that(result.stderr).contains(".venv is a file or symlink")
    assert_that(str(job.project / "local")).does_not_exist()
    assert_that(list(job.runner_temp.rglob("shared-name"))).is_empty()
    assert_nothing_exported(job)
