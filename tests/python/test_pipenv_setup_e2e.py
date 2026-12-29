# SPDX-License-Identifier: MIT
"""setup-python.sh under package-manager: pipenv with the real Pipenv (#1972).

The Bats suites drive scripts/ci/lib/python/pm.sh against stubs. These tests
run the deps step for real: uv installs the hash-locked Pipenv from
scripts/ci/python-tools/pipenv/requirements.txt or the candidate lock from
Renovate #2069 in an isolated action copy. Pipenv syncs a project
with an empty lock (tests/fixtures/python-pm/pipenv-empty). Pipenv follows
a ``.venv`` file in the project even with ``PIPENV_VENV_IN_PROJECT=0``, so a
checkout must not be able to choose where the environment goes or what the
job puts on its PATH.

They need uv, a uv-managed Python and PyPI, and skip without them.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from assertpy import assert_that
from python_pm_e2e import (
    ACTIONS,
    FIXTURES,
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


def _deps(
    job: Job,
    python_version: str,
    script: str = "setup-python.sh",
    **extra: str,
) -> subprocess.CompletedProcess[str]:
    """Run setup-python.sh's deps step for the job under package-manager: pipenv.

    Args:
        job: The job holding Pipfile and Pipfile.lock.
        python_version: The PYTHON_VERSION input.
        script: The setup action, optionally from a copy with a candidate lock.
        **extra: Additional job variables.

    Returns:
        The finished process, output captured.
    """
    deps = {"PYTHON_VERSION": python_version, **extra}
    result: subprocess.CompletedProcess[str] = run_action(
        job, "pipenv", script, "deps", deps
    )
    return result


@pytest.mark.parametrize("tool", ["pinned", "2026.19.0"])
def test_virtualenv_app_data_stays_in_the_job(
    job: Job, python_version: str, tool: str
) -> None:
    """The real virtualenv reports a private app data directory."""
    leak = job.runner_temp.parent / "leak"
    result = _deps(
        job,
        python_version,
        "setup-python.sh" if tool == "pinned" else _candidate_setup(job),
        PIPENV_VERBOSITY="1",
        COLUMNS="4096",
        VIRTUALENV_APP_DATA=str(leak),
    )
    assert_exit(result, 0)
    home, _ = exported_venv(job)
    assert_that(str(leak)).does_not_exist()
    assert_that(result.stdout + result.stderr).contains(
        f"app_data_dir={home}/pipenv/virtualenv"
    )


def _candidate_setup(job: Job) -> str:
    """Copy the action beside the hash-locked candidate from Renovate #2069.

    Args:
        job: The job whose temporary directory holds the copy.

    Returns:
        The copied setup script, leaving the production pin untouched.
    """
    tree = job.runner_temp / "ci"
    for relative in ("actions/setup-python.sh", "lib/github/output.sh"):
        target = tree / relative
        target.parent.mkdir(parents=True)
        shutil.copyfile(ACTIONS.parent / relative, target)
    shutil.copytree(ACTIONS.parent / "lib/python", tree / "lib/python")
    lock = tree / "python-tools/pipenv/requirements.txt"
    lock.parent.mkdir(parents=True)
    shutil.copyfile(FIXTURES / "pipenv-2026.19.0.lock", lock)
    return str(tree / "actions/setup-python.sh")


@pytest.mark.parametrize("tool", ["pinned", "2026.19.0"])
def test_deps_syncs_into_the_private_job_directory(
    job: Job, python_version: str, tool: str
) -> None:
    """Both installs use the same private environment and leave the checkout clean."""
    script = "setup-python.sh" if tool == "pinned" else _candidate_setup(job)
    original = {p: p.read_bytes() for p in job.project.iterdir()}
    assert_exit(_deps(job, python_version, script), 0)
    home, venv = exported_venv(job)
    if tool != "pinned":
        assert_that(job.github_lines("output")).contains(
            f"package-manager-version={tool}"
        )
    assert_that(job.github_lines("env")).contains(
        f"LGTM_CI_PYTHON_PM_HOME={home}", f"VIRTUAL_ENV={venv}"
    )
    assert_that(list(job.project.iterdir())).extracting("name").contains_only(
        "Pipfile", "Pipfile.lock"
    )
    assert_exit(_deps(job, python_version, script, LGTM_CI_PYTHON_PM_HOME=str(home)), 0)
    assert_that(job.github_lines("path")).is_equal_to([str(venv / "bin")] * 2)
    assert_that(list(job.project.iterdir())).extracting("name").contains_only(
        "Pipfile", "Pipfile.lock"
    )
    for path, content in original.items():
        assert_that(path.read_bytes()).is_equal_to(content)


@pytest.mark.parametrize("symlink", [False, True])
def test_an_outside_pointer_is_left_untouched(
    job: Job, python_version: str, symlink: bool
) -> None:
    """Neither an absolute path nor a symlink can send an install elsewhere."""
    outside = job.runner_temp.parent / "outside"
    outside.mkdir()
    pointer = job.project / ".venv"
    if symlink:
        pointer.symlink_to(outside, target_is_directory=True)
    else:
        pointer.write_text(f"{outside}\n", encoding="utf-8")
    assert_exit(_deps(job, python_version), 2)
    assert_nothing_exported(job)
    assert_that(list(outside.iterdir())).is_empty()
    if symlink:
        assert_that(pointer.readlink()).is_equal_to(outside)
    else:
        assert_that(pointer.read_text(encoding="utf-8")).is_equal_to(f"{outside}\n")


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
