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


def _group(evaluator: ModuleType, context: dict[str, Any], mode: str = "full") -> str:
    """Render the canary job's concurrency key for an event context.

    Args:
        evaluator: Repository GitHub expression evaluator.
        context: Flat GitHub event bindings.
        mode: What the decide job answered.

    Returns:
        Rendered concurrency group.
    """
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    group = workflow["jobs"]["canary"]["concurrency"]["group"]
    decided = context | {"needs.decide.outputs.mode": mode}
    return str(evaluator.render(group, decided))


def test_no_run_can_be_cancelled_before_it_has_a_job() -> None:
    """A workflow-level group cancels runs without jobs, which the gate keeps red."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))

    assert_that(workflow).does_not_contain_key("concurrency")
    assert_that(workflow["jobs"]["decide"]).does_not_contain_key("concurrency")


@pytest.mark.parametrize(
    ("changes", "mode", "supersedes"),
    [
        ({"github.event.pull_request.head.sha": "new-head"}, "full", True),
        ({"github.event.pull_request.head.sha": "new-head"}, "skip", False),
        ({"github.event.pull_request.number": 43}, "full", False),
        ({"github.event.action": "labeled"}, "skip", False),
    ],
    ids=["new-head", "new-head-without-work", "different-pr", "label-without-work"],
)
def test_canary_supersession(
    load_script: Callable[[str], ModuleType],
    changes: dict[str, Any],
    mode: str,
    supersedes: bool,
) -> None:
    """A new commit's canary cancels the older one; a skipped job never does."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    original = {
        "github.event_name": "pull_request",
        "github.event.pull_request.number": 42,
        "github.event.pull_request.head.sha": "old-head",
        "github.event.action": "synchronize",
        "github.run_id": "100",
    }
    current = original | changes | {"github.run_id": "101"}
    assert_that(
        _group(evaluator=evaluator, context=original)
        == _group(evaluator=evaluator, context=current, mode=mode),
    ).is_equal_to(supersedes)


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


def test_same_ref_dispatches_get_distinct_groups(
    load_script: Callable[[str], ModuleType],
) -> None:
    """Two manual dispatches on one ref never cancel each other (#1123, #1352)."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    first = _group(evaluator=evaluator, context=_dispatch(run_id="900"))
    second = _group(evaluator=evaluator, context=_dispatch(run_id="901"))
    assert_that(first).is_not_equal_to(second)
    assert_that(first).does_not_contain("refs/heads/main")


def test_dispatch_never_joins_a_pr_group(
    load_script: Callable[[str], ModuleType],
) -> None:
    """A dispatch whose run ID equals a PR number keeps its own group."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    pull = {
        "github.event_name": "pull_request",
        "github.event.pull_request.number": 42,
        "github.event.action": "synchronize",
        "github.run_id": "7",
    }
    assert_that(_group(evaluator=evaluator, context=pull)).is_not_equal_to(
        _group(evaluator=evaluator, context=_dispatch(run_id="42")),
    )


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
        "github.event.pull_request.head.repo.fork": False,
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
        ({}, "labeled", WAIVE, True),
        ({}, "labeled", "release-bump", False),
        # A repository that is itself a fork still tests its own branches.
        ({"github.event.pull_request.head.repo.fork": True}, "opened", None, True),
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
    """The decide job runs for this repository's branches; a deleted fork is null."""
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
        "github.event.pull_request.number": 42 if event == "pull_request" else None,
        "inputs.include-manual": include,
    }
    cancel = workflow["jobs"]["canary"]["concurrency"]["cancel-in-progress"]
    assert_that(evaluator.render(cancel, context)).is_equal_to(event == "pull_request")
    group = _group(evaluator=evaluator, context=context)
    if event == "workflow_dispatch":
        other = context | _dispatch("901", "refs/heads/next")
        queued = group == _group(evaluator=evaluator, context=other)
        assert_that(queued).is_equal_to(enabled)
    assert_that(group).is_not_equal_to(
        _group(evaluator=evaluator, context=_dispatch("901"))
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
