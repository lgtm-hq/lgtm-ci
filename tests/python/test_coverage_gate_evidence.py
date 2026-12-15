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
- a coverage artifact that never arrived, which the publisher tolerates;
- a Python run without a coverage report under an explicit line threshold
  of 0;
- a negative single threshold, which must reach the gate's validation.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import gha_expr
import pytest
import yaml
from assertpy import assert_that
from deploy_trigger_workflow import rendered

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
ACTIONS = ROOT / ".github" / "actions"
SCRIPTS = ROOT / "scripts" / "ci" / "actions"
FIXTURES = ROOT / "tests" / "fixtures"
PUBLISHER = "reusable-publish-test-summary.yml"
METRICS = ("lines", "branches", "functions", "statements")
#: The variables a script run keeps from the caller's environment.
KEPT_ENV = ("PATH", "HOME", "TMPDIR", "SYSTEMROOT")
#: The script each composite action runs.
ACTION_SCRIPTS = {
    "check-coverage-threshold": "check-coverage-threshold.sh",
    "generate-coverage-comment": "generate-coverage-comment.sh",
}
INDEXED = re.compile(r"inputs\['([A-Za-z0-9_-]+)'\]")

Context = dict[str, gha_expr.Value]

pytestmark = pytest.mark.skipif(
    shutil.which("jq") is None,
    reason="the coverage scripts need jq",
)


def _load(workflow: str) -> dict[Any, Any]:
    """Return a workflow file as YAML (``on`` reads as ``True``)."""
    document: dict[Any, Any] = yaml.safe_load(
        (WORKFLOWS / workflow).read_text(encoding="utf-8"),
    )
    return document


def _step(document: dict[Any, Any], name: str) -> dict[str, Any]:
    """Return the one step called ``name`` in any job of a workflow."""
    found = [
        step
        for job in document["jobs"].values()
        for step in job.get("steps", [])
        if step.get("name") == name
    ]
    assert_that(found).described_as(name).is_length(1)
    step: dict[str, Any] = found[0]
    return step


def _render(mapping: dict[str, Any], context: Context) -> dict[str, str]:
    """Render a step's ``with:`` or ``env:`` mapping in a context.

    A YAML boolean or number is first written as the workflow file writes it.
    """

    def written(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return INDEXED.sub(r"inputs.\1", value)
        return json.dumps(value)

    return {key: rendered(written(value), context) for key, value in mapping.items()}


def _runs(step: dict[str, Any], context: Context, *, failed: bool = False) -> bool:
    """Tell whether a step's ``if:`` admits it; ``failed`` is the job's status."""
    scenario = {**context, "job.status": "failure" if failed else "success"}
    return bool(gha_expr.evaluate(str(step.get("if", "success()")), scenario))


def _value(value: Any) -> gha_expr.Value:
    """Return a YAML or Python value as the evaluator types it (numbers are floats)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    typed: gha_expr.Value = value
    return typed


def _defaults(inputs: dict[str, Any]) -> Context:
    """Return a workflow's or an action's inputs at their defaults."""
    return {
        f"inputs.{name}": _value(spec.get("default")) for name, spec in inputs.items()
    }


def _workflow_inputs(workflow: str, **given: Any) -> Context:
    """Return a reusable workflow's input context, defaults plus ``given``."""
    context = _defaults(_load(workflow)[True]["workflow_call"]["inputs"])
    context.update(
        {f"inputs.{key.replace('_', '-')}": _value(v) for key, v in given.items()},
    )
    return context


def _script(
    name: str, env: dict[str, str], cwd: Path
) -> subprocess.CompletedProcess[str]:
    """Run an action script with a fresh ``GITHUB_OUTPUT`` under ``cwd``."""
    outputs = cwd / f"{name}.output"
    outputs.write_text("", encoding="utf-8")
    full = {key: os.environ[key] for key in KEPT_ENV if key in os.environ}
    full.update(env)
    full["GITHUB_OUTPUT"] = str(outputs)
    return subprocess.run(
        ["bash", str(SCRIPTS / name)],
        cwd=cwd,
        env=full,
        capture_output=True,
        text=True,
        check=False,
    )


def _outputs(name: str, cwd: Path) -> dict[str, str]:
    """Return the single-line outputs a script wrote."""
    lines = (cwd / f"{name}.output").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if re.match(r"^[a-z-]+=", line))


