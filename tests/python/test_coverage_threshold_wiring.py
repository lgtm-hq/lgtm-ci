# SPDX-License-Identifier: MIT
"""Contract: the coverage comment states the thresholds the gate enforced (#1775).

A workflow that gates coverage and publishes the comment takes one set of
threshold inputs and hands it to both. Each facade (test-node, test-python,
rust-test and coverage, with their read-only variants) keeps its single line
threshold, a number where ``0`` disables it, and declares a string input per
metric beside it whose default, the empty string, means "not configured" and
so differs from an explicit ``"0"``. The facade passes all five to its
``check-coverage-threshold`` step with the report that step reads, runs that
step when any of them is set, and forwards all five to
``reusable-publish-test-summary.yml``. The publisher hands them to the rich
coverage comment with ``enforced-thresholds: "true"`` and to the totals
summary. A literal threshold for the comment, the bug #1775 fixed, fails the
contract, and so does a publishing caller that drops a threshold on the way.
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
METRICS = ("lines", "branches", "functions", "statements")
GATE = "check-coverage-threshold"
COMMENT = "generate-coverage-comment"


@dataclass(frozen=True)
class Facade:
    """A workflow that gates coverage with the gate action.

    Attributes:
        workflow: File name under ``.github/workflows``.
        prefix: Its threshold input names: ``<prefix>`` for the single line
            threshold, ``<prefix>-<metric>`` for the per-metric ones.
        publishes: Whether the file calls the publisher (read-only variants
            do not).
        always_gates: Whether the gate step runs without a condition on the
            thresholds.
    """

    workflow: str
    prefix: str
    publishes: bool = True
    always_gates: bool = False


FACADES = (
    Facade("reusable-test-node.yml", "coverage-threshold"),
    Facade("reusable-test-node-run.yml", "coverage-threshold", publishes=False),
    Facade("reusable-test-python.yml", "coverage-threshold"),
    Facade("reusable-rust-test.yml", "coverage-threshold"),
    Facade("reusable-rust-test-run.yml", "coverage-threshold", publishes=False),
    Facade("reusable-coverage.yml", "threshold", always_gates=True),
)
FACADE_IDS = [facade.workflow for facade in FACADES]
PUBLISHING = [facade for facade in FACADES if facade.publishes]

#: Publishing workflows with a line threshold only: their gate is not the
#: gate action (the shell lane) or they have none.
LINE_ONLY_CALLERS = ("reusable-test-shell.yml",)
#: Publishing workflows without any coverage threshold.
NO_THRESHOLD_CALLERS = (
    "reusable-test-node-custom.yml",
    "reusable-test-e2e-playwright.yml",
    "reusable-site-quality.yml",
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


def _action(name: str) -> dict[str, Any]:
    """Return an action's metadata."""
    document: dict[str, Any] = yaml.safe_load(
        (ROOT / ".github" / "actions" / name / "action.yml").read_text(
            encoding="utf-8"
        ),
    )
    return document


@pytest.mark.parametrize("facade", FACADES, ids=FACADE_IDS)
def test_facade_keeps_its_single_line_threshold(facade: Facade) -> None:
    """The legacy input is still a number whose default, 0, disables it."""
    declared = _inputs(_load(facade.workflow))[facade.prefix]
    assert_that(declared["type"]).is_equal_to("number")
    assert_that(declared["default"]).is_equal_to(0)
    assert_that(declared["required"]).is_false()


@pytest.mark.parametrize("facade", FACADES, ids=FACADE_IDS)
def test_facade_declares_an_optional_threshold_per_metric(facade: Facade) -> None:
    """Each metric has a string input whose empty default is not an explicit zero."""
    inputs = _inputs(_load(facade.workflow))
    for metric in METRICS:
        declared = inputs[f"{facade.prefix}-{metric}"]
        assert_that(declared["type"]).is_equal_to("string")
        assert_that(declared["default"]).is_equal_to("")
        assert_that(declared["required"]).is_false()


