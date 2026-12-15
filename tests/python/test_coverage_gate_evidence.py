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
from dataclasses import dataclass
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


def _upload(staged: Path, store: Path) -> None:
    """Upload a staged directory as the workflows do: ``overwrite: true`` and
    ``if-no-files-found: ignore``, so nothing staged leaves the artifact an
    earlier attempt stored."""
    if staged.is_dir() and any(path.is_file() for path in staged.rglob("*")):
        shutil.rmtree(store, ignore_errors=True)
        shutil.copytree(staged, store)


def _publish(call: dict[str, str], cwd: Path, store: Path) -> dict[str, str] | None:
    """Run the publisher's download and its report check for a call.

    ``store`` is the coverage artifact as stored, a directory that may not
    exist. The download is a copy of it; the real check script then decides.

    Returns:
        The rich comment's ``with:``, or ``None`` when the publisher takes the
        totals summary instead.
    """
    document = _load(PUBLISHER)
    context = _workflow_inputs(PUBLISHER)
    context.update({f"inputs.{key}": value for key, value in call.items()})
    context["inputs.rich-coverage-comment"] = (
        call.get("rich-coverage-comment") == "true"
    )
    download = cwd / "coverage-test-summary"
    shutil.rmtree(download, ignore_errors=True)
    outcome = "skipped"
    if _runs(_step(document, "Download coverage artifact"), context):
        outcome = "success" if store.is_dir() else "failure"
        if store.is_dir():
            shutil.copytree(store, download)
    context["steps.download-coverage.outcome"] = outcome
    # Tolerated: a download that ran always concludes success.
    context["steps.download-coverage.conclusion"] = (
        "skipped" if outcome == "skipped" else "success"
    )
    # The wiring test requires this step; a publisher without it selects by
    # the download alone, which is what these tests then show.
    steps = document["jobs"]["publish-test-summary"]["steps"]
    check = next((s for s in steps if s.get("id") == "coverage-report"), None)
    if check is not None and _runs(check, context):
        name = "check-rich-coverage-report.sh"
        result = _script(name, _render(check["env"], context), cwd)
        assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
        context["steps.coverage-report.outputs.available"] = _outputs(name, cwd)[
            "available"
        ]
    rich = _step(document, "Generate rich coverage summary")
    totals = _step(document, "Generate test run summary")
    if not _runs(rich, context):
        assert_that(_runs(totals, context)).is_true()
        return None
    assert_that(_runs(totals, context)).is_false()
    return _render(rich["with"], context)


#: The Node parser's own report path, and a path a caller may set instead.
DEFAULT_SUMMARY = "coverage/coverage-summary.json"
CUSTOM_SUMMARY = "custom/summary.json"
#: A per-file Istanbul report: 8 of 10 lines, and no ``total`` for the parser.
PER_FILE_REPORT = "coverage/istanbul-lines-only.json"


