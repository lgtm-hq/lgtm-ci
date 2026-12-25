# SPDX-License-Identifier: MIT
"""setup-python.sh and run-pytest.sh under package-manager: poetry, for real (#1972).

The Bats suites drive scripts/ci/lib/python/pm.sh against stubs. These tests
run the deps step for real: uv installs the hash-locked Poetry from
scripts/ci/python-tools/poetry/requirements.txt, Poetry syncs
tests/fixtures/python-pm/poetry-consumer, and run-pytest runs its suite from
the Poetry environment. A project's poetry.toml asking for an in-project or
no virtual environment must not move the environment into the checkout or
the interpreter, one choosing virtualenv's app data or other options fails
before any environment is made, and poetry.lock is never rewritten. The
fixture's own package is installed and imports from the environment alone.
Its extra "ordering" is installed only when EXTRAS names it (#2004): the
extra's package then imports and its suite passes, an extra the project does
not define fails in Poetry, and a flag or malformed name fails before Poetry
is even installed.

They need uv, a uv-managed Python and PyPI, and skip without them.
"""

from __future__ import annotations

import hashlib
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
    """The major.minor of a uv-managed Python 3.12 or newer.

    Returns:
        A version such as ``3.12``.
    """
    version: str = managed_python_version(">=3.12")
    return version


@pytest.fixture(name="job")
def fixture_job(tmp_path: Path) -> Job:
    """A project copied from poetry-consumer and an empty RUNNER_TEMP.

    Args:
        tmp_path: pytest's per-test directory.

    Returns:
        The job.
    """
    return prepare_job(tmp_path, "poetry-consumer")