def _action(
    action: str,
    given: dict[str, str],
    cwd: Path,
) -> subprocess.CompletedProcess[str]:
    """Run a composite action's script with the action's own ``env:`` mapping."""
    document = yaml.safe_load(
        (ACTIONS / action / "action.yml").read_text(encoding="utf-8"),
    )
    context = _defaults(document["inputs"])
    context.update({f"inputs.{key}": value for key, value in given.items()})
    script = ACTION_SCRIPTS[action]
    step = next(s for s in document["runs"]["steps"] if script in str(s.get("run", "")))
    return _script(script, _render(step["env"], context), cwd)


def _comment(with_: dict[str, str], cwd: Path) -> tuple[dict[str, str], str]:
    """Render the rich comment as the publisher calls it: outputs and body."""
    result = _action("generate-coverage-comment", with_, cwd)
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
    text = (cwd / "generate-coverage-comment.sh.output").read_text(encoding="utf-8")
    return _outputs("generate-coverage-comment.sh", cwd), text


def _selected(with_: dict[str, str] | None) -> dict[str, str]:
    """Return the rich comment's inputs, which the scenario must have selected."""
    assert_that(with_).is_not_none()
    return with_ or {}


def _publisher_rich_with(call: dict[str, str], download: str) -> dict[str, str] | None:
    """Return the rich comment's ``with:`` for a publisher call, or ``None``
    when the publisher takes the totals summary instead.

    ``download`` is the coverage download's outcome. Its conclusion is always
    ``success`` when it ran, because the step is tolerated.
    """
    context = _workflow_inputs(PUBLISHER)
    context.update({f"inputs.{key}": value for key, value in call.items()})
    context["inputs.rich-coverage-comment"] = (
        call.get("rich-coverage-comment") == "true"
    )
    context["steps.download-coverage.outcome"] = download
    context["steps.download-coverage.conclusion"] = "success"
    document = _load(PUBLISHER)
    rich = _step(document, "Generate rich coverage summary")
    totals = _step(document, "Generate test run summary")
    if not _runs(rich, context):
        assert_that(_runs(totals, context)).is_true()
        return None
    assert_that(_runs(totals, context)).is_false()
    return _render(rich["with"], context)


