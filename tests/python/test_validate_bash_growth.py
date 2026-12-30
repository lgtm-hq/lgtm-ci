# SPDX-License-Identifier: MIT
"""Tests for the limit on the amount of Bash under ``scripts/`` (#1424).

``scripts/ci/quality/validate_bash_growth.py`` compares a pull request with
the commit it is built on and fails when the lines of Bash code grow, unless a
maintainer set the label. Each test builds a throwaway git repository.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = "scripts/ci/quality/validate_bash_growth.py"
WORKFLOW = ".github/workflows/bash-growth.yml"
LABEL = "bash-growth-approved"
OLD = "scripts/ci/old.sh"
NEW = "scripts/ci/new.sh"
FIVE = "#!/usr/bin/env bash\n" + "make\n" * 5
IDENTITY = ("-c", "user.name=test", "-c", "user.email=test@example.invalid")
Files = dict[str, str | None]
Run = Callable[..., tuple[int, str]]


def git(repo: Path, *args: str) -> str:
    """Run git in a throwaway repository, unsigned and with a fixed identity."""
    argv = ["git", "-C", str(repo), *IDENTITY, "-c", "commit.gpgsign=false", *args]
    done = subprocess.run(
        argv, check=True, capture_output=True, text=True
    )  # noqa: S603
    return done.stdout.strip()


def commit(repo: Path, files: Files) -> None:
    """Write (or, for ``None``, delete) files and commit them all."""
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            path.unlink()
        else:
            path.write_text(text, encoding="utf-8")
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "--allow-empty", "--message", "change")


@pytest.fixture(name="check", scope="module")
def fixture_check(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the check once per module."""
    return load_script(SCRIPT_PATH)


@pytest.fixture(name="repo")
def fixture_repo(tmp_path: Path) -> Path:
    """Return a repository whose main has one Bash file of five code lines."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch=main")
    commit(repo, {OLD: FIVE, "README.md": "x\n"})
    return repo


@pytest.fixture(name="run")
def fixture_run(
    check: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Run:
    """Return a function that runs the check as a job of a given event."""

    def run(
        repo: Path,
        event: str = "pull_request",
        labels: list[str] | Exception | None = None,
    ) -> tuple[int, str]:
        """Return the exit code and what was printed; ``labels`` is GitHub's answer."""

        def api(path: str) -> Any:
            """Answer the one request the check may make."""
            assert_that(path).is_equal_to("repos/an-org/renamed-copy/pulls/7")
            if isinstance(labels, Exception):
                raise labels
            return {"labels": [{"name": name} for name in labels or []]}

        for name, value in {
            "GITHUB_ACTIONS": "true",
            "GITHUB_EVENT_NAME": event,
            "GITHUB_REPOSITORY": "an-org/renamed-copy",
            "GITHUB_SERVER_URL": "https://git.example.invalid",
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
            "PR_NUMBER": "7",
        }.items():
            monkeypatch.setenv(name, value)
        code = check.main(["--repo-root", str(repo)], api=api)
        printed = capsys.readouterr()
        return code, printed.out + printed.err

    return run


def pull_request(repo: Path, files: Files) -> None:
    """Commit files on a branch and merge it, as GitHub's test merge does."""
    git(repo, "switch", "--quiet", "--create", "change")
    commit(repo, files)
    git(repo, "switch", "--quiet", "main")
    git(repo, "merge", "--quiet", "--no-ff", "--message", "merge", "change")


@pytest.mark.parametrize(
    ("files", "growth"),
    [
        pytest.param({NEW: FIVE}, 5, id="new-file"),
        pytest.param({OLD: FIVE + "make\n"}, 1, id="longer-file"),
        pytest.param({"scripts/tool": FIVE}, 5, id="known-by-first-line"),
        pytest.param({"scripts/lib.sh": "make\n"}, 1, id="library-without-first-line"),
        pytest.param({"scripts/a.sh.in": "make\n"}, 1, id="template-by-name"),
        pytest.param({f"{OLD}.in": FIVE}, 5, id="unrelated-file-beside-a-script"),
        pytest.param({"scripts/a.zsh": "make\n"}, 1, id="zsh-by-name"),
        pytest.param({"scripts/a.ksh": "make\n"}, 1, id="ksh-by-name"),
        pytest.param({"scripts/a.SH": "make\n"}, 1, id="upper-case-name"),
        pytest.param({"scripts/a.Bash.IN": "make\n"}, 1, id="upper-case-template"),
        pytest.param({"scripts/a.v2": FIVE}, 5, id="unknown-ending"),
        pytest.param({"scripts/a.txt": FIVE}, 5, id="first-line-before-ending"),
        pytest.param({"scripts/a.sh.j2": FIVE}, 5, id="script-as-a-template"),
        pytest.param({"scripts/a.bats": FIVE}, 5, id="script-named-bats"),
        pytest.param({"scripts/a": f"\ufeff\n\n{FIVE}"}, 5, id="byte-order-mark"),
        pytest.param(
            {"scripts/a": "# MIT\n" * 5 + "\n#shellcheck disable=SC1 shell=sh\nmake\n"},
            1,
            id="directive-after-a-long-header",
        ),
        pytest.param({OLD: None, NEW: FIVE + "make\n"}, 1, id="moved-and-longer"),
        pytest.param({"scripts/ü b.sh": FIVE}, 5, id="unusual-name"),
    ],
)
def test_growth_fails(repo: Path, run: Run, files: Files, growth: int) -> None:
    """More Bash code than on the base fails and says by how much."""
    pull_request(repo, files)
    code, printed = run(repo)
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains(f"5 before, {5 + growth} after ({growth:+d})")
    listed = [line for line in printed.splitlines() if line.startswith("- ")]
    assert_that(listed).is_length(1)
    assert_that(listed[0]).ends_with(f"`: +{growth}")


