# SPDX-License-Identifier: MIT
"""Run the action that posts comments; only ``gh`` is a stand-in (#2241).

Every step of the action runs, with its own condition and environment. So a test sees
what a workflow would write on the pull request, and how the job ends.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import mock

import publisher_run as base
from workflow_run import Scene, Stand

SCRIPTS = base.PROJECT_ROOT / "scripts/ci/actions"
STEPS = ("Detect PR number", "Load test summary body", "Post comment")
HEAD = str(base.PULL_REQUEST["github.event.pull_request.head.sha"])
EVENT = {"github.event.pull_request.number": 7.0, "github.run_id": "2"}
BOT = {"login": "github-actions[bot]", "id": 41898282, "type": "Bot"}
#: What fails is a part of the words the tool is called with.
FAILS = """#!/bin/sh
here=$(dirname "$0")
case "$*" in
*"$(cat "$here/fails")"*) echo "gh: HTTP 503" >&2; exit 1 ;;
"""
#: It writes down what is written.
GH = f"""{FAILS}*graphql*) cat "$here/viewer.json" ;;
*" -X "*) printf '%s\\n' "$@" >>"$here/written"; echo '{{"id": 5, "html_url": "x"}}' ;;
*/comments*) cat "$here/comments.json" ;;
*/pulls/7*) cat "$here/pull.json" ;;
esac
"""
MKTEMP = f"""{FAILS}*) exec {shutil.which("mktemp")} "$@" ;;
esac
"""


@dataclass(frozen=True)
class Posted:
    """What the action did: its exit code, its log, its steps and what it wrote."""

    code: int
    log: str
    written: str
    steps: Mapping[str, str]


@dataclass(frozen=True)
class Now:
    """How GitHub and the job are when the action runs.

    Attributes:
        head: The commit the pull request has.
        title: The title it has.
        fails: A part of the requests GitHub does not answer, or of the name of a
            temporary file that cannot be made.
        event: What is different in the event of the run.
    """

    head: str = HEAD
    title: str = "fix: it"
    fails: str = "(nothing)"
    event: Mapping[str, Any] | None = None


def comment(
    body: str, marker: str = "m", user: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Return a comment as GitHub lists it; each has the same number, 5."""
    return {"id": 5, "user": user or BOT, "body": f"<!-- lgtm-ci:{marker} -->\n{body}"}


def post(
    root: Path,
    told: Mapping[str, str],
    body: str,
    there: Sequence[Mapping[str, Any]] = (),
    **how: Any,
) -> Posted:
    """Post a text with these inputs of the action.

    Args:
        root: A folder of the test.
        told: The inputs of the step that uses the action.
        body: The text of the comment, which goes into its file.
        there: The comments of the pull request.
        how: What is different from ``Now()``.
    """
    now = Now(**how)
    tools = root / "tools-of-the-job"
    tools.mkdir()
    viewer = {"login": BOT["login"], "databaseId": BOT["id"]}
    for name, answer in {
        "viewer.json": {"data": {"viewer": viewer}},
        "comments.json": list(there),
        "pull.json": {"head": {"sha": now.head}, "title": now.title},
    }.items():
        (tools / name).write_text(json.dumps(answer))
    (tools / "fails").write_text(now.fails)
    for name, text in {"gh": GH, "mktemp": MKTEMP}.items():
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    path = f"{tools}{os.pathsep}{os.environ['PATH']}"
    with (
        mock.patch.dict(os.environ, {"PATH": path}),
        mock.patch.dict(base.PULL_REQUEST, EVENT | dict(now.event or {})),
    ):
        done = Scene(root / "posted", "reusable-validate.yml").action(
            "post-pr-comment",
            {name: Stand(real=True) for name in STEPS},
            lambda workspace: (workspace / "said.md").write_text(body, "utf-8"),
            **{**told, "file": "said.md"},
        )
    written = tools / "written"
    return Posted(
        int(done.result != "success"),
        done.log,
        written.read_text("utf-8") if written.exists() else "",
        done.steps,
    )
