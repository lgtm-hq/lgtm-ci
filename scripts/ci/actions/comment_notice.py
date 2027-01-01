#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Decide whether a report is posted, or a notice takes its place (#2241).

Usage: python3 -I comment_notice.py {preview|report}
       python3 -I comment_notice.py text < FILE

With ``text`` it only exits 0 when the text, which was sanitised before, is not empty
and has more than blanks, else 1: for the script that puts a frame around it, so that
both go by one rule.

It runs after the step that writes the text of the comment. When there is a text, it is
posted as it is. Otherwise a notice goes into the file, and only a comment that is
there already is changed. All values come from the environment:

    MESSAGE_FILE      the file with the text; the notice goes there
    TITLE             the name of the report, the heading of the notice
    ARTIFACT_URL      preview: the address of the artifact, or nothing
    RESOLVED          report: "true" when the caller knows that the problem is gone
    DOWNLOAD          report: outcome of the step that downloads the artifact
    EVENT_NAME, PULL_REQUEST, HEAD_REPOSITORY, GITHUB_REPOSITORY   the pull request

The output ``mode`` is for the poster: upsert, settle, or skip. A notice is only for the
pull request the event names, when its branch is in this repository: for any other
event the poster would search for one. ``summary`` is the line an earlier run has in the
list of previous runs. Standard library only.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:  # python3 -I leaves it off
    sys.path.insert(0, str(LIB))

markup: Any = import_module("report.markup")
notice: Any = import_module("report.notice")
place: Any = import_module("report.place")


def _preview(env: Mapping[str, str]) -> Any:
    """Return why there is no link, or None when there is one."""
    if _has_text(env):
        return None
    given = env.get("ARTIFACT_URL", "")
    return notice.State.UNSAFE_PREVIEW if given else notice.State.NO_PREVIEW


def _report(env: Mapping[str, str]) -> Any:
    """Return why there is no report, or None when there is one."""
    if env.get("RESOLVED") == "true":
        return notice.State.PASSED
    if env.get("DOWNLOAD") != "success":
        return notice.State.UNREAD_REPORT
    return None if _has_text(env) else notice.State.NO_REPORT


def _own(env: Mapping[str, str]) -> bool:
    """Tell whether the event names a pull request from this repository."""
    return (
        env.get("EVENT_NAME") in ("pull_request", "pull_request_target")
        and bool(env.get("PULL_REQUEST"))
        and env.get("HEAD_REPOSITORY") == env.get("GITHUB_REPOSITORY")
    )


def _has_text(env: Mapping[str, str]) -> bool:
    """Tell whether the step before wrote a text for the comment."""
    file = Path(env["MESSAGE_FILE"])
    return file.is_file() and _shows(file.read_bytes())


def _shows(said: bytes) -> bool:
    """Tell whether a text has more than blanks, in any locale of the runner."""
    return bool(markup.shows(said.decode("utf-8", "replace")))


def main(argv: list[str]) -> int:
    """Write the notice, if one is needed, and how the poster is to work."""
    env = os.environ
    if argv == ["text"]:
        return 0 if _shows(sys.stdin.buffer.read()) else 1
    kinds = {"preview": _preview, "report": _report}
    if len(argv) != 1 or argv[0] not in kinds:
        print("Usage: comment_notice.py {preview|report|text}", file=sys.stderr)
        return 2
    state = kinds[argv[0]](env)
    mode, summary = "upsert", ""
    if state is not None:
        mode, summary = "settle" if _own(env) else "skip", str(state)
        said = notice.message(state, env.get("TITLE", ""))
        target = env["MESSAGE_FILE"]
        Path(target).unlink(missing_ok=True)  # what is there is not to be posted
        place.send(said, comment=target, red=False)
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as file:
        file.write(f"mode={mode}\nsummary={summary}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
