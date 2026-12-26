# SPDX-License-Identifier: MIT
"""Tests for the workflow steps that record and publish BATS durations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
MAIN_ONLY = (
    "github.event_name == 'push' && github.ref == "
    "format('refs/heads/{0}', github.event.repository.default_branch) "
    "&& !github.event.repository.fork"
)


def _steps(workflow: str, job: str) -> list[dict[str, Any]]:
    """Return one job's steps of a workflow file."""
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    document = yaml.safe_load(text)
    steps: list[dict[str, Any]] = document["jobs"][job]["steps"]
    return steps


def _by_name(steps: list[dict[str, Any]], name: str) -> tuple[int, dict[str, Any]]:
    """Return a step and its position."""
    for index, step in enumerate(steps):
        if step.get("name") == name:
            return index, step
    raise AssertionError(f"no step {name!r}")


def _condition(step: dict[str, Any]) -> str:
    """Return a step's if: with whitespace collapsed."""
    return " ".join(str(step["if"]).split())


@pytest.mark.parametrize(
    "workflow",
    ["reusable-test-shell.yml", "reusable-test-shell-run.yml"],
)
def test_shard_step_is_best_effort_and_main_only(workflow: str) -> None:
    """The shard step runs on default-branch pushes and cannot fail the shard."""
    steps = _steps(workflow, "test-sharded")
    record_at, record = _by_name(steps, "Record shard BATS durations")
    upload_at, upload = _by_name(steps, "Upload test results")
    recheck_at, _recheck = _by_name(steps, "Recheck harden-runner agent")

    assert_that(_condition(record)).contains(MAIN_ONLY).contains("!cancelled()")
    assert_that(record["continue-on-error"]).is_true()
    assert_that(record["run"]).contains("bats-durations.py").contains(" shard ")
    for argument in (
        '--run-attempt "$GITHUB_RUN_ATTEMPT"',
        '--sha "$GITHUB_SHA"',
        "--filter-marker bats-filter-used.txt",
        "--wall-ms-file bats-duration-ms.txt",
        "--bats-version-file bats-version.txt",
    ):
        assert_that(record["run"]).contains(argument)
    assert_that(record["run"]).does_not_contain("${{")
    assert_that(record["env"]).does_not_contain_key("TEST_FILTER")
    assert_that(record_at).is_less_than(upload_at)
    assert_that(recheck_at).is_equal_to(len(steps) - 1)
    assert_that(upload["with"]["path"]).contains("/bats-durations-shard.json")


@pytest.mark.parametrize(
    "workflow",
    ["reusable-test-shell.yml", "reusable-test-shell-run.yml"],
)
def test_aggregate_publishes_durations_on_main_only(workflow: str) -> None:
    """Merge and upload: main only, best effort, stable name, 90 days."""
    steps = _steps(workflow, "aggregate")
    merge_at, merge = _by_name(steps, "Merge shard BATS durations")
    upload_at, upload = _by_name(steps, "Upload BATS durations")
    warn_at, warn = _by_name(steps, "Warn on failed BATS durations upload")
    download_at, _download = _by_name(steps, "Finalize shard TAP download")
    recheck_at, _recheck = _by_name(steps, "Recheck harden-runner agent")

    assert_that(_condition(merge)).contains(MAIN_ONLY)
    assert_that(merge["continue-on-error"]).is_true()
    assert_that(merge["run"]).contains('--run-attempt "$GITHUB_RUN_ATTEMPT"')
    assert_that(merge["run"]).does_not_contain("${{")
    assert_that(upload["continue-on-error"]).is_true()
    assert_that(upload["if"]).contains("steps.durations.outcome == 'success'")
    assert_that(upload["with"]["name"]).is_equal_to(
        "${{ inputs.artifact-prefix }}-bats-durations",
    )
    assert_that(upload["with"]["retention-days"]).is_equal_to(90)
    assert_that(upload["with"]["path"]).ends_with("/bats-durations.json")
    assert_that(warn["if"]).contains("steps.upload-durations.outcome == 'failure'")
    assert_that([download_at, merge_at, upload_at, warn_at, recheck_at]).is_sorted()
    assert_that(recheck_at).is_equal_to(len(steps) - 1)


