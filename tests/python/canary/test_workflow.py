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


def _group(evaluator: ModuleType, context: dict[str, Any]) -> str:
    """Render the actual workflow concurrency key for an event context.

    Args:
        evaluator: Repository GitHub expression evaluator.
        context: Flat GitHub event bindings.

    Returns:
        Rendered concurrency group.
    """
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return str(evaluator.render(workflow["concurrency"]["group"], context))


@pytest.mark.parametrize(
    ("changes", "supersedes"),
    [
        ({"github.event.pull_request.head.sha": "new-head"}, True),
        ({"github.event.pull_request.number": 43}, False),
        (
            {
                "github.event.action": "labeled",
                "github.event.label.name": "unrelated-label",
            },
            False,
        ),
        (
            {
                "github.event.action": "labeled",
                "github.event.label.name": "needs-external-canary",
            },
            True,
        ),
        (
            {
                "github.event.action": "labeled",
                "github.event.label.name": "canary-informational",
            },
            True,
        ),
    ],
    ids=["new-head", "different-pr", "unrelated-label", "force", "override"],
)
def test_canary_supersession(
    load_script: Callable[[str], ModuleType],
    changes: dict[str, Any],
    supersedes: bool,
) -> None:
    """Cancel older PR heads while preserving unrelated-label fast skips."""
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
        == _group(evaluator=evaluator, context=current),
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


def test_canary_group_still_cancels_in_progress() -> None:
    """Superseded PR heads still cancel; only the group key changed."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert_that(workflow["concurrency"]["cancel-in-progress"]).is_true()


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
        "inputs.include-manual": include,
    }
    queue = workflow["jobs"]["canary"]["concurrency"]
    assert_that(queue["cancel-in-progress"]).is_false()
    group = evaluator.render(queue["group"], context)
    other = context | _dispatch("901", "refs/heads/next")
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
