#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Ask whether this build of the site may still be published (#2203).

Usage: python3 -I published_site.py

The tip of the branch is always published. For any other commit the last successful
deployment of the same workflow file decides. reusable-deploy-pages.yml writes the
commit it has published into the name of a step, which GitHub keeps with the run, also
for an earlier attempt. That a newer commit or run exists says nothing: it may never
publish.

    the published commit contains this one    overtaken: nothing to do
    it is older, on another line, or none     publish
    nobody can tell                           do not publish, and say so

Only runs of this repository on this branch count, started by an event that publishes.
They are read newest first. A run that was started again can have published after every
newer one, so the reading ends only where no run further down can have done that. A list
cut short, or more than ``REQUESTS`` requests, is no answer: nobody can tell.

The output ``skip`` is "true" or "false"; a run that is skipped has one line on its
page.

BUILT_COMMIT and BRANCH are what was checked out. GITHUB_REPOSITORY,
GITHUB_REPOSITORY_ID and GITHUB_RUN_ID are those of the runner, GH_TOKEN reads actions
and contents. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from importlib import import_module
from itertools import count
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

LIB = Path(__file__).resolve().parents[1] / "lib"
for _path in (str(LIB / "bundle"), str(LIB / "github"), str(LIB)):
    if _path not in sys.path:  # python3 -I leaves them off
        sys.path.insert(0, _path)

find_report: Any = import_module("find_report")
launcher: Any = import_module("gh_launcher")
messages: Any = import_module("report.message")
place: Any = import_module("report.place")
#: The deploy job of reusable-deploy-pages.yml and its step have this name; the commit
#: is in the name of the step right after it.
DEPLOY = "Deploy to GitHub Pages"
SAID = re.compile(r"Published ([0-9a-f]{40}|[0-9a-f]{64})")
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z")
#: The events that publish, those of the deploy job of reusable-deploy-pages.yml.
TRUSTED = (
    "push",
    "workflow_dispatch",
    "schedule",
    "workflow_run",
    "release",
    "create",
    "delete",
    "repository_dispatch",
    "registry_package",
    "page_build",
    "public",
    "branch_protection_rule",
)
#: Most requests for the whole question. A short history takes six.
REQUESTS = 30
PAGE = find_report.PAGE
#: GitHub lists no more than 1,000 runs for one search, as if there were no others.
MOST_PAGES = find_report.MOST_PAGES
#: How long after its creation a run can publish at the latest: GitHub starts it again
#: for 30 days, and it ends after 35.
LATEST = timedelta(days=30 + 35)

#: What helps when nobody can tell: only the last commit of the branch is published
#: without a question. With a path filter the newest run can be an older one. The guide
#: says the same (docs/pages-publishing.md).
ADVICE = (
    "Start a new deployment for the latest commit on this branch. If no run exists for "
    "it, use Run workflow on the branch or trigger the workflow that builds the site."
)

#: When a deployment ended, and the commit it named, or "".
Deployment = tuple[datetime, str]


class UnclearError(Exception):
    """Nobody can tell which commit is published; the text says why."""


@dataclass
class Asking:
    """The requests of one question.

    Attributes:
        search: The repository.
        left: How many requests may still be made.
    """

    search: Any
    left: int = REQUESTS

    def one(self, path: str) -> dict[str, Any] | None:
        """Return what GitHub says for a path, or None for "not found"."""
        if not self.left:
            raise UnclearError(f"{REQUESTS} requests to GitHub did not show it")
        self.left -= 1
        command = [self.search.program, "api", f"repos/{self.search.name}/{path}"]
        done = subprocess.run(command, check=False, capture_output=True)
        if done.returncode and b"HTTP 404" in done.stderr:
            return None
        said = json.loads(done.stdout) if not done.returncode else None
        if not isinstance(said, dict):
            raise UnclearError("GitHub did not answer")
        return said

    def page(self, path: str, key: str, number: int, **query: str) -> list[Any]:
        """Return one page of a list."""
        asked = urlencode(query | {"per_page": str(PAGE), "page": str(number)})
        found = (self.one(f"actions/{path}?{asked}") or {}).get(key)
        if not isinstance(found, list) or not all(isinstance(x, dict) for x in found):
            raise UnclearError("GitHub did not answer")
        return found


def _time(said: object) -> datetime:
    """Return a time of GitHub."""
    if not TIME.fullmatch(str(said)):
        raise UnclearError("GitHub gave a run without its time")
    return datetime.fromisoformat(str(said)[:19])


