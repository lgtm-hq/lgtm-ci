#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Decide whether a version PR only releases managed tool-pin bumps (#1946).

Read-only. It writes ``action=merge`` with the PR number, head
and default-branch tip only when all of these hold; otherwise ``action=none``,
or ``action=disarm`` when the version PR has auto-merge on:

* the head is the release bot's one open, same-repository version PR on a
  ``release/`` branch, titled ``chore(release): version X.Y.Z``, and GitHub
  reports it mergeable (``clean``);
* the latest External Consumer Canary run for that head succeeded on a pull
  request and its job carries the ``external canary verdict`` notice
  ``pass <head>``;
* the PR is exactly one commit on top of the default branch's current tip: a
  verified release-bot commit (committer web-flow) touching only release files;
* every commit on the default branch since the latest release tag came from a
  merged Renovate PR whose commits are all Renovate's and verified, and
  changes only managed tool-pin locations by swapping versions or digests
  (``tool_pin_rules.py``).

A separate write script (tool-pin-release-write) performs the merge or disarm.

Usage:
    python3 scripts/ci/release/tool-pin-release-gate.py
"""

# pylint: disable=invalid-name  # CLI script; hyphenated filename is the invocation contract

from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
rules = importlib.import_module("tool_pin_rules")

CANARY_WORKFLOW = "external-consumer-canary.yml"
CANARY_JOB = "🐤 External Consumer Canary"
VERDICT_TITLE = "external canary verdict"
SHA = re.compile(r"[0-9a-f]{40}")
PIN_TITLE = re.compile(r"fix\(deps\): \S")
RELEASE_TITLE = re.compile(r"chore\(release\): version \d+\.\d+\.\d+")
WEB_FLOW = "web-flow"
# GitHub's compare and commit endpoints truncate at these sizes.
MAX_FILES = 300
MAX_PR_COMMITS = 250

Api = Callable[[str], Any]


class Refused(Exception):
    """A check failed; the message says which."""


def gh_api(path: str) -> Any:
    """GET a GitHub API path with gh and return the parsed JSON."""
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["gh", "api", "-X", "GET", path],  # noqa: S607 - gh on PATH
        check=True,
        capture_output=True,
        timeout=60,
    )
    return json.loads(result.stdout)


def require(ok: object, reason: str) -> None:
    """Raise Refused with ``reason`` unless ``ok``."""
    if not ok:
        raise Refused(reason)


def verified_by(detail: dict[str, Any], author: str) -> bool:
    """Return whether a commit is GitHub-signed (web-flow) and by ``author``."""
    commit = detail.get("commit") or {}
    return (
        (detail.get("author") or {}).get("login") == author
        and (detail.get("committer") or {}).get("login") == WEB_FLOW
        and (commit.get("verification") or {}).get("verified") is True
    )


def version_pr(api: Api, env: dict[str, str], head: str) -> dict[str, Any]:
    """Return the release bot's single open version PR at ``head``."""
    repo = env["GITHUB_REPOSITORY"]
    found = [
        pr
        for pr in api(f"repos/{repo}/commits/{head}/pulls")
        if pr.get("state") == "open"
        and (pr.get("head") or {}).get("sha") == head
        and str((pr.get("head") or {}).get("ref", "")).startswith("release/")
        and ((pr.get("head") or {}).get("repo") or {}).get("full_name") == repo
        and (pr.get("base") or {}).get("ref") == env["DEFAULT_BRANCH"]
        and (pr.get("user") or {}).get("login") == env["RELEASE_BOT"]
        and RELEASE_TITLE.fullmatch(str(pr.get("title", "")))
    ]
    require(
        len(found) == 1,
        f"{len(found)} open version PRs from the release bot have head {head}",
    )
    return found[0]


def check_canary(api: Api, repo: str, head: str) -> None:
    """Require a full canary pass recorded for ``head``."""
    runs = api(
        f"repos/{repo}/actions/workflows/{CANARY_WORKFLOW}/runs"
        f"?head_sha={head}&event=pull_request&per_page=1",
    ).get("workflow_runs", [])
    require(
        runs and runs[0].get("conclusion") == "success",
        "the latest canary run for this head did not succeed",
    )
    jobs = api(f"repos/{repo}/actions/runs/{runs[0]['id']}/jobs?filter=latest").get(
        "jobs", []
    )
    job = next((item for item in jobs if item.get("name") == CANARY_JOB), None)
    require(
        job and job.get("conclusion") == "success", "the canary job did not succeed"
    )
    check_run = str(job.get("check_run_url", "")).rsplit("/", 1)[-1]
    notes = api(f"repos/{repo}/check-runs/{check_run}/annotations?per_page=100")
    require(
        any(
            n.get("title") == VERDICT_TITLE
            and n.get("annotation_level") == "notice"
            and str(n.get("message", "")).strip() == f"pass {head}"
            for n in notes
        ),
        f"the canary did not record a full pass for {head} (skipped, waived or nothing applicable)",
    )


