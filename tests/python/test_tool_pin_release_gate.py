# SPDX-License-Identifier: MIT
# pylint: disable=too-many-lines  # One case per gate rule over shared API fixtures.
"""Tests for the tool-pin release path (#1946): gate, write script, wiring."""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
REPO = "lgtm-hq/lgtm-ci"
HEAD = "a" * 40
TIP = "b" * 40
TAG = "v0.126.0"
BOT = "lgtm-release-bot[bot]"
RENOVATE = "renovate[bot]"
OLD = "sha256:" + "1" * 64
NEW = "sha256:" + "2" * 64
VERSIONS_ENV = (
    "@@ -1,2 +1,2 @@\n # renovate: datasource=pypi depName=lintro\n"
    '-DEFAULT_LINTRO_VERSION="0.190.0"\n+DEFAULT_LINTRO_VERSION="0.191.0"'
)
IMAGE = (
    f'@@ -9 +9 @@\n-  default: "ghcr.io/lgtm-hq/py-lintro@{OLD}"\n'
    f'+  default: "ghcr.io/lgtm-hq/py-lintro@{NEW}"'
)
CANARY_RUNS_PATH = (
    f"repos/{REPO}/actions/workflows/external-consumer-canary.yml/runs"
    f"?head_sha={HEAD}&event=pull_request&per_page=100"
)
ENV = {
    "GITHUB_REPOSITORY": REPO,
    "HEAD_SHA": HEAD,
    "DEFAULT_BRANCH": "main",
    "RELEASE_BOT": BOT,
    "PIN_AUTHOR": RENOVATE,
    "RELEASE_FILES": "CHANGELOG.md",
}


