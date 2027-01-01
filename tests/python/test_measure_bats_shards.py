# SPDX-License-Identifier: MIT
"""Regression tests for the hosted BATS rollout measurements."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

IDS = [str(n) for n in range(1, 11)]


@pytest.fixture(name="mod")
def fixture_mod(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the read-only CLI."""
    return load_script("scripts/ci/maintenance/measure_bats_shards.py")


@pytest.fixture(name="api")
def fixture_api(fixtures_dir: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Expand one representative job into an unordered eight-way matrix."""
    path = fixtures_dir / "actions/bats-shards.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    job = data["job"]
    jobs: list[dict[str, Any]] = [
        dict(
            job,
            id=i,
            name=f"shell-tests / 🐚 Shell Tests (shard {i}/8)",
            steps=[data["step"].copy()],
        )
        for i in reversed(range(8))
    ]
    jobs[0]["steps"][0]["completed_at"] = "2026-12-15T10:02:55Z"
    plan = {"name": "Plan coverage shards", "conclusion": "success"}
    jobs.extend(
        [
            dict(job, id=8, name="shell-tests / Coverage shard matrix", steps=[plan]),
            dict(job, id=9, name="quality"),
            {"id": 10, "conclusion": "skipped"},
        ]
    )
    responses = {
        "runs/42": data["run"],
        "runs/42/attempts/1/jobs?per_page=100": {"jobs": jobs, "total_count": 11},
        "jobs/8/logs": data["log"],
    }

    def get(command: list[str], timeout: int) -> bytes:
        """Serve the exact GET endpoints without credentials or network access."""
        assert_that(command[0]).ends_with("/lib/github/run-gh")
        assert_that(command[1:4]).is_equal_to(["api", "--method", "GET"])
        assert_that(timeout).is_positive()
        value = responses[command[-1].removeprefix("repos/lgtm-hq/lgtm-ci/actions/")]
        return (value if isinstance(value, str) else json.dumps(value)).encode()

    monkeypatch.setattr(subprocess, "check_output", get)
    return responses


@pytest.mark.usefixtures("api")
def test_step_order_and_job_minutes(mod: ModuleType) -> None:
    """Count all active jobs but compare coverage steps only, in shard order."""
    row = mod.measure(42)
    assert_that(row.source).starts_with("49488280837 attempt 1 at ")
    assert_that(row.shards).is_equal_to((100,) * 7 + (115,))
    assert_that(row.spread).is_equal_to(15)
    assert_that(row.elapsed).is_equal_to(300)
    assert_that(row.job_seconds).is_equal_to(2400)


def test_legacy_sample_needs_no_logs(mod: ModuleType, api: dict[str, Any]) -> None:
    """Runs preceding the rollout had no plan step or plan log."""
    api["runs/42"]["created_at"] = "2026-12-14T12:00:00Z"
    del api["jobs/8/logs"]
    assert_that(mod.measure).raises(ValueError).when_called_with(42)
    api["runs/42/attempts/1/jobs?per_page=100"]["jobs"][8]["steps"].clear()
    assert_that(mod.measure(42).source).is_equal_to("legacy hash")


@pytest.mark.parametrize("problem", ["fallback", "missing", "ambiguous"])
def test_require_plan(mod: ModuleType, api: dict[str, Any], problem: str) -> None:
    """A requested strategy cannot attest to what setup actually selected."""
    key = "jobs/8/logs"
    api[key] = {
        "fallback": "All shards use hash.",
        "missing": "",
        "ambiguous": api[key] * 2,
    }[problem]
    assert_that(mod.measure).raises(ValueError).when_called_with(42)


@pytest.mark.parametrize(
    "problem",
    [
        "retry",
        "job",
        "partial",
        "duplicate",
        "untimed",
        "step",
        "runner",
        "plan",
        "zero",
    ],
)
def test_incomplete_measurement(
    mod: ModuleType, api: dict[str, Any], problem: str
) -> None:
    """Never summarize partial jobs, retry snapshots or a bad shard matrix."""
    page = api["runs/42/attempts/1/jobs?per_page=100"]
    jobs = page["jobs"]
    if problem == "retry":
        api["runs/42"]["run_attempt"] = 2
    elif problem == "job":
        jobs[0]["run_id"] += 1
    elif problem == "partial":
        page["total_count"] += 1
    elif problem == "duplicate":
        jobs[0]["name"] = jobs[1]["name"]
    elif problem == "untimed":
        jobs[-2]["completed_at"] = None
    elif problem == "runner":
        jobs[0]["runner_name"] = None
    elif problem == "plan":
        jobs[8]["steps"].clear()
    elif problem == "zero":
        step = jobs[0]["steps"][0]
        step["completed_at"] = step["started_at"]
    else:
        jobs[0]["steps"].clear()
    assert_that(mod.measure).raises(ValueError).when_called_with(42)


def test_summary(
    mod: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Compute medians before rounding and treat exactly 15 percent as a miss."""
    monkeypatch.setattr(
        mod,
        "measure",
        lambda i: mod.Sample("one", 300 + i, 61, (100,) * 7 + (109 + i,)),
    )
    assert_that(mod.main(IDS)).is_zero()
    assert_that(capsys.readouterr().out).contains(
        "Median PR seconds: 305.5",
        "Total job-minutes: 10.17",
        "Median spread: 14.50%",
        "Below 15%: 5/10",
    )
    monkeypatch.setattr(
        mod, "measure", lambda i: mod.Sample(str(i), 300, 60, (100,) * 8)
    )
    assert_that(mod.main(IDS)).is_equal_to(1)
    assert_that(capsys.readouterr().out).does_not_contain("Median")
    assert_that(mod.main).raises(SystemExit).when_called_with(["1"] * 10)
