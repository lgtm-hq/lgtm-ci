#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Find the report that may go onto the site, in the runs of this repository.

Usage: python3 -I find_report.py --workflow NAME --artifact NAME --commit SHA
           --gh PROGRAM [--branch NAME] [--require-success true|false]

It prints the id of the run, the id of the artifact, and ``commit`` or ``branch`` for
the search that found them, or nothing. ``--workflow`` is a display name or a file name;
empty, the artifact is one of this run (GITHUB_RUN_ID), and the word is ``run``.
The runs of the commit come first, then those of ``--branch``; in each of the two a push
comes before a run by hand and one by the clock, and the newest before an older one.

A run counts only when this repository started it on its own code, by an event the
site is deployed for, and when it still has the report. What GitHub does not say counts
as no. Exits 1 when GitHub does not answer, or when a run has two such artifacts and
none is clearly the newest: an older report must not stand in for either.

GITHUB_REPOSITORY and GITHUB_REPOSITORY_ID are those of the runner. Standard library
only.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlencode

#: The events reusable-deploy-site-with-reports.yml builds for, the best one first.
TRUSTED = ("push", "workflow_dispatch", "schedule")
ENDED = ("success", "failure", "cancelled", "timed_out")
PAGE = 100
#: Most pages of one list. For a search of runs GitHub gives no more than these 1,000
#: itself; for workflows and artifacts it is a limit of this script.
MOST_PAGES = 10
#: Most runs of one event that are asked for the report, each with a request: for the
#: commit, and as many again for the branch.
MOST_RUNS = 100


class SilentError(Exception):
    """GitHub did not answer, or said something that is no answer."""


class UnclearError(Exception):
    """A run has the report twice, and nobody can say which one is newer."""


def _say(words: str) -> None:
    """Write a line for the log."""
    print(words, file=sys.stderr)


@dataclass(frozen=True)
class Search:
    """The runs and artifacts of one repository.

    Attributes:
        program: What asks the API, such as ``gh``.
        name: The repository, as owner/name.
        number: Its id, or 0 when the runner does not say it; then no run fits.
    """

    program: str
    name: str
    number: int

    def listed(self, path: str, key: str, **query: str) -> Iterator[dict[str, Any]]:
        """Yield every entry of a list of the API, page by page."""
        for page in range(1, MOST_PAGES + 1):
            asked = urlencode(query | {"per_page": str(PAGE), "page": str(page)})
            command = [self.program, "api", f"repos/{self.name}/actions/{path}?{asked}"]
            done = subprocess.run(command, check=False, stdout=subprocess.PIPE)
            try:
                found = json.loads(done.stdout)[key] if not done.returncode else None
            except (ValueError, KeyError, TypeError):
                found = None
            if not isinstance(found, list):
                raise SilentError(path)
            yield from (one for one in found if isinstance(one, dict))
            if len(found) < PAGE:
                return
        _say(f"Only the first {MOST_PAGES * PAGE} entries of {path} were read")

    def is_own(self, run: dict[str, Any]) -> bool:
        """Tell whether the code of a run is that of this repository itself."""
        if self.number < 1:
            return False
        for key in ("repository", "head_repository"):
            one = run.get(key)
            if not isinstance(one, dict):
                return False  # a fork that was deleted has none
            number = one.get("id")
            if isinstance(number, bool) or number != self.number:
                return False
            if str(one.get("full_name")).lower() != self.name.lower():
                return False
        return True

    def workflow(self, wanted: str) -> int | None:
        """Return the number of a workflow by its display name or its file."""
        for one in self.listed("workflows", "workflows"):
            if is_called(one, wanted) and isinstance(one.get("id"), int):
                return int(one["id"])
        return None

    def report(self, run: int, artifact: str) -> int | None:
        """Return the newest artifact of a run with this name that is still there.

        A failed job that runs again leaves the earlier one in the list, and ids do not
        rise with time, so the date decides.

        Raises:
            UnclearError: When the dates do not name one. The search ends then.
        """
        path = f"runs/{run}/artifacts"
        found = [
            (_moment(one.get("created_at")), int(one["id"]))
            for one in self.listed(path, "artifacts", name=artifact)
            if one.get("name") == artifact
            and one.get("expired") is False
            and isinstance(one.get("id"), int)
        ]
        if len(found) < 2:
            return found[0][1] if found else None
        moments = sorted(moment for moment, _ in found if moment)
        if len(moments) < len(found) or moments[-1] == moments[-2]:
            raise UnclearError(
                f"Run {run} has {len(found)} artifacts {artifact}, none clearly newest"
            )
        return max((moment, number) for moment, number in found if moment)[1]


