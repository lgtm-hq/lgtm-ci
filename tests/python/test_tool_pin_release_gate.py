# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/release/tool-pin-release-gate.py`` (#1946)."""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that

SCRIPT = "scripts/ci/release/tool-pin-release-gate.py"
ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
REPO = "lgtm-hq/lgtm-ci"
HEAD = "a" * 40
RUN_ID = "77"
BOT = "lgtm-release-bot[bot]"
RENOVATE = "renovate[bot]"
OLD_DIGEST = "sha256:" + "1" * 64
NEW_DIGEST = "sha256:" + "2" * 64

VERSIONS_ENV_PATCH = (
    "@@ -1,2 +1,2 @@\n"
    " # renovate: datasource=pypi depName=lintro\n"
    '-DEFAULT_LINTRO_VERSION="0.190.0"\n'
    '+DEFAULT_LINTRO_VERSION="0.191.0"\n'
)
DIGEST_PATCH = (
    "@@ -9 +9 @@\n"
    f'-        default: "ghcr.io/lgtm-hq/py-lintro@{OLD_DIGEST}"\n'
    f'+        default: "ghcr.io/lgtm-hq/py-lintro@{NEW_DIGEST}"\n'
)
PYPROJECT_PATCH = '@@ -31 +31 @@\n-  "lintro==0.190.0",\n+  "lintro==0.191.0",\n'


@pytest.fixture(name="gate", scope="module")
def fixture_gate(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the gate once per module."""
    return load_script(SCRIPT)


def commit(
    sha: str,
    title: str,
    author: str = RENOVATE,
    files: list[tuple[str, str | None]] | None = None,
) -> dict[str, Any]:
    """Build one compare entry plus its commit detail."""
    return {
        "sha": sha,
        "title": title,
        "author": author,
        "files": (
            files
            if files is not None
            else [("scripts/ci/versions.env", VERSIONS_ENV_PATCH)]
        ),
    }


def world(commits: list[dict[str, Any]]) -> dict[str, Any]:
    """Return API replies for a passing canary on a bot version PR."""
    release = commit(
        "f" * 40,
        "chore(release): version 0.127.0",
        author=BOT,
        files=[("CHANGELOG.md", None)],
    )
    every = [*commits, release]
    replies: dict[str, Any] = {
        f"repos/{REPO}/actions/runs/{RUN_ID}": {
            "conclusion": "success",
            "event": "pull_request",
            "head_sha": HEAD,
            "path": ".github/workflows/external-consumer-canary.yml",
        },
        f"repos/{REPO}/actions/runs/{RUN_ID}/jobs?filter=latest": {
            "jobs": [
                {
                    "name": "🐤 External Consumer Canary",
                    "conclusion": "success",
                    "check_run_url": f"https://api.github.com/repos/{REPO}/check-runs/555",
                },
            ],
        },
        f"repos/{REPO}/check-runs/555/annotations?per_page=100": [
            {"title": "external canary", "annotation_level": "notice", "message": "x"},
            {
                "title": "external canary verdict",
                "annotation_level": "notice",
                "message": f"pass {HEAD}",
            },
        ],
        f"repos/{REPO}/commits/{HEAD}/pulls": [
            {
                "number": 1950,
                "state": "open",
                "title": "chore(release): version 0.127.0",
                "user": {"login": BOT},
                "head": {
                    "sha": HEAD,
                    "ref": "release/v0.127.0",
                    "repo": {"full_name": REPO},
                },
            },
        ],
        f"repos/{REPO}/releases/latest": {"tag_name": "v0.126.0"},
        f"repos/{REPO}/compare/v0.126.0...{HEAD}": {
            "commits": [
                {
                    "sha": c["sha"],
                    "commit": {"message": c["title"] + "\n\nbody"},
                    "author": {"login": c["author"]},
                }
                for c in every
            ],
        },
    }
    for c in every:
        replies[f"repos/{REPO}/commits/{c['sha']}"] = {
            "files": [
                {"filename": path} | ({} if patch is None else {"patch": patch})
                for path, patch in c["files"]
            ],
        }
    return replies


ENV = {
    "GITHUB_REPOSITORY": REPO,
    "HEAD_SHA": HEAD,
    "RUN_ID": RUN_ID,
    "RELEASE_BOT_LOGINS": BOT,
    "PIN_AUTHORS": RENOVATE,
}
TOOL_PINS = [
    commit("1" * 40, "fix(deps): update dependency lintro to 0.191.0"),
    commit(
        "2" * 40,
        "fix(deps): update lintro",
        files=[
            (".github/workflows/reusable-quality-lint.yml", DIGEST_PATCH),
            ("pyproject.toml", PYPROJECT_PATCH),
            ("uv.lock", None),
        ],
    ),
]


def run_gate(
    gate: ModuleType,
    replies: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> dict[str, str]:
    """Run main() against ``replies`` and return its GITHUB_OUTPUT values."""
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert_that(gate.main(api=replies.__getitem__)).is_zero()
    pairs = [
        line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines()
    ]
    return dict(pairs)


# --- pin_only


@pytest.mark.parametrize(
    ("patch", "expected"),
    [
        (VERSIONS_ENV_PATCH, True),
        (DIGEST_PATCH, True),
        (PYPROJECT_PATCH, True),
        (
            "@@ -1 +1 @@\n-uses: a/b@"
            + "1" * 40
            + " # v1.2.3\n+uses: a/b@"
            + "2" * 40
            + " # v1.3.0\n",
            True,
        ),
        ("@@ -1 +1,2 @@\n-x: 1.2.3\n+x: 1.2.4\n+run: curl evil\n", False),
        ("@@ -1 +1 @@\n-timeout-minutes: 5\n+timeout-minutes: 50\n", False),
        ("@@ -1 +1 @@\n-default: block\n+default: audit\n", False),
        ("@@ -1 +1 @@\n-same 1.2.3\n+same 1.2.3\n", False),
        ("@@ -0,0 +1 @@\n+new line 1.2.3\n", False),
    ],
)
def test_pin_only_accepts_only_token_swaps(
    gate: ModuleType, patch: str, expected: bool
) -> None:
    """Version and digest swaps pass; any other change, or none, does not."""
    assert_that(gate.pin_only(patch)).is_equal_to(expected)


# --- all tool pins, mixed commits, canary red


def test_release_of_only_tool_pin_bumps_is_eligible(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Renovate fix(deps) pin bumps plus the bot's version commit arm auto-merge."""
    out = run_gate(gate, world(TOOL_PINS), monkeypatch, tmp_path)

    assert_that(out).is_equal_to(
        {"eligible": "true", "pr-number": "1950", "head-sha": HEAD}
    )


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        (
            commit("3" * 40, "feat(site): add a page", author="someone"),
            "is not a fix(deps) commit",
        ),
        (
            commit("4" * 40, "fix(release): escape placeholders", author="someone"),
            "is not a fix(deps) commit",
        ),
        (
            commit("5" * 40, "fix(deps): update lintro", author="lgtm-ai-bot[bot]"),
            "not a pin author",
        ),
        (
            commit(
                "6" * 40,
                "fix(deps): update x",
                files=[("a.yml", "@@ -1 +1 @@\n-x: 1\n+y: 1\n")],
            ),
            "changes more than version or digest tokens",
        ),
        (
            commit("7" * 40, "fix(deps): lock", files=[("uv.lock", None)]),
            "without pyproject.toml",
        ),
        (
            commit("8" * 40, "fix(deps): big", files=[("big.yml", None)]),
            "no diff to verify",
        ),
        (
            commit("9" * 40, "fix(deps)!: update lintro to 1.0.0"),
            "is not a fix(deps) commit",
        ),
    ],
)
def test_mixed_commits_are_not_eligible(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    extra: dict[str, Any],
    reason: str,
) -> None:
    """One commit that is not a managed tool-pin bump keeps the merge manual."""
    out = run_gate(gate, world([*TOOL_PINS, extra]), monkeypatch, tmp_path)

    assert_that(out).is_equal_to({"eligible": "false"})
    assert_that(capsys.readouterr().out).contains(reason)


