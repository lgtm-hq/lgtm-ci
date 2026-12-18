#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Decide whether a version PR may auto-merge: tool-pin bumps only (#1946).

Runs from release-auto-merge.yml after an External Consumer Canary run
completes. It writes ``eligible=true`` (plus the PR number and head) only when
all of these hold, and otherwise explains why not without failing:

* the canary run concluded success on a pull request, for this exact head,
  and its job carries the ``external canary verdict`` notice ``pass <head>``
  (a full run with no gate failure; a skipped or waived run never emits it);
* the head belongs to one open, same-repository version PR opened by the
  release bot on a ``release/`` branch, titled ``chore(release): version X.Y.Z``;
* every commit the PR releases (since the latest release tag, apart from the
  bot's own version commit) is a ``fix(deps):`` commit by a pin author
  (Renovate) whose diff changes nothing but version and digest tokens. A lock
  file may change only beside its manifest in the same commit.

Patch and minor releases qualify alike. GitHub auto-merge then still waits for
every required check. Uses ``gh api`` with GH_TOKEN (read-only scopes).

Usage:
    python3 scripts/ci/release/tool-pin-release-gate.py
"""

# pylint: disable=invalid-name  # CLI script; hyphenated filename is the invocation contract

from __future__ import annotations

import json
import os
import posixpath
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CANARY_WORKFLOW = ".github/workflows/external-consumer-canary.yml"
CANARY_JOB = "🐤 External Consumer Canary"
VERDICT_TITLE = "external canary verdict"
SHA = re.compile(r"[0-9a-f]{40}")
PIN_TITLE = re.compile(r"fix\(deps\): \S")
RELEASE_TITLE = re.compile(r"chore\(release\): version \d+\.\d+\.\d+")
# Version and digest tokens a pin bump may change: sha256 digests, 40/64-hex
# commit or content digests, and dotted versions (optionally v-prefixed, with
# a pre-release or build suffix).
PIN_TOKEN = re.compile(
    r"sha256:[0-9a-f]{64}"
    r"|(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])"
    r"|(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])"
    r"|(?<![\w.])v?\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.]+)?(?![\w.])",
)
LOCKFILE_MANIFESTS = {"uv.lock": "pyproject.toml", "package-lock.json": "package.json"}

Api = Callable[[str], Any]


@dataclass(frozen=True)
class ChangedFile:
    """One file a commit changes, with its unified diff when GitHub sends it."""

    path: str
    patch: str | None


@dataclass(frozen=True)
class Commit:
    """One released commit."""

    sha: str
    title: str
    author: str
    files: tuple[ChangedFile, ...]


def normalize(line: str) -> str:
    """Replace every version and digest token with a placeholder."""
    return PIN_TOKEN.sub("<pin>", line)


def pin_only(patch: str) -> bool:
    """Return whether a diff changes only version and digest tokens.

    Args:
        patch: Unified diff hunks of one file.

    Returns:
        True when the removed and added lines are equal once tokens are
        normalized, and at least one line changed.
    """
    removed: list[str] = []
    added: list[str] = []
    for line in patch.splitlines():
        if line.startswith("-") and not line.startswith("---"):
            removed.append(line[1:])
        elif line.startswith("+") and not line.startswith("+++"):
            added.append(line[1:])
    if not removed or removed == added:
        return False
    return Counter(map(normalize, removed)) == Counter(map(normalize, added))


def commit_problems(commit: Commit, pin_authors: frozenset[str]) -> list[str]:
    """Return why a released commit is not a managed tool-pin bump.

    Args:
        commit: The commit.
        pin_authors: Logins allowed to author tool-pin bumps.

    Returns:
        Reasons; empty when the commit qualifies.
    """
    short = commit.sha[:8]
    problems: list[str] = []
    if not PIN_TITLE.match(commit.title):
        problems.append(f"{short} is not a fix(deps) commit: {commit.title!r}")
    if commit.author not in pin_authors:
        problems.append(
            f"{short} is by {commit.author or 'an unknown author'}, not a pin author"
        )
    if not commit.files:
        problems.append(f"{short} changes no files")
    paths = {changed.path for changed in commit.files}
    for changed in commit.files:
        manifest_name = LOCKFILE_MANIFESTS.get(posixpath.basename(changed.path))
        if manifest_name is not None:
            manifest = posixpath.join(posixpath.dirname(changed.path), manifest_name)
            if manifest not in paths:
                problems.append(f"{short} changes {changed.path} without {manifest}")
            continue
        if changed.patch is None:
            problems.append(f"{short} {changed.path}: no diff to verify")
        elif not pin_only(changed.patch):
            problems.append(
                f"{short} {changed.path} changes more than version or digest tokens"
            )
    return problems


def decide(
    commits: Iterable[Commit],
    release_bots: frozenset[str],
    pin_authors: frozenset[str],
) -> list[str]:
    """Return why the release may not auto-merge; empty means it may.

    Args:
        commits: Commits between the latest release tag and the PR head.
        release_bots: Logins of the release bot.
        pin_authors: Logins allowed to author tool-pin bumps.

    Returns:
        Reasons; empty when every released commit is a tool-pin bump.
    """
    released = [
        commit
        for commit in commits
        if not (commit.author in release_bots and RELEASE_TITLE.fullmatch(commit.title))
    ]
    if not released:
        return ["the version PR releases no commits"]
    return [
        problem
        for commit in released
        for problem in commit_problems(commit, pin_authors)
    ]


def canary_passed(annotations: Iterable[dict[str, Any]], head: str) -> bool:
    """Return whether the canary job annotated a pass for ``head``."""
    return any(
        item.get("title") == VERDICT_TITLE
        and item.get("annotation_level") == "notice"
        and str(item.get("message", "")).strip() == f"pass {head}"
        for item in annotations
    )


def pr_problems(
    pr: dict[str, Any], head: str, repo: str, release_bots: frozenset[str]
) -> list[str]:
    """Return why a pull request is not this head's version PR."""
    checks = [
        (pr.get("state") == "open", "is not open"),
        ((pr.get("head") or {}).get("sha") == head, "head is not the canary's commit"),
        (
            str((pr.get("head") or {}).get("ref", "")).startswith("release/"),
            "is not on a release/ branch",
        ),
        (
            ((pr.get("head") or {}).get("repo") or {}).get("full_name") == repo,
            "comes from another repository",
        ),
        (
            (pr.get("user") or {}).get("login") in release_bots,
            "was not opened by the release bot",
        ),
        (
            bool(RELEASE_TITLE.fullmatch(str(pr.get("title", "")))),
            "is not titled chore(release): version X.Y.Z",
        ),
    ]
    return [f"#{pr.get('number')} {reason}" for ok, reason in checks if not ok]


def gh_api(path: str) -> Any:
    """GET a GitHub API path with gh and return the parsed JSON."""
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["gh", "api", "-X", "GET", path],  # noqa: S607 - gh on PATH
        check=True,
        capture_output=True,
        timeout=60,
    )
    return json.loads(result.stdout)