def check_version_commit(api: Api, env: dict[str, str], head: str, tip: str) -> None:
    """Require exactly one verified release-bot commit on top of ``tip``."""
    repo = env["GITHUB_REPOSITORY"]
    compare = api(f"repos/{repo}/compare/{tip}...{head}")
    require(
        compare.get("ahead_by") == 1 and compare.get("behind_by") == 0,
        f"the version PR is not exactly one commit on the current {env['DEFAULT_BRANCH']} tip",
    )
    detail = api(f"repos/{repo}/commits/{head}")
    require(
        [p.get("sha") for p in detail.get("parents", [])] == [tip],
        "the version commit's parent is not the current tip",
    )
    require(
        verified_by(detail, env["RELEASE_BOT"]),
        "the version commit is not a verified release-bot commit",
    )
    require(
        RELEASE_TITLE.fullmatch(str(detail["commit"]["message"]).split("\n", 1)[0]),
        "the version commit is not titled chore(release): version X.Y.Z",
    )
    allowed = set(env["RELEASE_FILES"].split(","))
    files = {entry["filename"] for entry in detail.get("files", [])}
    require(
        files and files <= allowed,
        f"the version commit touches {sorted(files - allowed) or 'nothing'}, not only {sorted(allowed)}",
    )


def check_released_commit(api: Api, env: dict[str, str], item: dict[str, Any]) -> None:
    """Require one released commit to be a verified Renovate tool-pin bump."""
    repo, sha, author = env["GITHUB_REPOSITORY"], item["sha"], env["PIN_AUTHOR"]
    short = sha[:8]
    title = str(item["commit"]["message"]).split("\n", 1)[0]
    require(PIN_TITLE.match(title), f"{short} is not a fix(deps) commit: {title!r}")
    detail = api(f"repos/{repo}/commits/{sha}")
    require(verified_by(detail, author), f"{short} is not a verified {author} commit")
    files = detail.get("files", [])
    require(0 < len(files) < MAX_FILES, f"{short} lists {len(files)} files")
    pulls = [
        pr
        for pr in api(f"repos/{repo}/commits/{sha}/pulls")
        if pr.get("merge_commit_sha") == sha and pr.get("merged_at")
    ]
    require(
        len(pulls) == 1 and (pulls[0].get("user") or {}).get("login") == author,
        f"{short} is not the merge of one {author} PR",
    )
    commits = api(f"repos/{repo}/pulls/{pulls[0]['number']}/commits?per_page=100")
    require(
        0 < len(commits) < MAX_PR_COMMITS,
        f"{short}: PR #{pulls[0]['number']} lists {len(commits)} commits",
    )
    for commit in commits:
        require(
            verified_by(commit, author),
            f"{short}: PR #{pulls[0]['number']} has a commit not verified as {author}'s",
        )
    paths = {entry["filename"] for entry in files}
    problems = [
        problem
        for entry in files
        for problem in rules.file_problems(entry["filename"], entry.get("patch"), paths)
    ]
    require(not problems, f"{short}: {problems[0]}" if problems else "")


def check(api: Api, env: dict[str, str]) -> dict[str, str]:
    """Run every check; return the outputs to write."""
    repo, head, default = (
        env["GITHUB_REPOSITORY"],
        env["HEAD_SHA"],
        env["DEFAULT_BRANCH"],
    )
    require(SHA.fullmatch(head), "HEAD_SHA is malformed")
    pr = version_pr(api, env, head)
    outputs = {"pr-number": str(pr["number"]), "head-sha": head}
    try:
        pr = api(f"repos/{repo}/pulls/{pr['number']}")
        require(
            pr.get("mergeable_state") == "clean",
            f"GitHub reports the PR {pr.get('mergeable_state')!r}, not clean",
        )
        check_canary(api, repo, head)
        tip = api(f"repos/{repo}/git/ref/heads/{default}")["object"]["sha"]
        check_version_commit(api, env, head, tip)
        tag = api(f"repos/{repo}/releases/latest")["tag_name"]
        compare = api(f"repos/{repo}/compare/{tag}...{tip}")
        released = compare.get("commits", [])
        require(released, f"nothing on {default} since {tag}")
        require(
            compare.get("total_commits") == len(released),
            "the compare listing is truncated",
        )
        for item in released:
            check_released_commit(api, env, item)
    except Refused as err:
        print(f"::notice title=tool-pin release::not merging: {err}")
        return outputs | {"action": "disarm" if pr.get("auto_merge") else "none"}
    return outputs | {"action": "merge", "base-sha": tip}


def main(api: Api = gh_api) -> int:
    """Write the decision; a refusal is a notice, never a red job."""
    env = {
        key: os.environ.get(key, "")
        for key in (
            "GITHUB_REPOSITORY",
            "HEAD_SHA",
            "DEFAULT_BRANCH",
            "RELEASE_BOT",
            "PIN_AUTHOR",
            "RELEASE_FILES",
        )
    }
    try:
        outputs = check(api, env)
    except Refused as err:
        outputs = {"action": "none"}
        print(f"::notice title=tool-pin release::not merging: {err}")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as handle:
        for key, value in outputs.items():
            print(f"{key}={value}", file=handle)
    print(f"tool-pin release: action={outputs['action']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
