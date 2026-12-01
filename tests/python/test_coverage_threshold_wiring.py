# SPDX-License-Identifier: MIT
"""Contract: every workflow that gates coverage and publishes the comment passes
the per-metric thresholds through, from one set of inputs to both (#1775).

A facade (test-node, test-python, rust-test and coverage, with their read-only
variants) declares a branch, function and statement threshold beside its line
threshold, hands all four to its ``check-coverage-threshold`` step together
with the report that step reads, and forwards all four to
``reusable-publish-test-summary.yml``. The publisher hands them to the rich
coverage comment with ``strict-thresholds: "true"``, so the comment states
the thresholds the gate enforced, and to the totals summary. A literal
threshold of 0 for the comment, the bug #1775 fixed, fails the contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
PUBLISHER = "reusable-publish-test-summary.yml"
METRICS = ("branches", "functions", "statements")
GATE = "check-coverage-threshold"


@dataclass(frozen=True)
class Facade:
    """A workflow that gates coverage and (in its publishing form) publishes it.

    Attributes:
        workflow: File name under ``.github/workflows``.
        prefix: Its threshold input names: ``<prefix>`` for lines,
            ``<prefix>-<metric>`` for the others.
        publishes: Whether the file calls the publisher (read-only variants
            do not).
    """

    workflow: str
    prefix: str
    publishes: bool = True


FACADES = (
    Facade("reusable-test-node.yml", "coverage-threshold"),
    Facade("reusable-test-node-run.yml", "coverage-threshold", publishes=False),
    Facade("reusable-test-python.yml", "coverage-threshold"),
    Facade("reusable-rust-test.yml", "coverage-threshold"),
    Facade("reusable-rust-test-run.yml", "coverage-threshold", publishes=False),
    Facade("reusable-coverage.yml", "threshold"),
)


def _load(workflow: str) -> dict[Any, Any]:
    """Return a workflow file as YAML (``on`` reads as ``True``)."""
    document: dict[Any, Any] = yaml.safe_load(
        (WORKFLOWS / workflow).read_text(encoding="utf-8"),
    )
    return document


def _inputs(document: dict[Any, Any]) -> dict[str, Any]:
    """Return a reusable workflow's inputs."""
    inputs: dict[str, Any] = document[True]["workflow_call"]["inputs"]
    return inputs


def _gate_steps(document: dict[Any, Any]) -> list[dict[str, Any]]:
    """Return every step, in any job, that uses the coverage gate."""
    return [
        step
        for job in document["jobs"].values()
        for step in job.get("steps", [])
        if str(step.get("uses", "")).endswith(f"/actions/{GATE}")
    ]


def _publish_calls(document: dict[Any, Any]) -> list[dict[str, Any]]:
    """Return every job that calls the publisher."""
    return [
        job
        for job in document["jobs"].values()
        if str(job.get("uses", "")).endswith(f"/{PUBLISHER}")
    ]


def _ref(name: str) -> str:
    """Return the expression that reads input ``name``."""
    return f"${{{{ inputs.{name} }}}}"


@pytest.mark.parametrize("facade", FACADES, ids=[facade.workflow for facade in FACADES])
def test_facade_declares_a_threshold_per_metric(facade: Facade) -> None:
    """Each metric has a number input that defaults to 0 (none)."""
    inputs = _inputs(_load(facade.workflow))
    for metric in METRICS:
        declared = inputs[f"{facade.prefix}-{metric}"]
        assert_that(declared["type"]).is_equal_to("number")
        assert_that(declared["default"]).is_equal_to(0)
        assert_that(declared["required"]).is_false()


@pytest.mark.parametrize("facade", FACADES, ids=[facade.workflow for facade in FACADES])
def test_the_gate_receives_every_threshold_and_its_report(facade: Facade) -> None:
    """The gate gets all four thresholds, the report and its format, and runs
    whenever any threshold is set."""
    steps = _gate_steps(_load(facade.workflow))
    assert_that(steps).is_length(1)
    gate = steps[0]
    condition = " ".join(str(gate.get("if", "")).split())
    with_ = gate["with"]
    assert_that(with_["threshold"]).is_equal_to(_ref(facade.prefix))
    for metric in METRICS:
        name = f"{facade.prefix}-{metric}"
        assert_that(with_[f"threshold-{metric}"]).is_equal_to(_ref(name))
        if facade.workflow != "reusable-coverage.yml":
            assert_that(condition).contains(f"inputs.{name} > 0")
    assert_that(str(with_["coverage-file"]).strip()).is_not_empty()
    assert_that(str(with_["coverage-format"]).strip()).is_not_empty()