@pytest.mark.parametrize(
    "files",
    [
        pytest.param({"README.md": "y\n"}, id="no-bash"),
        pytest.param({OLD: FIVE + "\n  # why\n\t\n"}, id="comments-and-blank-lines"),
        pytest.param({OLD: None, "scripts/lib/moved.sh": FIVE}, id="moved"),
        pytest.param({OLD: None, NEW: FIVE}, id="as-much-removed"),
        pytest.param({OLD: "make\n"}, id="smaller"),
        pytest.param({OLD: None}, id="last-bash-gone"),
        pytest.param({"scripts/a.py": "#!/usr/bin/env python3\nx = 1\n"}, id="python"),
        pytest.param({"scripts/a.md": f"# Use\n\n{FIVE}"}, id="quoted-in-markdown"),
        pytest.param({"scripts/a.py": f'TEXT = """\n{FIVE}'}, id="quoted-in-python"),
        pytest.param(
            {"scripts/a.txt": "# shellcheck shell=bash\nmake\n"},
            id="other-ending-before-a-directive",
        ),
        pytest.param({"scripts/a": f"text\n{FIVE}"}, id="quoted-without-ending"),
        pytest.param(
            {"scripts/a": "x = 1\n# shellcheck shell=bash\ny = 2\n"},
            id="directive-after-code",
        ),
        pytest.param(
            {"scripts/a": "#!/usr/bin/env python3\n# shellcheck shell=bash\nx = 1\n"},
            id="other-interpreter",
        ),
        pytest.param({"tests/bats/a.sh": FIVE}, id="outside-scripts"),
    ],
)
def test_no_growth_passes(repo: Path, run: Run, files: Files) -> None:
    """The same amount of Bash code or less passes without asking for labels."""
    pull_request(repo, files)
    code, printed = run(repo, labels=OSError("no request expected"))
    assert_that(printed).contains("OK")
    assert_that(code).is_equal_to(0)


def test_smaller_total_is_the_next_baseline(repo: Path, run: Run) -> None:
    """After Bash was removed, growing back to the old total fails."""
    commit(repo, {OLD: "make\n"})
    pull_request(repo, {OLD: FIVE})
    code, printed = run(repo)
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains("1 before, 5 after (+4)")


def test_message_names_files_rule_and_ways_out(repo: Path, run: Run) -> None:
    """The message lists the largest growth first, the rule and what to do."""
    pull_request(repo, {OLD: FIVE + "make\n", NEW: FIVE, "scripts/::x`.sh": "a\nb\n"})
    _, printed = run(repo)
    listed = [line for line in printed.splitlines() if line.startswith("- ")]
    assert_that(listed).is_equal_to(
        [f"- `{NEW}`: +5", "- `scripts/??x?.sh`: +2", f"- `{OLD}`: +1"]
    )
    assert_that(printed).contains("New logic is Python", "Move the logic to Python")
    assert_that(printed).contains(LABEL, "re-run this job", "upstream")
    assert_that(printed).contains("::error title=Bash growth::")
    page = "https://git.example.invalid/an-org/renamed-copy/blob/HEAD/docs/"
    link = f"{page}source-standard.md#the-amount-of-bash-does-not-grow"
    assert_that(printed.splitlines()).contains(f"The rule: {link}")


def test_label_passes_and_is_stated(repo: Path, run: Run, tmp_path: Path) -> None:
    """With the label GitHub reports now, growth passes and the numbers stay visible."""
    pull_request(repo, {NEW: FIVE})
    assert_that(run(repo, labels=["ci"])[0]).is_equal_to(1)
    code, printed = run(repo, labels=["ci", LABEL])
    assert_that(code).is_equal_to(0)
    assert_that(printed).contains(f"approved with the label `{LABEL}`", "(+5)")
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert_that(summary).contains("Ask a maintainer", "approved with the label")


def refused(answer: str) -> Exception:
    """Return the error of a gh call that GitHub answered with an error."""
    return subprocess.CalledProcessError(1, "gh", stderr=answer.encode())


