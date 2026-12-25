# SPDX-License-Identifier: MIT
"""reusable-test-python with package-manager: pipenv (#1982).

The test job's Python window runs as the runner would, with the recording
stubs of tests/helpers/python_pm_stubs.bash (the ``Job`` harness of
test_reusable_test_python_package_manager.py): Pipenv verifies and syncs
Pipfile.lock in a subdirectory, pytest runs from its venv, the Pipenv
download cache follows cache-mode, and a missing lock or plugin or a
planted cache link fails closed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from assertpy import assert_that
from test_reusable_test_python_package_manager import (
    ALL_PLUGINS,
    CACHE_CASES,
    PIPENV_LAYOUTS,
    PLATFORM,
    PUSH,
    UV_CACHE_STEPS,
    Job,
    failure,
    uv_verbs,
)


@pytest.mark.parametrize("layout", sorted(PIPENV_LAYOUTS))
def test_pipenv_consumer_in_a_subdirectory_runs_pytest_from_its_venv(
    tmp_path: Path,
    layout: str,
) -> None:
    """Pipenv installs from Pipfile.lock and pytest runs from its venv, never uv."""
    job = Job(tmp_path, PIPENV_LAYOUTS[layout], env=ALL_PLUGINS)
    context = job.run("pipenv")
    assert_that(job.failed).is_none()
    assert_that(context["steps.run.outputs.exit-code"]).is_equal_to("0")
    assert_that(set(job.ran) & set(UV_CACHE_STEPS)).is_empty()
    assert_that(set(uv_verbs(job)) & {"sync", "run", "cache", "lock"}).is_empty()
    pip = [c for c in job.runner.calls("uv") if c.startswith("pip install")]
    assert_that(pip).is_length(1)
    assert_that(pip[0]).contains("--require-hashes", "--only-binary :all:")
    pipenv = job.runner.calls("pipenv")
    assert_that(pipenv).contains("verify")
    assert_that([c for c in pipenv if c.startswith("sync --dev")]).is_length(1)
    project = job.project.resolve()
    assert_that("\n".join(pipenv)).contains(f"env PIPFILE={project}/Pipfile ")
    pytest_args = job.runner.read(Path(f"{job.runner.calls_prefix}_venv_pytest"))
    assert_that(pytest_args).contains("tests", "--json-report", "--cov")
    assert_that(job.runner.caches).is_equal_to(
        ["Restore Pipenv or Poetry cache: actions/cache/restore"]
    )


def test_pipenv_python_version_reaches_the_interpreter_lookup(tmp_path: Path) -> None:
    """A matrix leg's version picks the uv-managed interpreter Pipenv uses."""
    job = Job(tmp_path, PIPENV_LAYOUTS["pipfile-only"], env=ALL_PLUGINS)
    job.run("pipenv", github={"python": "3.13"})
    assert_that(job.failed).is_none()
    finds = {c for c in job.runner.calls("uv") if c.startswith("python find")}
    assert_that(finds).is_equal_to(
        {"python find --system --managed-python --no-config 3.13"}
    )


@pytest.mark.parametrize(
    ("modules", "coverage", "missing"),
    [
        ("pytest", True, "pytest-json-report pytest-cov"),
        ("pytest pytest_jsonreport", True, "pytest-cov"),
        ("pytest_jsonreport", False, "pytest"),
    ],
)
def test_pipenv_missing_locked_plugin_fails_naming_it(
    tmp_path: Path,
    modules: str,
    coverage: bool,
    missing: str,
) -> None:
    """A plugin missing from Pipfile.lock fails Setup pytest; nothing installs it."""
    job = Job(tmp_path, PIPENV_LAYOUTS["dual-lock"], env={"FAKE_MODULES": modules})
    job.run("pipenv", {"coverage": coverage})
    failed = failure(job)
    assert_that(job.ran[-1]).is_equal_to("Setup pytest")
    assert_that(failed.stderr).contains(
        f"Missing from the pipenv environment: {missing}."
    )
    assert_that(uv_verbs(job)).does_not_contain("run")
    (
        assert_that(job.runner.calls("uv"))
        .does_not_contain("pip install pytest pytest-json-report")
        .does_not_contain("pip install pytest-cov")
    )


