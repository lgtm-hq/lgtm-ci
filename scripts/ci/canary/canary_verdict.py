# SPDX-License-Identifier: MIT
"""Read the External Consumer Canary's recorded full pass (#1946, #1339).

A green run is not proof that the fixture set ran. Only the notice that a full
run without a gate failure leaves on the canary job's check run is.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

CANARY_WORKFLOW = "external-consumer-canary.yml"
CANARY_JOB = "🐤 External Consumer Canary"
VERDICT_TITLE = "external canary verdict"
# Check-run annotations come at most 50 per page whatever per_page asks for;
# read every page (#1971), up to a bound that refuses an endless listing.
ANNOTATION_PAGE = 50
MAX_ANNOTATION_PAGES = 20

Api = Callable[[str], Any]


class Unproven(Exception):
    """The run does not prove a full pass; the message says why."""


def full_pass(api: Api, repo: str, run_id: int, head: str) -> dict[str, Any]:
    """Return the canary job of ``run_id`` that recorded a full pass for ``head``."""
    jobs = api(f"repos/{repo}/actions/runs/{run_id}/jobs?filter=latest").get("jobs", [])
    job: dict[str, Any] | None = next(
        (item for item in jobs if item.get("name") == CANARY_JOB), None
    )
    if job is None or job.get("conclusion") != "success":
        raise Unproven("the canary job did not succeed")
    check_run = str(job.get("check_run_url", "")).rsplit("/", 1)[-1]
    notes = check_run_annotations(
        api, f"repos/{repo}/check-runs/{check_run}/annotations"
    )
    if not any(
        n.get("title") == VERDICT_TITLE
        and n.get("annotation_level") == "notice"
        and str(n.get("message", "")).strip() == f"pass {head}"
        for n in notes
    ):
        raise Unproven(
            f"the canary did not record a full pass for {head}"
            " (skipped, waived or nothing applicable)"
        )
    return job


def check_run_annotations(api: Api, path: str) -> list[Any]:
    """Read every page of a check run's annotations."""
    notes: list[Any] = []
    for page in range(1, MAX_ANNOTATION_PAGES + 1):
        batch = api(f"{path}?per_page={ANNOTATION_PAGE}&page={page}")
        notes.extend(batch)
        if len(batch) < ANNOTATION_PAGE:
            return notes
    raise Unproven(
        f"the canary job has over {ANNOTATION_PAGE * MAX_ANNOTATION_PAGES} annotations"
    )
