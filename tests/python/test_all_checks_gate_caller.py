"""Keep the additive gate scheduled alongside every PR-triggered check."""

from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that
from workflow_yaml import MISSING, Workflow

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


@pytest.fixture(scope="module", name="workflows")
def fixture_workflows() -> dict[str, Workflow]:
    """Read each caller once for the cross-workflow contracts."""
    return {path.name: Workflow(path) for path in WORKFLOWS.glob("*.yml")}


def test_gate_covers_other_workflows_pull_request_events(
    workflows: dict[str, Workflow],
) -> None:
    """A later label/title event must invalidate the previous gate result."""
    gate_events = workflows["all-checks-gate.yml"].pull_request_types()
    for name, workflow in workflows.items():
        missing = workflow.pull_request_types() - gate_events
        assert_that(missing).described_as(f"{name}: missing {missing}").is_empty()


def test_gate_is_dedicated_read_only_and_fail_closed(
    workflows: dict[str, Workflow],
) -> None:
    """Dogfood the current local reusable without hiding checks or empty heads."""
    gate = workflows["all-checks-gate.yml"]
    assert_that(gate.job_ids()).is_equal_to(("gate",))
    assert_that(gate.job_uses("gate")).is_equal_to(
        "./.github/workflows/reusable-all-checks-gate.yml"
    )
    assert_that(gate.permissions()).is_equal_to({})
    assert_that(gate.job_field("gate", "permissions")).is_equal_to(
        dict.fromkeys(("actions", "checks", "contents", "statuses"), "read")
    )
    assert_that(gate.job_field("gate", "with")).is_equal_to(
        {
            "allow-empty": False,
            "cancelled-without-jobs": "fail",
            "fail-on-draft": True,
            "egress-policy": "block",
            "egress-preset": "github-results",
            "timeout-minutes": 90,
        }
    )
    callers = []
    for name, workflow in workflows.items():
        for job in workflow.job_ids():
            uses = workflow.job_uses(job)
            if isinstance(uses, str) and "reusable-all-checks-gate.yml" in uses:
                callers.append(name)
    assert_that(callers).is_equal_to(["all-checks-gate.yml"])


def test_gate_covers_merge_queue_and_isolates_concurrency(
    workflows: dict[str, Workflow],
) -> None:
    """PR and merge-queue only; label/title refreshes must not cancel each other."""
    gate = workflows["all-checks-gate.yml"]
    # A push run on main gates nothing and only turns main red (#1289).
    assert_that(gate.events()).does_not_contain("push").contains("merge_group")
    assert_that(gate.pull_request_types()).contains("edited", "labeled")
    assert_that(gate.concurrency_field("cancel-in-progress")).is_same_as(False)
    assert_that(gate.concurrency_field("group")).contains(
        "github.workflow",
        "github.event_name",
        "github.event.pull_request.head.sha || github.sha",
    )


PR_CANCELLING_CALLERS = (
    "validate-action-pinning.yml",
    "validate-lintro-version.yml",
    "npm-set-self-test.yml",
    "playwright-python-self-test.yml",
    "python-pipenv-self-test.yml",
    "python-poetry-self-test.yml",
    "ai-review.yml",
    "dependency-review.yml",
)

NON_PR_EVENTS = (
    ("push", "refs/heads/main"),
    ("merge_group", "refs/heads/gh-readonly-queue/main/pr-1289-head"),
    ("workflow_dispatch", "refs/heads/main"),
)


def _identity(
    evaluator: ModuleType,
    name: str,
    context: dict[str, Any],
) -> tuple[str, Any]:
    """Return a caller's (group, cancel-in-progress) for one execution.

    Args:
        evaluator: Repository GitHub expression evaluator.
        name: Workflow file name under .github/workflows.
        context: Flat GitHub context bindings.

    Returns:
        Case-folded group (GitHub compares groups case-insensitively) and the
        evaluated cancel-in-progress value.
    """
    workflow = Workflow(WORKFLOWS / name)
    group = evaluator.render(workflow.concurrency_field("group"), context)
    assert_that(group).described_as(name).does_not_contain("${{")
    assert_that(group.strip()).described_as(name).is_not_empty()
    cancel = evaluator.render(workflow.concurrency_field("cancel-in-progress"), context)
    return group.casefold(), cancel


