# SPDX-License-Identifier: MIT
"""Tests for ``deploy-pages.sh``, the steps of the ``deploy-pages`` action (#1424)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from assertpy import assert_that
from bash_script import BashScript

BASH_UNDER_TEST = "scripts/ci/actions/deploy-pages.sh"


@pytest.fixture(name="script")
def fixture_script(tmp_path: Path) -> BashScript:
    """Return the script in a scratch directory."""
    return BashScript(BASH_UNDER_TEST, tmp_path)


def test_prepare_builds_and_reports_the_site(script: BashScript) -> None:
    """The build runs first, its command stays out of the log, files are counted."""
    build = "mkdir dist && echo made-up-token >dist/index.html"
    result = script.run(STEP="prepare", BUILD_COMMAND=build)
    assert_that(result.returncode).is_equal_to(0)
    assert_that(result.stdout + result.stderr).does_not_contain("made-up-token")
    assert_that(str(script.cwd / "dist/.nojekyll")).is_file()
    outputs = script.lines("GITHUB_OUTPUT")
    assert_that(outputs).is_equal_to(["source-path=dist", "file-count=2"])


@pytest.mark.parametrize(
    ("build", "message"),
    [
        ("true", "Source path does not exist: dist"),
        ("mkdir dist", "Source path is empty: dist"),
        ("mkdir dist && touch dist/a && false", ""),
    ],
    ids=["no directory", "no files", "failed build"],
)
def test_prepare_fails_without_a_site(
    script: BashScript,
    build: str,
    message: str,
) -> None:
    """A failed build, a missing or an empty directory stops the deployment."""
    result = script.run(STEP="prepare", BUILD_COMMAND=build)
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).contains(message)
    assert_that(script.lines("GITHUB_OUTPUT")).is_empty()


@pytest.mark.parametrize("linked", [False, True])
def test_validate_fails_on_symbolic_links(script: BashScript, linked: bool) -> None:
    """Pages takes no symbolic links, so a site with one is not valid and stops."""
    site = script.cwd / "site"
    site.mkdir()
    if linked:
        (site / "link").symlink_to("elsewhere")
    result = script.run(STEP="validate", SOURCE_PATH="site")
    assert_that(result.returncode).is_equal_to(1 if linked else 0)
    expected = [f"valid={str(not linked).lower()}"]
    assert_that(script.lines("GITHUB_OUTPUT")).is_equal_to(expected)
    if linked:
        assert_that(result.stdout + result.stderr).contains("Symbolic links detected")


def test_validate_fails_on_a_file_over_100_megabytes(script: BashScript) -> None:
    """A file Pages refuses stops the upload; a sparse file takes no disk space."""
    site = script.cwd / "site"
    site.mkdir()
    (site / "index.html").write_text("ok", "utf-8")
    with (site / "big.bin").open("wb") as big:
        big.truncate(101 * 1024 * 1024)
    result = script.run(STEP="validate", SOURCE_PATH="site")
    assert_that(result.returncode).is_equal_to(1)
    assert_that(script.lines("GITHUB_OUTPUT")).is_equal_to(["valid=false"])
    assert_that(result.stdout + result.stderr).contains("Large files detected")


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any directory")
def test_validate_fails_when_a_directory_cannot_be_read(script: BashScript) -> None:
    """A find error is an issue, not a pass: what it did not see may be refused."""
    closed = script.cwd / "site" / "closed"
    closed.mkdir(parents=True)
    (closed / "link").symlink_to("elsewhere")
    closed.chmod(0)
    try:
        result = script.run(STEP="validate", SOURCE_PATH="site")
    finally:
        closed.chmod(0o755)
    assert_that(result.returncode).is_equal_to(1)
    assert_that(script.lines("GITHUB_OUTPUT")).is_equal_to(["valid=false"])
    assert_that(result.stdout + result.stderr).contains("site could not be read")


@pytest.mark.parametrize("suffix", ["", "/"])
def test_validate_rejects_symlink_site_root(script: BashScript, suffix: str) -> None:
    """A symlink used as the site root fails even with a trailing slash."""
    real = script.cwd / "real_site"
    real.mkdir()
    (real / "index.html").write_text("ok", "utf-8")
    (script.cwd / "link_site").symlink_to(real)
    result = script.run(STEP="validate", SOURCE_PATH=f"link_site{suffix}")
    assert_that(result.returncode).is_equal_to(1)
    assert_that(script.lines("GITHUB_OUTPUT")).is_equal_to(["valid=false"])


def test_validate_fails_without_the_directory(script: BashScript) -> None:
    """A missing site fails the step and is not valid."""
    assert_that(script.run(STEP="validate").returncode).is_equal_to(1)
    assert_that(script.lines("GITHUB_OUTPUT")).is_equal_to(["valid=false"])


@pytest.mark.parametrize(
    ("url", "text"),
    [
        ("https://pages.example/", "[https://pages.example/](https://pages.example/)"),
        ("", "Deployment in progress"),
    ],
)
def test_summary_says_whether_the_site_is_live(
    script: BashScript,
    url: str,
    text: str,
) -> None:
    """The summary links the page once there is an address."""
    result = script.run(STEP="summary", PAGE_URL=url, FILE_COUNT="7")
    assert_that(result.returncode).is_equal_to(0)
    summary = "\n".join(script.lines("GITHUB_STEP_SUMMARY"))
    assert_that(summary).contains(text).contains("**Files:** 7")


def test_unknown_step_fails(script: BashScript) -> None:
    """A step the script does not know fails and is named."""
    result = script.run(STEP="nope")
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).contains("Unknown step: nope")
