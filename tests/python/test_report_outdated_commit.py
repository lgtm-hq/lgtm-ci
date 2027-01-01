# SPDX-License-Identifier: MIT
"""A run whose commit was replaced leaves the pull request's comment alone (#2123).

A new push cancels the run of the older commit, and that run still ends its last
jobs. The comment then belongs to the run of the newer commit. These tests call the
workflow that posts as the shell workflow does, and run its real script with the
environment of its real step. Only ``gh`` is a stand-in: it answers and keeps a log.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import publisher_run as base
import pytest
from assertpy import assert_that
from workflow_run import Scene

POSTER = base.PROJECT_ROOT / "scripts/ci/actions/post-pr-comment.sh"
OURS, NEWER = str(base.PULL_REQUEST["github.event.pull_request.head.sha"]), "c" * 40
CANCELLED = "The job was cancelled before it finished"
GH = """#!/usr/bin/env bash
printf '%s\\n' "$*" >>"$GH_LOG"
case "$*" in
*graphql*) echo '{"data":{"viewer":{"login":"bot","databaseId":1}}}' ;;
*" POST "* | *" PATCH "*) echo '{"id":99,"html_url":"https://github.com/c/99"}' ;;
*/pulls/7*) [ "$GH_HEAD" ] && printf '{"head":{"sha":"%s"},"title":"x"}' "$GH_HEAD" ;;
*/comments*) echo "$GH_COMMENTS" ;;
*) exit 1 ;;
esac
"""
EARLIER = json.dumps(
    [
        {
            "id": 5,
            "user": {"login": "bot", "id": 1},
            "body": "<!-- lgtm-ci:unit -->\nThe result of the newer commit",
        }
    ]
)


@dataclass(frozen=True)
class Posted:
    """What the script did."""

    code: int
    calls: str
    outputs: str
    page: str
    log: str


def _post(
    root: Path, result: str, head: str, comments: str = "[]", **env: str
) -> Posted:
    """Post the report of a run that ended with a result, while the head is ``head``."""
    scene = Scene(root, "reusable-test-shell.yml")
    given = {"test-suite-name": "Unit", "comment-marker": "unit", "job-result": result}
    given["results-artifact-pattern"] = "unit-results-*"
    scene.post(base.publisher_inputs({"with": given}, {}))
    (root / "bin").mkdir()
    (root / "bin" / "gh").write_text(GH)
    (root / "bin" / "gh").chmod(0o755)
    (root / "body.md").write_text(scene.comment or "")
    for name in ("log", "outputs", "page"):
        (root / name).touch()
    own = {
        "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": str(root),
        "GITHUB_STEP_SUMMARY": str(root / "page"),
        "GITHUB_OUTPUT": str(root / "outputs"),
        "GH_LOG": str(root / "log"),
        "GH_HEAD": head,
        "GH_COMMENTS": comments,
        "GH_TOKEN": "made-up",
        "PR_NUMBER": "7",
    }
    load = {"STEP": "load-file", "COMMENT_FILE": str(root / "body.md")}
    subprocess.run(["bash", str(POSTER)], env=own | load, check=True)
    lines = (root / "outputs").read_text("utf-8").splitlines()
    loaded = dict(line.split("=", 1) for line in lines if "=" in line)
    snapshot = {
        "BODY_SNAPSHOT": loaded["snapshot"],
        "BODY_SNAPSHOT_STATE": loaded["state"],
        "BODY_SNAPSHOT_BYTES": loaded["bytes"],
    }
    done = subprocess.run(
        ["bash", str(POSTER)],
        env=scene.posted | own | snapshot | env,
        capture_output=True,
        text=True,
        check=False,
    )
    told = {
        name: (root / name).read_text("utf-8") for name in ("log", "outputs", "page")
    }
    return Posted(
        done.returncode,
        told["log"],
        told["outputs"],
        told["page"],
        done.stdout + done.stderr,
    )


@pytest.mark.parametrize("comments", ["[]", EARLIER], ids=["no comment", "a comment"])
@pytest.mark.parametrize("result", ["cancelled", "failure", "skipped"])
def test_a_replaced_commit_writes_no_comment(
    tmp_path: Path, result: str, comments: str
) -> None:
    """It creates none and changes none; its own page says why."""
    done = _post(tmp_path, result, NEWER, comments)
    assert_that(done.code).described_as(done.log).is_equal_to(0)
    assert_that(done.calls).contains("/pulls/7")
    assert_that(done.calls).does_not_contain("POST").does_not_contain(
        "PATCH"
    ).does_not_contain("DELETE")
    assert_that(done.outputs).contains("action-taken=skipped")
    assert_that(done.page).contains("Replaced by a newer commit", NEWER[:7])


@pytest.mark.parametrize(
    ("comments", "write"),
    [("[]", "-X POST"), (EARLIER, "-X PATCH")],
    ids=["created", "updated"],
)
def test_a_run_cancelled_on_the_current_head_says_so(
    tmp_path: Path, comments: str, write: str
) -> None:
    """Somebody stopped it, and no other run will tell."""
    done = _post(tmp_path, "cancelled", OURS, comments)
    assert_that(done.code).described_as(done.log).is_equal_to(0)
    assert_that(done.calls).contains(write, CANCELLED)
    assert_that(done.page).is_empty()


@pytest.mark.parametrize("head", ["", "null"], ids=["no answer", "no commit"])
def test_a_head_that_cannot_be_read(tmp_path: Path, head: str) -> None:
    """Nothing is written that may be outdated, and the step says why it failed."""
    done = _post(tmp_path, "cancelled", head, EARLIER)
    assert_that(done.code).is_equal_to(1)
    assert_that(done.log).contains("Could not read the head of PR #7")
    assert_that(done.calls).does_not_contain("POST").does_not_contain(
        "PATCH"
    ).does_not_contain("DELETE")


def test_an_event_without_a_pull_request_asks_nothing(tmp_path: Path) -> None:
    """A push or a manual run knows no head to compare with."""
    done = _post(tmp_path, "cancelled", NEWER, EVENT_PULL_REQUEST_HEAD_SHA="")
    assert_that(done.code).described_as(done.log).is_equal_to(0)
    assert_that(done.calls).contains("-X POST").does_not_contain("/pulls/7")


def test_only_the_job_that_posts_reads_the_head() -> None:
    """The check needs no permission of its own; ``actions`` is for the results."""
    job = base.load(base.PUBLISHER)["jobs"]["publish-test-summary"]
    assert_that(job["permissions"]).is_equal_to(
        {"actions": "read", "contents": "read", "pull-requests": "write"}
    )
