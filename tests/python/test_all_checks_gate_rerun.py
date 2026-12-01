"""The privileged gate refresh must stay narrow and execute trusted code only."""

from pathlib import Path
from typing import Any

import yaml
from assertpy import assert_that

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
CALLER = "all-checks-gate-rerun.yml"
REUSABLE = "reusable-all-checks-gate-rerun.yml"
HANDLER = "scripts/ci/actions/all-checks-gate-rerun.sh"
PERMISSIONS = {"actions": "write", "contents": "read"}
REFRESH_STEP = "Refresh failed gates for the completed head"
GATE_INPUT = "${{ inputs.gate-workflow }}"
# The exact hosts the companion used before it called the reusable form.
CALLER_HOSTS = [
    "github.com:443",
    "api.github.com:443",
    "codeload.github.com:443",
    "objects.githubusercontent.com:443",
    "release-assets.githubusercontent.com:443",
]


def _load(name: str) -> dict[str, Any]:
    """Load one workflow file.

    Args:
        name: File name under .github/workflows.

    Returns:
        The parsed workflow.
    """
    workflow: dict[str, Any] = yaml.safe_load((WORKFLOWS / name).read_text())
    return workflow


def _triggers(workflow: dict[Any, Any]) -> dict[str, Any]:
    """Return the trigger map, which PyYAML may key as True.

    Args:
        workflow: A parsed workflow.

    Returns:
        The workflow's ``on`` mapping.
    """
    triggers: dict[str, Any] = workflow["on"] if "on" in workflow else workflow[True]
    return triggers


def test_rerun_names_cover_pr_workflows_without_self_loop() -> None:
    """Explicit names must follow additions and renames of PR workflows."""
    handler = _load(CALLER)
    trigger = _triggers(handler)["workflow_run"]
    expected = set()
    for path in WORKFLOWS.glob("*.yml"):
        workflow = yaml.safe_load(path.read_text())
        triggers = workflow.get("on", workflow.get(True, {}))
        pr_triggered = "pull_request" in triggers or "pull_request_target" in triggers
        if pr_triggered and workflow["name"] != "All Checks Gate":
            expected.add(workflow["name"])
    assert_that(set(trigger["workflows"])).is_equal_to(expected)
    assert_that(trigger["types"]).is_equal_to(["completed"])
    assert_that(handler["permissions"]).is_empty()
    assert_that(handler["concurrency"]["cancel-in-progress"]).is_false()
    assert_that(handler["concurrency"]["group"]).contains("github.event.workflow_run.head_sha")


def test_rerun_trigger_list_names_neither_gate_nor_companion() -> None:
    """The gate and the companion never trigger the companion (no loops)."""
    handler = _load(CALLER)
    names = set(_triggers(handler)["workflow_run"]["workflows"])
    assert_that(names).does_not_contain(_load("all-checks-gate.yml")["name"])
    assert_that(names).does_not_contain(handler["name"])


def test_rerun_caller_keeps_its_behaviour_through_the_reusable() -> None:
    """This repository's companion calls the local reusable with its old settings."""
    job = _load(CALLER)["jobs"]["refresh"]
    assert_that(job["uses"]).is_equal_to(f"./.github/workflows/{REUSABLE}")
    assert_that(job["permissions"]).is_equal_to(PERMISSIONS)
    assert_that(job["if"]).contains("run_attempt > 1")
    assert_that(job["if"]).contains("conclusion == 'success'")
    assert_that(job).does_not_contain("secrets")
    settings = job["with"]
    assert_that(settings["gate-workflow"]).is_equal_to("all-checks-gate.yml")
    assert_that(settings["timeout-minutes"]).is_equal_to(5)
    assert_that(settings["egress-policy"]).is_equal_to("block")
    assert_that(settings["allowed-endpoints-mode"]).is_equal_to("replace")
    assert_that(settings["allowed-endpoints"].split()).is_equal_to(CALLER_HOSTS)


def test_reusable_rerun_is_workflow_call_only_with_minimal_permissions() -> None:
    """The reusable asks for actions: write and contents: read, nothing more."""
    reusable = _load(REUSABLE)
    triggers = _triggers(reusable)
    assert_that(list(triggers)).is_equal_to(["workflow_call"])
    gate_input = triggers["workflow_call"]["inputs"]["gate-workflow"]
    assert_that(gate_input["required"]).is_true()
    assert_that(gate_input["type"]).is_equal_to("string")
    assert_that(reusable).does_not_contain("permissions")
    assert_that(list(reusable["jobs"])).is_equal_to(["refresh"])
    job = reusable["jobs"]["refresh"]
    assert_that(job["permissions"]).is_equal_to(PERMISSIONS)
    assert_that(job["if"]).contains("github.event_name == 'workflow_run'")
    assert_that(job["if"]).contains("run_attempt > 1")
    assert_that(job["if"]).contains("conclusion == 'success'")
    assert_that(job["concurrency"]["cancel-in-progress"]).is_false()
    assert_that(job["concurrency"]["group"]).contains("github.event.workflow_run.head_sha")
    # Two gates must not share a group: a pending run would be replaced.
    assert_that(job["concurrency"]["group"]).contains("inputs.gate-workflow")


def test_reusable_rerun_executes_only_pinned_tooling() -> None:
    """Never give pull request code, or the event's head, the write token."""
    steps = _load(REUSABLE)["jobs"]["refresh"]["steps"]
    harden = steps[0]
    assert_that(harden["uses"]).starts_with("step-security/harden-runner@")
    assert_that(steps[1]["name"]).is_equal_to("Verify harden-runner agent")
    assert_that(steps[-1]["name"]).is_equal_to("Recheck harden-runner agent")
    checkouts = [s for s in steps if s.get("uses", "").startswith("actions/checkout@")]
    assert_that(checkouts).is_length(1)
    checkout = checkouts[0]["with"]
    assert_that(checkout["repository"]).is_equal_to(
        "${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}"
    )
    assert_that(checkout["ref"]).starts_with("${{ job.workflow_sha")
    assert_that(checkout["path"]).is_equal_to(".lgtm-ci-tooling")
    assert_that(checkout["persist-credentials"]).is_false()
    assert_that(checkout["ref"]).does_not_contain("github.event")
    for step in steps:
        assert_that(step.get("uses", "")).described_as(step["name"]).does_not_contain(
            "download-artifact"
        )
        assert_that(str(step.get("with", {}).get("ref", ""))).described_as(
            step["name"]
        ).does_not_contain("github.event")


def test_reusable_rerun_passes_the_gate_name_through_the_environment() -> None:
    """The gate name reaches the handler as data, never as shell text."""
    steps = _load(REUSABLE)["jobs"]["refresh"]["steps"]
    (refresh,) = [s for s in steps if s["name"] == REFRESH_STEP]
    assert_that(refresh["run"]).is_equal_to(f"bash .lgtm-ci-tooling/{HANDLER}")
    assert_that(refresh["env"]["GATE_WORKFLOW"]).is_equal_to(GATE_INPUT)
    assert_that(refresh["env"]["GH_TOKEN"]).is_equal_to("${{ github.token }}")
    for step in steps:
        assert_that(step.get("run", "")).described_as(step["name"]).does_not_match(
            r"\$\{\{\s*inputs\.gate-workflow"
        )
