# SPDX-License-Identifier: MIT
"""A value from outside never names the server the token goes to (#2183)."""

from __future__ import annotations

from pathlib import Path

import pytest
from assertpy import assert_that
from gh_recorder import Recorder

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / "scripts/ci"
BASH_UNDER_TEST = "scripts/ci/lib/github/check-input"
CHECK = str(ROOT / BASH_UNDER_TEST)


@pytest.fixture(name="gh")
def fixture_gh(tmp_path: Path) -> Recorder:
    """Return the stand-in for ``gh``."""
    return Recorder(tmp_path)


@pytest.mark.parametrize(
    ("kind", "value", "plain"),
    [
        ("pull-request", "12", True),
        ("pull-request", "https://api.git.example.com/x/y/pull/1", False),
        ("pull-request", "-R", False),
        ("pull-request", "", False),
        ("repository", "o-1/r.x_y", True),
        ("repository", "other.ghe.com/o/r", False),
        ("repository", "https://x.example/o/r", False),
        ("repository", "r", False),
    ],
)
def test_an_input_that_names_a_server_is_refused_off_github_com(
    gh: Recorder, kind: str, value: str, plain: bool
) -> None:
    """Every value that is no plain number or ``owner/name``; a terminal is free."""
    gh.run(CHECK, kind, "NAME", value)
    assert_that([gh.code, gh.said]).is_equal_to([0, ""])
    gh.run(CHECK, kind, "NAME", value, GITHUB_SERVER_URL="https://acme.ghe.com")
    assert_that(gh.code).is_equal_to(0 if plain else 1)
    assert_that("NAME is not a plain" in gh.said).is_not_equal_to(plain)
    gh.run(CHECK, "endpoint", "NAME", value)
    assert_that(gh.code).is_equal_to(2)


@pytest.mark.parametrize(
    ("kind", "value", "same"),
    [
        ("pull-request", "12", True),
        ("pull-request", "feature/a/b", True),
        ("pull-request", "someone:branch", True),
        ("pull-request", "https://github.com/o/r/pull/1", True),
        ("pull-request", "HTTPS://GitHub.com/o/r/pull/1", True),
        ("pull-request", "https://x.ghe.com/o/r/pull/1", False),
        ("pull-request", "https://github.com@x.example/o/r/pull/1", False),
        ("pull-request", "https://github.com.x.example/o/r/pull/1", False),
        ("repository", "o/r", True),
        ("repository", "github.com/o/r", True),
        ("repository", "https://github.com/o/r.git", True),
        ("repository", "https://www.github.com/o/r", True),
        ("repository", "git@github.com:o/r.git", True),
        ("repository", "ssh://git@ssh.github.com/o/r", True),
        ("repository", "other.ghe.com/o/r", False),
        ("repository", "https://other.ghe.com/o/r", False),
        ("repository", "https://u:p@other.ghe.com/o/r", False),
        ("repository", "git@other.example:o/r", False),
        ("repository", "other.example:8443/o/r", False),
    ],
)
def test_on_github_com_only_another_server_is_refused(
    gh: Recorder, kind: str, value: str, same: bool
) -> None:
    """``gh`` takes each of these, and would take the token there."""
    gh.run(CHECK, kind, "NAME", value, GITHUB_SERVER_URL="https://github.com")
    assert_that(gh.code).is_equal_to(0 if same else 1)
    assert_that("must not name another server" in gh.said).is_not_equal_to(same)


OTHER = "https://api.git.example.com/x/y/pull/1"
INPUTS = {
    "release/get-pr-author.sh": {"PR_NUMBER": OTHER},
    "release/enable-auto-merge.sh": {"PR_NUMBER": OTHER},
    "actions/assign-codeowner.sh": {"PR_NUMBER": OTHER},
    "release/recover/redispatch-homebrew.sh": {"REPO": "other.ghe.com/o/r"},
    "release/create-github-release.sh": {"REPO": "other.ghe.com/o/r"},
    "release/check-version-pr-merge-queue.sh": {"REPO": "other.ghe.com/o/r"},
    "release/recover/verify-recovery-artifacts.sh": {
        "SIGNER_REPO": "other.ghe.com/o/r"
    },
    "actions/npm/verify-artifacts.sh": {"SIGNER_REPO": "other.ghe.com/o/r"},
    "actions/verify-attestation.sh": {"REPO": "other.ghe.com/o/r"},
}


@pytest.mark.parametrize("server", ["https://github.com", "https://git.example.com"])
@pytest.mark.parametrize("script", INPUTS)
def test_each_script_checks_what_comes_from_outside(
    gh: Recorder, script: str, server: str
) -> None:
    """No call is made, also with another ``gh`` chosen."""
    env = {"PR_AUTHOR": "x", "CODEOWNERS_PATH": "/dev/null", "WORKFLOW": "a.yml"}
    env |= {"STEP": "verify", "TARGET": "oci://x.example/i", "TARGET_TYPE": "image"}
    env |= {"OWNER": "o", "SIGNER_WORKFLOW": "a.yml", "RUNNER_TEMP": str(gh.folder)}
    env |= {"ARTIFACTS_DIR": ".", "RELEASE_MANIFEST": "m", "GITHUB_REPOSITORY": "o/r"}
    env |= {"CHECKSUMS_FILE": "m", "PACKAGES_DIR": ".", "ORDER": "."}
    env |= {"REF": "main", "TAG": "v1.2.3", "GH_TOKEN": "x", "GH_CMD": "gh"}
    env |= INPUTS[script] | {"GITHUB_SERVER_URL": server}
    assert_that(gh.run("bash", str(CI / script), **env)).is_empty()
    assert_that(gh.code).is_equal_to(1)
    assert_that(gh.said).contains("::error title=Invalid input::")
