# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/docs/validate_example_pins.py`` (#2277).

Each lgtm-ci ``uses:`` in ``examples/*.yml`` must resolve, read offline with
``git cat-file``: the pinned commit is local, the workflow or action exists
there, the ``with:`` and ``secrets:`` keys are declared there, and a
``# vX.Y.Z`` comment names a tag on the same commit. A ``<sha>`` placeholder is
read at HEAD.
"""

from __future__ import annotations

import itertools
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/docs/validate_example_pins.py"
PROJECT_ROOT = Path(__file__).resolve().parents[3]
BASE = "lgtm-hq/lgtm-ci/.github"
WORKFLOW = (
    "on:\n  workflow_call:\n    inputs:\n      name:\n        type: string\n"
    "    secrets:\n      TOKEN:\n        required: false\n"
    "jobs:\n  a:\n    runs-on: x\n    steps: []\n"
)
JOB_IDS = itertools.count()
ACTION = (
    "name: demo\ninputs:\n  path:\n    required: false\nruns:\n  using: composite\n"
)


@dataclass(frozen=True)
class Repo:
    """A test repository with two commits.

    Attributes:
        root: The repository root.
        first: The commit tagged v1.0.0: the workflow and action, one input each.
        second: HEAD: the workflow also declares ``extra``; ``reusable-new.yml``
            exists only here.
    """

    root: Path
    first: str
    second: str


@pytest.fixture(name="validator", scope="module")
def fixture_validator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the validator once per module."""
    return load_script(SCRIPT)


def git(root: Path, *args: str) -> str:
    """Run one git command in a test repository and return its output."""
    config = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    config += ["-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
    done = subprocess.run(
        ["git", *config, *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def write(root: Path, relative: str, text: str) -> None:
    """Write a file under the repository root, creating its directory."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture(name="repo")
def fixture_repo(tmp_path: Path) -> Repo:
    """Return a repository whose HEAD added an input and a workflow."""
    git(tmp_path, "init", "--quiet")
    write(tmp_path, ".github/workflows/reusable-demo.yml", WORKFLOW)
    write(tmp_path, ".github/actions/demo/action.yml", ACTION)
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "--quiet", "-m", "first")
    git(tmp_path, "tag", "v1.0.0")
    first = git(tmp_path, "rev-parse", "HEAD")
    extra = WORKFLOW.replace(
        "    secrets:", "      extra:\n        type: string\n    secrets:"
    )
    write(tmp_path, ".github/workflows/reusable-demo.yml", extra)
    write(tmp_path, ".github/workflows/reusable-new.yml", WORKFLOW)
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "--quiet", "-m", "second")
    return Repo(root=tmp_path, first=first, second=git(tmp_path, "rev-parse", "HEAD"))


def example(repo: Repo, *jobs: str) -> None:
    """Write ``examples/ci.yml`` with the given jobs."""
    write(repo.root, "examples/ci.yml", "on: push\njobs:\n" + "".join(jobs))


def call(uses: str, given: str = "name", secrets: str = "TOKEN") -> str:
    """Render a job calling a reusable workflow."""
    text = f"  call-{next(JOB_IDS)}:\n    uses: {BASE}/workflows/{uses}\n"
    if given:
        text += f"    with:\n      {given}: x\n"
    if secrets == "inherit":
        text += "    secrets: inherit\n"
    elif secrets:
        text += f"    secrets:\n      {secrets}: ${{{{ secrets.T }}}}\n"
    return text


def step(uses: str, given: str = "path") -> str:
    """Render a job with one step using a composite action."""
    return (
        "  steps:\n    runs-on: x\n    steps:\n"
        f"      - uses: {BASE}/actions/{uses}\n        with:\n          {given}: x\n"
    )


def run(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> tuple[int, str]:
    """Run the validator on the repository and return its code and output."""
    code = validator.main(["--repo-root", str(repo.root)])
    return code, capsys.readouterr().out


def test_valid_pins_pass(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Real SHAs with declared keys and a matching tag comment pass."""
    example(
        repo,
        call(f"reusable-demo.yml@{repo.first} # v1.0.0"),
        call(f"reusable-demo.yml@{repo.second}", given="extra", secrets="inherit"),
        step(f"demo@{repo.first} # v1.0.0"),
    )
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(0)
    assert_that(out).contains("OK: 3 lgtm-ci reference(s)")


def test_workflow_missing_at_sha_fails(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A workflow that the pinned commit does not have fails, naming the line."""
    example(repo, call(f"reusable-new.yml@{repo.first}"))
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains(
        f"examples/ci.yml:4: .github/workflows/reusable-new.yml does not exist "
        f"at {repo.first[:12]}",
    )


def test_action_missing_at_sha_fails(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An action directory without ``action.yml`` at the pin fails."""
    example(repo, step(f"absent@{repo.first}"))
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains(".github/actions/absent/action.yml does not exist")


def test_unknown_commit_fails(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A SHA that is not a local commit fails instead of passing as absent."""
    example(repo, call(f"reusable-demo.yml@{'a' * 40}"))
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("is not a local commit")


def test_tree_sha_fails(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A Git tree SHA is rejected even when the file exists inside that tree."""
    tree = git(repo.root, "rev-parse", f"{repo.first}^{{tree}}")
    example(repo, call(f"reusable-demo.yml@{tree}"))
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains(f"{tree[:12]} is not a local commit")


def test_input_missing_at_sha_fails(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An input added after the pinned commit fails at that pin."""
    example(repo, call(f"reusable-demo.yml@{repo.first}", given="extra"))
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains(
        f"`with: extra` is not an input of reusable-demo.yml@{repo.first[:12]}",
    )


def test_unknown_action_input_and_secret_fail(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An undeclared action input and an undeclared secret both fail."""
    example(
        repo,
        call(f"reusable-demo.yml@{repo.first}", secrets="OTHER"),
        step(f"demo@{repo.first}", given="nope"),
    )
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("`secrets: OTHER` is not a secret of")
    assert_that(out).contains("`with: nope` is not an input of demo@")


def test_mismatched_tag_comment_fails(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A version comment naming a tag on another commit fails."""
    example(repo, call(f"reusable-demo.yml@{repo.second} # v1.0.0"))
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains(
        f"`# v1.0.0` is {repo.first[:12]}, not the pinned {repo.second[:12]}",
    )


def test_tag_absent_locally_is_not_checked(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A version comment whose tag is not in the checkout is left alone."""
    example(repo, call(f"reusable-demo.yml@{repo.first} # v9.9.9"))
    code, _ = run(validator, repo, capsys)
    assert_that(code).is_equal_to(0)


def test_placeholder_is_checked_at_head(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A ``<sha>`` placeholder resolves at HEAD, where ``extra`` exists."""
    example(
        repo,
        call("reusable-new.yml@<sha> # vX.Y.Z"),
        call("reusable-demo.yml@<sha>", given="extra"),
        step("demo@<sha> # vX.Y.Z"),
    )
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(0)
    assert_that(out).contains("OK: 3 lgtm-ci reference(s)")


def test_placeholder_reads_head_not_the_work_tree(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An uncommitted workflow and input do not satisfy a placeholder."""
    write(repo.root, ".github/workflows/reusable-local.yml", WORKFLOW)
    example(
        repo,
        call("reusable-local.yml@<sha>"),
        step("demo@<sha>", given="nope"),
    )
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("reusable-local.yml does not exist at HEAD")
    assert_that(out).contains("`with: nope` is not an input of demo@HEAD")


def test_other_refs_fail(
    validator: ModuleType,
    repo: Repo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A branch or short SHA is neither a pin nor a placeholder."""
    example(repo, call("reusable-demo.yml@main"), step(f"demo@{repo.first[:12]}"))
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("`@main` is neither a full commit SHA nor `<sha>`")
    assert_that(out).contains("ERROR: 2 example pin problem(s)")


def test_live_examples_pass(
    validator: ModuleType,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Every reference in the repository's examples resolves at its pin."""
    shallow = subprocess.run(
        ["git", "-C", str(PROJECT_ROOT), "rev-parse", "--is-shallow-repository"],
        check=False,
        capture_output=True,
        text=True,
    )
    if shallow.returncode == 0 and shallow.stdout.strip() == "true":
        pytest.skip(
            "shallow checkout lacks historical pins; CI runs example-pins "
            "with fetch-depth: 0",
        )
    code = validator.main(["--repo-root", str(PROJECT_ROOT)])
    out = capsys.readouterr().out
    assert_that(code).is_equal_to(0)
    assert_that(out).matches(r"OK: [1-9]\d* lgtm-ci reference\(s\)")