@pytest.mark.parametrize(
    ("error", "advice"),
    [
        (
            refused(
                "gh: https://cdn.invalid/labels?sig=hidden (HTTP 403)\n::warning::x"
            ),
            "permission",
        ),
        (
            refused("gh: Not Found (HTTP 404)"),
            "needs the permission pull-requests: read",
        ),
        (refused("gh: API rate limit exceeded (HTTP 403)"), "re-run"),
        (refused("gh: Bad Gateway (HTTP 502)"), "re-run"),
        (subprocess.TimeoutExpired("gh", 60), "re-run"),
        (OSError("no gh"), "re-run"),
        (ValueError("not JSON"), "re-run"),
    ],
)
def test_unreadable_labels_fail(
    repo: Path, run: Run, error: Exception, advice: str
) -> None:
    """Growth never passes unread, and the advice fits the reason."""
    pull_request(repo, {NEW: FIVE})
    code, printed = run(repo, labels=error)
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains("could not read the labels", advice)
    assert_that(printed).does_not_contain("\n::warning").does_not_contain("sig=hidden")
    other = "permission" if advice == "re-run" else "re-run"
    assert_that(printed).does_not_contain(other)


@pytest.mark.parametrize("event", ["push", "merge_group", "workflow_dispatch"])
def test_other_events_show_the_total(repo: Path, run: Run, event: str) -> None:
    """Outside a pull request the total and the change are shown, not judged."""
    commit(repo, {NEW: FIVE})
    code, printed = run(repo, event=event, labels=OSError("no request expected"))
    assert_that(code).is_equal_to(0)
    assert_that(printed).contains("Not judged", event, "10 lines", "(+5 with")


@pytest.mark.parametrize(
    ("depth", "expected"),
    [(1, "check out with fetch-depth: 2"), (2, "5 before, 10 after (+5)")],
)
def test_shallow_clone(
    repo: Path, run: Run, tmp_path: Path, depth: int, expected: str
) -> None:
    """Two commits deep is enough; without the base it fails and says why."""
    pull_request(repo, {NEW: FIVE})
    clone = tmp_path / "clone"
    git(repo, "clone", "--quiet", f"--depth={depth}", repo.as_uri(), str(clone))
    code, printed = run(clone)
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains(expected)


def test_branch_checkout_fails_with_the_reason(repo: Path, run: Run) -> None:
    """The pull request's own head would hide all but its last commit."""
    commit(repo, {NEW: FIVE})
    commit(repo, {"README.md": "y\n"})
    code, printed = run(repo)
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains("not the merge commit")


@pytest.mark.usefixtures("no_github_ci")
def test_local_run_compares_with_the_merge_base(
    repo: Path,
    check: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``--base-ref`` ignores what the base gained since the branch started."""
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    git(repo, "switch", "--quiet", "--create", "change")
    commit(repo, {NEW: FIVE})
    git(repo, "switch", "--quiet", "main")
    commit(repo, {"scripts/other.sh": FIVE})
    git(repo, "switch", "--quiet", "change")
    argv = ["--repo-root", str(repo), "--base-ref"]
    assert_that(check.main([*argv, "main"])).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains("5 before, 10 after (+5)")
    assert_that(check.main([*argv, "gone"])).is_equal_to(1)
    assert_that(capsys.readouterr().err).contains("gone")


def test_workflow_runs_the_check_with_read_access_only() -> None:
    """The job gets the base commit, reads only, and judges every base branch."""
    workflow = yaml.safe_load((ROOT / WORKFLOW).read_text(encoding="utf-8"))
    triggers = workflow.get("on", workflow.get(True))
    assert_that(triggers["pull_request"]).is_equal_to(
        {"types": ["opened", "synchronize", "reopened", "edited"]}
    )
    assert_that(triggers).contains("push", "merge_group")
    assert_that(workflow["permissions"]).is_empty()
    job = workflow["jobs"]["bash-growth"]
    assert_that(job["permissions"]).is_equal_to(
        {"contents": "read", "pull-requests": "read"}
    )
    assert_that(job["if"]).contains("github.event.changes.base")
    checkout = next(s for s in job["steps"] if "actions/checkout@" in s.get("uses", ""))
    assert_that(checkout["with"]).is_equal_to(
        {"persist-credentials": False, "fetch-depth": 2}
    )
    step = next(s for s in job["steps"] if SCRIPT_PATH in s.get("run", ""))
    assert_that(step["env"]).contains_key("GH_TOKEN", "PR_NUMBER")


def test_label_and_switch_are_documented() -> None:
    """The source standard names the label and how to switch the check off."""
    text = (ROOT / "docs/source-standard.md").read_text(encoding="utf-8")
    name = yaml.safe_load((ROOT / WORKFLOW).read_text(encoding="utf-8"))["name"]
    assert_that(text).contains(LABEL, f'gh workflow disable "{name}"')
    assert_that(text).contains("**Outside the check:**", "a here-document or a revert")
    assert_that(text).contains("a template and the script generated from it both count")
    assert_that(text).contains("do not make this job a required check by itself")
