#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Merge a checked tool-pin version PR, or turn stray auto-merge off (#1946).

The only writes of the tool-pin release path, kept apart from the read-only
``tool-pin-release-gate.py check`` so only these steps publish.

``merge`` re-reads the default-branch tip and the PR head immediately before
the call: the tip must still be BASE_SHA (the version commit's parent the
check verified) and the head HEAD_SHA. It then squash-merges with
``--match-head-commit``, which GitHub refuses when the head moved. Nothing is
left armed, and GitHub still enforces every ruleset requirement.

The squash merge body carries a ``Release-Base: <BASE_SHA>`` trailer;
release-auto-tag.yml refuses to tag a release whose first parent differs.
After the merge this step also checks the merged state and the first
parent, and fails red naming any extra commits.

``disarm`` turns off auto-merge the release bot enabled on an ineligible
version PR.

Usage:
    python3 scripts/ci/release/tool-pin-release-write.py merge|disarm
"""

# pylint: disable=invalid-name  # CLI script; hyphenated filename is the invocation contract

from __future__ import annotations

import importlib
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
api_module = importlib.import_module("tool_pin_api")
gh_api, gh, RUN_GH = api_module.gh_api, api_module.gh, api_module.RUN_GH
describe_commits, TRAILER = api_module.describe_commits, api_module.TRAILER

SHA = re.compile(r"[0-9a-f]{40}")

Api = Callable[[str], Any]
Run = Callable[[list[str]], None]


def merge(api: Api, run: Run, env: dict[str, str]) -> str | None:
    """Merge the PR; return why not, or None after merging."""
    repo, number = env["GITHUB_REPOSITORY"], env["PR_NUMBER"]
    base, head = env["BASE_SHA"], env["HEAD_SHA"]
    if not (number.isdigit() and SHA.fullmatch(base) and SHA.fullmatch(head)):
        return "PR_NUMBER, BASE_SHA or HEAD_SHA is malformed"
    # PR first, then the tip: the tip read is the last thing before the merge.
    pr = api(f"repos/{repo}/pulls/{number}")
    if pr.get("state") != "open" or (pr.get("head") or {}).get("sha") != head:
        return "the version PR closed or its head moved after the checks"
    tip = api(f"repos/{repo}/git/ref/heads/{env['DEFAULT_BRANCH']}")["object"]["sha"]
    if tip != base:
        return f"{env['DEFAULT_BRANCH']} moved to {tip} after the checks"
    run(
        [
            RUN_GH,
            "pr",
            "merge",
            number,
            "--repo",
            repo,
            "--squash",
            "--match-head-commit",
            head,
            # release-auto-tag.yml refuses to tag a release whose first parent
            # is not this approved base (verify-release-base.py).
            "--body",
            f"Tool-pin-only release merged by release-auto-merge.yml (#1946).\n\n"
            f"{TRAILER}: {base}",
        ]
    )
    return verify_merge(api, env)


def verify_merge(api: Api, env: dict[str, str]) -> str | None:
    """Return a loud reason when the merge did not land directly on BASE_SHA.

    A push to the default branch between the tip read and the merge call
    puts unchecked commits into the release; name them so a person stops the
    tag.
    """
    repo, base = env["GITHUB_REPOSITORY"], env["BASE_SHA"]
    pr = api(f"repos/{repo}/pulls/{env['PR_NUMBER']}")
    merged = pr.get("merge_commit_sha")
    if pr.get("merged") is not True or not merged:
        return "merge call returned, but GitHub does not report the PR merged"
    parents = [p.get("sha") for p in api(f"repos/{repo}/commits/{merged}")["parents"]]
    if parents[:1] == [base]:
        return None
    names = describe_commits(api, repo, base, parents[0])
    return (
        f"merged as {merged[:8]} on {parents[0][:8]}, not the checked {base[:8]}:"
        f" unchecked commits in this release: {names or 'unknown'}."
        " release-auto-tag.yml refuses to tag it; review them."
    )


def main(command: str, api: Api = gh_api, run: Run = gh) -> int:
    """Run ``merge`` or ``disarm``; annotate a refusal."""
    env = {
        key: os.environ.get(key, "")
        for key in (
            "GITHUB_REPOSITORY",
            "DEFAULT_BRANCH",
            "PR_NUMBER",
            "BASE_SHA",
            "HEAD_SHA",
        )
    }
    if command == "merge":
        reason = merge(api, run, env)
        if reason is not None:
            prefix = "" if reason.startswith("merged") else "not merged: "
            print(f"::error title=tool-pin release::{prefix}{reason}")
            return 1
        print(f"merged version PR #{env['PR_NUMBER']} at {env['HEAD_SHA']}")
        return 0
    if command == "disarm":
        if not env["PR_NUMBER"].isdigit():
            print("::error title=tool-pin release::PR_NUMBER is malformed")
            return 1
        run(
            [
                RUN_GH,
                "pr",
                "merge",
                env["PR_NUMBER"],
                "--repo",
                env["GITHUB_REPOSITORY"],
                "--disable-auto",
            ]
        )
        print(
            "::warning title=tool-pin release::auto-merge turned off on ineligible"
            f" version PR #{env['PR_NUMBER']}",
        )
        return 0
    print(f"::error::unknown command {command!r}")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
