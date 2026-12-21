#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Decide whether a version PR only releases managed tool-pin bumps (#1946).

Read-only. It writes ``action=merge`` with the PR number, head
and default-branch tip only when all of these hold; otherwise ``action=none``,
or ``action=disarm`` when the release bot itself enabled auto-merge on the
version PR (auto-merge a person enabled is never touched):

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
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
rules = importlib.import_module("tool_pin_rules")
gh_api = importlib.import_module("tool_pin_api").gh_api

CANARY_WORKFLOW = "external-consumer-canary.yml"
CANARY_JOB = "🐤 External Consumer Canary"
VERDICT_TITLE = "external canary verdict"
SHA = re.compile(r"[0-9a-f]{40}")
PIN_TITLE = re.compile(r"fix\(deps\): \S")
RELEASE_TITLE = re.compile(r"chore\(release\): version \d+\.\d+\.\d+")
WEB_FLOW = "web-flow"
# GitHub's commit endpoint pages files at 300 and the PR commits endpoint
# lists at most 250 commits: at either size the listing may be cut, so refuse.
MAX_FILES = 300
MAX_PR_COMMITS = 250
PAGE = 100
# Check-run annotations come at most 50 per page whatever per_page asks for;
# read every page (#1971), up to a bound that refuses an endless listing.
ANNOTATION_PAGE = 50
MAX_ANNOTATION_PAGES = 20
# GitHub computes mergeability lazily: re-read "unknown" with backoff.
MERGEABLE_DELAYS = (2.0, 4.0, 8.0)
SLEEP: Callable[[float], None] = time.sleep

Api = Callable[[str], Any]


class Refused(Exception):
    """A check failed; the message says which."""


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
    pr: dict[str, Any] = found[0]
    return pr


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
    if job is None or job.get("conclusion") != "success":
        raise Refused("the canary job did not succeed")
    check_run = str(job.get("check_run_url", "")).rsplit("/", 1)[-1]
    notes = check_run_annotations(
        api, f"repos/{repo}/check-runs/{check_run}/annotations"
    )
    require(
        any(
            n.get("title") == VERDICT_TITLE
            and n.get("annotation_level") == "notice"
            and str(n.get("message", "")).strip() == f"pass {head}"
            for n in notes
        ),
        f"the canary did not record a full pass for {head}"
        " (skipped, waived or nothing applicable)",
    )


def check_run_annotations(api: Api, path: str) -> list[Any]:
    """Read every page of a check run's annotations."""
    notes: list[Any] = []
    for page in range(1, MAX_ANNOTATION_PAGES + 1):
        batch = api(f"{path}?per_page={ANNOTATION_PAGE}&page={page}")
        notes.extend(batch)
        if len(batch) < ANNOTATION_PAGE:
            return notes
    raise Refused(
        f"the canary job has over {ANNOTATION_PAGE * MAX_ANNOTATION_PAGES}"
        " annotations",
    )


