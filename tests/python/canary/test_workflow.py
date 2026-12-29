# SPDX-License-Identifier: MIT
"""Behavioral contracts for canary supersession and cancellation cleanup."""

from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = PROJECT_ROOT / ".github/workflows/external-consumer-canary.yml"


def test_pull_request_runs_share_no_lane() -> None:
    """Whatever two runs share, GitHub can cancel in; see also the queue test."""
    workflow: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    decide: dict[str, Any] = workflow["jobs"]["decide"]

    assert_that(workflow).does_not_contain_key("concurrency")
    assert_that(decide).does_not_contain_key("concurrency")


def _dispatch(run_id: str, ref: str = "refs/heads/main") -> dict[str, Any]:
    """Build a manual-dispatch context on ``ref`` (#1352).

    Args:
        run_id: The dispatch's run ID.
        ref: Branch the canary was dispatched on, also passed as ``inputs.ref``.

    Returns:
        Flat GitHub event bindings.
    """
    return {
        "github.event_name": "workflow_dispatch",
        "github.ref": ref,
        "inputs.ref": ref,
        "github.run_id": run_id,
    }


REPO_NAME = "github.event.pull_request.head.repo.full_name"
FORCE, WAIVE = "needs-external-canary", "canary-informational"


def _pull(changes: dict[str, Any], action: str, label: str | None) -> dict[str, Any]:
    """Build the context of a pull request event, as run 101.

    Args:
        changes: Pull request fields that differ from an ordinary branch.
        action: Event activity type.
        label: Label of a ``labeled`` event.

    Returns:
        Flat GitHub event bindings.
    """
    return {
        "github.event_name": "pull_request",
        "github.repository": "lgtm-hq/lgtm-ci",
        "github.run_id": "101",
        "github.event.action": action,
        "github.event.label.name": label,
        "github.event.pull_request.number": 42,
        "github.event.repository.fork": False,
        REPO_NAME: "lgtm-hq/lgtm-ci",
    } | changes


@pytest.mark.parametrize(
    ("pull", "action", "label", "decides"),
    [
        ({}, "opened", None, True),
        ({}, "synchronize", None, True),
        ({}, "reopened", None, True),
        ({}, "ready_for_review", None, True),
        ({}, "labeled", FORCE, True),
        ({}, "labeled", WAIVE, False),
        ({}, "labeled", "release-bump", False),
        # A copy that is itself a fork has no fixture App.
        ({"github.event.repository.fork": True}, "opened", None, False),
        ({REPO_NAME: "outsider/lgtm-ci"}, "opened", None, False),
        ({REPO_NAME: "outsider/lgtm-ci"}, "labeled", FORCE, False),
        ({REPO_NAME: None}, "synchronize", None, False),
    ],
)
def test_forks_and_other_labels_are_skipped(
    load_script: Callable[[str], ModuleType],
    pull: dict[str, Any],
    action: str,
    label: str | None,
    decides: bool,
) -> None:
    """Only this repository's own branches decide; a deleted fork is null."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    job = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["decide"]

    running = evaluator.evaluate(job["if"], _pull(pull, action, label))

    assert_that(running).is_equal_to(decides)


def test_canary_job_shows_as_skipped_without_work(
    load_script: Callable[[str], ModuleType],
) -> None:
    """Only the decision ``full`` starts the job, whatever else is written."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    job = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["canary"]
    assert_that(job["needs"]).is_equal_to("decide")
    for mode, runs in (("full", True), ("skip", False), ("", False)):
        context = {"needs.decide.outputs.mode": mode}
        assert_that(evaluator.evaluate(job["if"], context)).is_equal_to(runs)


def test_scripts_read_the_canary_job_by_its_name(
    load_script: Callable[[str], ModuleType],
) -> None:
    """The readers must tell the canary job from the decide job."""
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    name = jobs["canary"]["name"]
    runs = (PROJECT_ROOT / "scripts/ci/canary/runs.sh").read_text(encoding="utf-8")
    assert_that(runs).contains(f'CANARY_JOB_NAME="{name}"\n')
    verdict = load_script("scripts/ci/canary/canary_verdict.py")
    assert_that(verdict.CANARY_JOB).is_equal_to(name)
    evaluator = load_script("tests/helpers/gha_expr.py")
    decide = evaluator.render(jobs["decide"]["name"], _pull({}, "opened", None))
    mode = load_script("scripts/ci/canary/run_mode.py")
    assert_that(decide).is_equal_to(mode.DECIDE_JOB.format(42))


@pytest.mark.parametrize(
    ("event", "include", "enabled"),
    [
        ("pull_request", False, False),
        ("pull_request", True, False),
        ("workflow_dispatch", False, False),
        ("workflow_dispatch", True, True),
    ],
)
def test_release_dispatch_queue(
    load_script: Callable[[str], ModuleType],
    event: str,
    include: bool,
    enabled: bool,
) -> None:
    """Only release dispatches share a non-cancelling group across refs."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    option = workflow["on"]["workflow_dispatch"]["inputs"]["include-manual"]
    assert_that(option["type"]).is_equal_to("boolean")
    assert_that(option["default"]).is_false()
    evaluator = load_script("tests/helpers/gha_expr.py")
    context = _dispatch("900") | {
        "github.event_name": event,
        "github.event.pull_request.number": 42,
        "github.event.pull_request.head.sha": "a" * 40,
        "github.event.before": "b" * 40,
        "github.run_attempt": 1.0,
        "inputs.include-manual": include,
    }
    queue = workflow["jobs"]["canary"]["concurrency"]
    assert_that(queue["cancel-in-progress"]).is_false()
    group = evaluator.render(queue["group"], context)
    # The same event again: two runs of one commit share everything but their ID.
    other = context | {"github.run_id": "901", "github.ref": "refs/heads/next"}
    assert_that(group == evaluator.render(queue["group"], other)).is_equal_to(enabled)
    assert_that(group).is_not_equal_to(
        evaluator.render(queue["group"], _dispatch("901"))
    )
    steps = workflow["jobs"]["canary"]["steps"]
    step = next(s for s in steps if s.get("name") == "Run external consumer canary")
    setting = step["env"]["CANARY_INCLUDE_MANUAL"]
    assert_that(evaluator.render(setting, context)).is_equal_to(enabled)


@pytest.mark.parametrize("status", ["success", "failure", "cancelled"])
@pytest.mark.parametrize("token", ["fixture-token", ""])
def test_cleanup_runs_after_cancellation(
    load_script: Callable[[str], ModuleType],
    status: str,
    token: str,
) -> None:
    """Run cleanup even after cancellation when the fixture token is present."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    cleanup = next(
        step
        for step in workflow["jobs"]["canary"]["steps"]
        if step.get("run", "").endswith(" --cleanup")
    )
    evaluator = load_script("tests/helpers/gha_expr.py")
    assert_that(
        evaluator.evaluate(
            expression=cleanup["if"],
            context={
                "job.status": status,
                "steps.fixture-token.outputs.token": token,
            },
        ),
    ).is_equal_to(bool(token))