def _poetry(
    job: Job, script: str, step: str, extra: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run one step of an action script for the job under package-manager: poetry.

    Args:
        job: The job to run in.
        script: setup-python.sh or run-pytest.sh.
        step: The STEP to run.
        extra: Further environment variables.

    Returns:
        The finished process, output captured.
    """
    result: subprocess.CompletedProcess[str] = run_action(
        job, "poetry", script, step, extra
    )
    return result


def _sha256(path: Path) -> str:
    """Return the sha256 of a file.

    Args:
        path: The file to hash.

    Returns:
        The lowercase hex digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _imports(venv: Path, job: Job, module: str) -> bool:
    """Report whether the environment imports a module, away from the checkout.

    Args:
        venv: The Poetry environment.
        job: The job, whose RUNNER_TEMP is the working directory.
        module: The module to import.

    Returns:
        True when the import succeeds in isolated mode.
    """
    result = subprocess.run(
        [str(venv / "bin" / "python"), "-I", "-c", f"import {module}"],
        capture_output=True,
        text=True,
        check=False,
        cwd=job.runner_temp,
    )
    return result.returncode == 0


def _run_suite(job: Job, test_path: str) -> subprocess.CompletedProcess[str]:
    """Run run-pytest's setup and run steps in the environment deps exported.

    Args:
        job: The job deps ran in.
        test_path: The TEST_PATH to run.

    Returns:
        The finished run step.
    """
    exported = dict(line.split("=", 1) for line in job.github_lines("env"))
    later = {
        "LGTM_CI_PYTHON_PM_HOME": exported["LGTM_CI_PYTHON_PM_HOME"],
        "COVERAGE": "true",
    }
    assert_exit(_poetry(job, "run-pytest.sh", "setup", later), 0)
    return _poetry(job, "run-pytest.sh", "run", {**later, "TEST_PATH": test_path})


def test_extras_install_the_extra_and_its_suite_passes(
    job: Job, python_version: str
) -> None:
    """EXTRAS=ordering installs sortedcontainers and both suites pass (#2004)."""
    lock = _sha256(job.project / "poetry.lock")
    deps = {"PYTHON_VERSION": python_version, "EXTRAS": "ordering"}
    result = _poetry(job, "setup-python.sh", "deps", deps)
    assert_exit(result, 0)
    assert_that(result.stdout).contains("poetry sync --extras ordering...")
    _, venv = exported_venv(job)
    assert_that(_sha256(job.project / "poetry.lock")).is_equal_to(lock)
    assert_that(_imports(venv, job, "sortedcontainers")).is_true()
    assert_that(_imports(venv, job, "poetry_consumer.ordering")).is_true()
    run = _run_suite(job, "tests")
    assert_exit(run, 0)
    assert_that(run.stdout).contains("2 passed")


def test_an_extra_the_project_does_not_define_fails_the_install(
    job: Job, python_version: str
) -> None:
    """Poetry refuses an unknown extra; nothing is exported or rewritten."""
    lock = _sha256(job.project / "poetry.lock")
    deps = {"PYTHON_VERSION": python_version, "EXTRAS": "ordering,missing"}
    result = _poetry(job, "setup-python.sh", "deps", deps)
    assert_that(result.returncode).described_as(result.stdout).is_equal_to(1)
    assert_that(result.stdout + result.stderr).contains("missing")
    assert_that(_sha256(job.project / "poetry.lock")).is_equal_to(lock)
    assert_nothing_exported(job)


@pytest.mark.parametrize("extras", ["--all-extras", "-E", "ordering,", "ordering;id"])
def test_invalid_extras_fail_before_poetry_is_installed(
    job: Job, python_version: str, extras: str
) -> None:
    """A flag or a malformed name exits 2 with no state directory or download."""
    deps = {"PYTHON_VERSION": python_version, "EXTRAS": extras}
    result = _poetry(job, "setup-python.sh", "deps", deps)
    assert_exit(result, 2)
    assert_that(result.stderr).contains("::error title=Invalid extras::")
    assert_that(list(job.runner_temp.iterdir())).is_empty()
    assert_nothing_exported(job)


def test_deps_syncs_outside_the_checkout_and_runs_the_suite(
    job: Job, python_version: str
) -> None:
    """The venv sits in the job directory, the lock is unchanged, pytest passes."""
    project = job.project
    (project / "poetry.toml").write_text(
        "[virtualenvs]\ncreate = false\nin-project = true\n", encoding="utf-8"
    )
    lock = _sha256(project / "poetry.lock")
    before = sorted(path.name for path in project.iterdir())
    deps = {"PYTHON_VERSION": python_version}
    assert_exit(_poetry(job, "setup-python.sh", "deps", deps), 0)
    home, venv = exported_venv(job)
    assert_that(_sha256(project / "poetry.lock")).is_equal_to(lock)
    assert_that(sorted(path.name for path in project.iterdir())).is_equal_to(before)
    # virtualenv's app data is the job's own, not the user's or the checkout's.
    assert_that(str(home / "poetry" / "virtualenv" / "py_info")).is_directory()
    # The project itself is installed: its package imports in isolated mode
    # from outside the checkout, with no pythonpath pointing there.
    imported = subprocess.run(
        [
            str(venv / "bin" / "python"),
            "-I",
            "-c",
            "from poetry_consumer.calc import add; print(add(2, 3))",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=job.runner_temp,
    )
    assert_that(imported.returncode).described_as(imported.stderr).is_equal_to(0)
    assert_that(imported.stdout.strip()).is_equal_to("5")

    exported = dict(line.split("=", 1) for line in job.github_lines("env"))
    assert_that(exported).contains_entry({"VIRTUAL_ENV": str(venv)})
    # Without extras the fixture's extra "ordering" stays out (#2004), so
    # only the suite that does not need it runs.
    assert_that(_imports(venv, job, "sortedcontainers")).is_false()
    run = _run_suite(job, "tests/test_poetry_consumer.py")
    assert_exit(run, 0)
    assert_that(run.stdout).contains("1 passed")
    assert_that(str(project / "pytest-results.json")).is_file()


def test_a_stale_lock_fails_without_rewriting_it(job: Job, python_version: str) -> None:
    """poetry check --lock stops the install and poetry.lock stays as committed."""
    pyproject = job.project / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text(encoding="utf-8").replace(
            "dependencies = []", 'dependencies = ["six"]'
        ),
        encoding="utf-8",
    )
    lock = _sha256(job.project / "poetry.lock")
    result = _poetry(job, "setup-python.sh", "deps", {"PYTHON_VERSION": python_version})
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stdout + result.stderr).contains("poetry lock")
    assert_that(_sha256(job.project / "poetry.lock")).is_equal_to(lock)
    assert_nothing_exported(job)


def test_virtualenv_options_from_poetry_toml_fail_before_any_environment(
    job: Job, python_version: str
) -> None:
    """A poetry.toml choosing virtualenv's app data fails, the checkout unchanged."""
    project = job.project
    (project / "poetry.toml").write_text(
        '[virtualenvs.options]\napp-data = "local-app-data"\n', encoding="utf-8"
    )
    before = sorted(str(path.relative_to(project)) for path in project.rglob("*"))
    result = _poetry(job, "setup-python.sh", "deps", {"PYTHON_VERSION": python_version})
    assert_exit(result, 2)
    assert_that(result.stdout + result.stderr).contains(
        "sets virtualenvs.options 'app-data';"
    )
    after = sorted(str(path.relative_to(project)) for path in project.rglob("*"))
    assert_that(after).is_equal_to(before)
    assert_that(list(job.runner_temp.glob("lgtm-ci-python-pm.*/venvs/*"))).is_empty()
    assert_nothing_exported(job)