@pytest.mark.parametrize("facade", FACADES, ids=FACADE_IDS)
def test_the_gate_receives_every_threshold_and_its_report(facade: Facade) -> None:
    """The gate gets all five thresholds, the report and its format, and runs
    whenever any threshold is set."""
    steps = _gate_steps(_load(facade.workflow))
    assert_that(steps).is_length(1)
    gate = steps[0]
    with_ = gate["with"]
    assert_that(with_["threshold"]).is_equal_to(_ref(facade.prefix))
    for metric in METRICS:
        assert_that(with_[f"threshold-{metric}"]).is_equal_to(
            _ref(f"{facade.prefix}-{metric}"),
        )
    assert_that(str(with_["coverage-file"]).strip()).is_not_empty()
    assert_that(str(with_["coverage-format"]).strip()).is_not_empty()
    condition = " ".join(str(gate.get("if", "")).split())
    if facade.always_gates:
        assert_that(condition).is_empty()
        return
    # Not "> 0": a negative value must reach the gate, which refuses it.
    assert_that(condition).contains(f"inputs.{facade.prefix} != 0")
    assert_that(condition).does_not_contain(f"inputs.{facade.prefix} > 0")
    for metric in METRICS:
        assert_that(condition).contains(f"inputs.{facade.prefix}-{metric} != ''")


@pytest.mark.parametrize("facade", PUBLISHING, ids=[f.workflow for f in PUBLISHING])
def test_the_publisher_receives_every_threshold(facade: Facade) -> None:
    """The publish call forwards the same five inputs the gate read."""
    calls = _publish_calls(_load(facade.workflow))
    assert_that(calls).is_length(1)
    with_ = calls[0]["with"]
    assert_that(with_["coverage-threshold"]).is_equal_to(_ref(facade.prefix))
    for metric in METRICS:
        assert_that(with_[f"coverage-threshold-{metric}"]).is_equal_to(
            _ref(f"{facade.prefix}-{metric}"),
        )


@pytest.mark.parametrize("facade", PUBLISHING, ids=[f.workflow for f in PUBLISHING])
def test_the_gate_and_the_comment_read_the_same_report(facade: Facade) -> None:
    """The report the gate reads is the one the facade uploads for the comment."""
    document = _load(facade.workflow)
    gate = _gate_steps(document)[0]["with"]
    publish = _publish_calls(document)[0]["with"]
    gate_file = " ".join(str(gate["coverage-file"]).split())
    comment_file = " ".join(str(publish["coverage-file"]).split())
    gate_format = " ".join(str(gate["coverage-format"]).split())
    comment_format = " ".join(str(publish["coverage-format"]).split())
    if facade.workflow == "reusable-test-node.yml":
        # With a per-metric threshold the gate reads coverage-summary-file
        # under working-directory, the path the comment reads. With only the
        # single threshold it reads the parser's percentage, so the staging
        # step puts the parser's report at that path instead; what the two
        # then judge is run for real in test_coverage_gate_evidence.py.
        assert_that(gate_file).is_equal_to(comment_file)
        assert_that(gate_format).is_equal_to(comment_format)
        stage = next(
            step
            for job in document["jobs"].values()
            for step in job.get("steps", [])
            if step.get("name") == "Stage coverage for test summary"
        )
        evidence = " ".join(str(stage["env"]["GATE_EVIDENCE_FILE"]).split())
        assert_that(evidence).contains("inputs.coverage-threshold != 0")
        for metric in METRICS:
            assert_that(evidence).contains(f"inputs.coverage-threshold-{metric} == ''")
        # Empty unless the gate judged the parser's percentage; then the
        # staging step also gets that percentage, to stage the report only
        # when the comment would show it.
        assert_that(evidence).ends_with("&& 'coverage/coverage-summary.json' || '' }}")
        assert_that(stage["env"]["GATE_LINE_PERCENT"]).is_equal_to(
            "${{ steps.parse.outputs.coverage-percent }}",
        )
    elif facade.workflow == "reusable-test-python.yml":
        # The run's own report, in the format the comment is told.
        assert_that(gate_file).contains("steps.run.outputs.coverage-file")
        assert_that(gate_format).is_equal_to(comment_format)
    elif facade.workflow == "reusable-rust-test.yml":
        assert_that(gate_file).ends_with(f"/{comment_file}")
        assert_that(gate_format).is_equal_to(comment_format)
    else:
        # The merged report and the format the merge step gave it.
        assert_that(gate_file).contains("steps.collect.outputs.merged-coverage-file")
        assert_that(comment_file).contains(
            "needs.coverage.outputs.merged-coverage-file"
        )
        assert_that(gate_format).contains("steps.collect.outputs.merged-format")
        assert_that(comment_format).contains("needs.coverage.outputs.merged-format")


