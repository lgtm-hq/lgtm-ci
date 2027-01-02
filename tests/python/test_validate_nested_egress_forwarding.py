# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/workflows/validate_nested_egress_forwarding.py`` (#2277).

A ``reusable-*.yml`` job that calls another reusable must forward
``runner-image``, ``allowed-endpoints`` and ``allowed-endpoints-mode`` as
``inputs.<name>`` whenever both caller and callee declare them. Known gaps sit
in an exception list that may only shrink: a stale entry fails, and so does an
entry the base revision does not list.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/workflows/validate_nested_egress_forwarding.py"
LISTED = "scripts/ci/workflows/nested-egress-forwarding-exceptions.txt"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
NAMES = ("runner-image", "allowed-endpoints", "allowed-endpoints-mode")
DECLARES = "on:\n  workflow_call:\n    inputs:\n" + "".join(
    f"      {name}:\n        type: string\n        default: ''\n" for name in NAMES
)
CALLEE = DECLARES + "jobs:\n  publish:\n    runs-on: ubuntu-latest\n    steps: []\n"
FORWARDS = "".join(f"      {name}: ${{{{ inputs.{name} }}}}\n" for name in NAMES)

# Outside CI the ratchet compares only with an explicit --base-ref.
pytestmark = pytest.mark.usefixtures("no_github_ci")


@pytest.fixture(name="validator", scope="module")
def fixture_validator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the validator once per module."""
    return load_script(SCRIPT)


@pytest.fixture(name="repo")
def fixture_repo(tmp_path: Path) -> Path:
    """Return a repository root with a callee that takes all three inputs."""
    workflows = tmp_path / ".github/workflows"
    workflows.mkdir(parents=True)
    (workflows / "reusable-publish-demo.yml").write_text(CALLEE, encoding="utf-8")
    return tmp_path


def write_caller(
    repo: Path, forwards: str = FORWARDS, declares: str = DECLARES
) -> None:
    """Write ``reusable-demo.yml`` calling the publisher with the given block."""
    text = (
        declares
        + "jobs:\n  publish:\n"
        + "    uses: ./.github/workflows/reusable-publish-demo.yml\n"
        + "    with:\n"
        + "      job-name: demo\n"
        + forwards
    )
    path = repo / ".github/workflows/reusable-demo.yml"
    path.write_text(text, encoding="utf-8")


def write_exceptions(repo: Path, *lines: str) -> None:
    """Write the exception list under the repository root."""
    path = repo / LISTED
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# header\n" + "".join(f"{line}\n" for line in lines))


def run(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    *extra: str,
) -> tuple[int, str]:
    """Run the validator on a repository and return its code and output."""
    code = validator.main(["--repo-root", str(repo), *extra])
    return code, capsys.readouterr().out


def git(repo: Path, *args: str) -> None:
    """Run one git command in a test repository."""
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        + ["-c", "commit.gpgsign=false", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def test_full_forwarding_passes(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A call that forwards all three inputs as expressions passes."""
    write_caller(repo)
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(0)
    assert_that(out).contains("OK: 0 known exception(s)")


