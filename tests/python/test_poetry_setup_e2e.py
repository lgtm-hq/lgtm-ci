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

They need uv, a uv-managed Python and PyPI, and skip without them.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest
from assertpy import assert_that

REPO_ROOT = Path(__file__).resolve().parents[2]
ACTIONS = REPO_ROOT / "scripts" / "ci" / "actions"
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "python-pm" / "poetry-consumer"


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
    """The major.minor of a uv-managed Python 3.12 or newer.

    Returns:
        A version such as ``3.12``.
    """
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    found = subprocess.run(
        [uv, "python", "find", "--system", "--managed-python", "--no-config", ">=3.12"],
        capture_output=True,
        text=True,
        check=False,
        cwd="/",
    )
    if found.returncode != 0:
        pytest.skip("no uv-managed Python 3.12 or newer is installed")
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
    for name in ("output", "env", "path"):
        (root / name).write_text("", encoding="utf-8")
    return project, runner_temp


def _run(
    script: str,
    step: str,
    project: Path,
    runner_temp: Path,
    extra: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    """Run one step of an action script for PROJECT under package-manager: poetry.

    Args:
        script: setup-python.sh or run-pytest.sh.
        step: The STEP to run.
        project: The checkout directory.
        runner_temp: The job's RUNNER_TEMP.
        extra: Further environment variables.

    Returns:
        The finished process, output captured.
    """
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(
            ("POETRY_", "VIRTUAL_ENV", "GITHUB_", "LGTM_CI_", "UV_PROJECT")
        )
    }
    env.update(
        {
            "STEP": step,
            "PYTHON_PACKAGE_MANAGER": "poetry",
            "RUNNER_TEMP": str(runner_temp),
            "GITHUB_OUTPUT": str(runner_temp.parent / "output"),
            "GITHUB_ENV": str(runner_temp.parent / "env"),
            "GITHUB_PATH": str(runner_temp.parent / "path"),
            **extra,
        },
    )
    return subprocess.run(
        ["bash", str(ACTIONS / script)],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=900,
    )


def _sha256(path: Path) -> str:
    """Return the sha256 of a file.

    Args:
        path: The file to hash.

    Returns:
        The lowercase hex digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_deps_syncs_outside_the_checkout_and_runs_the_suite(
    job: tuple[Path, Path], python_version: str
) -> None:
    """The venv sits in the job directory, the lock is unchanged, pytest passes."""
    project, runner_temp = job
    (project / "poetry.toml").write_text(
        "[virtualenvs]\ncreate = false\nin-project = true\n", encoding="utf-8"
    )
    lock = _sha256(project / "poetry.lock")
    before = sorted(path.name for path in project.iterdir())
    result = _run(
        "setup-python.sh",
        "deps",
        project,
        runner_temp,
        {"PYTHON_VERSION": python_version},
    )
    assert_that(result.returncode).described_as(
        result.stdout + result.stderr
    ).is_equal_to(0)
    homes = list(runner_temp.glob("lgtm-ci-python-pm.*"))
    assert_that(homes).is_length(1)
    path_lines = (runner_temp.parent / "path").read_text(encoding="utf-8").splitlines()
    assert_that(path_lines).is_length(1)
    venv = Path(path_lines[0]).parent
    assert_that(venv.parent).is_equal_to(homes[0] / "venvs")
    assert_that(_sha256(project / "poetry.lock")).is_equal_to(lock)
    assert_that(sorted(path.name for path in project.iterdir())).is_equal_to(before)
    # virtualenv's app data is the job's own, not the user's or the checkout's.
    assert_that(str(homes[0] / "poetry" / "virtualenv" / "py_info")).is_directory()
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
        cwd=runner_temp,
    )
    assert_that(imported.returncode).described_as(imported.stderr).is_equal_to(0)
    assert_that(imported.stdout.strip()).is_equal_to("5")

    exported = dict(
        line.split("=", 1)
        for line in (runner_temp.parent / "env")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    assert_that(exported).contains_entry({"VIRTUAL_ENV": str(venv)})
    later = {"LGTM_CI_PYTHON_PM_HOME": exported["LGTM_CI_PYTHON_PM_HOME"]}
    setup = _run(
        "run-pytest.sh", "setup", project, runner_temp, {**later, "COVERAGE": "true"}
    )
    assert_that(setup.returncode).described_as(setup.stdout + setup.stderr).is_equal_to(
        0
    )
    run = _run(
        "run-pytest.sh",
        "run",
        project,
        runner_temp,
        {**later, "COVERAGE": "true", "TEST_PATH": "tests"},
    )
    assert_that(run.returncode).described_as(run.stdout + run.stderr).is_equal_to(0)
    assert_that(run.stdout).contains("1 passed")
    assert_that(str(project / "pytest-results.json")).is_file()


def test_a_stale_lock_fails_without_rewriting_it(
    job: tuple[Path, Path], python_version: str
) -> None:
    """poetry check --lock stops the install and poetry.lock stays as committed."""
    project, runner_temp = job
    pyproject = project / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text(encoding="utf-8").replace(
            "dependencies = []", 'dependencies = ["six"]'
        ),
        encoding="utf-8",
    )
    lock = _sha256(project / "poetry.lock")
    result = _run(
        "setup-python.sh",
        "deps",
        project,
        runner_temp,
        {"PYTHON_VERSION": python_version},
    )
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stdout + result.stderr).contains("poetry lock")
    assert_that(_sha256(project / "poetry.lock")).is_equal_to(lock)
    for name in ("output", "env", "path"):
        assert_that((runner_temp.parent / name).read_text(encoding="utf-8")).is_empty()


def test_virtualenv_options_from_poetry_toml_fail_before_any_environment(
    job: tuple[Path, Path], python_version: str
) -> None:
    """A poetry.toml choosing virtualenv's app data fails, the checkout unchanged."""
    project, runner_temp = job
    (project / "poetry.toml").write_text(
        '[virtualenvs.options]\napp-data = "local-app-data"\n', encoding="utf-8"
    )
    before = sorted(str(path.relative_to(project)) for path in project.rglob("*"))
    result = _run(
        "setup-python.sh",
        "deps",
        project,
        runner_temp,
        {"PYTHON_VERSION": python_version},
    )
    assert_that(result.returncode).described_as(
        result.stdout + result.stderr
    ).is_equal_to(2)
    assert_that(result.stdout + result.stderr).contains(
        "sets virtualenvs.options app-data;"
    )
    after = sorted(str(path.relative_to(project)) for path in project.rglob("*"))
    assert_that(after).is_equal_to(before)
    assert_that(list(runner_temp.glob("lgtm-ci-python-pm.*/venvs/*"))).is_empty()
    for name in ("output", "env", "path"):
        assert_that((runner_temp.parent / name).read_text(encoding="utf-8")).is_empty()
