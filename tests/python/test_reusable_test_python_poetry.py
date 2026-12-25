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


def test_poetry_extras_reach_sync_one_argument_per_name(tmp_path: Path) -> None:
    """extras become --extras NAME pairs on poetry sync, each its own argument."""
    job = Job(tmp_path, POETRY_LAYOUTS["poetry-only"], env=ALL_PLUGINS)
    context = job.run("poetry", {"extras": "ordering, my_extra"})
    assert_that(job.failed).is_none()
    assert_that(context["steps.run.outputs.exit-code"]).is_equal_to("0")
    project = job.project.resolve()
    argv = [line for line in job.runner.calls("poetry_argv") if "<sync>" in line]
    assert_that(argv).is_equal_to(
        [
            f"<--no-plugins><--no-ansi><--project><{project}><sync>"
            "<--extras><ordering><--extras><my_extra>"
        ]
    )
    (
        assert_that(uv_verbs(job))
        .does_not_contain("sync")
        .does_not_contain("run")
        .does_not_contain("cache")
        .does_not_contain("lock")
    )


@pytest.mark.parametrize(
    "extras",
    ["--all-extras", "-E", "ordering,", "ordering;id", "ordering --with dev"],
)
def test_poetry_invalid_extras_stop_the_job_before_any_download(
    tmp_path: Path,
    extras: str,
) -> None:
    """A flag or a malformed name fails the first step that reads extras."""
    job = Job(tmp_path, POETRY_LAYOUTS["poetry-only"], env=ALL_PLUGINS)
    job.run("poetry", {"extras": extras})
    failed = failure(job)
    assert_that(failed.returncode).is_equal_to(2)
    assert_that(failed.stderr).contains("::error title=Invalid extras::")
    assert_that(job.ran[-1]).is_equal_to("Resolve Pipenv or Poetry cache key")
    assert_that(job.runner.caches).is_empty()
    assert_that(job.runner.calls("poetry")).is_empty()
    (
        assert_that(uv_verbs(job))
        .does_not_contain("pip")
        .does_not_contain("venv")
        .does_not_contain("sync")
    )


def test_poetry_cache_key_differs_with_extras_and_only_then(tmp_path: Path) -> None:
    """Legs that differ only in extras never share a key; no extras keeps the key."""
    keys: dict[str, tuple[str, str]] = {}
    for index, extras in enumerate(("", "ordering", "ordering,other")):
        root = tmp_path / str(index)
        root.mkdir()
        job = Job(root, POETRY_LAYOUTS["poetry-only"], env=ALL_PLUGINS)
        context = job.run("poetry", {"extras": extras})
        assert_that(job.failed).is_none()
        keys[extras] = (
            str(context["steps.pm-cache.outputs.key"]),
            str(context["steps.pm-cache.outputs.restore-keys"]),
        )
    sha = "[0-9a-f]{64}"
    base = rf"^poetry-v1-{PLATFORM}-[0-9.]+-3\.12\.9"
    assert_that(keys[""][0]).matches(rf"{base}-{sha}$")
    assert_that(keys[""][1]).matches(rf"{base}-$")
    assert_that(keys["ordering"][0]).matches(rf"{base}_extras-{sha}-{sha}$")
    assert_that(keys["ordering"][1]).matches(rf"{base}_extras-{sha}-$")
    assert_that({key for key, _ in keys.values()}).is_length(3)
    # No restore prefix of one set matches a key of another, the default included.
    for extras, (_, prefix) in keys.items():
        others = [key for name, (key, _) in keys.items() if name != extras]
        assert_that([key for key in others if key.startswith(prefix)]).is_empty()


def test_pipenv_extras_stop_the_job_naming_the_pipfile(tmp_path: Path) -> None:
    """Pipenv has no extras flag: a non-empty value exits 2 before any install."""
    job = Job(tmp_path, ("Pipfile", "Pipfile.lock"), env=ALL_PLUGINS)
    job.run("pipenv", {"extras": "ordering"})
    failed = failure(job)
    assert_that(failed.returncode).is_equal_to(2)
    assert_that(failed.stderr).contains(
        "::error title=Extras not supported::",
        "Declare the extra on the dependency's entry in the Pipfile",
    )
    assert_that(job.runner.caches).is_empty()
    assert_that(job.runner.calls("pipenv")).is_empty()
    (
        assert_that(uv_verbs(job))
        .does_not_contain("pip")
        .does_not_contain("venv")
        .does_not_contain("sync")
    )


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