def _node_context(**given: Any) -> Context:
    """Return the context of a same-repository pull request Node run."""
    context = _workflow_inputs(
        "reusable-test-node.yml",
        coverage=True,
        coverage_summary_file="custom/summary.json",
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


def _node_run(tmp_path: Path, context: Context) -> tuple[int, dict[str, str] | None]:
    """Run a Node test job's parse, gate and staging steps, then the publisher.

    The default summary path holds 0% and ``custom/summary.json`` 100%.

    Returns:
        The gate's exit status (0 when its ``if:`` skipped it) and the rich
        comment's ``with:``, or ``None`` when no report reached the publisher.
    """
    document = _load("reusable-test-node.yml")
    (tmp_path / "coverage").mkdir()
    (tmp_path / "custom").mkdir()
    shutil.copy(
        FIXTURES / "vitest" / "coverage-summary-0.json",
        tmp_path / "coverage" / "coverage-summary.json",
    )
    shutil.copy(
        FIXTURES / "vitest" / "coverage-summary-100.json",
        tmp_path / "custom" / "summary.json",
    )
    (tmp_path / "vitest-results.json").write_text(
        '{"numTotalTests":1,"numPassedTests":1,"numFailedTests":0,"numPendingTests":0}',
        encoding="utf-8",
    )
    parse = _script(
        "run-vitest.sh",
        _render(_step(document, "Parse results")["env"], context),
        tmp_path,
    )
    assert_that(parse.returncode).described_as(parse.stderr).is_equal_to(0)
    context = {
        **context,
        "steps.parse.outputs.coverage-percent": _outputs("run-vitest.sh", tmp_path)[
            "coverage-percent"
        ],
    }

    gate_step = _step(document, "Check coverage threshold")
    status = 0
    if _runs(gate_step, context):
        status = _action(
            "check-coverage-threshold",
            _render(gate_step["with"], context),
            tmp_path,
        ).returncode

    stage = _step(document, "Stage coverage for test summary")
    assert_that(_runs(stage, context, failed=status != 0)).is_true()
    staged = _script(
        "stage-node-coverage-test-summary.sh",
        _render(stage["env"], context),
        tmp_path,
    )
    assert_that(staged.returncode).described_as(staged.stderr).is_equal_to(0)
    # The upload and the publisher's download, as one copy.
    arrived = (tmp_path / "node-coverage-staged").is_dir()
    if arrived:
        shutil.copytree(
            tmp_path / "node-coverage-staged", tmp_path / "coverage-test-summary"
        )

    call = _render(document["jobs"]["publish-test-summary"]["with"], context)
    return status, _publisher_rich_with(call, "success" if arrived else "failure")


def test_a_legacy_node_gate_and_its_comment_judge_the_parsers_report(
    tmp_path: Path,
) -> None:
    """With the single threshold the comment shows the 0% the gate failed on,
    not the 100% of a custom ``coverage-summary-file``."""
    status, with_ = _node_run(tmp_path, _node_context(coverage_threshold=80))
    assert_that(status).is_equal_to(1)
    outputs, body = _comment(_selected(with_), tmp_path)
    assert_that(outputs["passed"]).is_equal_to("false")
    assert_that(body).contains("### 📊 Status: ⚠️ BELOW TARGET")
    assert_that(body).contains("| **Lines** | 🔴 0% | 80% |")
    assert_that(body).does_not_contain("Target met").does_not_contain("100%")


def test_a_per_metric_node_gate_and_its_comment_read_the_custom_summary(
    tmp_path: Path,
) -> None:
    """With a per-metric threshold both read ``coverage-summary-file``."""
    context = _node_context(coverage_threshold=0, coverage_threshold_lines="80")
    status, with_ = _node_run(tmp_path, context)
    assert_that(status).is_equal_to(0)
    outputs, body = _comment(_selected(with_), tmp_path)
    assert_that(outputs["passed"]).is_equal_to("true")
    assert_that(body).contains("| **Lines** | 🟢 100% | 80% |")


def test_an_ungated_node_comment_still_reads_the_custom_summary(tmp_path: Path) -> None:
    """Without a threshold nothing is gated and the staged report is unchanged."""
    status, with_ = _node_run(tmp_path, _node_context(coverage_threshold=0))
    assert_that(status).is_equal_to(0)
    body = _comment(_selected(with_), tmp_path)[1]
    assert_that(body).contains("### 📊 Status: ℹ️ RECORDED")
    assert_that(body).contains("| **Lines** | 100% | - |")


def test_a_legacy_node_gate_without_its_report_stages_no_other_report(
    tmp_path: Path,
) -> None:
    """When the parser's report is absent the comment never borrows the custom one."""
    document = _load("reusable-test-node.yml")
    context = _node_context(coverage_threshold=80)
    (tmp_path / "custom").mkdir()
    shutil.copy(
        FIXTURES / "vitest" / "coverage-summary-100.json",
        tmp_path / "custom" / "summary.json",
    )
    stage = _step(document, "Stage coverage for test summary")
    staged = _script(
        "stage-node-coverage-test-summary.sh",
        _render(stage["env"], context),
        tmp_path,
    )
    assert_that(staged.returncode).is_equal_to(0)
    assert_that((tmp_path / "node-coverage-staged").exists()).is_false()
    call = _render(document["jobs"]["publish-test-summary"]["with"], context)
    assert_that(_publisher_rich_with(call, "failure")).is_none()


def test_the_staged_report_is_the_one_the_parser_reads() -> None:
    """The single-threshold evidence path is the parser's own path."""
    document = _load("reusable-test-node.yml")
    context = _node_context(coverage_threshold=80, working_directory="app")
    parse = _render(_step(document, "Parse results")["env"], context)
    stage = _render(_step(document, "Stage coverage for test summary")["env"], context)
    assert_that(parse["COVERAGE_FILE"]).is_equal_to(
        f"{stage['WORKING_DIRECTORY']}/{stage['GATE_EVIDENCE_FILE']}",
    )


def _coverage_run(tmp_path: Path, **given: Any) -> tuple[Context, int]:
    """Merge the distinct-statements summary and gate it in the coverage workflow."""
    document = _load("reusable-coverage.yml")
    context = _workflow_inputs(
        "reusable-coverage.yml", publish_test_summary=True, **given
    )
    shutil.copy(
        FIXTURES / "vitest" / "coverage-summary-distinct-statements.json",
        tmp_path / "coverage-summary.json",
    )
    merge = _script(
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
    for key, value in _outputs("collect-coverage.sh", tmp_path).items():
        context[f"steps.collect.outputs.{key}"] = value
    context["steps.collect.outcome"] = "success"
    gate_step = _step(document, "Check coverage threshold")
    assert_that(_runs(gate_step, context)).is_true()
    gate = _action(
        "check-coverage-threshold",
        _render(gate_step["with"], context),
        tmp_path,
    )
    passed = _outputs("check-coverage-threshold.sh", tmp_path).get("passed", "")
    context["steps.threshold.outputs.passed"] = passed
    return context, gate.returncode


def test_a_failed_coverage_gate_still_uploads_its_report_and_stays_failed(
    tmp_path: Path,
) -> None:
    """Branches at 72.28% under a threshold of 73: the job fails, the merged
    report is uploaded, and the comment names the missed threshold."""
    document = _load("reusable-coverage.yml")
    context, status = _coverage_run(tmp_path, threshold_branches="73")
    assert_that(status).is_equal_to(1)
    message = _outputs("check-coverage-threshold.sh", tmp_path)["message"]
    assert_that(message).contains("branches 72.28% < 73%")

    upload = _step(document, "Upload coverage report")
    assert_that(_runs(upload, context, failed=True)).is_true()
    paths = _render(upload["with"], context)["path"]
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
    call = _render(document["jobs"]["publish-test-summary"]["with"], context)
    assert_that(call["job-result"]).is_equal_to("failure")

    (tmp_path / "coverage-test-summary").mkdir()
    shutil.copy(
        tmp_path / "merged-coverage.json",
        tmp_path / "coverage-test-summary" / "merged-coverage.json",
    )
    with_ = _publisher_rich_with(call, "success")
    outputs, body = _comment(_selected(with_), tmp_path)
    assert_that(outputs["passed"]).is_equal_to("false")
    assert_that(body).contains("### 📊 Status: ⚠️ BELOW TARGET")
    assert_that(body).contains("**Status:** Below target: branches.")
    assert_that(body).contains("| **Branches** | 🟡 72% | 73% |")
    assert_that(body).does_not_contain("MISSING").does_not_contain("unavailable")


def test_the_report_is_not_uploaded_when_collection_failed(tmp_path: Path) -> None:
    """Without a collected report there is nothing to upload."""
    document = _load("reusable-coverage.yml")
    context, _status = _coverage_run(tmp_path, threshold_branches="73")
    context["steps.collect.outcome"] = "failure"
    upload = _step(document, "Upload coverage report")
    assert_that(_runs(upload, context, failed=True)).is_false()


def test_a_coverage_artifact_that_never_arrived_gets_the_totals_summary() -> None:
    """A tolerated download failure selects the fallback, not a missing report."""
    call = {
        "rich-coverage-comment": "true",
        "coverage-artifact-name": "coverage-report",
        "coverage-file": "merged-coverage.json",
        "coverage-threshold-branches": "73",
    }
    assert_that(_publisher_rich_with(call, "failure")).is_none()
    assert_that(_publisher_rich_with(call, "success")).is_not_none()


def _python_gate(tmp_path: Path, report: str | None, **given: Any) -> int:
    """Parse a passing pytest run and gate it in ``reusable-test-python.yml``.

    ``report`` is the coverage.py JSON fixture the run wrote, or ``None`` when
    it wrote none.
    """
    document = _load("reusable-test-python.yml")
    context = _workflow_inputs("reusable-test-python.yml", coverage=True, **given)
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
        FIXTURES / "pytest" / "all-passing.json", tmp_path / "pytest-results.json"
    )
    if report is not None:
        shutil.copy(FIXTURES / "pytest" / report, tmp_path / "coverage.json")
        context["steps.run.outputs.coverage-file"] = "coverage.json"
    parse = _script(
        "run-pytest.sh",
        _render(_step(document, "Parse results")["env"], context),
        tmp_path,
    )
    assert_that(parse.returncode).described_as(parse.stderr).is_equal_to(0)
    context["steps.parse.outputs.coverage-percent"] = _outputs(
        "run-pytest.sh",
        tmp_path,
    ).get("coverage-percent", "")
    gate_step = _step(document, "Check coverage threshold")
    assert_that(_runs(gate_step, context)).is_true()
    return _action(
        "check-coverage-threshold",
        _render(gate_step["with"], context),
        tmp_path,
    ).returncode


def test_a_python_run_without_a_report_does_not_meet_a_line_threshold_of_zero(
    tmp_path: Path,
) -> None:
    """No coverage file and no percentage is no measurement, even against 0."""
    status = _python_gate(tmp_path, None, coverage_threshold_lines="0")
    assert_that(status).is_equal_to(1)
    outputs = _outputs("check-coverage-threshold.sh", tmp_path)
    assert_that(outputs["passed"]).is_equal_to("false")
    assert_that(outputs["message"]).contains("lines not measured (threshold 0%)")


def test_a_python_run_measuring_zero_meets_a_line_threshold_of_zero(
    tmp_path: Path,
) -> None:
    """A measured 0% is a measurement: it meets an explicit 0."""
    status = _python_gate(tmp_path, "coverage-0.json", coverage_threshold_lines="0")
    assert_that(status).is_equal_to(0)
    outputs = _outputs("check-coverage-threshold.sh", tmp_path)
    assert_that(outputs["passed"]).is_equal_to("true")


def test_a_python_run_without_a_report_still_fails_the_single_threshold(
    tmp_path: Path,
) -> None:
    """The single threshold keeps reading a missing percentage as 0, as before."""
    status = _python_gate(tmp_path, None, coverage_threshold=80)
    assert_that(status).is_equal_to(1)
    outputs = _outputs("check-coverage-threshold.sh", tmp_path)
    assert_that(outputs["message"]).is_equal_to("Coverage 0% is below threshold 80%")


GATED = (
    "reusable-test-node.yml",
    "reusable-test-node-run.yml",
    "reusable-test-python.yml",
    "reusable-rust-test.yml",
    "reusable-rust-test-run.yml",
)


@pytest.mark.parametrize("workflow", GATED)
def test_a_negative_single_threshold_reaches_the_gate_and_fails(
    workflow: str,
    tmp_path: Path,
) -> None:
    """With publishing off and no per-metric input, -1 is still validated."""
    document = _load(workflow)
    gate_step = _step(document, "Check coverage threshold")
    context = _workflow_inputs(workflow, coverage=True, coverage_threshold=-1)
    context["inputs.publish-test-summary"] = False
    context["needs.prepare.outputs.pipeline-skip"] = "false"
    context["steps.parse.outputs.coverage-percent"] = "90"
    assert_that(_runs(gate_step, context)).is_true()
    gate = _action(
        "check-coverage-threshold",
        _render(gate_step["with"], context),
        tmp_path,
    )
    assert_that(gate.returncode).is_equal_to(1)
    assert_that(gate.stdout + gate.stderr).contains("Invalid THRESHOLD value: -1")
    assert_that(_outputs("check-coverage-threshold.sh", tmp_path)).does_not_contain_key(
        "passed",
    )
    if gate_step.get("continue-on-error"):
        # Rust records the failure, then fails the job in a later step.
        fail = _step(document, "Fail on coverage threshold")
        failed = {**context, "steps.coverage-gate.outcome": "failure"}
        assert_that(_runs(fail, failed)).is_true()


@pytest.mark.parametrize("workflow", GATED)
def test_a_single_threshold_of_zero_stays_disabled(workflow: str) -> None:
    """Zero, the default, runs no gate; nor does a run without coverage."""
    gate_step = _step(_load(workflow), "Check coverage threshold")
    context = _workflow_inputs(workflow, coverage=True, coverage_threshold=0)
    context["needs.prepare.outputs.pipeline-skip"] = "false"
    assert_that(_runs(gate_step, context)).is_false()
    context = _workflow_inputs(workflow, coverage=False, coverage_threshold=-1)
    context["needs.prepare.outputs.pipeline-skip"] = "false"
    assert_that(_runs(gate_step, context)).is_false()