def _node_context(summary: str = CUSTOM_SUMMARY, **given: Any) -> Context:
    """Return the context of a same-repository pull request Node run."""
    context = _workflow_inputs(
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


def _node_parse_and_gate(tmp_path: Path, context: Context) -> tuple[str, int, str]:
    """Run a Node test job's parse and gate steps on the workspace as it is.

    Returns:
        The parse step's ``coverage-percent`` output (empty when it wrote
        none), the gate's exit status (0 when its ``if:`` skipped it) and the
        gate's ``message`` output.
    """
    document = _load("reusable-test-node.yml")
    parse = _script(
        "run-vitest.sh",
        _render(_step(document, "Parse results")["env"], context),
        tmp_path,
    )
    assert_that(parse.returncode).described_as(parse.stderr).is_equal_to(0)
    # An output the step did not write reads as empty, as in a workflow.
    percent = _outputs("run-vitest.sh", tmp_path).get("coverage-percent", "")
    context = {**context, "steps.parse.outputs.coverage-percent": percent}
    gate_step = _step(document, "Check coverage threshold")
    if not _runs(gate_step, context):
        return percent, 0, ""
    status = _action(
        "check-coverage-threshold",
        _render(gate_step["with"], context),
        tmp_path,
    ).returncode
    message = _outputs("check-coverage-threshold.sh", tmp_path).get("message", "")
    return percent, status, message


def _node_run(
    tmp_path: Path,
    context: Context,
    *,
    default: str | None,
    custom: str | None = None,
    stale: str | None = None,
) -> NodeRun:
    """Run a Node test job's parse, gate, staging and upload, then the publisher.

    Args:
        tmp_path: The job's workspace.
        context: The run's expression context.
        default: Fixture put at the parser's path, or ``None`` for no report.
        custom: Fixture put at ``custom/summary.json``, or ``None``.
        stale: Fixture an earlier attempt's artifact holds at the path the
            comment reads, or ``None`` when the run has no earlier artifact.

    Returns:
        What the job and the publisher did.
    """
    document = _load("reusable-test-node.yml")
    for path, fixture in ((DEFAULT_SUMMARY, default), (CUSTOM_SUMMARY, custom)):
        if fixture is not None:
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(FIXTURES / fixture, tmp_path / path)
    shutil.copy(
        FIXTURES / "vitest" / "all-passing.json",
        tmp_path / "vitest-results.json",
    )
    store = tmp_path / "artifact-store"
    call = _render(document["jobs"]["publish-test-summary"]["with"], context)
    if stale is not None:
        (store / call["coverage-file"]).parent.mkdir(parents=True)
        shutil.copy(FIXTURES / stale, store / call["coverage-file"])

    percent, status, message = _node_parse_and_gate(tmp_path, context)
    context = {**context, "steps.parse.outputs.coverage-percent": percent}
    for name in ("Stage coverage for test summary", "Upload coverage for test summary"):
        assert_that(_runs(_step(document, name), context, failed=status != 0)).is_true()
    _script(
        "stage-node-coverage-test-summary.sh",
        _render(_step(document, "Stage coverage for test summary")["env"], context),
        tmp_path,
    )
    _upload(tmp_path / "node-coverage-staged", store)
    return NodeRun(percent, status, message, _publish(call, tmp_path, store))


#: Where a caller's summary may be: elsewhere, or at the parser's own path.
SUMMARY_PATHS = (CUSTOM_SUMMARY, DEFAULT_SUMMARY)


@pytest.mark.parametrize("summary", SUMMARY_PATHS)
def test_a_legacy_node_gate_without_a_parsed_percentage_gets_the_totals_summary(
    summary: str,
    tmp_path: Path,
) -> None:
    """The review case: a per-file report gives the parser no percentage, so
    the gate judges 0 and fails; the comment must not compute 80% from it."""
    run = _node_run(
        tmp_path,
        _node_context(summary, coverage_threshold=80),
        default=PER_FILE_REPORT,
        custom="vitest/coverage-summary-0.json",
    )
    assert_that(run.percent).is_empty()
    assert_that(run.gate).is_equal_to(1)
    assert_that(run.message).is_equal_to("Coverage 0% is below threshold 80%")
    assert_that(run.rich).is_none()
    staged = [
        path.name
        for path in (tmp_path / "node-coverage-staged").rglob("*")
        if path.is_file()
    ]
    assert_that(staged).is_equal_to(["COVERAGE-SUMMARY-NOT-STAGED.txt"])


def test_the_reader_would_have_passed_the_report_the_gate_failed(
    tmp_path: Path,
) -> None:
    """Why that report must not be staged: read by the comment, it passes 80."""
    shutil.copy(FIXTURES / PER_FILE_REPORT, tmp_path / "summary.json")
    with_ = {
        "coverage-file": "summary.json",
        "format": "istanbul",
        "enforced-thresholds": "true",
        "threshold": "80",
    }
    outputs, body = _comment(with_, tmp_path)
    assert_that(outputs["passed"]).is_equal_to("true")
    assert_that(body).contains("Target met (lines >= 80%)")


@pytest.mark.parametrize("summary", SUMMARY_PATHS)
def test_a_legacy_node_gate_and_its_comment_judge_the_parsers_report(
    summary: str,
    tmp_path: Path,
) -> None:
    """A measured 0% is a percentage: the comment shows the 0% the gate failed
    on, not the 100% of a custom ``coverage-summary-file``."""
    run = _node_run(
        tmp_path,
        _node_context(summary, coverage_threshold=80),
        default="vitest/coverage-summary-0.json",
        custom="vitest/coverage-summary-100.json",
    )
    assert_that(run.percent).is_equal_to("0")
    assert_that(run.gate).is_equal_to(1)
    outputs, body = _comment(_selected(run.rich), tmp_path)
    assert_that(outputs["passed"]).is_equal_to("false")
    assert_that(body).contains("### 📊 Status: ⚠️ BELOW TARGET")
    assert_that(body).contains("| **Lines** | 🔴 0% | 80% |")
    assert_that(body).does_not_contain("Target met").does_not_contain("100%")


#: Reports at the parser's path, ``None`` for none.
PARSER_REPORTS = (
    PER_FILE_REPORT,
    "vitest/coverage-summary-0.json",
    "vitest/coverage-summary-standard.json",
    "vitest/coverage-summary-100.json",
    "vitest/coverage-summary-empty-map.json",
    None,
)


@pytest.mark.parametrize("summary", SUMMARY_PATHS)
@pytest.mark.parametrize("report", PARSER_REPORTS)
@pytest.mark.parametrize("threshold", [50, 80, 90])
def test_a_legacy_node_comment_never_contradicts_its_gate(
    summary: str,
    report: str | None,
    threshold: int,
    tmp_path: Path,
) -> None:
    """Whatever the parser's report holds, a rich comment shows the gate's own
    line percentage and verdict; a failed gate is never shown as passed."""
    run = _node_run(
        tmp_path,
        _node_context(summary, coverage_threshold=threshold),
        default=report,
        custom="vitest/coverage-summary-100.json",
    )
    if run.rich is None:
        # No percentage the comment could show: the totals summary instead.
        assert_that(run.percent).is_empty()
        assert_that(run.gate).is_equal_to(1)
        return
    assert_that(run.percent).is_not_empty()
    outputs, body = _comment(run.rich, tmp_path)
    assert_that(outputs["passed"]).is_equal_to("true" if run.gate == 0 else "false")
    assert_that(float(outputs["lines"])).is_equal_to(float(round(float(run.percent))))
    if run.gate != 0:
        assert_that(body).does_not_contain("✅ PASSED").does_not_contain("Target met")
    else:
        assert_that(body).contains(f"Target met (lines >= {threshold}%)")


def test_an_earlier_attempts_report_is_not_shown_for_this_attempt(
    tmp_path: Path,
) -> None:
    """A rerun that stages no summary replaces the artifact the first attempt
    left, so the comment cannot show that attempt's passing report."""
    run = _node_run(
        tmp_path,
        _node_context(coverage_threshold=80),
        default=PER_FILE_REPORT,
        custom="vitest/coverage-summary-0.json",
        stale="vitest/coverage-summary-100.json",
    )
    assert_that(run.gate).is_equal_to(1)
    assert_that(run.rich).is_none()
    assert_that((tmp_path / "artifact-store" / CUSTOM_SUMMARY).exists()).is_false()


def test_a_per_metric_node_gate_and_its_comment_read_the_custom_summary(
    tmp_path: Path,
) -> None:
    """With a per-metric threshold both read ``coverage-summary-file``, and the
    parser's percentage decides nothing."""
    context = _node_context(coverage_threshold=0, coverage_threshold_lines="80")
    run = _node_run(
        tmp_path,
        context,
        default=PER_FILE_REPORT,
        custom="vitest/coverage-summary-100.json",
    )
    assert_that(run.percent).is_empty()
    assert_that(run.gate).is_equal_to(0)
    outputs, body = _comment(_selected(run.rich), tmp_path)
    assert_that(outputs["passed"]).is_equal_to("true")
    assert_that(body).contains("| **Lines** | 🟢 100% | 80% |")


def test_a_per_metric_node_gate_reads_a_per_file_report_as_its_comment_does(
    tmp_path: Path,
) -> None:
    """The per-metric gate uses the comment's reader: both get 80% from the
    per-file report, so both pass 80 and both miss 90."""
    for threshold, status, cell in (("80", 0, "🟢 80%"), ("90", 1, "🟡 80%")):
        work = tmp_path / threshold
        work.mkdir()
        context = _node_context(
            DEFAULT_SUMMARY,
            coverage_threshold=0,
            coverage_threshold_lines=threshold,
        )
        run = _node_run(work, context, default=PER_FILE_REPORT)
        assert_that(run.gate).is_equal_to(status)
        outputs, body = _comment(_selected(run.rich), work)
        assert_that(outputs["passed"]).is_equal_to("true" if status == 0 else "false")
        assert_that(body).contains(f"| **Lines** | {cell} | {threshold}% |")


def test_an_ungated_node_comment_still_reads_the_custom_summary(tmp_path: Path) -> None:
    """Without a threshold nothing is gated and the staged report is unchanged."""
    run = _node_run(
        tmp_path,
        _node_context(coverage_threshold=0),
        default=PER_FILE_REPORT,
        custom="vitest/coverage-summary-100.json",
    )
    assert_that(run.gate).is_equal_to(0)
    body = _comment(_selected(run.rich), tmp_path)[1]
    assert_that(body).contains("### 📊 Status: ℹ️ RECORDED")
    assert_that(body).contains("| **Lines** | 100% | - |")


def test_the_staged_report_is_the_one_the_parser_reads() -> None:
    """The single-threshold evidence path is the parser's own path, and the
    percentage handed over is the parser's output."""
    document = _load("reusable-test-node.yml")
    context = _node_context(coverage_threshold=80, working_directory="app")
    context["steps.parse.outputs.coverage-percent"] = "85.5"
    parse = _render(_step(document, "Parse results")["env"], context)
    stage = _render(_step(document, "Stage coverage for test summary")["env"], context)
    assert_that(parse["COVERAGE_FILE"]).is_equal_to(
        f"{stage['WORKING_DIRECTORY']}/{stage['GATE_EVIDENCE_FILE']}",
    )
    assert_that(stage["GATE_LINE_PERCENT"]).is_equal_to("85.5")
    for given in (
        {"coverage_threshold": 0},
        {"coverage_threshold": 80, "coverage_threshold_lines": "80"},
        {"coverage_threshold": 80, "coverage_threshold_branches": "0"},
    ):
        other = _render(
            _step(document, "Stage coverage for test summary")["env"],
            _node_context(**given),
        )
        assert_that(other["GATE_EVIDENCE_FILE"]).is_empty()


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

    # The upload: the merged report as the artifact's content.
    store = tmp_path / "artifact-store"
    store.mkdir()
    shutil.copy(tmp_path / "merged-coverage.json", store / "merged-coverage.json")
    with_ = _publish(call, tmp_path, store)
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
    assert_that(_publish(call, tmp_path, store)).is_none()
    store.mkdir()
    (store / "COVERAGE-SUMMARY-NOT-STAGED.txt").write_text("why\n", encoding="utf-8")
    assert_that(_publish(call, tmp_path, store)).is_none()
    (store / "merged-coverage.json").write_text("{}", encoding="utf-8")
    assert_that(_publish(call, tmp_path, store)).is_not_none()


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
