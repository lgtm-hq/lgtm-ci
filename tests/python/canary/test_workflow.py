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
            True,  # Shares the lane so a push still cancels it, but only waits.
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


VERSION_PULL = {
    "github.event.pull_request.head.ref": "release/v1.2.3",
    "github.event.pull_request.user.login": "lgtm-release-bot[bot]",
}
FORK = {
    "github.event.pull_request.head.repo.fork": True,
    "github.event.pull_request.head.repo.full_name": "outsider/lgtm-ci",
}
OTHER_AUTHOR = VERSION_PULL | {"github.event.pull_request.user.login": "someone"}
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
        "github.event.pull_request.head.ref": "fix/thing",
        "github.event.pull_request.head.repo.fork": False,
        "github.event.pull_request.head.repo.full_name": "lgtm-hq/lgtm-ci",
        "github.event.pull_request.user.login": "someone",
    } | changes


@pytest.mark.parametrize(
    ("pull", "action", "label", "expected"),
    [
        ({}, "opened", None, (True, True)),
        ({}, "synchronize", None, (True, True)),
        ({}, "reopened", None, (True, True)),
        ({}, "ready_for_review", None, (True, True)),
        ({}, "labeled", "documentation", (False, None)),
        ({}, "labeled", FORCE, (True, False)),
        ({}, "labeled", WAIVE, (True, True)),
        (VERSION_PULL, "opened", None, (True, True)),
        (VERSION_PULL, "synchronize", None, (True, True)),
        (VERSION_PULL, "labeled", "release-bump", (False, None)),
        (VERSION_PULL, "labeled", FORCE, (False, None)),
        (VERSION_PULL, "labeled", WAIVE, (True, True)),
        (OTHER_AUTHOR, "labeled", FORCE, (True, False)),
        (FORK, "opened", None, (False, None)),
        (FORK, "labeled", FORCE, (False, None)),
        (VERSION_PULL | FORK, "opened", None, (False, None)),
    ],
)
def test_each_event_decides_waits_or_skips(
    load_script: Callable[[str], ModuleType],
    pull: dict[str, Any],
    action: str,
    label: str | None,
    expected: tuple[bool, bool | None],
) -> None:
    """A run without work is skipped in a lane of its own (#1339).

    ``expected`` says whether the decide job runs, and whether the run stops the
    canary in progress on the pull request; None means that they share no lane.
    """
    decides, cancels = expected
    evaluator = load_script("tests/helpers/gha_expr.py")
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    context = _pull(pull, action, label)

    running = evaluator.evaluate(workflow["jobs"]["decide"]["if"], context)
    group = _group(evaluator=evaluator, context=context)
    cancel = evaluator.render(workflow["concurrency"]["cancel-in-progress"], context)

    assert_that(running).is_equal_to(decides)
    assert_that(group.endswith("-active")).is_equal_to(decides)
    assert_that(group.endswith("-101")).is_not_equal_to(decides)
    if cancels is not None:
        assert_that(cancel).is_same_as(cancels)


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


@pytest.mark.parametrize(
    ("pull", "expected"),
    [
        ({}, False),
        (VERSION_PULL, True),
        (OTHER_AUTHOR, False),
        (VERSION_PULL | {"github.event.pull_request.head.ref": "topic"}, False),
        (VERSION_PULL | FORK, False),
    ],
    ids=["ordinary", "version", "other-author", "other-branch", "fork"],
)
def test_version_pull_requests_are_the_release_apps_own(
    load_script: Callable[[str], ModuleType],
    pull: dict[str, Any],
    expected: bool,
) -> None:
    """The decision script and release-auto-merge.yml mean the same author."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["decide"][
        "steps"
    ]
    env = next(step["env"] for step in steps if step.get("id") == "decide")

    found = evaluator.render(env["VERSION_PR"], _pull(pull, "opened", None))

    assert_that(found).is_same_as(expected)
    merge = WORKFLOW.with_name("release-auto-merge.yml").read_text(encoding="utf-8")
    author = VERSION_PULL["github.event.pull_request.user.login"]
    assert_that(merge).contains(f"RELEASE_BOT: {author}\n")


def test_scripts_read_the_canary_job_by_its_name(
    load_script: Callable[[str], ModuleType],
) -> None:
    """Both readers must find the job beside the decide job."""
    name = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["canary"][
        "name"
    ]
    runs = (PROJECT_ROOT / "scripts/ci/canary/runs.sh").read_text(encoding="utf-8")
    assert_that(runs).contains(f'CANARY_JOB_NAME="{name}"\n')
    verdict = load_script("scripts/ci/canary/canary_verdict.py")
    assert_that(verdict.CANARY_JOB).is_equal_to(name)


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