@pytest.mark.parametrize(
    "facade",
    [facade for facade in FACADES if facade.publishes],
    ids=[facade.workflow for facade in FACADES if facade.publishes],
)
def test_the_publisher_receives_every_threshold(facade: Facade) -> None:
    """The publish call forwards the same four inputs the gate read."""
    calls = _publish_calls(_load(facade.workflow))
    assert_that(calls).is_length(1)
    with_ = calls[0]["with"]
    assert_that(with_["coverage-threshold"]).is_equal_to(_ref(facade.prefix))
    for metric in METRICS:
        assert_that(with_[f"coverage-threshold-{metric}"]).is_equal_to(
            _ref(f"{facade.prefix}-{metric}"),
        )


def test_the_rich_comment_states_the_enforced_thresholds() -> None:
    """The comment reads the gate's thresholds strictly, never a literal 0."""
    document = _load(PUBLISHER)
    inputs = _inputs(document)
    for metric in METRICS:
        assert_that(inputs[f"coverage-threshold-{metric}"]["default"]).is_equal_to("0")
    steps = document["jobs"]["publish-test-summary"]["steps"]
    rich = next(step for step in steps if step.get("id") == "rich-coverage")
    with_ = rich["with"]
    assert_that(with_["strict-thresholds"]).is_equal_to("true")
    assert_that(with_["threshold-lines"]).is_equal_to(_ref("coverage-threshold"))
    for metric in METRICS:
        assert_that(with_[f"threshold-{metric}"]).is_equal_to(
            _ref(f"coverage-threshold-{metric}"),
        )


def test_the_totals_summary_receives_every_threshold() -> None:
    """The fallback summary gets the gate's other thresholds to list them."""
    steps = _load(PUBLISHER)["jobs"]["publish-test-summary"]["steps"]
    summary = next(step for step in steps if step.get("id") == "generate-test-summary")
    env = summary["env"]
    assert_that(env["COVERAGE_THRESHOLD"]).is_equal_to(_ref("coverage-threshold"))
    for metric in METRICS:
        assert_that(env[f"COVERAGE_THRESHOLD_{metric.upper()}"]).is_equal_to(
            _ref(f"coverage-threshold-{metric}"),
        )


def test_the_custom_node_variant_has_no_gate_and_sets_no_threshold() -> None:
    """The custom-command variant gates nothing, so its comment states none."""
    document = _load("reusable-test-node-custom.yml")
    assert_that(_gate_steps(document)).is_empty()
    inputs = _inputs(document)
    assert_that(inputs).does_not_contain_key("coverage-threshold")
    with_ = _publish_calls(document)[0]["with"]
    for name in ("coverage-threshold", *(f"coverage-threshold-{m}" for m in METRICS)):
        assert_that(with_).does_not_contain_key(name)


def test_the_comment_and_gate_actions_take_the_inputs() -> None:
    """The actions declare the new inputs and pass each to their script."""
    comment = yaml.safe_load(
        (ROOT / ".github/actions/generate-coverage-comment/action.yml").read_text(
            encoding="utf-8",
        ),
    )
    assert_that(comment["inputs"]["strict-thresholds"]["default"]).is_equal_to("false")
    assert_that(comment["inputs"]["threshold-statements"]["default"]).is_equal_to("")
    env = comment["runs"]["steps"][1]["env"]
    assert_that(env["STRICT_THRESHOLDS"]).is_equal_to(
        "${{ inputs['strict-thresholds'] }}",
    )
    assert_that(env["THRESHOLD_STATEMENTS"]).is_equal_to(
        "${{ inputs['threshold-statements'] }}",
    )
    gate = yaml.safe_load(
        (ROOT / f".github/actions/{GATE}/action.yml").read_text(encoding="utf-8"),
    )
    env = gate["runs"]["steps"][0]["env"]
    for metric in METRICS:
        assert_that(gate["inputs"][f"threshold-{metric}"]["default"]).is_equal_to("")
        assert_that(env[f"THRESHOLD_{metric.upper()}"]).is_equal_to(
            f"${{{{ inputs.threshold-{metric} }}}}",
        )
    assert_that(env["COVERAGE_FILE"]).is_equal_to("${{ inputs.coverage-file }}")
    assert_that(env["COVERAGE_FORMAT"]).is_equal_to("${{ inputs.coverage-format }}")
