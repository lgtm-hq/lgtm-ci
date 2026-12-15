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
    shutil.copy(wf.FIXTURES / PER_FILE_REPORT, tmp_path / "summary.json")
    with_ = {
        "coverage-file": "summary.json",
        "format": "istanbul",
        "enforced-thresholds": "true",
        "threshold": "80",
    }
    outputs, body = wf.render_comment(with_, tmp_path)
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
    outputs, body = wf.render_comment(wf.selected(run.rich), tmp_path)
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
    outputs, body = wf.render_comment(run.rich, tmp_path)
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


@pytest.mark.parametrize("summary", SUMMARY_PATHS)
def test_a_marker_only_artifact_never_borrows_a_report_from_the_checkout(
    summary: str,
    tmp_path: Path,
) -> None:
    """The Round 3 review case: the checkout already holds a 100% report where
    the download used to land, and the artifact holds only the marker. The
    old report is still there afterwards; the comment is the totals summary."""
    run = _node_run(
        tmp_path,
        _node_context(summary, coverage_threshold=80),
        default=PER_FILE_REPORT,
        custom="vitest/coverage-summary-0.json",
        checkout="vitest/coverage-summary-100.json",
    )
    assert_that(run.percent).is_empty()
    assert_that(run.gate).is_equal_to(1)
    assert_that((tmp_path / CHECKOUT_DOWNLOAD / summary).is_file()).is_true()
    stored = [path.name for path in (tmp_path / "artifact-store").rglob("*")]
    assert_that(stored).is_equal_to(["COVERAGE-SUMMARY-NOT-STAGED.txt"])
    assert_that(run.rich).is_none()


def test_a_first_attempt_without_a_parser_report_gets_the_totals_summary(
    tmp_path: Path,
) -> None:
    """With the parser's report absent and a custom summary, the marker is the
    first artifact of the run; a report in the checkout must not stand in."""
    run = _node_run(
        tmp_path,
        _node_context(coverage_threshold=80),
        default=None,
        custom="vitest/coverage-summary-100.json",
        checkout="vitest/coverage-summary-100.json",
    )
    assert_that(run.percent).is_empty()
    assert_that(run.gate).is_equal_to(1)
    assert_that(run.rich).is_none()


@pytest.mark.parametrize("summary", SUMMARY_PATHS)
def test_a_staged_report_is_read_from_the_download_not_the_checkout(
    summary: str,
    tmp_path: Path,
) -> None:
    """A valid report still reaches the comment, from the download directory:
    the gate's 0% is shown, not the 100% the checkout holds."""
    run = _node_run(
        tmp_path,
        _node_context(summary, coverage_threshold=80),
        default="vitest/coverage-summary-0.json",
        custom="vitest/coverage-summary-100.json",
        checkout="vitest/coverage-summary-100.json",
    )
    assert_that(run.gate).is_equal_to(1)
    with_ = wf.selected(run.rich)
    assert_that(with_["coverage-file"]).does_not_contain(str(tmp_path) + "/")
    assert_that(Path(with_["coverage-file"]).is_absolute()).is_true()
    outputs, body = wf.render_comment(with_, tmp_path)
    assert_that(outputs["passed"]).is_equal_to("false")
    assert_that(body).contains("| **Lines** | 🔴 0% | 80% |")
    assert_that(body).does_not_contain("Target met").does_not_contain("100%")


@pytest.mark.parametrize(
    "directory",
    ["", CHECKOUT_DOWNLOAD, "."],
    ids=["empty", "relative", "checkout-root"],
)
def test_without_a_fresh_download_directory_the_checkout_is_never_read(
    directory: str,
    tmp_path: Path,
) -> None:
    """An empty path would download into the checkout: the download is then
    skipped, and a relative directory is refused, so a report the checkout
    holds at the expected path selects nothing."""
    call = {
        "rich-coverage-comment": "true",
        "coverage-artifact-name": "node-coverage",
        "coverage-file": CUSTOM_SUMMARY,
        "coverage-threshold": "80",
    }
    store = tmp_path / "artifact-store"
    for root in (store, tmp_path, tmp_path / CHECKOUT_DOWNLOAD):
        (root / CUSTOM_SUMMARY).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(
            wf.FIXTURES / "vitest" / "coverage-summary-100.json",
            root / CUSTOM_SUMMARY,
        )
    assert_that(wf.publish(call, tmp_path, store, directory=directory)).is_none()
    # The same artifact in a fresh directory is rendered.
    assert_that(wf.publish(call, tmp_path, store)).is_not_none()


