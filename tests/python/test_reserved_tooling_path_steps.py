# SPDX-License-Identifier: MIT
"""Contract tests for the reserved tooling path check (#1830).

A repository that tracks anything under ``.lgtm-ci-tooling`` fails, by name,
before anything writes to that path. A tooling checkout empties the
directory first; through a tracked symbolic link that is the directory the
link points at (``-> docs``), or the repository itself (``-> .``). So the
check runs before the first write. The owner's decision on #1851: report it
once on pull requests and at release, nowhere else. These tests pin:

- the generated check runs in exactly four jobs, right after the caller
  checkout and before the first write to ``.lgtm-ci-tooling``, with no
  ``env:`` and the checkout's own ``if:``: the ``quality`` job of
  ``reusable-quality-lint.yml`` and the ``prepare``, ``version-update-hook``
  and ``version-pr`` jobs of ``reusable-release-version-pr.yml``; no other
  job or workflow carries it;
- ``checkout-and-harden`` does not carry the check: it is loaded from the
  bootstrap tooling checkout, which has already written the path;
- ``checkout-release-base.sh`` checks the release base before it checks it
  out (its own bats file runs that);
- the step text fails on a tracked file and on a tracked symbolic link to a
  directory or to ``.``, without touching the caller's tree, and passes a
  clean commit silently.
"""

from __future__ import annotations

import os
import subprocess
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
RELEASE = WORKFLOWS / "reusable-release-version-pr.yml"
ACTION = ROOT / ".github" / "actions" / "checkout-and-harden" / "action.yml"
BASE_SCRIPT = ROOT / "scripts" / "ci" / "release" / "checkout-release-base.sh"
CHECK_SCRIPT = ".github/actions/checkout-and-harden/refuse-reserved-tooling-path.sh"
CHECK = "Refuse files under the reserved tooling path"
RESOLVE = "Resolve release base"
BASE_CHECKOUT = "Check out release base"
MARKER = "# lgtm-ci-inline:begin refuse-reserved-tooling-path"
EXTRACT = "lgtm-ci-inline:begin verify-extract-hook-tooling"
BASE = "${{ steps.base.outputs.base-sha }}"
Step = dict[str, Any]
# The only jobs that run the check (owner decision on #1851).
CHECKED_JOBS = (
    "reusable-quality-lint.yml:quality",
    "reusable-release-version-pr.yml:prepare",
    "reusable-release-version-pr.yml:version-update-hook",
    "reusable-release-version-pr.yml:version-pr",
)


def _path(step: Step) -> str:
    """Return a step's ``with.path``, or an empty string."""
    with_ = step.get("with")
    return str(with_.get("path", "")).strip() if isinstance(with_, dict) else ""


def _is_checkout(step: Step) -> bool:
    """Tell whether a step runs actions/checkout."""
    return str(step.get("uses", "")).startswith("actions/checkout@")


def _writes_tooling(step: Step) -> bool:
    """Tell whether a step writes to .lgtm-ci-tooling."""
    if _is_checkout(step) and _path(step) == ".lgtm-ci-tooling":
        return True
    if EXTRACT in str(step.get("run", "")):
        return True
    uses = str(step.get("uses", ""))
    return "download-artifact" in uses and ".lgtm-ci-tooling" in _path(step)


def placement_problem(steps: list[Step]) -> str:
    """Say why a job's check is missing or misplaced, or return ``""``.

    Args:
        steps: The job's steps.

    Returns:
        An empty string when the job writes nothing to the path, checks no
        caller out before its first write, or runs the check right after its
        first caller checkout; otherwise what is wrong.
    """
    first_write = next((i for i, s in enumerate(steps) if _writes_tooling(s)), None)
    if first_write is None:
        return ""
    callers = [
        i
        for i in range(first_write)
        if _is_checkout(steps[i]) and not _path(steps[i]).startswith(".lgtm-ci-")
    ]
    if not callers:
        return ""
    after = callers[0] + 1
    step = steps[after] if after < len(steps) else {}
    if step.get("name") != CHECK:
        return f"step {after} is not {CHECK!r}"
    return _shape_problem(step, steps[callers[0]])