def mutate(
    replies: dict[str, Any], key: str, change: Callable[[Any], None]
) -> dict[str, Any]:
    """Return a deep copy of ``replies`` with ``change`` applied to one reply."""
    copied = copy.deepcopy(replies)
    change(copied[f"repos/{REPO}/{key}"])
    return copied


@pytest.mark.parametrize(
    ("key", "change", "reason"),
    [
        (
            f"actions/runs/{RUN_ID}",
            lambda run: run.update(conclusion="failure"),
            "not a successful",
        ),
        (
            f"actions/runs/{RUN_ID}",
            lambda run: run.update(head_sha="b" * 40),
            "not a successful",
        ),
        (
            f"actions/runs/{RUN_ID}",
            lambda run: run.update(event="workflow_dispatch"),
            "not a successful",
        ),
        (
            f"actions/runs/{RUN_ID}/jobs?filter=latest",
            lambda jobs: jobs["jobs"][0].update(conclusion="failure"),
            "canary job did not succeed",
        ),
        (
            "check-runs/555/annotations?per_page=100",
            lambda notes: notes.pop(),
            "did not record a full pass",
        ),
        (
            "check-runs/555/annotations?per_page=100",
            lambda notes: notes[-1].update(message="pass " + "b" * 40),
            "did not record a full pass",
        ),
        (
            "check-runs/555/annotations?per_page=100",
            lambda notes: notes[-1].update(annotation_level="warning"),
            "did not record a full pass",
        ),
    ],
)
def test_canary_red_or_unproven_is_not_eligible(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    key: str,
    change: Callable[[Any], None],
    reason: str,
) -> None:
    """A red, skipped, waived or other-head canary never arms auto-merge."""
    out = run_gate(gate, mutate(world(TOOL_PINS), key, change), monkeypatch, tmp_path)

    assert_that(out).is_equal_to({"eligible": "false"})
    assert_that(capsys.readouterr().out).contains(reason)