def _context(name: str, **overrides: Any) -> dict[str, Any]:
    """Build a pull_request execution context, with overrides applied.

    Args:
        name: Workflow file name, used for github.workflow_ref.
        **overrides: Dotted context paths to replace.

    Returns:
        Flat GitHub context bindings.
    """
    ref = overrides.get("github.ref", "refs/pull/1289/merge")
    return {
        "github.workflow_ref": f"lgtm-hq/lgtm-ci/.github/workflows/{name}@{ref}",
        "github.event_name": "pull_request",
        "github.event.pull_request.number": 1289,
        "github.ref": ref,
        "github.sha": "old-head",
        "github.run_id": "1001",
        "github.run_attempt": 1,
    } | overrides


def test_callers_replace_superseded_pull_request_runs(
    load_script: Callable[[str], ModuleType],
) -> None:
    """A new PR head shares the PR's group and cancels the superseded run."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    for name in PR_CANCELLING_CALLERS:
        first = _identity(evaluator, name, _context(name))
        assert_that(first[1]).described_as(name).is_same_as(True)
        newer = _context(
            name,
            **{"github.sha": "new-head", "github.run_id": "1002"},
        )
        assert_that(_identity(evaluator, name, newer)).described_as(name).is_equal_to(
            first
        )
        other_pr = _context(name, **{"github.event.pull_request.number": 1290})
        assert_that(_identity(evaluator, name, other_pr)[0]).described_as(
            name
        ).is_not_equal_to(first[0])


def test_callers_never_cancel_or_replace_non_pull_request_runs(
    load_script: Callable[[str], ModuleType],
) -> None:
    """Every non-PR run/attempt owns a group, so none is cancelled or replaced.

    cancel-in-progress: false alone is not enough: GitHub keeps one pending
    run per group and a newer queued run replaces it (#1289).
    """
    evaluator = load_script("tests/helpers/gha_expr.py")
    for name in PR_CANCELLING_CALLERS:
        pr_group = _identity(evaluator, name, _context(name))[0]
        for event, ref in NON_PR_EVENTS:
            groups: set[str] = set()
            for run_id in ("1001", "1002", "1003"):
                for attempt in (1, 2):
                    execution = _context(
                        name,
                        **{
                            "github.event_name": event,
                            "github.ref": ref,
                            "github.event.pull_request.number": None,
                            "github.run_id": run_id,
                            "github.run_attempt": attempt,
                        },
                    )
                    group, cancel = _identity(evaluator, name, execution)
                    case = f"{name} {event}"
                    assert_that(cancel).described_as(case).is_same_as(False)
                    assert_that(groups).described_as(case).does_not_contain(group)
                    assert_that(group).described_as(case).is_not_equal_to(pr_group)
                    groups.add(group)


def test_ai_review_supersession_is_caller_owned(
    load_script: Callable[[str], ModuleType],
) -> None:
    """The reusable has no group to collide with; the caller cancels per PR (#1352)."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    reusable = Workflow(WORKFLOWS / "reusable-ai-review.yml")
    assert_that(reusable.concurrency_field("group")).is_same_as(MISSING)
    for job in reusable.job_ids():
        assert_that(reusable.job_field(job, "concurrency")).is_same_as(MISSING)
    context = _context("ai-review.yml")
    group, cancel = _identity(evaluator, "ai-review.yml", context)
    assert_that(cancel).is_true()
    newer = context | {"github.run_id": "2002", "github.sha": "new-head"}
    assert_that(_identity(evaluator, "ai-review.yml", newer)).is_equal_to((group, True))
