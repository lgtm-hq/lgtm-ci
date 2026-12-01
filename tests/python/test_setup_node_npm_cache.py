# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/lib/node/setup_node_npm_cache.py`` (#1778).

With ``cache-mode: restore-only`` the Node test facades turn setup-node's
own npm cache off and restore its entry with ``actions/cache/restore``. The
script must name exactly the key and path setup-node at the pinned commit
saves under, and name nothing when setup-node would cache nothing. The
golden lock-file hash below was computed independently with JavaScript's
``crypto`` (the algorithm of ``@actions/glob``'s ``hashFiles``), not with
the code under test.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/lib/node/setup_node_npm_cache.py"
LOCK = '{\n  "lockfileVersion": 3\n}\n'
LOCK_HASH = "aae2e144afc5efeb6c0ea43a3ad3f677d282f645528eeb3550a79344a294d455"
NPM_CACHE = "/home/runner/.npm"


@pytest.fixture(name="planner", scope="module")
def fixture_planner(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the script once per module."""
    return load_script(SCRIPT)


def _fake_npm(directory: Path, *, stdout: str, status: int = 0) -> Path:
    """Write an ``npm`` that prints ``stdout`` and exits with ``status``."""
    bin_dir = directory / "bin"
    bin_dir.mkdir(exist_ok=True)
    npm = bin_dir / "npm"
    npm.write_text(
        "#!/bin/sh\n"
        '[ "$*" = "config get cache" ] || exit 99\n'
        f"printf '%s' '{stdout}'\n"
        f"exit {status}\n",
        encoding="utf-8",
    )
    npm.chmod(0o755)
    return bin_dir


def _workspace(tmp_path: Path, package: str, lock: str | None = LOCK) -> Path:
    workspace = tmp_path / "work"
    workspace.mkdir()
    (workspace / "package.json").write_text(package, encoding="utf-8")
    if lock is not None:
        (workspace / "package-lock.json").write_text(lock, encoding="utf-8")
    return workspace


Run = Callable[..., Any]
Runner = Callable[..., tuple[Any, str]]


@pytest.fixture(name="run")
def fixture_run(run_isolated: Run, tmp_path: Path) -> Runner:
    """Return a runner of the script with a fake npm and a GITHUB_OUTPUT.

    The runner takes the workspace and, as keywords, ``arch`` (RUNNER_ARCH),
    ``npm_stdout`` and ``npm_status``; it returns the finished process and
    what the script wrote to GITHUB_OUTPUT.
    """

    def _run(
        workspace: Path,
        *,
        arch: str = "X64",
        npm_stdout: str = NPM_CACHE + "\n",
        npm_status: int = 0,
    ) -> tuple[Any, str]:
        output = tmp_path / "github_output"
        output.write_text("", encoding="utf-8")
        bin_dir = _fake_npm(tmp_path, stdout=npm_stdout, status=npm_status)
        env = {
            "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin",
            "GITHUB_WORKSPACE": str(workspace),
            "GITHUB_OUTPUT": str(output),
            "RUNNER_OS": "Linux",
            "RUNNER_ARCH": arch,
        }
        result = run_isolated(SCRIPT, cwd=tmp_path, env=env)
        return result, output.read_text(encoding="utf-8")

    return _run


def test_golden_key_and_path(run: Runner, tmp_path: Path) -> None:
    """packageManager npm: setup-node's exact key and its npm cache path."""
    workspace = _workspace(tmp_path, '{"packageManager": "npm@10.9.2"}')
    result, output = run(workspace)
    assert_that(result.returncode).is_equal_to(0)
    assert_that(output).is_equal_to(
        f"key=node-cache-Linux-x64-npm-{LOCK_HASH}\npath={NPM_CACHE}\n",
    )


@pytest.mark.parametrize(
    ("runner_arch", "node_arch"),
    [("X64", "x64"), ("ARM64", "arm64"), ("X86", "ia32"), ("ARM", "arm")],
)
def test_arch_is_nodes_os_arch(
    run: Callable[..., tuple[Any, str]],
    tmp_path: Path,
    runner_arch: str,
    node_arch: str,
) -> None:
    """RUNNER_ARCH maps to the os.arch() value setup-node puts in the key."""
    workspace = _workspace(tmp_path, '{"packageManager": "npm"}')
    _, output = run(workspace, arch=runner_arch)
    assert_that(output).starts_with(f"key=node-cache-Linux-{node_arch}-npm-")


@pytest.mark.parametrize(
    "package",
    [
        '{"packageManager": "npm"}',
        '{"packageManager": "npm@10.9.2"}',
        '{"packageManager": "^npm@10"}',
        '{"devEngines": {"packageManager": {"name": "npm"}}}',
        '{"devEngines": {"packageManager": [{"name": "pnpm"}, {"name": "npm@^10"}]}}',
        '{"devEngines": {"packageManager": {"name": "yarn"}}, "packageManager": "npm"}',
    ],
)
def test_detects_npm_as_setup_node_does(
    planner: ModuleType,
    tmp_path: Path,
    package: str,
) -> None:
    """devEngines.packageManager first, then the top-level packageManager."""
    assert_that(planner.names_npm(_workspace(tmp_path, package))).is_true()


@pytest.mark.parametrize(
    "package",
    [
        "{}",
        '{"packageManager": "pnpm@9.1.0"}',
        '{"packageManager": "bun@1.3.5"}',
        '{"packageManager": "npm@10\\r"}',
        '{"packageManager": "npm@10\\u2028"}',
        '{"packageManager": "xnpm"}',
        '{"packageManager": 1}',
        '{"devEngines": {"packageManager": "npm"}}',
        '{"devEngines": {"packageManager": {"name": 1}}}',
        '{"devEngines": "npm"}',
        '["npm"]',
        '"npm"',
        '{"packageManager": "npm", "x": NaN}',
        '\ufeff{"packageManager": "npm"}',
        '{"packageManager": ',
    ],
)
def test_no_npm_no_cache(
    planner: ModuleType,
    tmp_path: Path,
    package: str,
) -> None:
    """What setup-node does not read as npm (or cannot parse) caches nothing."""
    assert_that(planner.names_npm(_workspace(tmp_path, package))).is_false()


def test_no_package_json_caches_nothing(planner: ModuleType, tmp_path: Path) -> None:
    """setup-node's try/catch treats a missing file as no package manager."""
    assert_that(planner.names_npm(tmp_path)).is_false()


def test_without_npm_the_outputs_are_empty(run: Runner, tmp_path: Path) -> None:
    """Nothing to restore: empty outputs, exit 0, no warning."""
    workspace = _workspace(tmp_path, '{"packageManager": "pnpm@9.1.0"}')
    result, output = run(workspace)
    assert_that(result.returncode).is_equal_to(0)
    assert_that(output).is_equal_to("key=\npath=\n")
    assert_that(result.stdout).contains("setup-node caches nothing")
    assert_that(result.stdout).does_not_contain("::warning")


def test_without_a_lock_file_the_outputs_are_empty(run: Runner, tmp_path: Path) -> None:
    """setup-node fails without a lock file; restore-only restores nothing."""
    workspace = _workspace(tmp_path, '{"packageManager": "npm"}', lock=None)
    result, output = run(workspace)
    assert_that(result.returncode).is_equal_to(0)
    assert_that(output).is_equal_to("key=\npath=\n")


def test_lock_file_order_and_hash(planner: ModuleType, tmp_path: Path) -> None:
    """package-lock.json, then npm-shrinkwrap.json, then yarn.lock."""
    workspace = _workspace(tmp_path, "{}", lock=None)
    (workspace / "yarn.lock").write_text("other", encoding="utf-8")
    (workspace / "npm-shrinkwrap.json").write_text(LOCK, encoding="utf-8")
    assert_that(planner.lock_file_hash(workspace)).is_equal_to(LOCK_HASH)
    (workspace / "package-lock.json").mkdir()
    # The first name present wins even as a directory, which hashes to "".
    assert_that(planner.lock_file_hash(workspace)).is_equal_to("")


@pytest.mark.parametrize("arch", ["", "x64", "RISCV64", "X64\n"])
def test_unknown_arch_warns_and_restores_nothing(
    run: Runner,
    tmp_path: Path,
    arch: str,
) -> None:
    """A key that cannot be computed is never guessed."""
    workspace = _workspace(tmp_path, '{"packageManager": "npm"}')
    result, output = run(workspace, arch=arch)
    assert_that(result.returncode).is_equal_to(0)
    assert_that(output).is_equal_to("key=\npath=\n")
    assert_that(result.stdout).starts_with("::warning title=npm cache not restored::")


@pytest.mark.parametrize(
    ("stdout", "status"),
    [("", 0), ("   \n", 0), (NPM_CACHE, 1), ("/a\n/b\n", 0)],
)
def test_npm_failure_warns_and_restores_nothing(
    run: Callable[..., tuple[Any, str]],
    tmp_path: Path,
    stdout: str,
    status: int,
) -> None:
    """No path, a failing npm or a two-line path: no restore, a warning."""
    workspace = _workspace(tmp_path, '{"packageManager": "npm"}')
    result, output = run(workspace, npm_stdout=stdout, npm_status=status)
    assert_that(result.returncode).is_equal_to(0)
    assert_that(output).is_equal_to("key=\npath=\n")
    assert_that(result.stdout).contains("::warning title=npm cache not restored::")


def test_npm_path_is_trimmed_as_javascript_trims(run: Runner, tmp_path: Path) -> None:
    """setup-node trims npm's output with JavaScript's trim()."""
    workspace = _workspace(tmp_path, '{"packageManager": "npm"}')
    _, output = run(workspace, npm_stdout=f"  {NPM_CACHE}\n\n")
    assert_that(output).ends_with(f"path={NPM_CACHE}\n")


@pytest.mark.parametrize("missing", ["GITHUB_WORKSPACE", "GITHUB_OUTPUT"])
def test_missing_environment_fails(
    planner: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: str,
) -> None:
    """Without the workspace or the output file the step fails."""
    monkeypatch.setenv("GITHUB_WORKSPACE", "/nonexistent")
    monkeypatch.setenv("GITHUB_OUTPUT", "/nonexistent/output")
    monkeypatch.delenv(missing)
    assert_that(planner.main()).is_equal_to(1)
    assert_that(capsys.readouterr().err).is_equal_to(f"{missing} is required\n")
