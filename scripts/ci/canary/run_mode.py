#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Decide whether the external consumer canary has work to do (#1339).

The canary job runs only on ``mode=full``. Any other run shows it as skipped,
never as a green check that did nothing. Unrelated labels and forks never get
here: the ``if:`` of the workflow's decide job filters them.

An API error or an unknown answer fails the job; it never reads as "nothing to
do".

Environment variables:
    GITHUB_REPOSITORY      lgtm-ci repository
    GITHUB_RUN_ID          this run; its creation time is when a label was added
    GH_TOKEN               token with actions, checks and pull-requests read
    EVENT_NAME             github.event_name
    EVENT_ACTION           github.event.action (pull_request)
    EVENT_LABEL            github.event.label.name (labeled)
    HEAD_SHA               pull request head
    PR_NUMBER              pull request number
    PR_LABELS              comma-separated label names of the pull request
    VERSION_PR             "true" for a version pull request of the release App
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
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "release")]
verdict = importlib.import_module("canary_verdict")
gh_api = importlib.import_module("tool_pin_api").gh_api

FORCE_LABEL = "needs-external-canary"
RELEVANT_PATHS = ".github/workflows/ .github/actions/ scripts/ci/ schemas/ examples/"
PAGE = 100
# GitHub lists at most 3,000 files of a pull request.
MAX_FILE_PAGES = 30

Api = Callable[[str], Any]


def relevant_file(api: Api, pull: str, prefixes: tuple[str, ...]) -> str | None:
    """Return why the changed files need the canary, or None when none does."""
    for page in range(1, MAX_FILE_PAGES + 1):
        files = api(f"{pull}/files?per_page={PAGE}&page={page}")
        for item in files:
            if item["filename"].startswith(prefixes):
                return f"pull request touches {item['filename']!r}"
        if len(files) < PAGE:
            return None
    return "pull request changes more files than GitHub lists"


def passed_while_waiting(api: Api, env: Mapping[str, str]) -> int | None:
    """Return the run that recorded a full pass after this label was added.

    A pass from before the label does not count: adding the label then asks for
    a new run.
    """
    repo, head = env["GITHUB_REPOSITORY"], env["HEAD_SHA"]
    own = api(f"repos/{repo}/actions/runs/{env['GITHUB_RUN_ID']}")
    runs = api(
        f"repos/{repo}/actions/workflows/{verdict.CANARY_WORKFLOW}/runs"
        f"?head_sha={head}&event=pull_request&status=success&per_page={PAGE}"
    )["workflow_runs"]
    for run in runs:
        if run["id"] == own["id"] or run["updated_at"] <= own["created_at"]:
            continue
        try:
            job = verdict.full_pass(api, repo, run["id"], head)
        except verdict.Unproven:
            continue
        if job["completed_at"] > own["created_at"]:
            return int(run["id"])
    return None


def decide(api: Api, env: Mapping[str, str]) -> tuple[str, str]:
    """Return the mode, ``full`` or ``skip``, and the reason."""
    if env["EVENT_NAME"] != "pull_request":
        return "full", f"{env['EVENT_NAME']} always runs the full fixture set"
    number = env["PR_NUMBER"]
    if not number.isdecimal():
        raise ValueError("PR_NUMBER is required for pull_request events")
    pull = f"repos/{env['GITHUB_REPOSITORY']}/pulls/{number}"
    state = api(pull)["state"]
    if state == "closed":
        return "skip", f"pull request #{number} is closed or merged"
    if state != "open":
        raise ValueError(f"unknown state of pull request #{number}: {state!r}")
    if env.get("VERSION_PR") == "true":
        return "full", "version pull requests always run the full fixture set"
    force = env.get("CANARY_FORCE_LABEL") or FORCE_LABEL
    if force in (label.strip() for label in env.get("PR_LABELS", "").split(",")):
        if env.get("EVENT_ACTION") == "labeled" and env.get("EVENT_LABEL") == force:
            run = passed_while_waiting(api, env)
            if run is not None:
                return "skip", f"run {run} passed in full on this commit meanwhile"
        return "full", f"label {force} forces a full run"
    paths = env.get("CANARY_RELEVANT_PATHS") or RELEVANT_PATHS
    reason = relevant_file(api, pull, tuple(paths.split()))
    nothing = f"no adoption-relevant changes (none of: {paths})"
    return ("full", reason) if reason else ("skip", nothing)


def main(api: Api = gh_api) -> int:
    """Write the decision; fail when it cannot be made."""
    try:
        mode, reason = decide(api, os.environ)
    except (KeyError, TypeError, ValueError, subprocess.SubprocessError) as err:
        detail = repr(getattr(err, "stderr", None) or err)
        print(f"::error title=external canary::cannot decide the run mode: {detail}")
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
