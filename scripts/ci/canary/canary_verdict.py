# SPDX-License-Identifier: MIT
"""Read the External Consumer Canary's jobs and recorded full pass (#1946, #1339).

A green run is not proof that the fixture set ran. Only the notice that a full
run without a gate failure leaves on the canary job's check run is.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

CANARY_WORKFLOW = "external-consumer-canary.yml"
CANARY_JOB = "🐤 External Consumer Canary"
VERDICT_TITLE = "external canary verdict"
RUNS_PAGE = 100
# Check-run annotations come at most 50 per page whatever per_page asks for;
# read every page (#1971), up to a bound that refuses an endless listing.
ANNOTATION_PAGE = 50
MAX_ANNOTATION_PAGES = 20

Api = Callable[[str], Any]


class Unproven(Exception):
    """The canary job does not prove a full pass; the message says why."""


def runs_on(api: Api, repo: str, head: str) -> list[dict[str, Any]]:
    """Return the pull request canary runs on ``head``, newest first."""
    runs: list[dict[str, Any]] = api(
        f"repos/{repo}/actions/workflows/{CANARY_WORKFLOW}/runs"
        f"?head_sha={head}&event=pull_request&per_page={RUNS_PAGE}"
    )["workflow_runs"]
    return runs


def jobs_of(api: Api, repo: str, run_id: int) -> dict[str, dict[str, Any]]:
    """Return the jobs of a run's latest attempt by name."""
    jobs = api(f"repos/{repo}/actions/runs/{run_id}/jobs?filter=latest")["jobs"]
    return {job["name"]: job for job in jobs}


def require_full_pass(api: Api, repo: str, job: dict[str, Any], head: str) -> None:
    """Raise Unproven unless the canary ``job`` recorded a full pass for ``head``."""
    if job.get("conclusion") != "success":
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
            " (waived or nothing applicable)"
        )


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
