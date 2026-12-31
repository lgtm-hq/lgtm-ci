# SPDX-License-Identifier: MIT
"""The coverage gate and its comment judge one piece of evidence (#1775).

``test_coverage_threshold_wiring.py`` checks which inputs each workflow hands
on. These tests run what the workflows run: each step's ``if:`` is evaluated
and its ``with:`` and ``env:`` are rendered from the workflow file by
``gha_expr``, then the real parse, gate, staging and comment scripts run on
the result. They cover the paths where the gate and the comment could still
part ways:

- a Node gate on the single line threshold while ``coverage-summary-file``
  names another report than the one the parser reads;
- a failed gate in ``reusable-coverage.yml``, whose merged report the comment
  needs to name the missed threshold;
- a Node gate on the single line threshold whose parser reported no
  percentage at all, while the comment's reader computes one from the same
  report;
- a coverage artifact that never arrived, or arrived without its report,
  which the publisher tolerates;
- an artifact that holds only a marker, extracted over a report the
  publisher's checkout already holds;
- a Python run without a coverage report under an explicit line threshold
  of 0;
- a negative single threshold, which must reach the gate's validation.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import coverage_gate_workflow as wf
import pytest
from assertpy import assert_that
from deploy_trigger_workflow import rendered

pytestmark = pytest.mark.skipif(
    shutil.which("jq") is None,
    reason="the coverage scripts need jq",
)

#: Where a publisher used to download coverage: a directory of its checkout.
CHECKOUT_DOWNLOAD = "coverage-test-summary"


#: The Node parser's own report path, and a path a caller may set instead.
DEFAULT_SUMMARY = "coverage/coverage-summary.json"
CUSTOM_SUMMARY = "custom/summary.json"
#: A per-file Istanbul report: 8 of 10 lines, and no ``total`` for the parser.
PER_FILE_REPORT = "coverage/istanbul-lines-only.json"


def _node_context(summary: str = CUSTOM_SUMMARY, **given: Any) -> wf.Context:
    """Return the context of a same-repository pull request Node run."""
    context = wf.workflow_inputs(
        "reusable-test-node.yml",
        coverage=True,
        coverage_summary_file=summary,
        **given,
    )
    context.update(
        {
            "github.event_name": "pull_request",
            "github.event.pull_request.head.repo.fork": False,
            "github.event.pull_request.draft": False,
            "matrix.node-version": "22",
            "job.workflow_sha": "0" * 40,
            "steps.run.outputs.exit-code": "0",
        },
    )
    return context


@dataclass(frozen=True)
class NodeRun:
    """What one Node test job and its publisher did.

    Attributes:
        percent: The parse step's ``coverage-percent`` output; empty when the
            step wrote none.
        gate: The gate's exit status (0 when its ``if:`` skipped it).
        message: The gate's ``message`` output.
        rich: The rich comment's ``with:``, or ``None`` when the publisher
            took the totals summary.
    """

    percent: str
    gate: int
    message: str
    rich: dict[str, str] | None


def _node_parse_and_gate(tmp_path: Path, context: wf.Context) -> tuple[str, int, str]:
    """Run a Node test job's parse and gate steps on the workspace as it is.

    Returns:
        The parse step's ``coverage-percent`` output (empty when it wrote
        none), the gate's exit status (0 when its ``if:`` skipped it) and the
        gate's ``message`` output.
    """
    document = wf.load_workflow("reusable-test-node.yml")
    parse = wf.run_script(
        "run-vitest.sh",
        wf.render_mapping(wf.find_step(document, "Parse results")["env"], context),
        tmp_path,
    )
    assert_that(parse.returncode).described_as(parse.stderr).is_equal_to(0)
    # An output the step did not write reads as empty, as in a workflow.
    percent = wf.script_outputs("run-vitest.sh", tmp_path).get("coverage-percent", "")
    context = {**context, "steps.parse.outputs.coverage-percent": percent}
    gate_step = wf.find_step(document, "Check coverage threshold")
    if not wf.step_runs(gate_step, context):
        return percent, 0, ""
    status = wf.run_action(
        "check-coverage-threshold",
        wf.render_mapping(gate_step["with"], context),
        tmp_path,
    ).returncode
    message = wf.script_outputs("check-coverage-threshold.sh", tmp_path).get(
        "message", ""
    )
    return percent, status, message


#: The reports a Node run can be given, by where each is put.
NODE_REPORTS = ("default", "custom", "stale", "checkout")


def _place_reports(
    tmp_path: Path,
    coverage_file: str,
    reports: dict[str, str | None],
) -> Path:
    """Put a Node run's fixtures where each belongs.

    Args:
        tmp_path: The job's workspace, which is also the publisher's checkout.
        coverage_file: The path the comment reads inside the artifact.
        reports: Fixtures by place: ``default`` at the parser's path,
            ``custom`` at ``custom/summary.json``, ``stale`` in the artifact
            an earlier attempt stored, ``checkout`` where a download into the
            checkout would put the report.

    Returns:
        The artifact store, which exists only with a ``stale`` report.
    """
    assert_that(set(reports) - set(NODE_REPORTS)).is_empty()
    store = tmp_path / "artifact-store"
    places = {
        "default": tmp_path / DEFAULT_SUMMARY,
        "custom": tmp_path / CUSTOM_SUMMARY,
        "stale": store / coverage_file,
        "checkout": tmp_path / CHECKOUT_DOWNLOAD / coverage_file,
    }
    for place, fixture in reports.items():
        if fixture is not None:
            places[place].parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(wf.FIXTURES / fixture, places[place])
    shutil.copy(
        wf.FIXTURES / "vitest" / "all-passing.json",
        tmp_path / "vitest-results.json",
    )
    return store


def _node_run(tmp_path: Path, context: wf.Context, **reports: str | None) -> NodeRun:
    """Run a Node test job's parse, gate, staging and upload, then the publisher.

    Args:
        tmp_path: The job's workspace.
        context: The run's expression context.
        **reports: The run's fixtures, as for ``_place_reports``; a place not
            named holds no report.

    Returns:
        What the job and the publisher did.
    """
    document = wf.load_workflow("reusable-test-node.yml")
    call = wf.render_mapping(document["jobs"]["publish-test-summary"]["with"], context)
    store = _place_reports(tmp_path, call["coverage-file"], reports)

    percent, status, message = _node_parse_and_gate(tmp_path, context)
    context = {**context, "steps.parse.outputs.coverage-percent": percent}
    for name in ("Stage coverage for test summary", "Upload coverage for test summary"):
        assert_that(
            wf.step_runs(wf.find_step(document, name), context, failed=status != 0)
        ).is_true()
    wf.run_script(
        "stage-node-coverage-test-summary.sh",
        wf.render_mapping(
            wf.find_step(document, "Stage coverage for test summary")["env"], context
        ),
        tmp_path,
    )
    wf.upload_artifact(tmp_path / "node-coverage-staged", store)
    return NodeRun(percent, status, message, wf.publish(call, tmp_path, store))


#: Where a caller's summary may be: elsewhere, or at the parser's own path.
SUMMARY_PATHS = (CUSTOM_SUMMARY, DEFAULT_SUMMARY)








#: Reports at the parser's path, ``None`` for none.
PARSER_REPORTS = (
    PER_FILE_REPORT,
    "vitest/coverage-summary-0.json",
    "vitest/coverage-summary-standard.json",
    "vitest/coverage-summary-100.json",
    "vitest/coverage-summary-empty-map.json",
    None,
)


























def _coverage_run(tmp_path: Path, **given: Any) -> tuple[wf.Context, int]:
    """Merge the distinct-statements summary and gate it in the coverage workflow."""
    document = wf.load_workflow("reusable-coverage.yml")
    context = wf.workflow_inputs(
        "reusable-coverage.yml", publish_test_summary=True, **given
    )
    shutil.copy(
        wf.FIXTURES / "vitest" / "coverage-summary-distinct-statements.json",
        tmp_path / "coverage-summary.json",
    )
    merge = wf.run_script(
        "collect-coverage.sh",
        {
            "STEP": "merge",
            "COVERAGE_FILES": "coverage-summary.json",
            "INPUT_FORMAT": "auto",
            "OUTPUT_FORMAT": "",
            "MERGE_STRATEGY": "union",
            "OUTPUT_FILE": "",
        },
        tmp_path,
    )
    assert_that(merge.returncode).described_as(merge.stderr).is_equal_to(0)
    for key, value in wf.script_outputs("collect-coverage.sh", tmp_path).items():
        context[f"steps.collect.outputs.{key}"] = value
    context["steps.collect.outcome"] = "success"
    gate_step = wf.find_step(document, "Check coverage threshold")
    assert_that(wf.step_runs(gate_step, context)).is_true()
    gate = wf.run_action(
        "check-coverage-threshold",
        wf.render_mapping(gate_step["with"], context),
        tmp_path,
    )
    passed = wf.script_outputs("check-coverage-threshold.sh", tmp_path).get(
        "passed", ""
    )
    context["steps.threshold.outputs.passed"] = passed
    return context, gate.returncode


def test_a_failed_coverage_gate_still_uploads_its_report_and_stays_failed(
    tmp_path: Path,
) -> None:
    """Branches at 72.28% under a threshold of 73: the job fails, the merged
    report is uploaded, and the comment names the missed threshold."""
    document = wf.load_workflow("reusable-coverage.yml")
    context, status = _coverage_run(tmp_path, threshold_branches="73")
    assert_that(status).is_equal_to(1)
    message = wf.script_outputs("check-coverage-threshold.sh", tmp_path)["message"]
    assert_that(message).contains("branches 72.28% < 73%")

    upload = wf.find_step(document, "Upload coverage report")
    assert_that(wf.step_runs(upload, context, failed=True)).is_true()
    paths = wf.render_mapping(upload["with"], context)["path"]
    assert_that(paths).contains("./merged-coverage.json")

    # The failed gate is not masked: the job and the publisher both see it.
    job = document["jobs"]["coverage"]
    assert_that(rendered(job["outputs"]["passed"], context)).is_equal_to("false")
    context.update(
        {
            "needs.coverage.result": "failure",
            "needs.coverage.outputs.passed": "false",
            "needs.coverage.outputs.merged-coverage-file": "merged-coverage.json",
            "needs.coverage.outputs.merged-format": "istanbul",
        },
    )
    call = wf.render_mapping(document["jobs"]["publish-test-summary"]["with"], context)
    assert_that(call["job-result"]).is_equal_to("failure")

    # The upload: the merged report as the artifact's content.
    store = tmp_path / "artifact-store"
    store.mkdir()
    shutil.copy(tmp_path / "merged-coverage.json", store / "merged-coverage.json")
    with_ = wf.publish(call, tmp_path, store)
    outputs, body = wf.render_comment(wf.selected(with_), tmp_path)
    assert_that(outputs["passed"]).is_equal_to("false")
    assert_that(body).contains("### 📊 Status: ⚠️ BELOW TARGET")
    assert_that(body).contains("**Status:** Below target: branches.")
    assert_that(body).contains("| **Branches** | 🟡 72% | 73% |")
    assert_that(body).does_not_contain("MISSING").does_not_contain("unavailable")


def test_the_report_is_not_uploaded_when_collection_failed(tmp_path: Path) -> None:
    """Without a collected report there is nothing to upload."""
    document = wf.load_workflow("reusable-coverage.yml")
    context, _status = _coverage_run(tmp_path, threshold_branches="73")
    context["steps.collect.outcome"] = "failure"
    upload = wf.find_step(document, "Upload coverage report")
    assert_that(wf.step_runs(upload, context, failed=True)).is_false()


def test_a_coverage_artifact_without_its_report_gets_the_totals_summary(
    tmp_path: Path,
) -> None:
    """A tolerated download failure, and an artifact that arrived without the
    report, both select the fallback; only a report that is there is rendered."""
    call = {
        "rich-coverage-comment": "true",
        "coverage-artifact-name": "coverage-report",
        "coverage-file": "merged-coverage.json",
        "coverage-threshold-branches": "73",
    }
    store = tmp_path / "artifact-store"
    assert_that(wf.publish(call, tmp_path, store)).is_none()
    store.mkdir()
    (store / "COVERAGE-SUMMARY-NOT-STAGED.txt").write_text("why\n", encoding="utf-8")
    assert_that(wf.publish(call, tmp_path, store)).is_none()
    (store / "merged-coverage.json").write_text("{}", encoding="utf-8")
    assert_that(wf.publish(call, tmp_path, store)).is_not_none()


def _python_gate(tmp_path: Path, report: str | None, **given: Any) -> int:
    """Parse a passing pytest run and gate it in ``reusable-test-python.yml``.

    ``report`` is the coverage.py JSON fixture the run wrote, or ``None`` when
    it wrote none.
    """
    document = wf.load_workflow("reusable-test-python.yml")
    context = wf.workflow_inputs("reusable-test-python.yml", coverage=True, **given)
    context.update(
        {
            "matrix.python-version": "3.12",
            "job.workflow_sha": "0" * 40,
            "steps.run.outputs.exit-code": "0",
            "steps.run.outputs.junit-file": "",
            "steps.run.outputs.coverage-file": "",
            "needs.prepare.outputs.pipeline-skip": "false",
        },
    )
    shutil.copy(
        wf.FIXTURES / "pytest" / "all-passing.json", tmp_path / "pytest-results.json"
    )
    if report is not None:
        shutil.copy(wf.FIXTURES / "pytest" / report, tmp_path / "coverage.json")
        context["steps.run.outputs.coverage-file"] = "coverage.json"
    parse = wf.run_script(
        "run-pytest.sh",
        wf.render_mapping(wf.find_step(document, "Parse results")["env"], context),
        tmp_path,
    )
    assert_that(parse.returncode).described_as(parse.stderr).is_equal_to(0)
    context["steps.parse.outputs.coverage-percent"] = wf.script_outputs(
        "run-pytest.sh",
        tmp_path,
    ).get("coverage-percent", "")
    gate_step = wf.find_step(document, "Check coverage threshold")
    assert_that(wf.step_runs(gate_step, context)).is_true()
    gate = wf.run_action(
        "check-coverage-threshold",
        wf.render_mapping(gate_step["with"], context),
        tmp_path,
    )
    return int(gate.returncode)








GATED = (
    "reusable-rust-test.yml",
    "reusable-rust-test-run.yml",
)


@pytest.mark.parametrize("workflow", GATED)
def test_a_negative_single_threshold_reaches_the_gate_and_fails(
    workflow: str,
    tmp_path: Path,
) -> None:
    """With publishing off and no per-metric input, -1 is still validated."""
    document = wf.load_workflow(workflow)
    gate_step = wf.find_step(document, "Check coverage threshold")
    context = wf.workflow_inputs(workflow, coverage=True, coverage_threshold=-1)
    context["inputs.publish-test-summary"] = False
    context["needs.prepare.outputs.pipeline-skip"] = "false"
    context["steps.parse.outputs.coverage-percent"] = "90"
    assert_that(wf.step_runs(gate_step, context)).is_true()
    gate = wf.run_action(
        "check-coverage-threshold",
        wf.render_mapping(gate_step["with"], context),
        tmp_path,
    )
    assert_that(gate.returncode).is_equal_to(1)
    assert_that(gate.stdout + gate.stderr).contains("Invalid THRESHOLD value: -1")
    assert_that(
        wf.script_outputs("check-coverage-threshold.sh", tmp_path)
    ).does_not_contain_key(
        "passed",
    )
    if gate_step.get("continue-on-error"):
        # Rust records the failure, then fails the job in a later step.
        fail = wf.find_step(document, "Fail on coverage threshold")
        failed = {**context, "steps.coverage-gate.outcome": "failure"}
        assert_that(wf.step_runs(fail, failed)).is_true()


@pytest.mark.parametrize("workflow", GATED)
def test_a_single_threshold_of_zero_stays_disabled(workflow: str) -> None:
    """Zero, the default, runs no gate; nor does a run without coverage."""
    gate_step = wf.find_step(wf.load_workflow(workflow), "Check coverage threshold")
    context = wf.workflow_inputs(workflow, coverage=True, coverage_threshold=0)
    context["needs.prepare.outputs.pipeline-skip"] = "false"
    assert_that(wf.step_runs(gate_step, context)).is_false()
    context = wf.workflow_inputs(workflow, coverage=False, coverage_threshold=-1)
    context["needs.prepare.outputs.pipeline-skip"] = "false"
    assert_that(wf.step_runs(gate_step, context)).is_false()
