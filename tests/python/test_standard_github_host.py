# SPDX-License-Identifier: MIT
"""The rule ``github-host`` of the source standard (#2183)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

RUN = '"$LIB_DIR/github/run-gh" '
API = "https://api.github.com/user"


@pytest.fixture(name="check", scope="module")
def fixture_check(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the check once per module."""
    return load_script("scripts/ci/quality/validate_source_standard.py")


@pytest.mark.parametrize(
    "text",
    [
        "gh api user",
        "gh \\\n  api user",
        "/usr/bin/gh api user",
        "x=$(gh api user)",
        "timeout 5 gh pr list",
        'with_request_errors gh "$@"',
        "GH_TOKEN=x gh api user",
        "echo x | xargs gh api",
        "if ! gh api user; then :; fi",
        'run() { gh "$@"; }',
        'GH="gh"',
        'GH="${GH_CMD:-gh}"',
        f'source "$D/github.sh"\ngh api user\n{RUN}api user',
        "command gh api user",
        "command -- gh api user",
        "command -p gh api user",
        f"curl {API}",
        'git clone "https://github.com/$GITHUB_REPOSITORY"',
        "git clone https://github.com/${GITHUB_REPOSITORY}.git x",
        'git -C x remote set-url origin "https://x-access-token:$T@github.com/o/r"',
        f'curl -H x \\\n  "{API}"',
    ],
)
@pytest.mark.parametrize(
    "name", ["scripts/ci/a.sh", ".github/actions/a/run.sh", "scripts/ci/a"]
)
def test_bash_starts_gh_through_the_launcher(
    check: ModuleType, tmp_path: Path, text: str, name: str
) -> None:
    """In scripts and actions, also in a file without an ending."""
    assert_that(
        _rules(check, tmp_path, name, f"#!/usr/bin/env bash\n{text}\n")
    ).is_equal_to(["github-host"])


@pytest.mark.parametrize(
    "text",
    [
        f"{RUN}api user",
        f"timeout 5 {RUN}api user",
        'GH="$D/run-gh"',
        "command -v gh >/dev/null",
        "command -V gh >/dev/null",
        "if ! command -v gh; then :; fi",
        'git clone "https://github.com/bats-core/${lib}.git" x',
        'git clone "$GITHUB_SERVER_URL/$GITHUB_REPOSITORY"',
        "for tool in gh jq; do :; done",
        "# gh api user",
        "echo 'run gh api user'",
        'log_error "gh failed (gh exit $code)"',
        f"# {API}",
    ],
)
def test_bash_that_does_so_or_only_talks_about_it_passes(
    check: ModuleType, tmp_path: Path, text: str
) -> None:
    """Looking for ``gh`` starts nothing."""
    assert_that(_rules(check, tmp_path, "scripts/ci/a.sh", f"{text}\n")).is_empty()


@pytest.mark.parametrize(
    ("text", "bad"),
    [
        ('run(["gh", "api"])', True),
        ('GH = "gh"\nrun([GH, "api"])', True),
        ('from github_host import api_url\nrun(["gh", "api"])', True),
        ('import github_host\ngithub_host.api_url()\nrun(["gh", "api"])', True),
        ('run("gh api user", shell=True)', True),
        ('run(["/usr/bin/gh", "api"])', True),
        (f'URL = "{API}"', True),
        ('URL = f"https://api.github.com/{x}"', True),
        ('run(["git", "clone", f"https://github.com/{repo}"])', True),
        ('run(["git", "push", f"https://x:{t}@github.com/o/r"])', True),
        ('run(["git", "clone", "https://github.com/bats-core/x"])', False),
        ('run(["git", "clone", f"{url()}/{repo}"])', False),
        ('run([launcher(), "api"])', False),
        ('print("gh gave no answer")', False),
        ('x = get("GITHUB_API_URL", "https://api.github.com")', False),
    ],
)
@pytest.mark.parametrize(
    "name", ["scripts/ci/a.py", "scripts/a.py", ".github/actions/a/run.py"]
)
def test_python_starts_gh_through_the_launcher(
    check: ModuleType, tmp_path: Path, text: str, bad: bool, name: str
) -> None:
    """A module that is loaded and not used helps nothing."""
    found = _rules(check, tmp_path, name, f'"""A module."""\n{text}\n')
    assert_that(found).is_equal_to(["github-host"] if bad else [])


def _rules(check: ModuleType, repo: Path, name: str, text: str) -> list[str]:
    """Return the rules a file breaks."""
    path = repo / name
    (repo / "scripts/ci").mkdir(parents=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    (repo / "scripts/ci/other.py").write_text('"""A module."""\n')
    offences, _, errors = check.check(repo)
    assert_that(errors).is_empty()
    return sorted({offence.rule for offence in offences})
