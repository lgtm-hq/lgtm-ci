# SPDX-License-Identifier: MIT
"""Contract queries over equivalent workflow layouts and a composite action."""

from collections.abc import Callable
from pathlib import Path

import pytest
from assertpy import assert_that
from workflow_yaml import MISSING, Workflow

Installer = Callable[[str, str], Path]


@pytest.fixture(name="workflow", params=["contract-block", "contract-flow"])
def fixture_workflow(
    request: pytest.FixtureRequest, install_fixture: Installer
) -> Workflow:
    """Exercise the same queries with different key order, quoting and layout."""
    return Workflow(install_fixture(f"workflows/{request.param}.yml", "workflow.yml"))


def test_job_order(install_fixture: Installer) -> None:
    """Job enumeration preserves document order even when lookup is by ID."""
    block = Workflow(install_fixture("workflows/contract-block.yml", "block.yml"))
    flow = Workflow(install_fixture("workflows/contract-flow.yml", "flow.yml"))
    assert_that(block.job_ids()).is_equal_to(("verify", "call"))
    assert_that(flow.job_ids()).is_equal_to(("call", "verify"))


def test_job_fields(workflow: Workflow) -> None:
    """Read job fields and reusable calls regardless of mapping layout."""
    assert_that(workflow.job_field("verify", "runs-on")).is_equal_to("ubuntu-latest")
    assert_that(workflow.job_uses("call")).is_equal_to(
        "./.github/workflows/reusable.yml"
    )
    assert_that(workflow.job_if("verify")).is_equal_to(
        "github.event_name == 'push' || github.event_name == 'pull_request'"
    )
    assert_that(workflow.job_if("call")).is_same_as(False)
    assert_that(workflow.permissions()).is_equal_to({})


def test_step_fields(workflow: Workflow) -> None:
    """Select the first duplicate name and fold only conditions, preserving literals."""
    assert_that(workflow.step_field("Record result", "run", job="verify")).is_equal_to(
        "echo first\necho second\n"
    )
    assert_that(workflow.step_if("Record result", job="verify")).is_equal_to(
        "success() && github.ref_name == 'two  spaces'"
    )


def test_triggers_and_outputs(workflow: Workflow) -> None:
    """Quoted and unquoted on keys expose output expressions and default PR types."""
    assert_that(workflow.output_expr("result")).is_equal_to(
        "${{ jobs.verify.outputs.result }}"
    )
    assert_that(workflow.pull_request_types()).is_equal_to(
        {"opened", "synchronize", "reopened"}
    )


def test_explicit_types(install_fixture: Installer) -> None:
    """Explicit event types replace defaults, and a bare workflow_call has no output."""
    workflow = Workflow(
        install_fixture("workflows/explicit-events.yml", "workflow.yml")
    )
    assert_that(workflow.pull_request_types()).is_equal_to({"edited", "labeled"})
    assert_that(workflow.output_expr("result")).is_same_as(MISSING)


def test_missing_fields(workflow: Workflow) -> None:
    """Missing jobs, steps and fields share a sentinel distinct from YAML values."""
    assert_that(workflow.job_field("missing", "runs-on")).is_same_as(MISSING)
    assert_that(workflow.job_if("missing")).is_same_as(MISSING)
    assert_that(workflow.job_uses("verify")).is_same_as(MISSING)
    assert_that(workflow.step_if("Record result", job="missing")).is_same_as(MISSING)
    assert_that(workflow.step_if("Record", job="verify")).is_same_as(MISSING)
    assert_that(workflow.step_field("Record result", "uses", job="verify")).is_same_as(
        MISSING
    )
    assert_that(workflow.output_expr("missing")).is_same_as(MISSING)


def test_composite_steps(install_fixture: Installer) -> None:
    """Composite steps keep false and empty fields distinct from missing ones."""
    action = Workflow(install_fixture("workflows/composite-steps.yml", "action.yml"))
    assert_that(action.job_ids()).is_empty()
    assert_that(action.pull_request_types()).is_empty()
    assert_that(action.step_if("Prepare")).is_equal_to("always() && !cancelled()")
    assert_that(action.step_if("Finish")).is_same_as(False)
    assert_that(action.step_field("Finish", "working-directory")).is_equal_to("")
    assert_that(action.step_field("Prepare", "working-directory")).is_same_as(MISSING)
    assert_that(action.step_if("Prepare", job="verify")).is_same_as(MISSING)


def test_null_containers_return_missing(install_fixture: Installer) -> None:
    """Explicitly null intermediate mappings yield MISSING without hiding leaf nulls."""
    workflow = Workflow(
        install_fixture("workflows/null-containers.yml", "workflow.yml")
    )
    assert_that(workflow.output_expr("result")).is_same_as(MISSING)
    assert_that(workflow.concurrency_field("group")).is_same_as(MISSING)
    assert_that(workflow.step_field("Run", "run", job="empty")).is_same_as(MISSING)
    assert_that(workflow.job_if("empty")).is_none()
