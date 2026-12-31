#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Decide whether the external consumer canary has work to do (#1339).

The canary job runs only on ``mode=full``. Any other run shows it as skipped,
never as a green check that did nothing. Other labels and forks never get
here: the ``if:`` of the workflow's decide job filters them.

Labels, branch and files are read from the pull request as it is now, not from
the event. An event that leaves the commit in place waits, for a bounded time,
until the older runs on it have decided, and skips when one of them is already
doing the same work. The pull request is read after that wait.

An API error or an unknown answer fails the job, and an older run that does not
decide in time means ``full``; neither reads as "nothing to do".

Environment variables:
    GITHUB_REPOSITORY      lgtm-ci repository
    GITHUB_RUN_ID          this run
    GITHUB_RUN_ATTEMPT     attempt; a re-run always does the work
    GH_TOKEN               token with actions, checks and pull-requests read
    EVENT_NAME             github.event_name
    EVENT_ACTION           github.event.action (pull_request)
    HEAD_SHA               pull request head of the event
    PR_NUMBER              pull request number
    PR_UPDATED_AT          when the event's pull request was last updated
    CANARY_FORCE_LABEL     label forcing a full run (default needs-external-canary)
    CANARY_RELEVANT_PATHS  space-separated path prefixes that need the canary
    GITHUB_OUTPUT          receives mode=full|skip
    GITHUB_STEP_SUMMARY    receives the reason for a skip (optional)
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "release")]
verdict = importlib.import_module("canary_verdict")
gh_api = importlib.import_module("tool_pin_api").gh_api

FORCE_LABEL = "needs-external-canary"
RELEVANT_PATHS = ".github/workflows/ .github/actions/ scripts/ci/ schemas/ examples/"
# The decide job's name in external-consumer-canary.yml (contract-tested).
DECIDE_JOB = "Decide canary run ({})"
# Events that do not bring a commit: its canary may be at work already. A pull
# request that was closed or had another head in between starts a new one.
SAME_COMMIT = ("labeled", "ready_for_review")
PAGE = 100
# GitHub lists at most 3,000 files of a pull request.
MAX_FILE_PAGES = 30
# Five minutes for older runs to decide; the job's timeout leaves room for it.
POLLS = 20
POLL_SECONDS = 15.0
# Two minutes for a newer run to start deciding, instead of a needless full run.
NEWER_POLLS = 9
# GitHub can answer with a state from before the event, such as "closed" (#2148).
STALE_POLLS = 4

Api = Callable[[str], Any]


def verified_removals(
    api: Api, pull: str, found: dict[str, Any], removed: dict[str, str]
) -> bool:
    """A deleted file links to the merge base, shared by many possible heads.

    Only the comparison of these exact commits can confirm the deletions.
    GitHub limits the comparison to 300 files. An unlisted removal needs a run.
    """
    base = found.get("base", {}).get("sha")
    if not base:
        return False
    repo = pull.rsplit("/pulls/", 1)[0]
    diff = api(f"{repo}/compare/{base}...{found['head']['sha']}?per_page=1")
    ancestor = diff["merge_base_commit"]["sha"]
    deleted = {row["filename"] for row in diff["files"] if row["status"] == "removed"}
    return deleted == removed.keys() and set(removed.values()) == {f"ref={ancestor}"}


def file_reason(
    item: dict[str, Any], prefixes: tuple[str, ...], head: str, removed: dict[str, str]
) -> str | None:
    """Check both names and record deletions to verify once after the last page."""
    for name in (item["filename"], item.get("previous_filename") or ""):
        if name.startswith(prefixes):
            return f"pull request touches {name!r}"
    if item.get("status") in ("renamed", "copied") and not item.get(
        "previous_filename"
    ):
        return "GitHub did not say where a renamed file came from"
    # Pages can come from different heads even with the right count (#2148).
    url = item.get("contents_url")
    if not isinstance(url, str) or not url:
        return "GitHub did not identify a changed file's commit"
    query = urlsplit(url).query
    if item.get("status") == "removed":
        removed[item["filename"]] = query
    elif query != f"ref={head}":
        return "GitHub listed a changed file from another commit"
    return None