def test_every_publishing_caller_is_classified() -> None:
    """No workflow calls the publisher without this contract knowing its thresholds."""
    callers = sorted(
        path.name
        for path in WORKFLOWS.glob("*.yml")
        if path.name != PUBLISHER and _publish_calls(_load(path.name))
    )
    known = sorted(
        [facade.workflow for facade in PUBLISHING]
        + list(LINE_ONLY_CALLERS)
        + list(NO_THRESHOLD_CALLERS),
    )
    assert_that(callers).is_equal_to(known)


@pytest.mark.parametrize("workflow", LINE_ONLY_CALLERS)
def test_a_line_only_caller_forwards_its_line_threshold(workflow: str) -> None:
    """A lane whose gate checks lines alone forwards that threshold and no other."""
    with_ = _publish_calls(_load(workflow))[0]["with"]
    assert_that(with_["coverage-threshold"]).is_equal_to(_ref("coverage-threshold"))
    for metric in METRICS:
        assert_that(with_).does_not_contain_key(f"coverage-threshold-{metric}")


@pytest.mark.parametrize("workflow", NO_THRESHOLD_CALLERS)
def test_a_caller_without_a_gate_sets_no_threshold(workflow: str) -> None:
    """A workflow that gates no coverage states no threshold in its comment."""
    document = _load(workflow)
    assert_that(_gate_steps(document)).is_empty()
    with_ = _publish_calls(document)[0]["with"]
    for name in ("coverage-threshold", *(f"coverage-threshold-{m}" for m in METRICS)):
        assert_that(with_).does_not_contain_key(name)


def test_the_publisher_declares_the_thresholds() -> None:
    """The legacy line threshold keeps its "0" default; the others default to empty."""
    inputs = _inputs(_load(PUBLISHER))
    assert_that(inputs["coverage-threshold"]["type"]).is_equal_to("string")
    assert_that(inputs["coverage-threshold"]["default"]).is_equal_to("0")
    for metric in METRICS:
        declared = inputs[f"coverage-threshold-{metric}"]
        assert_that(declared["type"]).is_equal_to("string")
        assert_that(declared["default"]).is_equal_to("")
        assert_that(declared["required"]).is_false()


def test_the_rich_comment_states_the_enforced_thresholds() -> None:
    """The comment gets the gate's thresholds, never a literal one."""
    steps = _load(PUBLISHER)["jobs"]["publish-test-summary"]["steps"]
    rich = next(step for step in steps if step.get("id") == "rich-coverage")
    with_ = rich["with"]
    assert_that(with_["enforced-thresholds"]).is_equal_to("true")
    assert_that(with_["threshold"]).is_equal_to(_ref("coverage-threshold"))
    for metric in METRICS:
        assert_that(with_[f"threshold-{metric}"]).is_equal_to(
            _ref(f"coverage-threshold-{metric}"),
        )
    thresholds = [value for key, value in with_.items() if key.startswith("threshold")]
    assert_that(thresholds).is_length(5)
    for value in thresholds:
        assert_that(str(value)).starts_with("${{ inputs.")


