# SPDX-License-Identifier: MIT
"""Tests for ``setup-env.sh``, the step of the ``setup-env`` action (#1424)."""

from __future__ import annotations

from pathlib import Path

import pytest
from assertpy import assert_that
from bash_script import BashScript

BASH_UNDER_TEST = "scripts/ci/actions/setup-env.sh"


@pytest.fixture(name="script")
def fixture_script(tmp_path: Path) -> BashScript:
    """Return the script in a scratch directory."""
    return BashScript(BASH_UNDER_TEST, tmp_path)


@pytest.mark.parametrize(
    ("system", "machine", "platform"),
    [
        ("Linux", "x86_64", "linux-x86_64"),
        ("Linux", "aarch64", "linux-arm64"),
        ("Darwin", "arm64", "darwin-arm64"),
        ("MINGW64_NT-10.0", "amd64", "windows-x86_64"),
        ("Linux", "i686", "linux-x86"),
        ("Linux", "riscv64", "linux-riscv64"),
    ],
)
def test_platform_names_are_normalised(
    script: BashScript,
    system: str,
    machine: str,
    platform: str,
) -> None:
    """The outputs use one name per system and processor."""
    script.stub("uname", f'[ "$1" = -s ] && echo {system} || echo {machine}')
    assert_that(script.run(BIN_DIR="bin").returncode).is_equal_to(0)
    name, arch = platform.split("-")
    expected = [f"os={name}", f"arch={arch}", f"platform={platform}"]
    assert_that(script.lines("GITHUB_OUTPUT")).is_equal_to(expected)


def test_paths_are_created_trimmed_and_added_in_order(script: BashScript) -> None:
    """The bin directory comes first; blank items in the list are skipped."""
    result = script.run(BIN_DIR="bin", ADD_TO_PATH=" one , ,two/three")
    assert_that(result.returncode).is_equal_to(0)
    expected = ["bin", "one", "two/three"]
    assert_that(script.lines("GITHUB_PATH")).is_equal_to(expected)
    for directory in expected:
        assert_that(str(script.cwd / directory)).is_directory()


def test_environment_is_set_for_later_steps(script: BashScript) -> None:
    """Later steps see the bin directory and no prompts or telemetry."""
    assert_that(script.run(BIN_DIR="bin").returncode).is_equal_to(0)
    lines = script.lines("GITHUB_ENV")
    for line in ("BIN_DIR=bin", "CI=true", "NONINTERACTIVE=1", "DO_NOT_TRACK=1"):
        assert_that(lines).contains(line)


def test_bin_dir_is_required(script: BashScript) -> None:
    """Without BIN_DIR the script fails and names the variable."""
    result = script.run()
    assert_that(result.returncode).is_not_equal_to(0)
    assert_that(result.stderr).contains("BIN_DIR is required")
