# SPDX-License-Identifier: MIT
"""The mark that two calls want to give a result the same name (#2123).

An artifact has one name in a run. When a job finds its name taken, it leaves a mark
beside the other's result. The mark fits every pattern that finds the result and holds
no record, so it keeps the run red, also when the failed job runs again and may then
replace what is there.
"""

from __future__ import annotations

from pathlib import Path

from .codec import RecordError, loads
from .declare import bounded
from .given import Given

FILE = "name-taken.txt"
RECORD = "results.v2.json"


def read(artifact: Path) -> str:
    """Return the sentence of a mark, or an empty text when it is none."""
    try:
        text = (artifact / FILE).read_text("utf-8", errors="replace")
    except OSError:
        return ""
    return bounded(" ".join(text.split()))[0]


def taken(given: Given, mine: Path, theirs: Path) -> str | None:
    """Say that somebody else has the name, or that nobody can tell.

    Args:
        given: The environment: ``RESULT_NAME`` and the input it comes from.
        mine: The folder this job wanted to upload.
        theirs: What has the name now, as it was downloaded.

    Returns:
        The sentence; an empty text when it is this job's own upload that GitHub
        accepted and then reported as failed; None when nothing was downloaded.
    """
    try:
        own, other = (folder / RECORD for folder in (mine, theirs))
        if own.read_bytes() == other.read_bytes():
            return ""
    except OSError:
        return None
    jobs = " and ".join(_job(path) for path in (other, own))
    wanted = given.need("NAMED_BY", "the input that gives the name")
    return (
        "Two calls in this run give their result the name "
        f"{given.text('RESULT_NAME')}: {jobs}. Give each call a name of its own: "
        f"set {wanted} to another value in one of them. Running the "
        "jobs again does not help, because the workflow file has to change"
    )


def _job(path: Path) -> str:
    """Return the link to the job that wrote a record."""
    try:
        run = loads(path.read_bytes()).run
    except RecordError:
        run = None
    return (run.job_url if run else None) or "a job without a link"