def _in_job(job: dict[str, Any]) -> list[Deployment]:
    """Return the deployments of a job.

    Their commit counts only in the job of the publisher, which is always called, and
    only right behind the deployment. Any other deployment does not say its commit.
    """
    steps = [step for step in job.get("steps") or [] if isinstance(step, dict)]
    called = str(job.get("name")).endswith(f" / {DEPLOY}")
    found = []
    for step, after in zip(steps, [*steps[1:], {}], strict=False):
        if step.get("name") == DEPLOY and step.get("conclusion") == "success":
            named = SAID.fullmatch(str(after.get("name")))
            fits = called and named and after.get("conclusion") == "success"
            when = _time(step.get("completed_at"))
            found.append((when, named[1] if named and fits else ""))
    return found


def _in_run(asking: Asking, run: int) -> list[Deployment]:
    """Return the deployments of all attempts of a run."""
    found = []
    for number in count(1):
        jobs = asking.page(f"runs/{run}/jobs", "jobs", number, filter="all")
        found += [one for job in jobs for one in _in_job(job)]
        if len(jobs) < PAGE:
            break
    return found


def published(asking: Asking, own: int, branch: str) -> str | None:
    """Return the commit of the last deployment, or None when there never was one.

    Args:
        asking: The requests.
        own: This run; the deployments of the same workflow file count.
        branch: The branch of the runs that count.

    Raises:
        UnclearError: When nobody can tell.
    """
    workflow = (asking.one(f"actions/runs/{own}") or {}).get("workflow_id")
    if not isinstance(workflow, int):
        raise UnclearError("GitHub did not say which workflow this is")
    path, found = f"workflows/{workflow}/runs", list[Deployment]()
    for number in range(1, MOST_PAGES + 1):
        listed = asking.page(path, "workflow_runs", number, branch=branch)
        runs = [
            (_time(run.get("updated_at")), int(run["id"]))
            for run in listed
            if asking.search.is_own(run) and run.get("event") in TRUSTED
        ]
        for changed, run in sorted(runs, reverse=True):
            if found and changed < max(found)[0]:
                break  # whatever this run has published was before
            found += _in_run(asking, run)
        if len(listed) < PAGE:
            break
        oldest = min(_time(run.get("created_at")) for run in listed)
        if found and oldest + LATEST < max(found)[0]:
            break  # and so was that of every run further down
    else:
        raise UnclearError(f"the last {MOST_PAGES * PAGE} runs do not show it")
    commit = max(found)[1] if found else None
    if commit == "":
        raise UnclearError("the last deployment does not name its commit")
    return commit


def decide(asking: Asking, built: str, branch: str, own: int) -> str:
    """Return "publish" or "overtaken".

    Raises:
        UnclearError: When nobody can tell, so that nothing is published on a guess.
    """
    tip = asking.one(f"git/ref/heads/{quote(branch)}") or {}
    if (tip.get("object") or {}).get("sha") == built:
        return "publish"
    there = published(asking, own, branch)
    if there is None or there == built:
        return "publish"
    said = asking.one(f"compare/{built}...{there}")
    if said is None:
        raise UnclearError("GitHub could not compare the two commits")
    if said.get("status") in ("behind", "diverged"):
        return "publish"
    if said.get("status") == "ahead":
        return "overtaken"
    raise UnclearError("GitHub did not say which of the two commits is newer")


def main() -> int:
    """Write the output, and a line on the page for a run that is skipped."""
    built, branch = os.environ.get("BUILT_COMMIT", ""), os.environ.get("BRANCH", "")
    if not COMMIT.fullmatch(built) or not branch:
        print("BUILT_COMMIT or BRANCH is missing or no full commit", file=sys.stderr)
        return 2
    number = os.environ.get("GITHUB_REPOSITORY_ID", "")
    search = find_report.Search(
        launcher.launcher(),
        os.environ["GITHUB_REPOSITORY"],
        int(number) if number.isascii() and number.isdigit() else 0,
    )
    note = None
    try:
        if not search.number:
            raise UnclearError("the runner does not say the id of this repository")
        own = int(os.environ["GITHUB_RUN_ID"])
        if decide(Asking(search), built, branch, own) != "publish":
            said = "A newer commit is published already, so this run has nothing to do."
            note = ("Not published again", said, messages.Box.NOTE)
    except (UnclearError, ValueError) as error:
        why = str(error) if isinstance(error, UnclearError) else "GitHub did not answer"
        said = f"It may be newer: {why}. {ADVICE}"
        result = "Not published, because nobody can tell which commit is on the site"
        note = (result, said, messages.Box.ATTENTION)
    if note:
        result, said, box = note
        page = os.environ.get(place.SUMMARY, "")
        place.send_line(messages.Message("🌐 Site", box, result, said), page)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as file:
        file.write(f"skip={str(note is not None).lower()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
