#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Refuse to tag a bot-merged release that is not on its approved base (#1946).

release-auto-merge.yml squash-merges a tool-pin-only version PR with a
``Release-Base: <sha>`` trailer naming the default-branch commit its checks
approved. A push that lands between those checks and the merge makes the
release commit's first parent something else, so unchecked commits would be
tagged. Run before tagging: a release commit with the trailer must have that
first parent; one without it (a person merged it) passes as before.

Usage:
    python3 scripts/ci/release/verify-release-base.py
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

SHA = re.compile(r"[0-9a-f]{40}")
TRAILER_LINE = re.compile(rf"^{api_module.TRAILER}:[ \t]*(\S*)[ \t]*$", re.MULTILINE)

Api = Callable[[str], Any]


def verify(api: Api, repo: str, sha: str) -> str | None:
    """Return why ``sha`` must not be tagged, or None when it may be."""
    detail = api(f"repos/{repo}/commits/{sha}")
    bases = TRAILER_LINE.findall(str(detail["commit"]["message"]))
    if not bases:
        print(f"no {api_module.TRAILER} trailer: a person merged this release")
        return None
    if len(bases) != 1 or not SHA.fullmatch(bases[0]):
        return f"malformed {api_module.TRAILER} trailer: {bases}"
    parents = [p.get("sha") for p in detail.get("parents", [])]
    if parents[:1] == bases:
        print(f"release {sha[:8]} is on its approved base {bases[0][:8]}")
        return None
    first = parents[0] if parents else "none"
    names = api_module.describe_commits(api, repo, bases[0], first)
    return (
        f"release {sha[:8]} is on {first[:8]}, not its approved base"
        f" {bases[0][:8]}; unchecked commits: {names or 'unknown'}."
        " Not tagging; review them and tag by hand."
    )


def main(api: Api = api_module.gh_api) -> int:
    """Annotate and fail when the release must not be tagged."""
    repo, sha = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get(
        "COMMIT_SHA", ""
    )
    if not SHA.fullmatch(sha):
        print(f"::error title=release base::COMMIT_SHA {sha!r} is malformed")
        return 1
    reason = verify(api, repo, sha)
    if reason is not None:
        print(f"::error title=release base::{reason}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