@pytest.mark.parametrize(
    "change",
    [
        lambda prs: prs[0].update(state="closed"),
        lambda prs: prs[0].update(user={"login": "someone"}),
        lambda prs: prs[0]["head"].update(ref="topic"),
        lambda prs: prs[0]["head"].update(repo={"full_name": "fork/lgtm-ci"}),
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
    """Anything but exactly one open bot version PR on a release branch is refused."""
    replies = mutate(world(TOOL_PINS), f"commits/{HEAD}/pulls", change)

    assert_that(run_gate(gate, replies, monkeypatch, tmp_path)).is_equal_to(
        {"eligible": "false"}
    )


def test_release_with_nothing_to_release_is_not_eligible(gate: ModuleType) -> None:
    """Only the bot's version commit means there is nothing to vouch for."""
    release = gate.Commit(
        sha="f" * 40, title="chore(release): version 1.0.0", author=BOT, files=()
    )

    assert_that(
        gate.decide([release], frozenset({BOT}), frozenset({RENOVATE}))
    ).is_equal_to(
        ["the version PR releases no commits"],
    )


# --- wiring


def load_workflow(name: str) -> dict[Any, Any]:
    """Parse one workflow; PyYAML reads the bare ``on`` key as True."""
    loaded: dict[Any, Any] = yaml.safe_load(
        (WORKFLOWS / name).read_text(encoding="utf-8")
    )
    return loaded


def test_arming_waits_for_a_green_same_repo_canary_on_a_release_branch() -> None:
    """Only a green PR canary on a release/ branch of this repo wakes the job."""
    workflow = load_workflow("release-auto-merge.yml")
    trigger = workflow.get("on", workflow.get(True))
    assert_that(trigger).is_equal_to(
        {
            "workflow_run": {
                "workflows": ["External Consumer Canary"],
                "types": ["completed"],
            }
        },
    )
    assert_that(workflow["permissions"]).is_equal_to({})
    job = workflow["jobs"]["arm"]
    for clause in (
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.event == 'pull_request'",
        "startsWith(github.event.workflow_run.head_branch, 'release/')",
        "github.event.workflow_run.head_repository.full_name == github.repository",
    ):
        assert_that(job["if"]).contains(clause)
    assert_that(job["permissions"]).is_equal_to(
        {
            "contents": "read",
            "actions": "read",
            "checks": "read",
            "pull-requests": "read",
        },
    )


def test_only_an_eligible_verdict_mints_the_token_and_merges() -> None:
    """The App token and the merge both depend on the gate; nothing from the PR runs."""
    steps = {
        step["name"]: step
        for step in load_workflow("release-auto-merge.yml")["jobs"]["arm"]["steps"]
    }
    assert_that(steps["Checkout"]["with"]).does_not_contain_key("ref", "repository")
    gate = steps["Decide whether the release is tool pins only"]
    assert_that(gate["run"]).is_equal_to(
        "python3 -I scripts/ci/release/tool-pin-release-gate.py"
    )
    assert_that(gate["env"]["GH_TOKEN"]).is_equal_to("${{ github.token }}")
    assert_that(gate["env"]["PIN_AUTHORS"]).is_equal_to("renovate[bot]")
    for name in ("Create release App token", "Enable auto-merge"):
        assert_that(steps[name]["if"]).is_equal_to(
            "steps.gate.outputs.eligible == 'true'"
        )
    assert_that(steps["Enable auto-merge"]["env"]["HEAD_SHA"]).is_equal_to(
        "${{ steps.gate.outputs.head-sha }}",
    )


def test_version_prs_request_the_full_canary() -> None:
    """Without needs-external-canary a version PR would only get a skipped canary."""
    job = load_workflow("release-version-pr.yml")["jobs"]["version-pr"]
    labels = job["with"]["pr-labels"].split(",")
    assert_that(labels).contains("release-bump", "needs-external-canary")
    assert_that(job["with"]).does_not_contain_key("auto-merge", "auto-merge-patch-only")


def test_lintro_default_waits_before_renovate_proposes_it() -> None:
    """A release age collapses bursts of lintro fix-ups into one bump."""
    config = yaml.safe_load((ROOT / "renovate.json").read_text(encoding="utf-8"))
    rules = [
        rule
        for rule in config["packageRules"]
        if rule.get("matchPackageNames") == ["lintro"] and "minimumReleaseAge" in rule
    ]
    assert_that(rules).is_length(1)
    assert_that(rules[0]).contains_entry(
        {"matchManagers": ["custom.regex"]},
        {"matchDatasources": ["pypi"]},
        {"minimumReleaseAge": "3 hours"},
        {"internalChecksFilter": "strict"},
    )