def test_a_download_directory_inside_the_checkout_is_refused(tmp_path: Path) -> None:
    """An absolute directory is still not this run's download when it is part
    of the checkout."""
    call = {
        "rich-coverage-comment": "true",
        "coverage-artifact-name": "node-coverage",
        "coverage-file": CUSTOM_SUMMARY,
    }
    store = tmp_path / "artifact-store"
    inside = tmp_path / CHECKOUT_DOWNLOAD
    for root in (store, inside):
        (root / CUSTOM_SUMMARY).parent.mkdir(parents=True)
        shutil.copy(
            wf.FIXTURES / "vitest" / "coverage-summary-100.json",
            root / CUSTOM_SUMMARY,
        )
    assert_that(wf.publish(call, tmp_path, store, directory=str(inside))).is_none()


def test_a_coverage_file_that_leaves_the_download_directory_is_refused(
    tmp_path: Path,
) -> None:
    """``coverage-file`` cannot climb out of the download into the checkout."""
    store = tmp_path / "artifact-store"
    store.mkdir()
    (store / "COVERAGE-SUMMARY-NOT-STAGED.txt").write_text("why\n", encoding="utf-8")
    shutil.copy(
        wf.FIXTURES / "vitest" / "coverage-summary-100.json",
        tmp_path / "summary.json",
    )
    for coverage_file in (str(tmp_path / "summary.json"), "../summary.json"):
        call = {
            "rich-coverage-comment": "true",
            "coverage-artifact-name": "node-coverage",
            "coverage-file": coverage_file,
        }
        assert_that(wf.publish(call, tmp_path, store)).is_none()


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
    outputs, body = wf.render_comment(wf.selected(run.rich), tmp_path)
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
        outputs, body = wf.render_comment(wf.selected(run.rich), work)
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
    body = wf.render_comment(wf.selected(run.rich), tmp_path)[1]
    assert_that(body).contains("### 📊 Status: ℹ️ RECORDED")
    assert_that(body).contains("| **Lines** | 100% | - |")


def test_the_staged_report_is_the_one_the_parser_reads() -> None:
    """The single-threshold evidence path is the parser's own path, and the
    percentage handed over is the parser's output."""
    document = wf.load_workflow("reusable-test-node.yml")
    context = _node_context(coverage_threshold=80, working_directory="app")
    context["steps.parse.outputs.coverage-percent"] = "85.5"
    parse = wf.render_mapping(wf.find_step(document, "Parse results")["env"], context)
    stage = wf.render_mapping(
        wf.find_step(document, "Stage coverage for test summary")["env"], context
    )
    assert_that(parse["COVERAGE_FILE"]).is_equal_to(
        f"{stage['WORKING_DIRECTORY']}/{stage['GATE_EVIDENCE_FILE']}",
    )
    assert_that(stage["GATE_LINE_PERCENT"]).is_equal_to("85.5")
    for given in (
        {"coverage_threshold": 0},
        {"coverage_threshold": 80, "coverage_threshold_lines": "80"},
        {"coverage_threshold": 80, "coverage_threshold_branches": "0"},
    ):
        other = wf.render_mapping(
            wf.find_step(document, "Stage coverage for test summary")["env"],
            _node_context(**given),
        )
        assert_that(other["GATE_EVIDENCE_FILE"]).is_empty()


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


def test_a_python_run_without_a_report_does_not_meet_a_line_threshold_of_zero(
    tmp_path: Path,
) -> None:
    """No coverage file and no percentage is no measurement, even against 0."""
    status = _python_gate(tmp_path, None, coverage_threshold_lines="0")
    assert_that(status).is_equal_to(1)
    outputs = wf.script_outputs("check-coverage-threshold.sh", tmp_path)
    assert_that(outputs["passed"]).is_equal_to("false")
    assert_that(outputs["message"]).contains("lines not measured (threshold 0%)")


def test_a_python_run_measuring_zero_meets_a_line_threshold_of_zero(
    tmp_path: Path,
) -> None:
    """A measured 0% is a measurement: it meets an explicit 0."""
    status = _python_gate(tmp_path, "coverage-0.json", coverage_threshold_lines="0")
    assert_that(status).is_equal_to(0)
    outputs = wf.script_outputs("check-coverage-threshold.sh", tmp_path)
    assert_that(outputs["passed"]).is_equal_to("true")


def test_a_python_run_without_a_report_still_fails_the_single_threshold(
    tmp_path: Path,
) -> None:
    """The single threshold keeps reading a missing percentage as 0, as before."""
    status = _python_gate(tmp_path, None, coverage_threshold=80)
    assert_that(status).is_equal_to(1)
    outputs = wf.script_outputs("check-coverage-threshold.sh", tmp_path)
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