def _moment(said: object) -> datetime | None:
    """Return the time GitHub gives, or None when it is none."""
    try:
        return datetime.strptime(str(said), "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None


def is_called(one: dict[str, Any], wanted: str) -> bool:
    """Tell whether a run or a workflow has this name or this file, without ending."""
    path = PurePosixPath(str(one.get("path")).partition("@")[0])
    stem = path.stem if path.suffix in (".yml", ".yaml") else path.name
    return wanted.lower() in (str(one.get("name")).lower(), stem.lower())


def fitting(
    search: Search, given: argparse.Namespace, path: str, query: dict[str, str]
) -> Iterator[int]:
    """Yield the runs of one search that may be used, the best one first."""
    results = ENDED if given.require_success == "false" else ENDED[:1]
    for event in TRUSTED:
        number = 0
        for run in search.listed(path, "workflow_runs", event=event, **query):
            fits = (
                run.get("event") == event
                and search.is_own(run)
                and run.get("conclusion") in results
                and is_called(run, given.workflow)
                and run.get("head_sha") == query.get("head_sha", run.get("head_sha"))
                and run.get("head_branch")
                == query.get("branch", run.get("head_branch"))
                and isinstance(run.get("id"), int)
            )
            if fits and number == MOST_RUNS:
                _say(f"Only {MOST_RUNS} runs by {event} were asked for the report")
                break
            if fits:
                number += 1
                yield int(run["id"])


def find(search: Search, given: argparse.Namespace) -> tuple[int, int, str] | None:
    """Return the run, the artifact and the search that found them."""
    if not given.workflow:
        run = int(os.environ["GITHUB_RUN_ID"])
        artifact = search.report(run, given.artifact)
        return (run, artifact, "run") if artifact else None
    for run in fitting(search, given, "runs", {"head_sha": given.commit}):
        if artifact := search.report(run, given.artifact):
            return run, artifact, "commit"
    number = search.workflow(given.workflow) if given.branch else None
    if number is None:
        return None
    path = f"workflows/{number}/runs"
    for run in fitting(search, given, path, {"branch": given.branch}):
        if artifact := search.report(run, given.artifact):
            return run, artifact, "branch"
    return None


def main(arguments: list[str]) -> int:
    """Print what was found."""
    parser = argparse.ArgumentParser()
    for name in ("--workflow", "--artifact", "--commit", "--gh"):
        parser.add_argument(name, required=True)
    parser.add_argument("--branch", default="")
    parser.add_argument("--require-success", default="true")
    given = parser.parse_args(arguments)
    said = os.environ.get("GITHUB_REPOSITORY_ID", "")
    number = int(said) if said.isascii() and said.isdigit() else 0
    if number < 1:
        _say("GITHUB_REPOSITORY_ID is no number, so no run can be trusted")
    try:
        search = Search(given.gh, os.environ["GITHUB_REPOSITORY"], number)
        found = find(search, given)
    except UnclearError as error:
        _say(str(error))
        return 1
    except SilentError as error:
        _say(f"GitHub did not answer for {error}")
        return 1
    if found:
        print(*found)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
