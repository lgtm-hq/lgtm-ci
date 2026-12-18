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

``disarm`` turns off auto-merge on an ineligible version PR.

Usage:
    python3 scripts/ci/release/tool-pin-release-write.py merge|disarm
"""

# pylint: disable=invalid-name  # CLI script; hyphenated filename is the invocation contract

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from typing import Any

SHA = re.compile(r"[0-9a-f]{40}")

Api = Callable[[str], Any]
Run = Callable[[list[str]], None]


def gh_api(path: str) -> Any:
    """GET a GitHub API path with gh and return the parsed JSON."""
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["gh", "api", "-X", "GET", path],  # noqa: S607 - gh on PATH
        check=True,
        capture_output=True,
        timeout=60,
    )
    return json.loads(result.stdout)


def gh(args: list[str]) -> None:
    """Run one gh write command."""
    subprocess.run(["gh", *args], check=True, timeout=60)  # noqa: S603,S607


def merge(api: Api, run: Run, env: dict[str, str]) -> str | None:
    """Merge the PR; return why not, or None after merging."""
    repo, number = env["GITHUB_REPOSITORY"], env["PR_NUMBER"]
    base, head = env["BASE_SHA"], env["HEAD_SHA"]
    if not (number.isdigit() and SHA.fullmatch(base) and SHA.fullmatch(head)):
        return "PR_NUMBER, BASE_SHA or HEAD_SHA is malformed"
    tip = api(f"repos/{repo}/git/ref/heads/{env['DEFAULT_BRANCH']}")["object"]["sha"]
    if tip != base:
        return f"{env['DEFAULT_BRANCH']} moved to {tip} after the checks"
    pr = api(f"repos/{repo}/pulls/{number}")
    if pr.get("state") != "open" or (pr.get("head") or {}).get("sha") != head:
        return "the version PR closed or its head moved after the checks"
    run(
        ["pr", "merge", number, "--repo", repo, "--squash", "--match-head-commit", head]
    )
    return None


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
            print(f"::error title=tool-pin release::not merged: {reason}")
            return 1
        print(f"merged version PR #{env['PR_NUMBER']} at {env['HEAD_SHA']}")
        return 0
    if command == "disarm":
        if not env["PR_NUMBER"].isdigit():
            print("::error title=tool-pin release::PR_NUMBER is malformed")
            return 1
        run(
            [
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
