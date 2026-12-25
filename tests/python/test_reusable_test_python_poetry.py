# SPDX-License-Identifier: MIT
"""reusable-test-python with package-manager: poetry (#1982).

The test job's Python window runs as the runner would, with the recording
stubs of tests/helpers/python_pm_stubs.bash (the ``Job`` harness of
test_reusable_test_python_package_manager.py): Poetry checks and syncs
poetry.lock in a subdirectory, pytest runs from its venv, the Poetry
download cache follows cache-mode, and a missing lock or plugin fails
closed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from assertpy import assert_that
from test_reusable_test_python_package_manager import (
    ALL_PLUGINS,
    CACHE_CASES,
    PLATFORM,
    PUSH,
    UV_CACHE_STEPS,
    Job,
    failure,
    uv_verbs,
)

POETRY_LAYOUTS = {
    "poetry-only": ("pyproject.toml", "poetry.lock"),
    "competing-locks": (
        "pyproject.toml",
        "poetry.lock",
        "uv.lock",
        "Pipfile",
        "Pipfile.lock",
    ),
}


@pytest.mark.parametrize("layout", sorted(POETRY_LAYOUTS))
def test_poetry_consumer_in_a_subdirectory_runs_pytest_from_its_venv(
    tmp_path: Path,
    layout: str,
) -> None:
    """Poetry checks and syncs poetry.lock and pytest runs from its venv, never uv."""
    job = Job(tmp_path, POETRY_LAYOUTS[layout], env=ALL_PLUGINS)
    context = job.run("poetry")
    assert_that(job.failed).is_none()
    assert_that(context["steps.run.outputs.exit-code"]).is_equal_to("0")
    assert_that(job.ran).contains("Install Pipenv or Poetry dependencies")
    assert_that(set(job.ran) & {"Install dependencies", *UV_CACHE_STEPS}).is_empty()
    assert_that(set(uv_verbs(job)) & {"sync", "run", "cache", "lock"}).is_empty()
    pip = [c for c in job.runner.calls("uv") if c.startswith("pip install")]
    assert_that(pip).is_length(1)
    assert_that(pip[0]).contains(
        "--require-hashes",
        "--only-binary :all:",
        "/python-tools/poetry/requirements.txt",
    )
    project = job.project.resolve()
    flags = f"--no-plugins --no-ansi --project {project}"
    commands = [c for c in job.runner.calls("poetry") if not c.startswith("  env")]
    assert_that(commands[1:]).is_equal_to(
        [f"{flags} check --lock", f"{flags} sync", f"{flags} env info --path"]
    )
    assert_that(commands[0]).starts_with(f"{flags} env use ")
    assert_that(job.runner.calls("pipenv")).is_empty()
    pytest_args = job.runner.read(Path(f"{job.runner.calls_prefix}_venv_pytest"))
    assert_that(pytest_args).contains("tests", "--json-report", "--cov")


@pytest.mark.parametrize("case", sorted(CACHE_CASES))
def test_poetry_cache_saves_only_new_default_branch_entries(
    tmp_path: Path,
    case: str,
) -> None:
    """Poetry's cache follows cache-mode; only a cold default-branch push saves."""
    cache_mode, github, warm, expected = CACHE_CASES[case]
    job = Job(tmp_path, POETRY_LAYOUTS["competing-locks"], env=ALL_PLUGINS, warm=warm)
    context = job.run("poetry", {"cache-mode": cache_mode}, github)
    assert_that(job.failed).is_none()
    assert_that(job.runner.caches).is_equal_to(expected)
    assert_that(set(job.ran) & set(UV_CACHE_STEPS)).is_empty()
    if cache_mode == "off":
        assert_that(context).does_not_contain_key("steps.pm-cache.outputs.key")
        return
    key = str(context["steps.pm-cache.outputs.key"])
    assert_that(key).starts_with(f"poetry-v1-{PLATFORM}-")
    assert_that(key).contains("-3.12.9-")
    cache = Path(job.runner.env["RUNNER_TEMP"]) / "lgtm-ci-poetry-cache"
    assert_that(context["steps.pm-cache.outputs.path"]).is_equal_to(str(cache))
    assert_that(job.runner.env["POETRY_CACHE_DIR"]).is_equal_to(str(cache))


def test_poetry_missing_locked_plugin_fails_naming_it(tmp_path: Path) -> None:
    """A plugin missing from poetry.lock fails Setup pytest; nothing installs it."""
    job = Job(tmp_path, POETRY_LAYOUTS["poetry-only"], env={"FAKE_MODULES": "pytest"})
    job.run("poetry")
    failed = failure(job)
    assert_that(job.ran[-1]).is_equal_to("Setup pytest")
    assert_that(failed.stderr).contains(
        "Missing from the poetry environment: pytest-json-report pytest-cov."
    )
    assert_that(uv_verbs(job)).does_not_contain("run")


def test_poetry_without_a_lockfile_skips_the_cache_and_fails_the_install(
    tmp_path: Path,
) -> None:
    """A pyproject.toml without poetry.lock writes no cache key and fails closed."""
    job = Job(tmp_path, ("pyproject.toml", "uv.lock"), env=ALL_PLUGINS)
    job.run("poetry", github=PUSH)
    failed = failure(job)
    assert_that(job.runner.caches).is_empty()
    assert_that(job.ran[-1]).is_equal_to("Install Pipenv or Poetry dependencies")
    assert_that(failed.stderr).contains("missing poetry.lock", "uv.lock")
    assert_that(job.runner.calls("poetry")).is_empty()