def released_commits(api: Api, repo: str, head: str) -> list[Commit]:
    """Return the commits between the latest release tag and ``head``."""
    tag = api(f"repos/{repo}/releases/latest")["tag_name"]
    compare = api(f"repos/{repo}/compare/{tag}...{head}")
    commits = []
    for item in compare.get("commits", []):
        detail = api(f"repos/{repo}/commits/{item['sha']}")
        commits.append(
            Commit(
                sha=item["sha"],
                title=str(item["commit"]["message"]).split("\n", 1)[0],
                author=str((item.get("author") or {}).get("login", "")),
                files=tuple(
                    ChangedFile(path=entry["filename"], patch=entry.get("patch"))
                    for entry in detail.get("files", [])
                ),
            ),
        )
    return commits


def evaluate(api: Api, env: dict[str, str]) -> tuple[list[str], int | None]:
    """Run every check; return (reasons, PR number). No reasons means eligible."""
    repo, head, run_id = env["GITHUB_REPOSITORY"], env["HEAD_SHA"], env["RUN_ID"]
    release_bots = frozenset(env["RELEASE_BOT_LOGINS"].split(","))
    pin_authors = frozenset(env["PIN_AUTHORS"].split(","))
    if not SHA.fullmatch(head) or not run_id.isdigit():
        return ["HEAD_SHA or RUN_ID is malformed"], None
    run = api(f"repos/{repo}/actions/runs/{run_id}")
    if (
        run.get("conclusion"),
        run.get("event"),
        run.get("head_sha"),
        run.get("path"),
    ) != (
        "success",
        "pull_request",
        head,
        CANARY_WORKFLOW,
    ):
        return [
            "the canary run is not a successful pull_request run of this head"
        ], None
    jobs = api(f"repos/{repo}/actions/runs/{run_id}/jobs?filter=latest").get("jobs", [])
    job = next((item for item in jobs if item.get("name") == CANARY_JOB), None)
    if job is None or job.get("conclusion") != "success":
        return ["the canary job did not succeed"], None
    check_run = str(job.get("check_run_url", "")).rsplit("/", 1)[-1]
    annotations = api(f"repos/{repo}/check-runs/{check_run}/annotations?per_page=100")
    if not canary_passed(annotations, head):
        return [
            f"the canary did not record a full pass for {head} (skipped or waived)"
        ], None
    prs = [
        pr
        for pr in api(f"repos/{repo}/commits/{head}/pulls")
        if not pr_problems(pr, head, repo, release_bots)
    ]
    if len(prs) != 1:
        return [
            f"{len(prs)} open version PRs from the release bot have this head"
        ], None
    return (
        decide(released_commits(api, repo, head), release_bots, pin_authors),
        prs[0]["number"],
    )


def main(api: Api = gh_api) -> int:
    """Write the decision to GITHUB_OUTPUT and the step summary."""
    env = {
        key: os.environ.get(key, "")
        for key in (
            "GITHUB_REPOSITORY",
            "HEAD_SHA",
            "RUN_ID",
            "RELEASE_BOT_LOGINS",
            "PIN_AUTHORS",
        )
    }
    reasons, number = evaluate(api, env)
    eligible = not reasons and number is not None
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print(f"eligible={'true' if eligible else 'false'}", file=output)
        if eligible:
            print(f"pr-number={number}", file=output)
            print(f"head-sha={env['HEAD_SHA']}", file=output)
    lines = (
        [f"Version PR #{number} releases only tool-pin bumps; arming auto-merge."]
        if eligible
        else ["Not arming auto-merge:", *(f"- {reason}" for reason in reasons)]
    )
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as handle:
            print("## Tool-pin release auto-merge", "", *lines, sep="\n", file=handle)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
