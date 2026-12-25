"""The pending-approval reporter stays narrow and hands inputs over safely."""

import re
from pathlib import Path
from typing import Any

import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
NAME = "reusable-pending-approval-reporter.yml"
WORKFLOW = ROOT / ".github/workflows" / NAME
GUIDE = ROOT / "docs/guides/notifications.md"
PERMISSIONS = {"actions": "read", "contents": "read", "issues": "write"}
REPORT_STEP = "Report pending environment approvals"


def _job() -> dict[str, Any]:
    """Load the reporter's only job.

    Returns:
        The parsed job.
    """
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    assert_that(list(jobs)).is_equal_to(["report"])
    job: dict[str, Any] = jobs["report"]
    return job


def test_job_holds_only_the_permissions_it_needs() -> None:
    """Nothing beyond reading runs and writing issues is granted."""
    assert_that(_job()["permissions"]).is_equal_to(PERMISSIONS)


def test_ticks_for_one_key_queue_instead_of_filing_twice() -> None:
    """Overlapping ticks are serialized, never cancelled."""
    assert_that(_job()["concurrency"]).is_equal_to(
        {
            "group": (
                "pending-approval-${{ github.repository }}-${{ inputs.tracking-key }}"
            ),
            "cancel-in-progress": False,
        },
    )


def test_inputs_reach_the_script_only_through_the_environment() -> None:
    """No input is interpolated into the command line."""
    step = next(s for s in _job()["steps"] if s.get("name") == REPORT_STEP)

    assert_that(step["run"]).is_equal_to(
        "bash .lgtm-ci-tooling/scripts/ci/release/report-pending-approval.sh",
    )
    assert_that(step["env"]).is_equal_to(
        {
            "GH_TOKEN": "${{ github.token }}",
            "WATCH_WORKFLOW": "${{ inputs.workflow }}",
            "APPROVAL_ENVIRONMENT": "${{ inputs.environment }}",
            "THRESHOLD_MINUTES": "${{ inputs.threshold-minutes }}",
            "TRACKING_KEY": "${{ inputs.tracking-key }}",
            "FAILURE_ISSUE_LABELS": "${{ inputs.failure-issue-labels }}",
        },
    )


def test_documented_caller_grants_exactly_the_job_permissions() -> None:
    """The guide's caller neither fails at startup nor over-grants."""
    fences = re.findall(
        r"```yaml\n(.*?)```",
        GUIDE.read_text(encoding="utf-8"),
        flags=re.DOTALL,
    )
    callers = [yaml.safe_load(fence) for fence in fences if f"/{NAME}@" in fence]

    assert_that(callers).is_length(1)
    assert_that(callers[0]["jobs"]["pending-approval"]["permissions"]).is_equal_to(
        PERMISSIONS,
    )