def test_pipenv_test_failure_reaches_the_exit_code_output(tmp_path: Path) -> None:
    """A failing suite keeps going to the report steps with its exit code."""
    env = {**ALL_PLUGINS, "MOCK_PYTEST_EXIT": "1"}
    job = Job(tmp_path, PIPENV_LAYOUTS["pipfile-only"], env=env)
    context = job.run("pipenv")
    assert_that(job.failed).is_none()
    assert_that(context["steps.run.outputs.exit-code"]).is_equal_to("1")


@pytest.mark.parametrize("case", sorted(CACHE_CASES))
@pytest.mark.parametrize("layout", ["pipfile-only", "dual-lock"])
def test_pipenv_cache_saves_only_new_default_branch_entries(
    tmp_path: Path,
    layout: str,
    case: str,
) -> None:
    """Only a cold push to the default branch saves; no mode touches the uv cache."""
    cache_mode, github, warm, expected = CACHE_CASES[case]
    job = Job(tmp_path, PIPENV_LAYOUTS[layout], env=ALL_PLUGINS, warm=warm)
    context = job.run("pipenv", {"cache-mode": cache_mode}, github)
    assert_that(job.failed).is_none()
    assert_that(job.runner.caches).is_equal_to(expected)
    assert_that(set(job.ran) & set(UV_CACHE_STEPS)).is_empty()
    assert_that(uv_verbs(job)).does_not_contain("cache")
    if cache_mode == "off":
        assert_that(context).does_not_contain_key("steps.pm-cache.outputs.key")
        return
    key = str(context["steps.pm-cache.outputs.key"])
    assert_that(key).starts_with(f"pipenv-v1-{PLATFORM}-")
    assert_that(key).contains("-3.12.9-")
    cache = Path(job.runner.env["RUNNER_TEMP"]) / "lgtm-ci-pipenv-cache"
    assert_that(context["steps.pm-cache.outputs.path"]).is_equal_to(str(cache))


def test_pipenv_without_a_lockfile_skips_the_cache_and_fails_the_install(
    tmp_path: Path,
) -> None:
    """A Pipfile without Pipfile.lock writes no cache key and fails closed."""
    job = Job(tmp_path, ("Pipfile", "pyproject.toml", "uv.lock"), env=ALL_PLUGINS)
    job.run("pipenv", github=PUSH)
    failed = failure(job)
    assert_that(job.runner.caches).is_empty()
    assert_that(job.ran[-1]).is_equal_to("Install Pipenv or Poetry dependencies")
    assert_that(failed.stderr).contains("missing Pipfile.lock", "pyproject.toml")


@pytest.mark.parametrize("target", ["", "pip", "pipenv"])
def test_pipenv_cache_symlink_fails_before_the_restore(
    tmp_path: Path,
    target: str,
) -> None:
    """A planted link at the cache directory or inside it fails before any restore."""
    job = Job(tmp_path, PIPENV_LAYOUTS["pipfile-only"], env=ALL_PLUGINS)
    cache = Path(job.runner.env["RUNNER_TEMP"]) / "lgtm-ci-pipenv-cache"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link = cache / target if target else cache
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(elsewhere)
    job.run("pipenv", github=PUSH)
    failed = failure(job)
    assert_that(job.ran[-1]).is_equal_to("Resolve Pipenv or Poetry cache key")
    assert_that(failed.stderr).contains("Untrusted Pipenv cache")
    assert_that(job.runner.caches).is_empty()
    assert_that(job.runner.calls("pipenv")).is_empty()
    assert_that(list(elsewhere.iterdir())).is_empty()
