# SPDX-License-Identifier: MIT
"""Take canary runs from their events through the decision to the gate (#1339).

``canary-release.json`` holds the four runs that opening and labelling the version
pull request for v0.131.1 started on one commit, trimmed to what the gate reads.
"""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that
from test_all_checks_gate_retry import gate

FIXTURE = Path(__file__).parent / "fixtures/gate_supersession/canary-release.json"
DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))
REPO = "lgtm-hq/lgtm-ci"
SHA, OTHER = "ab355fca9e04467780177f34f3757c8475d2f582", "b" * 40
CANARY = "🐤 External Consumer Canary"
DECIDE = "Decide canary run (2073)"
# Cancelled before it had a job, and cancelled with its canary job recorded.
NO_JOBS, NAMED_JOB = 52446798029, 52446798044
# Green in 24 seconds without work (label release-bump), and the full run.
NO_OP, FULL = 52446798601, 52446798716
Jobs = dict[int, dict[str, str]]


def judge(
    tmp_path: Path, captured: tuple[int, ...], made: Jobs, policy: str = "fail"
) -> subprocess.CompletedProcess[str]:
    """Run the gate on captured runs and on ones made from job conclusions."""
    runs = [run for run in DATA["workflow_runs"] if run["id"] in captured]
    urls = tuple(f"/runs/{run}/" for run in captured)
    checks = [
        check
        for check in DATA["check_runs"]
        if any(url in check["html_url"] for url in urls)
    ]
    for run, jobs in made.items():
        ends = set(jobs.values())
        worst = (end for end in ("failure", "cancelled", "success") if end in ends)
        runs.append(
            DATA["workflow_runs"][0] | {"id": run, "conclusion": next(worst, "skipped")}
        )
        checks += [
            DATA["check_runs"][0]
            | {
                "id": run * 10 + offset,
                "name": name,
                "conclusion": end,
                "html_url": f"https://github.com/{REPO}/actions/runs/{run}/job/1",
            }
            for offset, (name, end) in enumerate(jobs.items())
        ]
    prefix = f"repos/{REPO}/"
    result: subprocess.CompletedProcess[str] = gate(
        tmp_path,
        {
            "run": {},
            "jobs": [],
            "logs": {},
            "overrides": {
                f"{prefix}actions/runs?head_sha={SHA}&per_page=100": {
                    "workflow_runs": runs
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

    default = judge(tmp_path, runs, {}, policy="supersede")
    strict = judge(tmp_path / "strict", runs, {})

    assert_that(default.returncode).described_as(default.stdout).is_equal_to(0)
    assert_that(strict.returncode).described_as(strict.stdout).is_equal_to(1)
    assert_that(strict.stdout).contains(f"gh run rerun {NO_JOBS}")


def test_a_green_run_without_work_stands_in_for_a_cancelled_job(tmp_path: Path) -> None:
    """Known limit: the gate cannot see that a green job did nothing.

    The guide names it. This repository avoids it by skipping the job instead.
    """
    result = judge(tmp_path, (NAMED_JOB, NO_OP), {})

    assert_that(result.returncode).described_as(result.stdout).is_equal_to(0)


@pytest.mark.parametrize("cancelled", [NO_JOBS, NAMED_JOB])
@pytest.mark.parametrize("decide", ["skipped", "success"])
def test_a_skipped_canary_never_replaces_a_cancelled_one(
    tmp_path: Path, cancelled: int, decide: str
) -> None:
    """Ignored label or nothing to test: the cancelled run stays red."""
    made = {NO_OP: {DECIDE: decide, CANARY: "skipped"}}

    result = judge(tmp_path, (cancelled,), made)

    assert_that(result.returncode).described_as(result.stdout).is_equal_to(1)
    assert_that(result.stdout).contains(
        "workflow run External Consumer Canary: cancelled"
    )


@pytest.mark.parametrize(("end", "code"), [("cancelled", 0), ("failure", 1)])
def test_a_newer_pass_replaces_no_failure(tmp_path: Path, end: str, code: int) -> None:
    """Commit A, B, A: why the canary of a replaced commit is not ended red."""
    passed = {DECIDE: "success", CANARY: "success"}

    result = judge(tmp_path, (), {100: passed | {CANARY: end}, 102: passed})

    assert_that(result.returncode).described_as(result.stdout).is_equal_to(code)


def play(mode: ModuleType, events: list[tuple[int, str, str, str]]) -> Jobs:
    """Let runs decide in the given order; return their jobs, all canaries passed.

    An event is the run, its action, its commit, and the pull request's head when
    it decides. A run later in the list has not decided yet: older ones that look
    at it wait in vain. The canaries are still at work while the others decide.
    """
    commits = {run: sha for run, _, sha, _ in events}
    jobs: Jobs = {}

    def api(url: str, head: str) -> Any:
        """Version pull request 2073 and its canary runs so far."""
        path, _, query = url.removeprefix(f"repos/{REPO}/").partition("?")
        if path.endswith("/runs"):
            runs = [run for run, sha in commits.items() if sha in query]
            return {
                "workflow_runs": [
                    {
                        "id": run,
                        "status": "in_progress",
                        "pull_requests": [{"number": 2073}],
                    }
                    for run in runs
                ]
            }
        if path.endswith("/jobs"):
            ends = jobs.get(int(path.split("/")[-2]), {})
            return {
                "jobs": [
                    {
                        "name": name,
                        "status": "queued" if end == name else "completed",
                        "conclusion": end,
                    }
                    for name, end in ends.items()
                ]
            }
        if path.startswith("actions/runs/"):
            return {"created_at": "2026-12-29T04:11:40Z"}
        head_of = {"sha": head, "ref": "release/v0.131.1"}
        return {
            "state": "open",
            "head": head_of,
            "labels": [],
            "updated_at": "2026-12-29T04:11:40Z",
        }

    for run, action, sha, head in events:
        if action == "ignored":
            jobs[run] = {DECIDE: "skipped", CANARY: "skipped"}
            continue
        env = {
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_RUN_ID": str(run),
            "GITHUB_RUN_ATTEMPT": "1",
            "EVENT_NAME": "pull_request",
            "EVENT_ACTION": action,
            "HEAD_SHA": sha,
            "PR_NUMBER": "2073",
            "PR_UPDATED_AT": "2026-12-29T04:11:40Z",
        }
        full = mode.decide(lambda url, now=head: api(url, now), env)[0] == "full"
        # A canary at work carries its own name as conclusion until the end.
        jobs[run] = {DECIDE: "success", CANARY: CANARY if full else "skipped"}
    return {
        run: {name: "success" if end == name else end for name, end in ends.items()}
        for run, ends in jobs.items()
        if commits[run] == SHA
    }


@pytest.mark.parametrize(
    ("events", "full"),
    [
        (
            [
                (NO_JOBS, "opened", SHA, SHA),
                (NAMED_JOB, "labeled", SHA, SHA),
                (NO_OP, "ignored", SHA, SHA),
                (FULL, "labeled", SHA, SHA),
            ],
            [NO_JOBS],
        ),
        (
            [
                (100, "opened", OTHER, OTHER),
                (102, "synchronize", SHA, SHA),
                (101, "labeled", OTHER, SHA),
            ],
            [102],
        ),
        (
            [
                (100, "opened", OTHER, OTHER),
                (101, "reopened", OTHER, OTHER),
                (102, "synchronize", SHA, SHA),
            ],
            [102],
        ),
        (
            [
                (101, "labeled", SHA, SHA),
                (102, "reopened", SHA, SHA),
                (100, "opened", SHA, SHA),
            ],
            [100, 101, 102],
        ),
        (
            [
                (100, "opened", SHA, SHA),
                (102, "synchronize", SHA, SHA),
                (101, "synchronize", OTHER, SHA),
            ],
            [100, 102],
        ),
    ],
    ids=[
        "v0.131.1",
        "old-commit-wakes-up-late",
        "reopened-then-push",
        "opened-decides-last",
        "a-b-a-with-a-late-b",
    ],
)
def test_the_current_commit_ends_green(
    tmp_path: Path,
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
    events: list[tuple[int, str, str, str]],
    full: list[int],
) -> None:
    """Every order the reviews found: a full pass, nothing cancelled, gate green."""
    monkeypatch.setattr("time.sleep", lambda _seconds: None)

    jobs = play(load_script("scripts/ci/canary/run_mode.py"), events)
    result = judge(tmp_path, (), jobs)

    ran = sorted(run for run, ends in jobs.items() if ends[CANARY] == "success")
    assert_that(ran).is_equal_to(full)
    assert_that(result.returncode).described_as(result.stdout).is_equal_to(0)
