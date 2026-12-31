# SPDX-License-Identifier: MIT
"""What GitHub says about a job, without a request and without a permission (#2123).

The runner sets ``GITHUB_*`` and writes the event to a file. Only the id of the
job is not among them: the workflow passes ``job.check_run_id``, which is also the
number in the job's address. GitHub Enterprise Server does not have it; the record
then has no link to the job, and the report links the run.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from .declare import COMMIT, MAX_COUNT, MAX_ID, REPOSITORY, SERVER
from .given import Given, Misuse
from .model import Run

# In these events GITHUB_SHA is the merge of the pull request into its base.
# In pull_request_target it is the base itself, which is what is checked out.
MERGED = ("pull_request", "pull_request_review", "pull_request_review_comment")


def run(given: Given) -> Run:
    """Return the run, its two commits and the link to this job."""
    number = given.whole("GITHUB_RUN_ID", MAX_ID, least=1)
    attempt = given.whole("GITHUB_RUN_ATTEMPT", MAX_COUNT, least=1)
    server, repository = given.text("GITHUB_SERVER_URL"), given.text(
        "GITHUB_REPOSITORY"
    )
    known = re.fullmatch(SERVER, server) and re.fullmatch(REPOSITORY, repository)
    if number is None or attempt is None or not known:
        raise Misuse("the GITHUB_ variables are missing; run this in GitHub Actions")
    tested = _commit(given.text("GITHUB_SHA"))
    head = _head(given) if given.text("GITHUB_EVENT_NAME") in MERGED else tested
    found = Run(
        id=number,
        attempt=attempt,
        server_url=server,
        repository=repository,
        head_commit=head,
        tested_commit=tested,
    )
    job = given.whole("JOB_CHECK_RUN_ID", MAX_ID, least=1)
    if job is None:
        return found
    return replace(
        found, job_url=f"{server}/{repository}/actions/runs/{number}/job/{job}"
    )


def address(given: Given) -> str:
    """Return the address of this repository, from the environment alone."""
    return f"{given.text('GITHUB_SERVER_URL')}/{given.text('GITHUB_REPOSITORY')}"


def _commit(value: Any) -> str | None:
    """Return a full commit id, or None."""
    known = isinstance(value, str) and re.fullmatch(COMMIT, value)
    return value if known else None


def _head(given: Given) -> str | None:
    """Return the head commit of the pull request from the event's file."""
    try:
        event = json.loads(Path(given.text("GITHUB_EVENT_PATH")).read_bytes())
        return _commit(event["pull_request"]["head"]["sha"])
    except (OSError, ValueError, LookupError, TypeError, RecursionError):
        return None  # then the report names the tested commit as such
