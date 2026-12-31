# SPDX-License-Identifier: MIT
"""A threshold never moves to another figure and never disappears (#2123).

The files are real ones of coverage.py, and each case is compared with what
coverage.py itself says about the same runs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import report_build as build
import report_coverage as sample
import report_coverage_workers as workers
from assertpy import assert_that
from report import declare, gate, measured, render, view
from workflow_run import Scene

METRIC, VERDICT = declare.MetricName, declare.Verdict
BOTH = METRIC.LINES_AND_BRANCHES


def _verdicts(coverage: Any) -> dict[Any, Any]:
    """Return the verdict on each threshold of a coverage, by its metric."""
    return {one.metric: one.verdict for one in coverage.thresholds}


@pytest.mark.parametrize(
    ("case", "minimum", "native"),
    [
        # coverage.py: 13 of 15 lines and branches, 86.66 %. All 9 lines ran.
        ("credit", "90.00", VERDICT.MISSED),
        # coverage.py: 8 of 9, 88.88 %. Of the lines alone 6 of 7 ran, 85.71 %.
        ("no-branch", "87.00", VERDICT.MET),
    ],
)
def test_the_general_threshold_does_not_go_to_the_lines(
    case: str, minimum: str, native: Any, tmp_path: Path
) -> None:
    """Shards whose combined figure cannot be joined are not judged by their lines."""
    file = workers.shard(f"coverage-py/{case}/coverage.json")
    (tmp_path / "one").mkdir()
    alone = workers.one_job(tmp_path / "one", [file], COVERAGE_THRESHOLD=minimum)
    assert_that(_verdicts(alone)).is_equal_to({BOTH: native})
    whole = workers.collected(tmp_path, [file, file], COVERAGE_THRESHOLD=minimum)
    assert_that(_verdicts(whole.coverage)).is_equal_to({BOTH: VERDICT.NOT_MEASURED})
    assert_that(whole.coverage.figure(METRIC.LINES)).is_not_none()
    assert_that(whole.coverage.figure(BOTH)).is_none()
    assert_that(gate.passes(whole)).is_false()
    assert_that(gate.main_figure(whole)).is_none()
    assert_that(whole.coverage.reason).is_equal_to(
        sample.left_out("Branches and the combined figure", "coverage.py")
    )


def test_a_threshold_for_lines_takes_the_place_of_the_general_one(
    tmp_path: Path,
) -> None:
    """Only the caller moves a threshold: one for lines is judged by the lines."""
    file = workers.shard("coverage-py/credit/coverage.json")
    whole = workers.collected(
        tmp_path,
        [file, file],
        COVERAGE_THRESHOLD="90.00",
        COVERAGE_THRESHOLD_LINES="90.00",
    )
    assert_that(_verdicts(whole.coverage)).is_equal_to({METRIC.LINES: VERDICT.MET})


@pytest.mark.parametrize("only_measured", ["true", "false"])
def test_a_threshold_on_what_was_left_out_stays_and_blocks(
    only_measured: str, tmp_path: Path
) -> None:
    """Two Cobertura files of one job: both say 1 of 2 branches, and none is joined."""
    file = workers.shard("coverage-py/arm-one/coverage.xml")
    found = workers.one_job(
        tmp_path,
        [file, file],
        ONLY_MEASURED=only_measured,
        COVERAGE_THRESHOLD_BRANCHES="90.00",
    )
    assert_that(sample.figures(found)).is_equal_to({"lines": (3, 4, None)})
    assert_that(_verdicts(found)).is_equal_to({METRIC.BRANCHES: VERDICT.NOT_MEASURED})
    assert_that(gate.passes(build.record(coverage=found))).is_false()


def test_only_measured_skips_what_the_format_never_has(tmp_path: Path) -> None:
    """Cobertura has no functions: a coverage-only job is not asked for them."""
    file = workers.shard("coverage-py/arm-one/coverage.xml")
    env = {"COVERAGE_THRESHOLD_FUNCTIONS": "90.00", "COVERAGE_THRESHOLD_LINES": "50"}
    (tmp_path / "all").mkdir()
    asked = workers.one_job(tmp_path / "all", [file], **env)
    assert_that(_verdicts(asked)[METRIC.FUNCTIONS]).is_equal_to(VERDICT.NOT_MEASURED)
    (tmp_path / "only").mkdir()
    only = workers.one_job(tmp_path / "only", [file], **env, ONLY_MEASURED="true")
    assert_that(_verdicts(only)).is_equal_to({METRIC.LINES: VERDICT.MET})


def test_only_measured_skips_nothing_of_a_file_that_cannot_be_read(
    tmp_path: Path,
) -> None:
    """Nobody knows what a broken file would have held: every threshold stays."""
    broken = workers.Shard(b"<coverage", "coverage.xml")
    found = workers.one_job(
        tmp_path, [broken], ONLY_MEASURED="true", COVERAGE_THRESHOLD_FUNCTIONS="90"
    )
    assert_that(_verdicts(found)).is_equal_to({METRIC.FUNCTIONS: VERDICT.NOT_MEASURED})


@pytest.mark.parametrize(
    ("minimum", "label", "verdict"),
    [
        ("57.1428571428", "57.14…%", "✅ met"),
        ("57.1428571429", "57.14…%", "❌ missed"),
        ("57.14", "57.14%", "✅ met"),
        ("57.140", "57.14%", "✅ met"),
        ("57.1", "57.1%", "✅ met"),
        ("58", "58%", "❌ missed"),
    ],
)
def test_a_threshold_is_shown_cut_and_compared_exactly(
    minimum: str, label: str, verdict: str
) -> None:
    """4 of 7 lines are 57.142857…%: the label is short, the verdict is exact."""
    four_of_seven = measured.Metric(covered=4, total=7)
    record = build.record(coverage=build.coverage(minimum, lines=four_of_seven))
    report = render.render(view.line_up([record]))
    assert_that(report).contains(f"{verdict} ({label})")
    assert_that(record.coverage.thresholds[0].minimum).is_equal_to(minimum)
    if "missed" in verdict:
        assert_that(report).contains(f"is below the threshold of {label}")
    if "…" in label:
        assert_that(report).does_not_contain(minimum)


@pytest.mark.parametrize("order", [("flat", "logic"), ("logic", "flat")])
@pytest.mark.parametrize("collected", [False, True], ids=["one job", "collected"])
@pytest.mark.parametrize("only_measured", ["true", "false"])
def test_none_found_by_one_job_is_not_what_another_did_not_measure(
    order: tuple[str, str], collected: bool, only_measured: str, tmp_path: Path
) -> None:
    """One job looked for branches and found none; the other never looked."""
    files = [workers.shard(f"coverage-py/modes-{name}/coverage.json") for name in order]
    env = {"ONLY_MEASURED": only_measured, "COVERAGE_THRESHOLD_BRANCHES": "100"}
    found = (
        workers.collected(tmp_path, files, **env).coverage
        if collected
        else workers.one_job(tmp_path, files, **env)
    )
    assert_that(sample.figures(found)).is_equal_to({"lines": (5, 6, None)})
    assert_that(found.none_of(METRIC.BRANCHES)).is_false()
    assert_that(_verdicts(found)).is_equal_to({METRIC.BRANCHES: VERDICT.NOT_MEASURED})
    assert_that(gate.passes(build.record(coverage=found))).is_false()


def test_what_the_job_without_branch_coverage_could_not_say() -> None:
    """With branch coverage in both jobs, coverage.py itself finds 1 of 2 branches."""
    control = workers.real("coverage-py/modes-combined/coverage.json")
    found = sample.coverage_read.read([("combined", control)])
    assert_that(sample.figures(found)["branches"][:2]).is_equal_to((1, 2))
    flat = workers.real("coverage-py/modes-flat/coverage.json")
    alone = sample.coverage_read.read([("flat", flat)])
    assert_that(alone.none_of(METRIC.BRANCHES)).is_true()


#: One of 500 million lines ran. JSON writes such a percentage with an exponent.
#: coverage.py lists every line, so its file would have to be gigabytes long.
TINY = {
    "Istanbul": {"total": {"lines": {"total": 500_000_000, "covered": 1, "pct": 2e-7}}},
    "a figure alone": {"coverage": 1e-7},
}


@pytest.mark.parametrize("tool", TINY)
def test_a_tiny_percentage_is_the_same_number_everywhere(
    tmp_path: Path, tool: str
) -> None:
    """The comment and the threshold read it just above 0 (#2151)."""
    scene = Scene(tmp_path, "reusable-test-shell.yml")

    def lay(workspace: Path) -> None:
        """Leave the coverage file."""
        text = json.dumps(TINY[tool])
        assert_that(text).contains("e-07")
        (workspace / "cov.json").write_text(text, encoding="utf-8")

    said = scene.action(
        "generate-coverage-comment", None, lay, coverage_file="cov.json"
    )
    assert_that(said.result).described_as(said.log).is_equal_to("success")
    assert_that(said.outputs["lines-coverage"]).is_equal_to("0")
    assert_that(said.outputs["comment-body"]).contains("**0.00%**")
    for threshold, result in (("0.0000001", "success"), ("0.00000021", "failure")):
        judged = scene.action(
            "check-coverage-threshold",
            None,
            lay,
            coverage_file="cov.json",
            threshold=threshold,
        )
        assert_that(judged.result).described_as(judged.log).is_equal_to(result)
        assert_that(judged.context["steps.check.outputs.coverage-percent"]).is_equal_to(
            "0"
        )