def _shape_problem(step: Step, caller: Step) -> str:
    """Say what is wrong with the check step's shape, or return ``""``.

    Args:
        step: The step right after the caller checkout.
        caller: The caller checkout the check must follow.

    Returns:
        An empty string for the generated block with no extra key and the
        caller checkout's ``if:``; otherwise what is wrong.
    """
    problem = ""
    extra = sorted(set(step) - {"name", "shell", "run", "if"})
    if MARKER not in str(step.get("run", "")):
        problem = "the check is not the generated block"
    elif extra:
        problem = f"the check also sets {extra}"
    elif step.get("if") != caller.get("if"):
        problem = "the check's if: is not the caller checkout's"
    return problem


@cache
def _workflows() -> dict[str, dict[str, Any]]:
    """Return every workflow, parsed, by file name."""
    return {
        path.name: yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted(WORKFLOWS.glob("*.yml"))
    }


def _all_jobs() -> dict[str, list[Step]]:
    """Return the steps of every job of every workflow, by ``file:job``."""
    return {
        f"{name}:{job}": (spec or {}).get("steps") or []
        for name, data in _workflows().items()
        for job, spec in (data.get("jobs") or {}).items()
    }


def _is_check(step: Step) -> bool:
    """Tell whether a step is the check."""
    return step.get("name") == CHECK or MARKER in str(step.get("run", ""))


def _has_check(steps: list[Step]) -> bool:
    """Tell whether a job carries the check."""
    return any(_is_check(step) for step in steps)


def test_the_check_runs_in_exactly_the_four_jobs() -> None:
    """The lint job and the three release jobs carry it; no other job does."""
    checked = sorted(label for label, steps in _all_jobs().items() if _has_check(steps))
    assert_that(checked).is_equal_to(sorted(CHECKED_JOBS))


@pytest.mark.parametrize("label", CHECKED_JOBS)
def test_each_checked_job_runs_it_right_after_the_caller_checkout(label: str) -> None:
    """The check follows the caller checkout, before the first tooling write."""
    steps = _all_jobs()[label]
    assert_that([s for s in steps if _is_check(s)]).is_length(1)
    assert_that(any(_writes_tooling(s) for s in steps)).is_true()
    assert_that(placement_problem(steps)).described_as(label).is_empty()


CALLER = {"name": "Checkout repository", "uses": "actions/checkout@x"}
TOOLING = {
    "name": "Checkout lgtm-ci tooling",
    "uses": "actions/checkout@x",
    "with": {"path": ".lgtm-ci-tooling"},
}
GUARD = {"name": CHECK, "shell": "bash", "run": MARKER + "\n"}


@pytest.mark.parametrize(
    ("steps", "problem"),
    [
        ([CALLER, TOOLING], "is not"),
        ([CALLER, {"name": "Other", "run": "true"}, GUARD, TOOLING], "is not"),
        ([CALLER, {**GUARD, "run": "bash x.sh"}, TOOLING], "generated block"),
        ([CALLER, {**GUARD, "if": "false"}, TOOLING], "not the caller checkout's"),
        ([{**CALLER, "if": "a"}, GUARD, TOOLING], "not the caller checkout's"),
        ([{**CALLER, "if": "a"}, {**GUARD, "if": "b"}, TOOLING], "not the caller"),
        ([CALLER, {**GUARD, "env": {"COMMIT": "x"}}, TOOLING], "also sets"),
    ],
)
def test_placement_problem_names_a_missing_or_moved_check(
    steps: list[Step],
    problem: str,
) -> None:
    """The placement rule refuses a job without the check right after checkout."""
    assert_that(placement_problem(steps)).contains(problem)


def test_placement_problem_passes_a_job_without_a_caller_checkout() -> None:
    """A job that only checks the tooling out needs no check."""
    assert_that(placement_problem([TOOLING])).is_empty()
    assert_that(placement_problem([CALLER, GUARD, TOOLING])).is_empty()
    gated: list[Step] = [{**CALLER, "if": "a"}, {**GUARD, "if": "a"}, TOOLING]
    assert_that(placement_problem(gated)).is_empty()


def test_action_does_not_carry_the_late_check() -> None:
    """checkout-and-harden runs after the bootstrap write, too late to check."""
    data = yaml.safe_load(ACTION.read_text(encoding="utf-8"))
    names = [step.get("name") for step in data["runs"]["steps"]]
    assert_that(names).does_not_contain(CHECK)