def relevant_file(
    api: Api, pull: str, prefixes: tuple[str, ...], found: dict[str, Any]
) -> str | None:
    """Return why the changed files need the canary, or None when none does."""
    seen: set[str] = set()
    removed: dict[str, str] = {}
    expected = found.get("changed_files")
    for page in range(1, MAX_FILE_PAGES + 1):
        files = api(f"{pull}/files?per_page={PAGE}&page={page}")
        if not isinstance(files, list):
            raise TypeError("the changed files are not a list")
        for item in files:
            if item["filename"] in seen:
                return "GitHub repeated a changed file"
            seen.add(item["filename"])
            problem = file_reason(item, prefixes, found["head"]["sha"], removed)
            if problem:
                return problem
        if len(files) < PAGE:
            if (
                not isinstance(expected, int)
                or isinstance(expected, bool)
                or len(seen) != expected
            ):
                return "GitHub returned an inconsistent changed file count"
            if removed and not verified_removals(api, pull, found, removed):
                return "GitHub could not confirm the removed files for this commit"
            return None
    return "pull request changes more files than GitHub lists"


def work(
    api: Api, pull: str, found: dict[str, Any], env: Mapping[str, str]
) -> str | None:
    """Return why the pull request needs the canary, or None when it does not."""
    if int(env["GITHUB_RUN_ATTEMPT"]) > 1:
        return "a re-run always runs the full fixture set"
    if found["head"]["ref"].startswith("release/"):
        return "release branches always run the full fixture set"
    force = env.get("CANARY_FORCE_LABEL") or FORCE_LABEL
    if force in [label["name"] for label in found["labels"]]:
        return f"label {force} forces a full run"
    paths = env.get("CANARY_RELEVANT_PATHS") or RELEVANT_PATHS
    return relevant_file(
        api=api,
        pull=pull,
        prefixes=tuple(paths.split()),
        found=found,
    )


def run_at_work(api: Api, env: Mapping[str, str]) -> int | None:
    """Return the older run that does this run's work, once all have decided.

    That is a run of this pull request whose canary is queued or running, or
    recorded a full pass after this run was created. A pass from before it does
    not count, so a label added later still asks for a new run. If that canary
    fails or is cancelled, also when GitHub's job list still shows it running,
    the all-checks gate stays red on it: a skipped canary replaces nothing.
    """
    decided = DECIDE_JOB.format(env["PR_NUMBER"])
    repo, head, own = env["GITHUB_REPOSITORY"], env["HEAD_SHA"], env["GITHUB_RUN_ID"]
    created = api(f"repos/{repo}/actions/runs/{own}")["created_at"]
    for poll in range(POLLS):
        if poll:
            time.sleep(POLL_SECONDS)
        undecided = False
        for run in verdict.runs_on(api, repo, head):
            if run["id"] >= int(own):
                continue
            jobs = verdict.jobs_of(api, repo, run["id"])
            if jobs and decided not in jobs:
                continue  # Another pull request on this commit, or an ignored label.
            canary = jobs.get(verdict.CANARY_JOB)
            if canary is None:
                # GitHub lists the canary job only once the decide job is done.
                undecided = undecided or run["status"] != "completed"
            elif canary["status"] != "completed":
                return int(run["id"])
            elif canary["conclusion"] == "success" and canary["completed_at"] > created:
                try:
                    verdict.require_full_pass(api, repo, canary, head)
                except verdict.Unproven:
                    continue
                return int(run["id"])
        if not undecided:
            return None
    return None


