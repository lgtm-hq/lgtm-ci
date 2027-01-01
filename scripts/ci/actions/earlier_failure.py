#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Look whether the failure of an earlier run is still on the pull request (#2241).

Usage: python3 -I earlier_failure.py

A validation posts only when it fails. The job that posts costs a runner, so after a
pass it starts only when there is something to settle. This step asks for that before
the caller's script runs, which therefore gets neither the token nor a say in it.
All values come from the environment:

    COMMENT_MARKER     marker of the comment
    VALIDATION_NAME    name of the validation, as in the heading of its comment
    PULL_REQUEST       number of the pull request
    GH_TOKEN           a token that reads

The output ``earlier-failure`` is true, false, or unknown when GitHub does not say. The
token of a job with ``contents: read`` may read the comments of a public repository, but
not those of a private one. The job that posts has the right; after a pass it then looks
itself, and it looks once more in any case before it writes.

It never fails: the answer is not the result of the validation. Standard library only.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.client import HTTPException
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:  # python3 -I leaves it off
    sys.path.insert(0, str(LIB))

failed_check: Any = import_module("report.failed_check")
github_host: Any = import_module("github_host")
#: The account of the token the publishing job posts with.
POSTER = "github-actions[bot]"
SECONDS = 10  # for one answer of GitHub
PER_PAGE = 100
PAGES = 20
#: What reading an answer of another form raises.
ODD = (AttributeError, LookupError, TypeError)


def main() -> int:
    """Write the output."""
    env = os.environ
    check = (env.get("COMMENT_MARKER", ""), env.get("VALIDATION_NAME", ""))
    try:
        found = any(
            (comment.get("user") or {}).get("login") == POSTER
            and failed_check.shows_failure(comment["body"] or "", *check)
            for comment in _comments()
        )
        answer = str(found).lower()
    except (*ODD, OSError, ValueError, HTTPException) as error:
        answer = "unknown"
        code = (
            f" (HTTP {error.code})" if isinstance(error, urllib.error.HTTPError) else ""
        )
        print(
            "Not known whether the failure of an earlier run is on the pull request: "
            f"this job could not read its comments{code}. If this run passes, the job "
            "that posts looks for it."
        )
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as file:
        file.write(f"earlier-failure={answer}\n")
    return 0


def _comments() -> Iterator[dict[str, Any]]:
    """Yield the comments of the pull request, page by page.

    Raises:
        LookupError: When there are more than anybody reads.
    """
    env = os.environ
    where = f"repos/{env['GITHUB_REPOSITORY']}/issues/{env['PULL_REQUEST']}/comments"
    for page in range(1, PAGES + 1):
        request = urllib.request.Request(
            f"{github_host.api_url()}/{where}?per_page={PER_PAGE}&page={page}",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "comments"},
        )
        # Not handed on to another server.
        request.add_unredirected_header("Authorization", f"Bearer {env['GH_TOKEN']}")
        opener = urllib.request.build_opener()
        with opener.open(request, timeout=SECONDS) as answer:
            found = json.load(answer)
        yield from found
        if len(found) < PER_PAGE:
            return
    raise LookupError("too many comments")


if __name__ == "__main__":
    sys.exit(main())
