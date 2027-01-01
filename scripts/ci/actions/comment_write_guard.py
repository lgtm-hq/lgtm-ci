#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Ask right before a comment is written whether this run may still write it (#2241).

Usage: python3 -I comment_write_guard.py < own-comments.json

``post-pr-comment.sh`` runs it after its last read, with its own comments of the pull
request as a JSON list. All other values come from the environment:

    LGTM_CI_SKIP_OUTDATED_COMMIT   "true": not when the head of the pull request is
                                   another one than EVENT_PULL_REQUEST_HEAD_SHA
    LGTM_CI_EXPECTED_TITLE         a title as JSON: not when it has another one now
    LGTM_CI_ONLY_OVER_FAILURE      the name of a check: only over a comment whose newest
                                   result is that this check failed
    COMMENT_ID                     the comment that would be changed, or nothing
    MARKER                         its marker
    GITHUB_REPOSITORY, PR_NUMBER   the pull request

It prints why not, or nothing when the run may write. It exits 1 when GitHub does not
say. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[1] / "lib"
for folder in (LIB, LIB / "github"):  # python3 -I leaves them off
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

failed_check: Any = import_module("report.failed_check")
launcher: Any = import_module("gh_launcher")


def main() -> int:
    """Say why the comment may not be written, if so (or filter eligible comments)."""
    env = os.environ
    name = env.get("LGTM_CI_ONLY_OVER_FAILURE", "")
    if sys.argv[1:] == ["--filter"]:
        comments = json.load(sys.stdin)
        if name:
            comments = [
                one
                for one in comments
                if failed_check.shows_failure(
                    str(one.get("body", "")), env["MARKER"], name
                )
            ]
        print(json.dumps(comments))
        return 0
    if name and not _shows_failure(env, name):
        print("no comment shows an open failure of this check, so nothing is changed")
        return 0
    ours = env.get("EVENT_PULL_REQUEST_HEAD_SHA", "")
    if env.get("LGTM_CI_SKIP_OUTDATED_COMMIT") != "true":
        ours = ""
    title = json.loads(env.get("LGTM_CI_EXPECTED_TITLE") or "null")
    if not ours and title is None:
        return 0
    now = _pull_request(f"/repos/{env['GITHUB_REPOSITORY']}/pulls/{env['PR_NUMBER']}")
    if now is None:
        return 1
    head, called = now
    if ours and head != ours:
        print(
            "Replaced by a newer commit: the comment on the pull request is left to "
            f"the run of {head[:7]}."
        )
    elif title is not None and called != title:
        print(
            "The title was changed: the comment on the pull request is left to the run "
            "of the new title."
        )
    return 0


def _shows_failure(env: Mapping[str, str], name: str) -> bool:
    """Tell whether the comment that would be changed says that this check failed."""
    mine = (
        str(one["body"])
        for one in json.load(sys.stdin)
        if str(one["id"]) == env.get("COMMENT_ID")
    )
    return any(failed_check.shows_failure(body, env["MARKER"], name) for body in mine)


def _pull_request(where: str) -> tuple[str, str] | None:
    """Return the head and the title GitHub has now, or None when it does not say."""
    asked = [launcher.RUN_GH, "api", "-H", "Accept: application/vnd.github+json", where]
    done = subprocess.run(asked, stdout=subprocess.PIPE, check=False)
    try:
        told = json.loads(done.stdout)
        head, title = told["head"]["sha"], told["title"]
    except (ValueError, LookupError, TypeError):
        return None
    known = done.returncode == 0 and re.fullmatch("[0-9a-f]{40,64}", str(head))
    return (head, title) if known else None


if __name__ == "__main__":
    sys.exit(main())