def test_the_totals_summary_receives_every_threshold() -> None:
    """The fallback summary gets the line threshold and the gate's others."""
    steps = _load(PUBLISHER)["jobs"]["publish-test-summary"]["steps"]
    summary = next(step for step in steps if step.get("id") == "generate-test-summary")
    env = summary["env"]
    assert_that(env["COVERAGE_THRESHOLD"]).is_equal_to(_ref("coverage-threshold"))
    for metric in METRICS:
        assert_that(env[f"COVERAGE_THRESHOLD_{metric.upper()}"]).is_equal_to(
            _ref(f"coverage-threshold-{metric}"),
        )


def test_the_publisher_selects_its_path_by_the_report_check() -> None:
    """A tolerated download concludes success even when it failed, and an
    artifact can arrive without its report: one step answers both, from the
    download's outcome, and the comment path follows it."""
    text = (WORKFLOWS / PUBLISHER).read_text(encoding="utf-8")
    assert_that(text).does_not_contain("steps.download-coverage.conclusion")
    steps = _load(PUBLISHER)["jobs"]["publish-test-summary"]["steps"]
    by_id = {step["id"]: step for step in steps if "id" in step}
    check = by_id["coverage-report"]
    assert_that(check["env"]["DOWNLOAD_OUTCOME"]).is_equal_to(
        "${{ steps.download-coverage.outcome }}",
    )
    assert_that(str(by_id["rich-coverage"]["if"])).contains(
        "steps.coverage-report.outputs.available == 'true'",
    )
    # The test summary renders either way (#1787); which comment is posted
    # follows the table and the composer.
    assert_that(str(by_id["generate-test-summary"]["if"])).does_not_contain(
        "steps.coverage-report",
    )
    assert_that(str(by_id["compose"]["if"])).contains(
        "steps.rich-coverage.outcome == 'success'",
    )
    posts = {step["name"]: str(step.get("if")) for step in steps if "name" in step}
    assert_that(posts["Publish test summary from coverage table"]).contains(
        "steps.compose.outputs.mode == 'coverage'",
    )
    assert_that(posts["Publish test summary from file"]).contains(
        "steps.rich-coverage.outcome != 'success'"
        " || steps.compose.outputs.mode == 'combined'",
    )


def test_the_publisher_downloads_coverage_outside_its_checkout() -> None:
    """The download, the check and the renderer share one fresh directory under
    the runner's temporary directory; no path of the checkout is ever named,
    and without that directory nothing is downloaded."""
    text = (WORKFLOWS / PUBLISHER).read_text(encoding="utf-8")
    assert_that(text).does_not_contain("coverage-test-summary")
    steps = _load(PUBLISHER)["jobs"]["publish-test-summary"]["steps"]
    ids = [step.get("id") for step in steps]
    order = ["coverage-dir", "download-coverage", "coverage-report", "rich-coverage"]
    assert_that([step for step in ids if step in order]).is_equal_to(order)
    by_id = {step["id"]: step for step in steps if "id" in step}

    directory = "${{ steps.coverage-dir.outputs.path }}"
    make = by_id["coverage-dir"]
    assert_that(make["env"]).is_equal_to({"DOWNLOAD_LABEL": "coverage"})
    assert_that(make["run"]).ends_with("/make-results-download-dir.sh")
    assert_that(make).does_not_contain_key("continue-on-error")
    # The same helper, and the same idea, as the results download.
    assert_that(by_id["results-dir"]["run"]).is_equal_to(make["run"])

    download = by_id["download-coverage"]
    assert_that(download["with"]["path"]).is_equal_to(directory)
    assert_that(" ".join(str(download["if"]).split())).ends_with(
        "&& steps.coverage-dir.outputs.path != ''",
    )
    # The directory is made whenever the download may run.
    assert_that(" ".join(str(download["if"]).split())).starts_with(
        " ".join(str(make["if"]).split()),
    )

    check = by_id["coverage-report"]
    assert_that(check["env"]["DOWNLOAD_DIR"]).is_equal_to(directory)
    assert_that(check["env"]["COVERAGE_FILE"]).is_equal_to(
        "${{ inputs.coverage-file }}"
    )
    # The renderer reads the path the check resolved, never one of its own.
    assert_that(by_id["rich-coverage"]["with"]["coverage-file"]).is_equal_to(
        "${{ steps.coverage-report.outputs.report }}",
    )