def test_missing_forward_fails_with_line(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A call without `allowed-endpoints` in `with:` fails, naming the uses line."""
    write_caller(repo, forwards=FORWARDS.replace("      allowed-endpoints: ", "#"))
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains(
        "reusable-demo.yml:15: publish does not forward `allowed-endpoints`",
    )
    assert_that(out).contains("ERROR: 1 problem(s)")


def test_literal_value_fails(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A literal instead of an `inputs.*` expression fails."""
    literal = FORWARDS.replace(
        "${{ inputs.allowed-endpoints }}",
        "api.github.com:443",
    )
    write_caller(repo, forwards=literal)
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("passes `allowed-endpoints: api.github.com:443`")


def test_longer_input_name_does_not_count(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`inputs.allowed-endpoints-mode` does not forward `allowed-endpoints`."""
    wrong = FORWARDS.replace(
        "${{ inputs.allowed-endpoints }}",
        "${{ inputs.allowed-endpoints-mode }}",
    )
    write_caller(repo, forwards=wrong)
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("not inputs.allowed-endpoints")


def test_fallback_expression_passes(validator: ModuleType) -> None:
    """An expression that falls back to the same input forwards it."""
    value = "${{ inputs.allowed-endpoints-deploy || inputs.allowed-endpoints }}"
    assert_that(validator.reads_input(value, "allowed-endpoints")).is_true()
    assert_that(validator.reads_input("inputs.runner-image", "runner-image")).is_false()


@pytest.mark.parametrize(
    "value",
    [
        "${{ 'inputs.allowed-endpoints' }}",
        "${{ 'it''s inputs.allowed-endpoints' }}",
        "inputs.allowed-endpoints ${{ true }}",
        "${{ foo.inputs.allowed-endpoints }}",
    ],
    ids=["string-literal", "escaped-quote-literal", "outside-expr", "dotted-prefix"],
)
def test_quoted_or_non_expression_reference_fails(
    validator: ModuleType,
    value: str,
) -> None:
    """String literals or text outside `${{ ... }}` do not count as forwarding."""
    assert_that(validator.reads_input(value, "allowed-endpoints")).is_false()


def test_input_the_caller_lacks_is_not_required(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Nothing needs forwarding when the caller does not declare the input."""
    declares = DECLARES.replace("      runner-image:\n", "      other:\n")
    write_caller(
        repo,
        forwards=FORWARDS.replace("      runner-image: ", "#"),
        declares=declares,
    )
    code, _ = run(validator, repo, capsys)
    assert_that(code).is_equal_to(0)


def test_input_the_callee_lacks_is_not_required(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Nothing needs forwarding when the callee does not take the input."""
    callee = repo / ".github/workflows/reusable-publish-demo.yml"
    callee.write_text(CALLEE.replace("runner-image", "other"), encoding="utf-8")
    write_caller(repo, forwards=FORWARDS.replace("      runner-image: ", "#"))
    code, _ = run(validator, repo, capsys)
    assert_that(code).is_equal_to(0)


def test_listed_violation_passes(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A violation with an exception entry passes."""
    write_caller(repo, forwards=FORWARDS.replace("      runner-image: ", "#"))
    write_exceptions(repo, "reusable-demo.yml publish runner-image known gap")
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(0)
    assert_that(out).contains("OK: 1 known exception(s)")


def test_stale_exception_fails(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An entry that no longer matches a violation fails until it is deleted."""
    write_caller(repo)
    write_exceptions(repo, "reusable-demo.yml publish runner-image fixed now")
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains(
        "stale entry `reusable-demo.yml publish runner-image`; delete it",
    )


def test_malformed_and_repeated_entries_fail(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An entry without a reason and a repeated entry both fail."""
    write_caller(repo, forwards=FORWARDS.replace("      runner-image: ", "#"))
    entry = "reusable-demo.yml publish runner-image known gap"
    write_exceptions(repo, entry, entry, "reusable-demo.yml publish")
    code, out = run(validator, repo, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("line 3: reusable-demo.yml publish runner-image is")
    assert_that(out).contains("line 4: expected 3 fields and a reason")


def test_entry_new_against_the_base_fails(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An entry the base revision does not list fails: the list only shrinks."""
    write_caller(repo)
    write_exceptions(repo)
    git(repo, "init", "--quiet")
    git(repo, "add", ".")
    git(repo, "commit", "--quiet", "-m", "base")
    write_caller(repo, forwards=FORWARDS.replace("      runner-image: ", "#"))
    write_exceptions(repo, "reusable-demo.yml publish runner-image new gap")
    code, out = run(validator, repo, capsys, "--base-ref", "HEAD")
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("new entry `reusable-demo.yml publish runner-image`")
    assert_that(out).contains("the list may only shrink")


def test_missing_base_revision_fails(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A base revision that is not in the checkout fails instead of skipping."""
    write_caller(repo)
    git(repo, "init", "--quiet")
    code, out = run(validator, repo, capsys, "--base-ref", "HEAD^1")
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("base revision HEAD^1 is not available")


def test_live_tree_passes(
    validator: ModuleType,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Every nested call in the repository forwards, with no known gap left (#2286)."""
    code, out = run(validator, PROJECT_ROOT, capsys)
    assert_that(code).is_equal_to(0)
    assert_that(out).contains("OK: 0 known exception(s)", "none stale")