def test_base_checkout_runs_the_check_before_it_checks_out() -> None:
    """checkout-release-base.sh refuses the base before its git checkout."""
    text = BASE_SCRIPT.read_text(encoding="utf-8")
    path = f'RESERVED_CHECK="$SCRIPT_DIR/../../../{CHECK_SCRIPT}"'
    call = 'rs_local_env COMMIT="$BASE_SHA" bash "$RESERVED_CHECK" || rc=$?'
    assert_that(text).contains(path, call)
    assert_that(text.index(call)).is_less_than(text.index("checkout --quiet --detach"))
    release = _workflows()[RELEASE.name]["jobs"]
    for job in ("prepare", "version-pr"):
        steps = release[job]["steps"]
        names = [step.get("name") for step in steps]
        check = names.index(BASE_CHECKOUT)
        assert_that(check).is_equal_to(names.index(RESOLVE) + 1)
        assert_that(steps[check]["env"]).is_equal_to({"BASE_SHA": BASE})


def _git(repo: Path, *args: str) -> str:
    """Run git in the repository and return its output."""
    return subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _repo(tmp_path: Path, kind: str) -> Path:
    """Return a checked-out repository; ``kind`` says what it tracks there."""
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "docs" / "guide.md").write_text("guide\n", encoding="utf-8")
    tooling = repo / ".lgtm-ci-tooling"
    if kind == "file":
        tooling.mkdir()
        (tooling / "kept.txt").write_text("x\n", encoding="utf-8")
    elif kind == "link-to-dir":
        tooling.symlink_to("docs")
    elif kind == "link-to-root":
        tooling.symlink_to(".")
    _git(repo.parent, "init", "-q", str(repo))
    # Or `commit` starts it in the background, and its files come and go
    # between two snapshots.
    _git(repo, "config", "maintenance.auto", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "one")
    return repo


def _snapshot(repo: Path) -> dict[str, bytes]:
    """Return every file under the repository, .git included, by path."""
    return {
        str(path.relative_to(repo)): path.read_bytes()
        for path in sorted(repo.rglob("*"))
        if path.is_file() and not path.is_symlink()
    }


def _texts() -> list[str]:
    """Return each distinct check text the workflows carry."""
    steps = [step for job in _all_jobs().values() for step in job]
    return sorted({str(step["run"]) for step in steps if _is_check(step)})


def _run(text: str, repo: Path) -> subprocess.CompletedProcess[str]:
    """Run a step's text in the repository, as the runner would."""
    env = {"PATH": os.environ["PATH"], "HOME": str(repo.parent)}
    return subprocess.run(
        ["bash", "-e", "-c", text],
        cwd=repo,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def test_the_copies_are_one_text() -> None:
    """The four jobs carry the same generated text, so one run covers them."""
    assert_that(_texts()).is_length(1)


@pytest.mark.parametrize(
    ("kind", "named"),
    [
        ("file", ".lgtm-ci-tooling/kept.txt"),
        ("link-to-dir", "Tracked: .lgtm-ci-tooling\n"),
        ("link-to-root", "Tracked: .lgtm-ci-tooling\n"),
    ],
)
def test_the_step_fails_by_name_and_touches_nothing(
    kind: str,
    named: str,
    tmp_path: Path,
) -> None:
    """A tracked file or symbolic link fails the step; the tree is unchanged."""
    repo = _repo(tmp_path, kind)
    before = _snapshot(repo)

    result = _run(_texts()[0], repo)

    assert_that(result.returncode).described_as(kind).is_equal_to(2)
    assert_that(result.stdout).contains("::error title=reserved tooling path::", named)
    assert_that(_snapshot(repo)).is_equal_to(before)
    assert_that(_git(repo, "status", "--porcelain")).is_empty()


def test_the_step_passes_a_clean_commit(tmp_path: Path) -> None:
    """A commit that tracks nothing there passes and prints nothing."""
    repo = _repo(tmp_path, "none")
    result = _run(_texts()[0], repo)
    assert_that(result.returncode).is_equal_to(0)
    assert_that(result.stdout + result.stderr).is_empty()