@pytest.fixture(name="gate", scope="module")
def fixture_gate(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the read-only gate."""
    return load_script("scripts/ci/release/tool-pin-release-gate.py")


@pytest.fixture(name="writer", scope="module")
def fixture_writer(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the write script."""
    return load_script("scripts/ci/release/tool-pin-release-write.py")


def signed(author: str) -> dict[str, Any]:
    """Commit identity fields of a GitHub-signed commit by ``author``."""
    return {
        "author": {"login": author},
        "committer": {"login": "web-flow"},
        "commit": {"message": "", "verification": {"verified": True}},
    }


def pin_commit(
    sha: str,
    title: str = "fix(deps): update lintro",
    files: list[tuple[str, str | None]] | None = None,
) -> dict[str, Any]:
    """One released Renovate commit, its single PR and that PR's commits."""
    return {
        "sha": sha,
        "title": title,
        "detail": signed(RENOVATE)
        | {
            "files": [
                {"filename": p, "status": "modified"}
                | ({} if d is None else {"patch": d})
                for p, d in files or [("scripts/ci/versions.env", VERSIONS_ENV)]
            ]
        },
        "pulls": [
            {
                "number": int(sha[0], 16) + 100,
                "merge_commit_sha": sha,
                "merged_at": "x",
                "user": {"login": RENOVATE},
            }
        ],
        "pr_commits": [signed(RENOVATE)],
    }


TOOL_PINS = [
    pin_commit("1" * 40),
    pin_commit(
        "2" * 40, files=[(".github/workflows/reusable-quality-lint.yml", IMAGE)]
    ),
]


def world(released: list[dict[str, Any]]) -> dict[str, Any]:
    """API replies for a clean, canary-passed version PR on the current tip."""
    version: dict[str, Any] = signed(BOT) | {
        "parents": [{"sha": TIP}],
        "files": [{"filename": "CHANGELOG.md"}],
    }
    version["commit"] = version["commit"] | {
        "message": "chore(release): version 0.126.1\n\nbody"
    }
    replies: dict[str, Any] = {
        f"repos/{REPO}/commits/{HEAD}/pulls": [
            {
                "number": 1950,
                "state": "open",
                "title": "chore(release): version 0.126.1",
                "user": {"login": BOT},
                "base": {"ref": "main"},
                "head": {
                    "sha": HEAD,
                    "ref": "release/v0.126.1",
                    "repo": {"full_name": REPO},
                },
            },
        ],
        f"repos/{REPO}/pulls/1950": {
            "number": 1950,
            "mergeable_state": "clean",
            "auto_merge": None,
        },
        CANARY_RUNS_PATH: {
            "workflow_runs": [{"id": 77, "conclusion": "success"}],
        },
        f"repos/{REPO}/actions/runs/77/jobs?filter=latest": {
            "jobs": [
                {
                    "name": "🐤 External Consumer Canary",
                    "conclusion": "success",
                    "check_run_url": "https://x/check-runs/555",
                }
            ],
        },
        f"repos/{REPO}/check-runs/555/annotations?per_page=50&page=1": [
            {
                "title": "external canary verdict",
                "annotation_level": "notice",
                "message": f"pass {HEAD}",
            },
        ],
        f"repos/{REPO}/git/ref/heads/main": {"object": {"sha": TIP}},
        f"repos/{REPO}/compare/{TIP}...{HEAD}": {"ahead_by": 1, "behind_by": 0},
        f"repos/{REPO}/commits/{HEAD}": version,
        f"repos/{REPO}/releases/latest": {"tag_name": TAG},
        f"repos/{REPO}/compare/{TAG}...{TIP}": {
            "behind_by": 0,
            "total_commits": len(released),
            "commits": [
                {"sha": c["sha"], "commit": {"message": c["title"] + "\n\nbody"}}
                for c in released
            ],
        },
    }
    for c in released:
        replies[f"repos/{REPO}/commits/{c['sha']}"] = c["detail"]
        replies[f"repos/{REPO}/commits/{c['sha']}/pulls"] = c["pulls"]
        number = c["pulls"][0]["number"] if c["pulls"] else 0
        replies[f"repos/{REPO}/pulls/{number}/commits?per_page=100&page=1"] = c[
            "pr_commits"
        ]
    return replies


def run_gate(
    gate: ModuleType,
    replies: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> dict[str, str]:
    """Run the gate against ``replies``; return its GITHUB_OUTPUT values."""
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert_that(gate.main(api=replies.__getitem__)).is_zero()
    return dict(
        line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines()
    )


def edit(
    replies: dict[str, Any], key: str, change: Callable[[Any], None]
) -> dict[str, Any]:
    """Return a deep copy of ``replies`` with ``change`` applied to one reply."""
    copied = copy.deepcopy(replies)
    change(copied[f"repos/{REPO}/{key}"])
    return copied


# --- all tool pins


def test_release_of_only_tool_pin_bumps_merges(
    gate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verified Renovate pin bumps under a verified version commit on the tip merge."""
    out = run_gate(gate, world(TOOL_PINS), monkeypatch, tmp_path)

    assert_that(out).is_equal_to(
        {"pr-number": "1950", "head-sha": HEAD, "action": "merge", "base-sha": TIP}
    )


# --- mixed commits


def bot_commit_in_pr(c: dict[str, Any]) -> None:
    """A Renovate PR that also carries an agent commit (the #1809 shape)."""
    c["pr_commits"].append(signed("lgtm-ai-bot[bot]"))


@pytest.mark.parametrize(
    ("commit", "reason"),
    [
        (
            pin_commit("3" * 40, title="feat(site): add a page"),
            "is not a fix(deps) commit",
        ),
        (
            pin_commit("4" * 40, title="fix(release): escape placeholders"),
            "is not a fix(deps) commit",
        ),
        (
            pin_commit("5" * 40, title="fix(deps)!: update lintro to 1.0.0"),
            "is not a fix(deps) commit",
        ),
        (
            pin_commit("6" * 40, files=[(".github/workflows/ci.yml", IMAGE)]),
            "not a managed tool-pin location",
        ),
        (
            pin_commit(
                "7" * 40,
                files=[
                    (
                        "scripts/ci/versions.env",
                        VERSIONS_ENV.replace('"0.191.0"', '"0.180.0"'),
                    )
                ],
            ),
            "downgrades a pin",
        ),
        (
            pin_commit("8" * 40, files=[("uv.lock", None)]),
            "changes without pyproject.toml",
        ),
        (
            pin_commit("9" * 40, files=[(f"f{i}.txt", "") for i in range(300)]),
            "lists 300 files",
        ),
    ],
)
def test_mixed_commits_keep_the_merge_manual(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    commit: dict[str, Any],
    reason: str,
) -> None:
    """One released commit that is not a managed tool-pin bump stops the merge."""
    out = run_gate(gate, world([*TOOL_PINS, commit]), monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("none")
    assert_that(capsys.readouterr().out).contains(reason)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (
            lambda c: c["detail"].update(author={"login": "someone"}),
            "is not a verified renovate[bot] commit",
        ),
        (
            lambda c: c["detail"]["commit"].update(verification={"verified": False}),
            "is not a verified renovate[bot] commit",
        ),
        (
            lambda c: c["detail"].update(committer={"login": "someone"}),
            "is not a verified renovate[bot] commit",
        ),
        (bot_commit_in_pr, "has a commit not verified as renovate[bot]'s"),
        (
            lambda c: c["pulls"][0].update(user={"login": "lgtm-ai-bot[bot]"}),
            "is not the merge of one renovate[bot] PR",
        ),
        (
            lambda c: c["pulls"][0].update(merge_commit_sha="f" * 40),
            "is not the merge of one renovate[bot] PR",
        ),
    ],
)
def test_renovate_identity_is_proven_per_commit_and_pr(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[dict[str, Any]], None],
    reason: str,
) -> None:
    """A forged author, an unsigned commit or a foreign PR commit stops the merge."""
    commits = copy.deepcopy(TOOL_PINS)
    change(commits[0])

    out = run_gate(gate, world(commits), monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("none")
    assert_that(capsys.readouterr().out).contains(reason)


# --- stale or forged version commit (P1, P2)


@pytest.mark.parametrize(
    ("key", "change", "reason"),
    [
        (
            f"compare/{TIP}...{HEAD}",
            lambda c: c.update(ahead_by=2),
            "not exactly one commit on the current main tip",
        ),
        (
            f"compare/{TIP}...{HEAD}",
            lambda c: c.update(behind_by=1),
            "not exactly one commit on the current main tip",
        ),
        (
            f"commits/{HEAD}",
            lambda c: c.update(parents=[{"sha": "c" * 40}]),
            "parent is not the current tip",
        ),
        (
            f"commits/{HEAD}",
            lambda c: c.update(author={"login": "someone"}),
            "not a verified release-bot commit",
        ),
        (
            f"commits/{HEAD}",
            lambda c: c["commit"].update(verification={"verified": False}),
            "not a verified release-bot commit",
        ),
        (
            f"commits/{HEAD}",
            lambda c: c["files"].append({"filename": "scripts/ci/x.sh"}),
            "touches ['scripts/ci/x.sh']",
        ),
        (
            f"compare/{TAG}...{TIP}",
            lambda c: c.update(total_commits=99),
            "compare listing is truncated",
        ),
        (
            f"compare/{TAG}...{TIP}",
            lambda c: c.update(behind_by=1),
            "is not an ancestor of main (behind_by=1)",
        ),
        (
            f"compare/{TAG}...{TIP}",
            lambda c: c.pop("behind_by"),
            "is not an ancestor of main (behind_by=None)",
        ),
        (
            f"compare/{TAG}...{TIP}",
            lambda c: c.update(behind_by=None),
            "is not an ancestor of main (behind_by=None)",
        ),
        (
            f"compare/{TAG}...{TIP}",
            lambda c: c.update(behind_by=False),
            "is not an ancestor of main (behind_by=False)",
        ),
        (
            f"compare/{TAG}...{TIP}",
            lambda c: c.update(behind_by="0"),
            "is not an ancestor of main (behind_by='0')",
        ),
        ("pulls/1950", lambda c: c.update(mergeable_state="blocked"), "not clean"),
    ],
)
def test_stale_or_forged_version_pr_is_refused(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    key: str,
    change: Callable[[Any], None],
    reason: str,
) -> None:
    """Main moved, extra commits, an unsigned or foreign version commit: no merge."""
    out = run_gate(gate, edit(world(TOOL_PINS), key, change), monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("none")
    assert_that(capsys.readouterr().out).contains(reason)


# --- canary red


@pytest.mark.parametrize(
    ("key", "change"),
    [
        (
            CANARY_RUNS_PATH.removeprefix(f"repos/{REPO}/"),
            lambda r: r["workflow_runs"][0].update(conclusion="failure"),
        ),
        (
            CANARY_RUNS_PATH.removeprefix(f"repos/{REPO}/"),
            lambda r: r["workflow_runs"][0].update(conclusion="skipped"),
        ),
        (
            CANARY_RUNS_PATH.removeprefix(f"repos/{REPO}/"),
            lambda r: r["workflow_runs"].insert(0, {"id": 78, "conclusion": None}),
        ),
        (
            "actions/runs/77/jobs?filter=latest",
            lambda r: r["jobs"][0].update(conclusion="skipped"),
        ),
        (
            "actions/runs/77/jobs?filter=latest",
            lambda r: r["jobs"][0].update(conclusion="failure"),
        ),
        ("check-runs/555/annotations?per_page=50&page=1", lambda r: r.clear()),
        (
            "check-runs/555/annotations?per_page=50&page=1",
            lambda r: r[0].update(message="pass " + "c" * 40),
        ),
        (
            "check-runs/555/annotations?per_page=50&page=1",
            lambda r: r[0].update(annotation_level="warning"),
        ),
    ],
)
def test_canary_red_or_unproven_is_refused(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    key: str,
    change: Callable[[Any], None],
) -> None:
    """A red, skipped, waived or other-head canary never leads to a merge."""
    out = run_gate(gate, edit(world(TOOL_PINS), key, change), monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("none")


def test_a_later_ignored_label_does_not_hide_the_full_pass(
    gate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Labels leave newer canary runs whose canary job was skipped (#1339)."""
    skipped = [{"id": 79, "conclusion": "skipped"}, {"id": 78, "conclusion": "success"}]
    replies = edit(
        world(TOOL_PINS),
        CANARY_RUNS_PATH.removeprefix(f"repos/{REPO}/"),
        lambda r: r["workflow_runs"].__setitem__(slice(0, 0), skipped),
    )
    replies[f"repos/{REPO}/actions/runs/78/jobs?filter=latest"] = {
        "jobs": [{"name": "🐤 External Consumer Canary", "conclusion": "skipped"}]
    }

    out = run_gate(gate, replies, monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("merge")


def test_ineligible_pr_with_auto_merge_on_is_disarmed(
    gate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Auto-merge the release bot enabled on a failing version PR is turned off."""
    replies = edit(
        world(TOOL_PINS),
        "pulls/1950",
        lambda c: c.update(auto_merge={"enabled_by": {"login": BOT}}),
    )
    replies = edit(
        replies, "check-runs/555/annotations?per_page=50&page=1", lambda r: r.clear()
    )

    out = run_gate(gate, replies, monkeypatch, tmp_path)

    assert_that(out).is_equal_to(
        {"pr-number": "1950", "head-sha": HEAD, "action": "disarm"}
    )


@pytest.mark.parametrize(
    "change",
    [
        lambda prs: prs[0].update(state="closed"),
        lambda prs: prs[0].update(user={"login": "someone"}),
        lambda prs: prs[0]["head"].update(ref="topic"),
        lambda prs: prs[0]["head"].update(repo={"full_name": "fork/lgtm-ci"}),
        lambda prs: prs[0].update(base={"ref": "next"}),
        lambda prs: prs[0].update(title="chore(release): version next"),
        lambda prs: prs.append(copy.deepcopy(prs[0])),
    ],
)
def test_only_the_bots_single_version_pr_qualifies(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    change: Callable[[Any], None],
) -> None:
    """Anything but exactly one open bot version PR into main is refused."""
    out = run_gate(
        gate,
        edit(world(TOOL_PINS), f"commits/{HEAD}/pulls", change),
        monkeypatch,
        tmp_path,
    )

    assert_that(out).is_equal_to({"action": "none"})


# --- write script: re-check right before the merge


WRITE_ENV = {
    "GITHUB_REPOSITORY": REPO,
    "DEFAULT_BRANCH": "main",
    "PR_NUMBER": "1950",
    "BASE_SHA": TIP,
    "HEAD_SHA": HEAD,
}


def run_writer(
    writer: ModuleType,
    command: str,
    replies: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[int, list[list[str]]]:
    """Run the write script; return its exit code and the gh writes it made."""
    for key, value in WRITE_ENV.items():
        monkeypatch.setenv(key, value)
    writes: list[list[str]] = []
    code = writer.main(command, api=replies.__getitem__, run=writes.append)
    return code, writes


MERGED = "d" * 40
OPEN_PR: dict[str, Any] = {
    f"repos/{REPO}/git/ref/heads/main": {"object": {"sha": TIP}},
    f"repos/{REPO}/pulls/1950": {
        "state": "open",
        "head": {"sha": HEAD},
        "merged": True,
        "merge_commit_sha": MERGED,
    },
    f"repos/{REPO}/commits/{MERGED}": {"parents": [{"sha": TIP}]},
}


def test_merge_is_a_squash_bound_to_the_checked_head(
    writer: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the tip and head unchanged, one squash merge with --match-head-commit."""
    code, writes = run_writer(writer, "merge", OPEN_PR, monkeypatch)

    assert_that(code).is_zero()
    assert_that(writes).is_equal_to(
        [
            [
                writer.RUN_GH,
                "pr",
                "merge",
                "1950",
                "--repo",
                REPO,
                "--squash",
                "--match-head-commit",
                HEAD,
                "--body",
                "Tool-pin-only release merged by release-auto-merge.yml (#1946)."
                f"\n\nRelease-Base: {TIP}",
            ]
        ]
    )


@pytest.mark.parametrize(
    ("key", "value", "reason"),
    [
        (
            f"repos/{REPO}/git/ref/heads/main",
            {"object": {"sha": "c" * 40}},
            "main moved",
        ),
        (
            f"repos/{REPO}/pulls/1950",
            {"state": "open", "head": {"sha": "c" * 40}, "merge_commit_sha": None},
            "head moved",
        ),
        (
            f"repos/{REPO}/pulls/1950",
            {"state": "closed", "head": {"sha": HEAD}},
            "closed",
        ),
    ],
)
def test_merge_refuses_when_main_or_the_head_moved(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    writer: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    key: str,
    value: dict[str, Any],
    reason: str,
) -> None:
    """A feat landing on main after the checks, or a refreshed head, stops the merge."""
    code, writes = run_writer(writer, "merge", OPEN_PR | {key: value}, monkeypatch)

    assert_that(code).is_equal_to(1)
    assert_that(writes).is_empty()
    assert_that(capsys.readouterr().out).contains(reason)


def test_disarm_only_turns_auto_merge_off(
    writer: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """disarm makes exactly one --disable-auto call."""
    code, writes = run_writer(writer, "disarm", {}, monkeypatch)

    assert_that(code).is_zero()
    assert_that(writes).is_equal_to(
        [[writer.RUN_GH, "pr", "merge", "1950", "--repo", REPO, "--disable-auto"]]
    )


# --- wiring


def load_workflow(name: str) -> dict[Any, Any]:
    """Parse one workflow; PyYAML reads the bare ``on`` key as True."""
    loaded: dict[Any, Any] = yaml.safe_load(
        (WORKFLOWS / name).read_text(encoding="utf-8")
    )
    return loaded


def test_wakes_on_gate_or_canary_for_same_repo_release_branches() -> None:
    """Any conclusion counts (a red state may need disarming); same-repo only."""
    workflow = load_workflow("release-auto-merge.yml")
    trigger: dict[str, Any] = workflow.get("on", workflow.get(True)) or {}
    assert_that(trigger["workflow_run"]["workflows"]).is_equal_to(
        ["All Checks Gate", "External Consumer Canary"]
    )
    job = workflow["jobs"]["release"]
    assert_that(job["if"]).does_not_contain("conclusion")
    for clause in (
        "github.event.workflow_run.event == 'pull_request'",
        "startsWith(github.event.workflow_run.head_branch, 'release/')",
        "github.event.workflow_run.head_repository.full_name == github.repository",
    ):
        assert_that(job["if"]).contains(clause)
    assert_that(job["concurrency"]["group"]).does_not_contain("release-version-pr")
    assert_that(job["permissions"]).is_equal_to(
        {
            "contents": "read",
            "actions": "read",
            "checks": "read",
            "pull-requests": "read",
        },
    )


def test_writes_only_follow_the_read_only_check() -> None:
    """The App token, disarm and merge all depend on the check's action."""
    steps = {
        s["name"]: s
        for s in load_workflow("release-auto-merge.yml")["jobs"]["release"]["steps"]
    }
    assert_that(steps["Checkout"]["with"]).does_not_contain_key("ref", "repository")
    check = steps["Check the version PR"]
    assert_that(check["run"]).is_equal_to(
        "python3 -I scripts/ci/release/tool-pin-release-gate.py"
    )
    assert_that(check["env"]["GH_TOKEN"]).is_equal_to("${{ github.token }}")
    assert_that(steps["Merge version PR"]["if"]).is_equal_to(
        "steps.gate.outputs.action == 'merge'"
    )
    assert_that(steps["Merge version PR"]["run"]).ends_with(
        "tool-pin-release-write.py merge"
    )
    assert_that(steps["Merge version PR"]["env"]["BASE_SHA"]).is_equal_to(
        "${{ steps.gate.outputs.base-sha }}"
    )
    disarm = steps["Turn off auto-merge on an ineligible version PR"]
    assert_that(disarm["if"]).is_equal_to("steps.gate.outputs.action == 'disarm'")
    assert_that(disarm["run"]).ends_with("tool-pin-release-write.py disarm")


def test_version_prs_request_the_full_canary() -> None:
    """The label keeps the full canary for a version PR of another author."""
    job = load_workflow("release-version-pr.yml")["jobs"]["version-pr"]
    assert_that(job["with"]["pr-labels"].split(",")).contains(
        "release-bump", "needs-external-canary"
    )
    assert_that(job["with"]).does_not_contain_key("auto-merge", "auto-merge-patch-only")


def test_every_lintro_pypi_pin_waits_before_renovate_proposes_it() -> None:
    """A release age on all PyPI lintro pins collapses bursts of fix-ups."""
    config = yaml.safe_load((ROOT / "renovate.json").read_text(encoding="utf-8"))
    rules = [
        r
        for r in config["packageRules"]
        if "minimumReleaseAge" in r and "lintro" in r.get("matchPackageNames", [])
    ]
    assert_that(rules).is_length(1)
    assert_that(rules[0]).contains_entry(
        {"matchDatasources": ["pypi"]},
        {"matchPackageNames": ["lintro"]},
        {"minimumReleaseAge": "3 hours"},
        {"internalChecksFilter": "strict"},
    )
    assert_that(rules[0]).does_not_contain_key("matchManagers", "matchFileNames")


def test_human_auto_merge_is_never_touched(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Auto-merge a person enabled stays on even when the check fails."""
    replies = edit(
        world(TOOL_PINS),
        "pulls/1950",
        lambda c: c.update(auto_merge={"enabled_by": {"login": "a-maintainer"}}),
    )
    replies = edit(
        replies, "check-runs/555/annotations?per_page=50&page=1", lambda r: r.clear()
    )

    out = run_gate(gate, replies, monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("none")
    assert_that(capsys.readouterr().out).contains("enabled by a-maintainer alone")


def test_unknown_mergeability_is_re_read_with_backoff(
    gate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """'unknown' is re-read until GitHub settles; then the release merges."""
    replies = world(TOOL_PINS)
    states = iter(["unknown", "unknown", "clean"])
    pr_key = f"repos/{REPO}/pulls/1950"
    clean = replies[pr_key]
    delays: list[float] = []
    monkeypatch.setattr(gate, "SLEEP", delays.append)

    def api(path: str) -> Any:
        """Answer the PR read with the next mergeability state."""
        if path == pr_key:
            return clean | {"mergeable_state": next(states)}
        return replies[path]

    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    assert_that(gate.main(api=api)).is_zero()

    assert_that((tmp_path / "out").read_text(encoding="utf-8")).contains("action=merge")
    assert_that(delays).is_equal_to([2.0, 4.0])


def test_mergeability_that_stays_unknown_is_refused(
    gate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """After the backoff, a still-unknown state refuses the merge."""
    monkeypatch.setattr(gate, "SLEEP", lambda _delay: None)
    replies = edit(
        world(TOOL_PINS), "pulls/1950", lambda c: c.update(mergeable_state="unknown")
    )

    assert_that(run_gate(gate, replies, monkeypatch, tmp_path)["action"]).is_equal_to(
        "none"
    )


def test_pr_commits_are_read_on_every_page(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An agent commit on the second page of a Renovate PR is still found."""
    commits = [pin_commit("1" * 40)]
    commits[0]["pr_commits"] = [signed(RENOVATE)] * 100
    replies = world(commits)
    number = commits[0]["pulls"][0]["number"]
    replies[f"repos/{REPO}/pulls/{number}/commits?per_page=100&page=2"] = [
        signed("lgtm-ai-bot[bot]"),
    ]

    out = run_gate(gate, replies, monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("none")
    assert_that(capsys.readouterr().out).contains("has a commit not verified")


def test_a_pr_with_250_commits_is_refused(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """At GitHub's 250-commit listing cap the PR may be cut, so it is refused."""
    commits = [pin_commit("1" * 40)]
    replies = world(commits)
    number = commits[0]["pulls"][0]["number"]
    for page in (1, 2, 3):
        size = 100 if page < 3 else 50
        replies[f"repos/{REPO}/pulls/{number}/commits?per_page=100&page={page}"] = [
            signed(RENOVATE),
        ] * size

    out = run_gate(gate, replies, monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("none")
    assert_that(capsys.readouterr().out).contains("lists 250 commits")


def test_a_renamed_pin_file_is_refused(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The commit's file status reaches the rules: a rename is not a bump."""
    commits = [pin_commit("1" * 40)]
    commits[0]["detail"]["files"][0].update(
        status="renamed", previous_filename="scripts/ci/old.env"
    )

    out = run_gate(gate, world(commits), monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("none")
    assert_that(capsys.readouterr().out).contains("is renamed, not modified in place")


def test_merge_reads_the_pr_before_the_tip(
    writer: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tip is the last read before the merge call."""
    reads: list[str] = []

    def api(path: str) -> Any:
        """Record each read."""
        reads.append(path)
        return OPEN_PR[path]

    for key, value in WRITE_ENV.items():
        monkeypatch.setenv(key, value)
    assert_that(writer.main("merge", api=api, run=lambda _args: None)).is_zero()

    assert_that(reads[:2]).is_equal_to(
        [f"repos/{REPO}/pulls/1950", f"repos/{REPO}/git/ref/heads/main"],
    )


def test_a_merge_that_landed_on_another_parent_fails_red(
    writer: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A push between the tip read and the merge is named so a person stops the tag."""
    slipped = "e" * 40
    replies = OPEN_PR | {
        f"repos/{REPO}/commits/{MERGED}": {"parents": [{"sha": slipped}]},
        f"repos/{REPO}/compare/{TIP}...{slipped}": {
            "commits": [{"sha": slipped, "commit": {"message": "feat: sneak in\n"}}],
        },
    }

    code, writes = run_writer(writer, "merge", replies, monkeypatch)

    assert_that(code).is_equal_to(1)
    assert_that(writes).is_length(1)
    out = capsys.readouterr().out
    assert_that(out).starts_with("::error title=tool-pin release::merged as dddddddd")
    assert_that(out).contains("eeeeeeee 'feat: sneak in'")
    assert_that(out).contains("release-auto-tag.yml refuses to tag it")


def test_merge_requires_github_to_report_the_pr_merged(
    writer: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A merge_commit_sha alone (GitHub sets one for open PRs) is not proof."""
    reads = {"n": 0}
    open_pr = OPEN_PR[f"repos/{REPO}/pulls/1950"] | {"merged": False}

    def api(path: str) -> Any:
        """Report the PR open (merged: false) on every read."""
        reads["n"] += 1
        return open_pr if path.endswith("/pulls/1950") else OPEN_PR[path]

    for key, value in WRITE_ENV.items():
        monkeypatch.setenv(key, value)
    code = writer.main("merge", api=api, run=lambda _argv: None)

    assert_that(code).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains("does not report the PR merged")


# --- release-auto-tag: refuse to tag a bot merge that left its approved base


@pytest.fixture(name="base_check", scope="module")
def fixture_base_check(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load verify-release-base.py."""
    return load_script("scripts/ci/release/verify-release-base.py")


RELEASE = "f" * 40


def release_commit(message: str, parent: str) -> dict[str, Any]:
    """API replies for a release commit and the compare it may need."""
    return {
        f"repos/{REPO}/commits/{RELEASE}": {
            "commit": {"message": message},
            "parents": [{"sha": parent}],
        },
        f"repos/{REPO}/compare/{TIP}...{'e' * 40}": {
            "commits": [{"sha": "e" * 40, "commit": {"message": "feat: sneak in"}}],
        },
    }


def run_base_check(
    base_check: ModuleType, replies: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> int:
    """Run verify-release-base.py against ``replies``."""
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("COMMIT_SHA", RELEASE)
    code: int = base_check.main(api=replies.__getitem__)
    return code


def test_a_bot_release_on_its_approved_base_is_tagged(
    base_check: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first parent equals the Release-Base trailer: tag."""
    message = f"chore(release): version 0.127.0 (#1950)\n\nbody\n\nRelease-Base: {TIP}"

    assert_that(
        run_base_check(base_check, release_commit(message, TIP), monkeypatch)
    ).is_zero()


def test_a_human_merged_release_is_tagged_as_before(
    base_check: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No trailer: a person merged it, nothing to verify."""
    replies = release_commit("chore(release): version 0.127.0 (#1950)", "e" * 40)

    assert_that(run_base_check(base_check, replies, monkeypatch)).is_zero()
    assert_that(capsys.readouterr().out).contains("a person merged this release")


def test_a_bot_release_off_its_approved_base_is_not_tagged(
    base_check: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A push slipped in before the merge: no tag, and the commits are named."""
    message = f"chore(release): version 0.127.0\n\nRelease-Base: {TIP}"

    code = run_base_check(base_check, release_commit(message, "e" * 40), monkeypatch)

    assert_that(code).is_equal_to(1)
    out = capsys.readouterr().out
    assert_that(out).starts_with("::error title=release base::")
    assert_that(out).contains("eeeeeeee 'feat: sneak in'")
    assert_that(out).contains("Not tagging")


@pytest.mark.parametrize(
    "trailer",
    [
        "Release-Base: not-a-sha",
        f"Release-Base: {TIP}\nRelease-Base: {TIP}",
    ],
)
def test_a_malformed_release_base_is_not_tagged(
    base_check: ModuleType, monkeypatch: pytest.MonkeyPatch, trailer: str
) -> None:
    """A malformed or repeated trailer refuses the tag."""
    replies = release_commit(f"chore(release): version 0.127.0\n\n{trailer}", TIP)

    assert_that(run_base_check(base_check, replies, monkeypatch)).is_equal_to(1)


def test_tagging_waits_for_the_base_check() -> None:
    """auto-tag runs only after verify-release-base passed or was skipped."""
    jobs = load_workflow("release-auto-tag.yml")["jobs"]
    verify = jobs["verify-release-base"]
    assert_that(verify["if"]).is_equal_to("github.event_name == 'push'")
    assert_that(verify["permissions"]).is_equal_to({"contents": "read"})
    run = next(
        s for s in verify["steps"] if "verify-release-base.py" in str(s.get("run"))
    )
    assert_that(run["env"]["COMMIT_SHA"]).is_equal_to("${{ github.sha }}")
    tag = jobs["auto-tag"]
    assert_that(tag["needs"]).is_equal_to("verify-release-base")
    assert_that(tag["if"]).contains("needs.verify-release-base.result == 'success'")
    assert_that(tag["if"]).contains("needs.verify-release-base.result == 'skipped'")


# --- canary annotations past one page and the kill-switch (#1971)

ANNOTATIONS = f"repos/{REPO}/check-runs/555/annotations?per_page=50"
NOISE = {"title": "fixture", "annotation_level": "warning", "message": "x"}


def test_a_verdict_after_fifty_annotations_is_found(
    gate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """GitHub returns 50 annotations a page; the verdict on page 3 still counts."""
    replies = world(TOOL_PINS)
    verdict = replies[f"{ANNOTATIONS}&page=1"][0]
    replies[f"{ANNOTATIONS}&page=1"] = [NOISE] * 50
    replies[f"{ANNOTATIONS}&page=2"] = [NOISE] * 50
    replies[f"{ANNOTATIONS}&page=3"] = [NOISE, verdict]

    out = run_gate(gate, replies, monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("merge")


def test_an_endless_annotation_listing_is_refused(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Every page full up to the bound: refuse rather than read forever."""
    replies = world(TOOL_PINS)
    verdict = replies[f"{ANNOTATIONS}&page=1"][0]
    for page in range(1, gate.verdict.MAX_ANNOTATION_PAGES + 1):
        replies[f"{ANNOTATIONS}&page={page}"] = [NOISE] * 49 + [verdict]

    out = run_gate(gate, replies, monkeypatch, tmp_path)

    assert_that(out["action"]).is_equal_to("none")
    assert_that(capsys.readouterr().out).contains("annotations")


def test_a_repository_variable_pauses_release_merges() -> None:
    """LGTM_CI_AUTO_MERGE_RELEASES=false skips the job; unset keeps it running.

    The whole condition is pinned, so an appended ``|| true`` fails. GitHub
    compares strings case-insensitively, so ``FALSE`` pauses the job too.
    """
    job = load_workflow("release-auto-merge.yml")["jobs"]["release"]

    assert_that(job["if"]).is_equal_to(
        "github.event.workflow_run.event == 'pull_request'"
        " && startsWith(github.event.workflow_run.head_branch, 'release/')"
        " && github.event.workflow_run.head_repository.full_name == github.repository"
        " && vars.LGTM_CI_AUTO_MERGE_RELEASES != 'false'",
    )