@pytest.mark.parametrize(
    "workflow",
    ["reusable-test-shell.yml", "reusable-test-shell-run.yml"],
)
def test_one_default_branch_plan_drives_every_leg(workflow: str) -> None:
    """A PR cannot supply history and an absent setup output fails closed."""
    # pylint: disable=too-many-locals  # One assertion chain per workflow step.
    jobs = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))["jobs"]
    setup = jobs["shard-setup"]
    assert_that(setup["permissions"]).is_equal_to({"contents": "read"})
    validation = _by_name(jobs["test"]["steps"], "Validate shard strategy")[1]
    assert_that(validation["run"]).ends_with("bats_sharding.py validate")
    steps = setup["steps"]
    checkout_at, checkout = _by_name(steps, "Checkout repository")
    # #1949: discovery needs no history; the snapshot has its own checkout.
    assert_that(checkout["with"]["fetch-depth"]).is_equal_to(1)
    matrix_at = _by_name(steps, "Generate coverage shard matrix")[0]
    ref_at, ref = _by_name(steps, "Choose BATS duration snapshot commit")
    fetch_at, fetch = _by_name(steps, "Fetch BATS duration snapshot")
    plan_at, plan = _by_name(steps, "Plan coverage shards")
    assert_that([checkout_at, matrix_at, ref_at, fetch_at, plan_at]).is_sorted()
    duration_only = "inputs.shard-strategy == 'duration'"
    assert_that(ref["if"]).is_equal_to(duration_only)
    assert_that(ref["run"]).ends_with("bats_sharding.py snapshot-ref")
    assert_that(fetch["if"]).is_equal_to(duration_only)
    # A failed fetch falls back to hash with a warning instead of failing setup.
    assert_that(fetch["continue-on-error"]).is_true()
    assert_that(fetch["uses"]).starts_with("actions/checkout@")
    assert_that(fetch["with"]).is_equal_to(
        {
            "ref": "${{ steps.snapshot-ref.outputs.ref }}",
            "path": ".lgtm-ci-bats-snapshot",
            "fetch-depth": 1,
            "sparse-checkout": (
                ".github/${{ inputs.artifact-prefix }}-bats-durations.json"
            ),
            "sparse-checkout-cone-mode": False,
            "persist-credentials": False,
        },
    )
    assert_that(plan["run"]).ends_with("bats_sharding.py plan")
    assert_that(plan["env"]["SHARD_STRATEGY"]).is_equal_to(
        "${{ inputs.shard-strategy }}"
    )
    assert_that(plan["env"]["SNAPSHOT_DIR"]).contains(".lgtm-ci-bats-snapshot")
    assert_that(plan["env"]["SNAPSHOT_REF"]).is_equal_to(
        "${{ steps.snapshot-ref.outputs.ref }}"
    )
    assert_that(plan["env"]).does_not_contain_key("SNAPSHOT_SHA")
    assert_that(str(setup)).does_not_contain("head.sha")
    assert_that(setup["outputs"]["plan"]).is_equal_to(
        "${{ steps.assignment.outputs.plan }}"
    )
    leg = jobs["test-sharded"]
    assert_that(leg["needs"]).is_equal_to("shard-setup")
    run = _by_name(leg["steps"], "Run BATS tests with coverage")[1]
    assert_that(run["env"]["SHARD_PLAN"]).is_equal_to(
        "${{ needs.shard-setup.outputs.plan || 'invalid' }}",
    )
    assert_that(run["env"]["KCOV_SUITE_TIMEOUT_MINUTES"]).is_equal_to("15")
    assert_that(run["env"]).does_not_contain_key(
        "SNAPSHOT_SHA", "SNAPSHOT_DIR", "SNAPSHOT_REF", "SHARD_STRATEGY"
    )
    gate = _by_name(jobs["aggregate"]["steps"], "Fail if a coverage shard failed")[1]
    assert_that(_condition(gate)).contains("needs.test-sharded.result != 'success'")


def test_ci_opts_into_duration_with_twelve_shards() -> None:
    """The repository retains its twelve shards and coverage floor."""
    jobs = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["jobs"]
    inputs = jobs["shell-tests"]["with"]
    assert_that(inputs["coverage-shards"]).is_equal_to(12)
    assert_that(inputs["shard-strategy"]).is_equal_to("duration")
    assert_that(inputs["coverage-threshold"]).is_equal_to(84)