def takes_over(api: Api, repo: str, run: dict[str, Any], number: str) -> bool | None:
    """Whether a newer run decides for this pull request; None while it is queued.

    A branch can have several PRs and an ignored label skips the whole run.
    """
    pulls = run.get("pull_requests")
    if run.get("conclusion") == "skipped" or (
        pulls and not any(pr["number"] == int(number) for pr in pulls)
    ):
        return False
    jobs = verdict.jobs_of(api, repo, run["id"])
    decision = jobs.get(DECIDE_JOB.format(number))
    if not decision:
        # GitHub lists a new run before its jobs.
        return False if jobs or run.get("status") == "completed" else None
    if decision.get("status") in ("queued", "waiting", "pending", "requested"):
        return None
    return (decision.get("status"), decision.get("conclusion")) in {
        ("in_progress", None),
        ("completed", "success"),
    }


def current_pull(api: Api, pull: str, env: Mapping[str, str]) -> dict[str, Any]:
    """Return the pull request, never older than the event that started the run."""
    for poll in range(STALE_POLLS):
        if poll:
            time.sleep(POLL_SECONDS)
        found: dict[str, Any] = api(pull)
        # Both are UTC in one format, so their text sorts by time.
        if found["updated_at"] >= env["PR_UPDATED_AT"]:
            return found
    raise ValueError("GitHub keeps answering with an older pull request")


def replaced(api: Api, env: Mapping[str, str], head: str) -> bool:
    """Whether a newer run took over; its decision normally waits for a runner."""
    repo, own = env["GITHUB_REPOSITORY"], int(env["GITHUB_RUN_ID"])
    for poll in range(NEWER_POLLS):
        if poll:
            time.sleep(POLL_SECONDS)
        answers = {
            takes_over(api=api, repo=repo, run=run, number=env["PR_NUMBER"])
            for run in verdict.runs_on(api, repo, head)
            if run["id"] > own
        }
        if True in answers or None not in answers:
            return True in answers
    return False


def decide(api: Api, env: Mapping[str, str]) -> tuple[str, str]:
    """Return the mode, ``full`` or ``skip``, and the reason."""
    if env["EVENT_NAME"] != "pull_request":
        return "full", f"{env['EVENT_NAME']} always runs the full fixture set"
    number, repo = env["PR_NUMBER"], env["GITHUB_REPOSITORY"]
    if not number.isdecimal():
        raise ValueError("PR_NUMBER is required for pull_request events")
    at_work = None
    if int(env["GITHUB_RUN_ATTEMPT"]) == 1 and env["EVENT_ACTION"] in SAME_COMMIT:
        at_work = run_at_work(api, env)
    pull = f"repos/{repo}/pulls/{number}"
    found = current_pull(api, pull, env)
    if found["state"] not in ("open", "closed"):
        raise ValueError(f"unknown state of pull request #{number}")
    skip = None
    head = found["head"]["sha"]
    if found["state"] == "closed":
        skip = f"pull request #{number} is closed or merged"
    # A different PR can use the same commit, including a fork (#2148).
    elif head != env["HEAD_SHA"] and replaced(api, env, head):
        skip = "a newer commit replaced this one"
    if skip:
        return "skip", skip
    if head == env["HEAD_SHA"]:
        reason = work(api, pull, found, env)
    else:
        # The answer may be out of date, and so may its labels and files.
        reason = "GitHub names another commit without a newer run for this pull request"
    if reason is None:
        return "skip", "no adoption-relevant changes"
    if at_work is not None:
        return "skip", f"run {at_work} does this work on the same commit"
    return "full", reason


def main(api: Api = gh_api) -> int:
    """Write the decision; fail when it cannot be made."""
    try:
        mode, reason = decide(api, os.environ)
    except (
        KeyError,
        TypeError,
        ValueError,
        subprocess.SubprocessError,
        OSError,
    ) as err:
        print(
            "::error title=external canary::cannot decide the run mode "
            f"from gh api ({type(err).__name__})"
        )
        return 1
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as handle:
        print(f"mode={mode}", file=handle)
    print(f"external canary: {mode}: {reason}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if mode == "skip":
        print(f"::notice title=external canary::skipped: {reason}")
        if summary:
            with Path(summary).open("a", encoding="utf-8") as handle:
                print(f"## External consumer canary\n\nSkipped: {reason}.", file=handle)
    return 0


if __name__ == "__main__":
    sys.exit(main())