def test_the_merged_report_is_uploaded_after_a_failed_gate() -> None:
    """The upload waits for the collection, not for the gate."""
    steps = _load("reusable-coverage.yml")["jobs"]["coverage"]["steps"]
    upload = next(
        step for step in steps if step.get("name") == "Upload coverage report"
    )
    assert_that(" ".join(str(upload["if"]).split())).is_equal_to(
        "always() && steps.collect.outcome == 'success'",
    )
    assert_that(upload).does_not_contain_key("continue-on-error")
    gate = next(step for step in steps if step.get("id") == "threshold")
    assert_that(gate).does_not_contain_key("continue-on-error")


def test_the_history_line_never_reads_an_unmeasured_percentage() -> None:
    """A report without a line percentage adds no "n/a%" to the comment history."""
    text = (WORKFLOWS / PUBLISHER).read_text(encoding="utf-8")
    assert_that(text).contains("steps.rich-coverage.outputs.lines-coverage != 'n/a'")


def test_the_gate_action_takes_the_thresholds_and_the_report() -> None:
    """The gate declares each input and passes it to its script."""
    gate = _action(GATE)
    inputs = gate["inputs"]
    assert_that(inputs["threshold"]["default"]).is_equal_to("0")
    env = gate["runs"]["steps"][0]["env"]
    assert_that(env["THRESHOLD"]).is_equal_to("${{ inputs.threshold }}")
    for metric in METRICS:
        assert_that(inputs[f"threshold-{metric}"]["default"]).is_equal_to("")
        assert_that(inputs[f"threshold-{metric}"]["required"]).is_false()
        assert_that(env[f"THRESHOLD_{metric.upper()}"]).is_equal_to(
            f"${{{{ inputs.threshold-{metric} }}}}",
        )
    assert_that(env["COVERAGE_FILE"]).is_equal_to("${{ inputs.coverage-file }}")
    assert_that(env["COVERAGE_FORMAT"]).is_equal_to("${{ inputs.coverage-format }}")


def test_the_comment_action_takes_the_same_thresholds() -> None:
    """The comment declares the gate's inputs and keeps its own check by default."""
    comment = _action(COMMENT)
    inputs = comment["inputs"]
    assert_that(inputs["enforced-thresholds"]["default"]).is_equal_to("false")
    assert_that(inputs["threshold"]["default"]).is_equal_to("")
    env = next(
        step for step in comment["runs"]["steps"] if step.get("id") == "generate"
    )["env"]
    assert_that(env["ENFORCED_THRESHOLDS"]).is_equal_to(
        "${{ inputs['enforced-thresholds'] }}",
    )
    assert_that(env["THRESHOLD"]).is_equal_to("${{ inputs.threshold }}")
    for metric in METRICS:
        assert_that(inputs[f"threshold-{metric}"]["default"]).is_equal_to("")
        assert_that(env[f"THRESHOLD_{metric.upper()}"]).is_equal_to(
            f"${{{{ inputs['threshold-{metric}'] }}}}",
        )


def test_no_default_gate_is_added() -> None:
    """With every input at its default no facade's threshold check can fail."""
    for facade in FACADES:
        inputs = _inputs(_load(facade.workflow))
        defaults = [inputs[facade.prefix]["default"]] + [
            inputs[f"{facade.prefix}-{metric}"]["default"] for metric in METRICS
        ]
        assert_that(defaults).is_equal_to([0, "", "", "", ""])
