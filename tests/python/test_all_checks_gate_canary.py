# SPDX-License-Identifier: MIT
"""Replay the canary runs of a real version pull request through the gate (#1339).

``canary-release.json`` holds the four runs that opening and labelling the version
pull request for v0.131.1 started on one commit, trimmed to what the gate reads.
"""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that
from test_all_checks_gate_retry import gate

FIXTURE = Path(__file__).parent / "fixtures/gate_supersession/canary-release.json"
REPO = "lgtm-hq/lgtm-ci"
SHA = "ab355fca9e04467780177f34f3757c8475d2f582"
CANARY = "🐤 External Consumer Canary"
DECIDE = "Decide canary run (2073)"
# Cancelled before it had a job, and cancelled with its canary job recorded.
NO_JOBS, NAMED_JOB = 52446798029, 52446798044
# Green in 24 seconds without work (label release-bump), and the full run.
NO_OP, FULL = 52446798601, 52446798716


def replay(
    tmp_path: Path,
    runs: tuple[int, ...],
    policy: str = "fail",
    reshaped: dict[int, dict[str, str]] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the gate on some captured runs.

    ``reshaped`` replaces the jobs of a run with the ones today's workflow gives
    it, as job name to conclusion; a run whose jobs are all skipped is skipped.
    """
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    kept = [run for run in data["workflow_runs"] if run["id"] in runs]
    checks: list[dict[str, Any]] = []
    for run in kept:
        own = [c for c in data["check_runs"] if f"/runs/{run['id']}/" in c["html_url"]]
        jobs = (reshaped or {}).get(run["id"])
        if jobs is not None:
            own = [
                own[0] | {"id": own[0]["id"] + offset, "name": name, "conclusion": end}
                for offset, (name, end) in enumerate(jobs.items())
            ]
            ends = set(jobs.values())
            run["conclusion"] = "skipped" if ends == {"skipped"} else "success"
        checks += own
    prefix = f"repos/{REPO}/"
    result: subprocess.CompletedProcess[str] = gate(
        tmp_path,
        {
            "run": {},
            "jobs": [],
            "logs": {},
            "overrides": {
                f"{prefix}actions/runs?head_sha={SHA}&per_page=100": {
                    "workflow_runs": kept
                },
                f"{prefix}commits/{SHA}/check-runs?filter=all&per_page=100": {
                    "check_runs": checks
                },
                f"{prefix}commits/{SHA}/status?per_page=100": {"statuses": []},
            },
            "env": {
                "HEAD_SHA": SHA,
                "GITHUB_REPOSITORY": REPO,
                "CANCELLED_WITHOUT_JOBS": policy,
            },
        },
    )
    return result


def test_strict_gate_refused_the_old_release_shape(tmp_path: Path) -> None:
    """The jobless run turned the strict gate red although the full run passed."""
    runs = (NO_JOBS, NAMED_JOB, NO_OP, FULL)
    (tmp_path / "strict").mkdir()

    default = replay(tmp_path, runs, policy="supersede")
    strict = replay(tmp_path / "strict", runs)

    assert_that(default.returncode).described_as(default.stdout).is_equal_to(0)
    assert_that(strict.returncode).described_as(strict.stdout).is_equal_to(1)
    assert_that(strict.stdout).contains(f"gh run rerun {NO_JOBS}")


def test_a_green_run_without_work_stands_in_for_a_cancelled_job(tmp_path: Path) -> None:
    """Known limit: the gate cannot see that a green job did nothing.

    The guide names it. This repository avoids it by skipping the job instead.
    """
    result = replay(tmp_path, (NAMED_JOB, NO_OP))

    assert_that(result.returncode).described_as(result.stdout).is_equal_to(0)


@pytest.mark.parametrize("cancelled", [NO_JOBS, NAMED_JOB])
@pytest.mark.parametrize("decide", ["skipped", "success"])
def test_a_skipped_canary_never_replaces_a_cancelled_one(
    tmp_path: Path, cancelled: int, decide: str
) -> None:
    """Ignored label or nothing to test: the cancelled run stays red."""
    result = replay(
        tmp_path,
        (cancelled, NO_OP),
        reshaped={NO_OP: {DECIDE: decide, CANARY: "skipped"}},
    )

    assert_that(result.returncode).described_as(result.stdout).is_equal_to(1)
    assert_that(result.stdout).contains(
        "workflow run External Consumer Canary: cancelled"
    )


def test_strict_gate_accepts_the_new_release_shape(tmp_path: Path) -> None:
    """One full run on open and skipped label runs: green, nothing to re-run."""
    result = replay(
        tmp_path,
        (NAMED_JOB, NO_OP, FULL),
        reshaped={
            NAMED_JOB: {DECIDE: "success", CANARY: "success"},
            NO_OP: {DECIDE: "skipped", CANARY: "skipped"},
            FULL: {DECIDE: "success", CANARY: "skipped"},
        },
    )

    assert_that(result.returncode).described_as(result.stdout).is_equal_to(0)
    assert_that(result.stdout).does_not_contain("cancelled")