def check_version_commit(api: Api, env: dict[str, str], head: str, tip: str) -> None:
    """Require exactly one verified release-bot commit on top of ``tip``."""
    repo = env["GITHUB_REPOSITORY"]
    compare = api(f"repos/{repo}/compare/{tip}...{head}")
    require(
        compare.get("ahead_by") == 1 and compare.get("behind_by") == 0,
        "the version PR is not exactly one commit on the current"
        f" {env['DEFAULT_BRANCH']} tip",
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
    extra = sorted(files - allowed) or "nothing"
    require(
        files and files <= allowed,
        f"the version commit touches {extra}, not only {sorted(allowed)}",
    )


def paged(api: Api, path: str) -> list[Any]:
    """Read every page of a list endpoint, up to MAX_PR_COMMITS items."""
    items: list[Any] = []
    page = 1
    while True:
        batch = api(f"{path}?per_page={PAGE}&page={page}")
        items.extend(batch)
        if len(batch) < PAGE or len(items) >= MAX_PR_COMMITS:
            return items
        page += 1


def mergeable_state(api: Api, repo: str, number: int) -> dict[str, Any]:
    """Read the PR, re-reading while GitHub still reports mergeability unknown."""
    pr: dict[str, Any] = api(f"repos/{repo}/pulls/{number}")
    for delay in MERGEABLE_DELAYS:
        if pr.get("mergeable_state") not in (None, "unknown"):
            break
        SLEEP(delay)
        pr = api(f"repos/{repo}/pulls/{number}")
    return pr


def check_renovate_pr(api: Api, repo: str, sha: str, author: str) -> None:
    """Require ``sha`` to merge one ``author`` PR whose commits are all theirs."""
    short = sha[:8]
    pulls = [
        pr
        for pr in api(f"repos/{repo}/commits/{sha}/pulls")
        if pr.get("merge_commit_sha") == sha and pr.get("merged_at")
    ]
    require(
        len(pulls) == 1 and (pulls[0].get("user") or {}).get("login") == author,
        f"{short} is not the merge of one {author} PR",
    )
    number = pulls[0]["number"]
    commits = paged(api, f"repos/{repo}/pulls/{number}/commits")
    require(
        0 < len(commits) < MAX_PR_COMMITS,
        f"{short}: PR #{number} lists {len(commits)} commits",
    )
    for commit in commits:
        require(
            verified_by(commit, author),
            f"{short}: PR #{number} has a commit not verified as {author}'s",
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
    check_renovate_pr(api, repo, sha, author)
    paths = {entry["filename"] for entry in files}
    problems = [
        problem
        for entry in files
        for problem in rules.file_problems(
            entry["filename"],
            entry.get("patch"),
            paths,
            status=str(entry.get("status", "")),
        )
    ]
    require(not problems, f"{short}: {problems[0]}" if problems else "")


def check_released(api: Api, env: dict[str, str], tip: str) -> None:
    """Require every commit since the latest tag to be a tool-pin bump."""
    repo = env["GITHUB_REPOSITORY"]
    tag = api(f"repos/{repo}/releases/latest")["tag_name"]
    compare = api(f"repos/{repo}/compare/{tag}...{tip}")
    # The tag must be an ancestor of the tip: on diverged history the
    # listing omits the tag's own commits, so nothing below proves them.
    behind = compare.get("behind_by")
    require(
        isinstance(behind, int) and not isinstance(behind, bool) and behind == 0,
        f"{tag} is not an ancestor of {env['DEFAULT_BRANCH']} (behind_by={behind!r})",
    )
    released = compare.get("commits", [])
    require(released, f"nothing on {env['DEFAULT_BRANCH']} since {tag}")
    require(
        compare.get("total_commits") == len(released),
        "the compare listing is truncated",
    )
    for item in released:
        check_released_commit(api, env, item)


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
        pr = mergeable_state(api, repo, pr["number"])
        require(
            pr.get("mergeable_state") == "clean",
            f"GitHub reports the PR {pr.get('mergeable_state')!r}, not clean",
        )
        check_canary(api, repo, head)
        tip = api(f"repos/{repo}/git/ref/heads/{default}")["object"]["sha"]
        check_version_commit(api, env, head, tip)
        check_released(api, env, tip)
    except Refused as err:
        print(f"::notice title=tool-pin release::not merging: {err}")
        enabled_by = ((pr.get("auto_merge") or {}).get("enabled_by") or {}).get("login")
        if pr.get("auto_merge") and enabled_by != env["RELEASE_BOT"]:
            print(
                "::notice title=tool-pin release::leaving auto-merge enabled by"
                f" {enabled_by or 'someone'} alone",
            )
        disarm = bool(pr.get("auto_merge")) and enabled_by == env["RELEASE_BOT"]
        return outputs | {"action": "disarm" if disarm else "none"}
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
