# SPDX-License-Identifier: MIT
"""The rule for coverage files, read from its page and tried on real files (#2123).

``docs/contract/results-v2-readers.md`` holds one table: for each format, one
file or several, what each metric gives. This test reads that table and nothing
else, and hands the real files of ``SAMPLES`` to the same function the commands
use. So the page cannot promise what the code does not do.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import report_build as build
import report_coverage_workers as workers
from assertpy import assert_that
from report import declare

PAGE = build.ROOT / "docs" / "contract" / "results-v2-readers.md"
HEADING = "### What is shown, and what a threshold gives"
METRIC, VERDICT = declare.MetricName, declare.Verdict
#: The columns of the table, in its order. The last is coverage.py's own figure.
COLUMNS = (
    METRIC.LINES,
    METRIC.BRANCHES,
    METRIC.FUNCTIONS,
    METRIC.STATEMENTS,
    METRIC.LINES_AND_BRANCHES,
)
#: A threshold for each metric that can have one, and the general one.
EACH = {f"COVERAGE_THRESHOLD_{name.value.upper()}": "50.00" for name in COLUMNS[:4]}
GENERAL = {"COVERAGE_THRESHOLD": "50.00"}
JUDGED = (VERDICT.MET, VERDICT.MISSED)
#: Real files for each row of the table, by its first two cells.
SAMPLES = {
    ("LCOV", "one"): ["coverage-py/arm-one/coverage.lcov"],
    ("LCOV", "several"): [
        "coverage-py/arm-one/coverage.lcov",
        "coverage-py/arm-two/coverage.lcov",
    ],
    ("LCOV", "several, one counts more lines than it names"): [
        "llvm-cov-closure/passed/lcov.info",
        "llvm-cov-closure/merged/lcov.info",
    ],
    ("Cobertura XML", "one"): ["coverage-py/arm-one/coverage.xml"],
    ("Cobertura XML", "several"): [
        "coverage-py/arm-one/coverage.xml",
        "coverage-py/arm-two/coverage.xml",
    ],
    ("Cobertura XML", "several, one counts more lines than it names"): [
        "../coverage-real/coverlet-hidden.xml",
        "../coverage-real/coverlet-hidden.xml",
    ],
    ("coverage.py JSON", "one"): ["coverage-py/arm-one/coverage.json"],
    ("coverage.py JSON", "several"): [
        "coverage-py/arm-one/coverage.json",
        "coverage-py/arm-two/coverage.json",
    ],
    ("coverage.py JSON", "several, one does not measure branches"): [
        "coverage-py/modes-flat/coverage.json",
        "coverage-py/modes-logic/coverage.json",
    ],
    ("coverage.py JSON", "several, one only counts its branches"): [
        "coverage-py/credit/coverage.json",
        "coverage-py/credit/coverage.json",
    ],
    ("coverage.py JSON", "several, one only counts its lines"): [
        "coverage-py-mixed/imported-then/coverage.json",
        "coverage-py-mixed/called-now/coverage.json",
    ],
    ("Istanbul or c8, coverage-final.json", "one"): ["c8/yes/coverage-final.json"],
    ("Istanbul or c8, coverage-final.json", "several"): [
        "c8/yes/coverage-final.json",
        "c8/none/coverage-final.json",
    ],
    ("Istanbul or c8, coverage-final.json", "several, branch maps of a file differ"): [
        "c8/yes/coverage-final.json",
        "c8/no/coverage-final.json",
    ],
    ("Istanbul or c8, coverage-final.json", "several, all maps of a file differ"): [
        "istanbul-maps/first-left-out/coverage-final.json",
        "istanbul-maps/last-left-out/coverage-final.json",
    ],
    ("Istanbul, coverage-summary.json", "one"): [
        "vitest/passed/coverage/coverage-summary.json"
    ],
    ("Istanbul, coverage-summary.json", "several"): [
        "vitest/passed/coverage/coverage-summary.json",
        "jest/passed/coverage/coverage-summary.json",
    ],
    ("Go cover profile", "one"): ["go/passed/cover.out"],
    ("Go cover profile", "several"): ["go/passed/cover.out", "go/passed/cover.out"],
    ("JaCoCo XML", "one"): ["junit-maven/passed/jacoco.xml"],
    ("JaCoCo XML", "several"): [
        "junit-maven/passed/jacoco.xml",
        "junit-maven/passed/jacoco.xml",
    ],
}


def _rows() -> list[list[str]]:
    """Return the rows of the rule's table, as the page has them."""
    blocks = PAGE.read_text("utf-8").split(HEADING)[1].split("\n\n")
    table = next(block for block in blocks if block.startswith("|"))
    lines = table.splitlines()[2:]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]


ROWS = _rows()


def _verdicts(folder: Path, row: list[str], **env: str) -> tuple[Any, dict[Any, Any]]:
    """Return the coverage of a row's files, and the verdict on each threshold."""
    files = [workers.shard(case) for case in SAMPLES[row[0], row[1]]]
    folder.mkdir()
    found = workers.one_job(folder, files, **env)
    return found, {one.metric: one.verdict for one in found.thresholds}


def test_the_table_has_a_sample_for_every_row() -> None:
    """No row of the page goes untried, and no sample stands for a row that is gone."""
    assert_that({(row[0], row[1]) for row in ROWS}).is_equal_to(set(SAMPLES))
    words = {cell for row in ROWS for cell in row[2:]}
    assert_that(words).is_equal_to({"shown", "joined", "left out", "never", "refused"})


@pytest.mark.parametrize("row", ROWS, ids=[" / ".join(row[:2]) for row in ROWS])
def test_a_metric_is_shown_and_judged_as_the_table_says(
    row: list[str], tmp_path: Path
) -> None:
    """Each cell: whether there is a figure, and what a threshold on it gives."""
    cells = dict(zip(COLUMNS, row[2:], strict=True))
    found, verdicts = _verdicts(tmp_path / "all", row, **EACH)
    _, only = _verdicts(tmp_path / "only", row, **EACH, ONLY_MEASURED="true")
    figures = {name for name in COLUMNS if found.figure(name) is not None}
    assert_that(figures).is_equal_to(
        {name for name, cell in cells.items() if cell in ("shown", "joined")}
    )
    refused = found.state is declare.CoverageState.UNREADABLE
    assert_that(refused).is_equal_to("refused" in cells.values())
    for name in COLUMNS[:4]:
        if cells[name] in ("shown", "joined"):
            assert_that(JUDGED).contains(verdicts[name], only[name])
            continue
        assert_that(verdicts[name]).is_equal_to(VERDICT.NOT_MEASURED)
        if cells[name] == "never":
            assert_that(only).does_not_contain_key(name)
        else:
            assert_that(only[name]).is_equal_to(VERDICT.NOT_MEASURED)


@pytest.mark.parametrize("row", ROWS, ids=[" / ".join(row[:2]) for row in ROWS])
def test_the_general_threshold_stays_on_the_figure_it_means(
    row: list[str], tmp_path: Path
) -> None:
    """It is for the combined figure where the files have one, joined or not."""
    combined = row[-1]
    for mode in ({}, {"ONLY_MEASURED": "true"}):
        folder = tmp_path / ("only" if mode else "all")
        _, verdicts = _verdicts(folder, row, **GENERAL, **mode)
        own = METRIC.LINES if combined in ("never", "refused") else COLUMNS[-1]
        assert_that(list(verdicts)).is_equal_to([own])
        cell = row[2] if own is METRIC.LINES else combined
        if cell in ("shown", "joined"):
            assert_that(JUDGED).contains(verdicts[own])
        else:
            assert_that(verdicts[own]).is_equal_to(VERDICT.NOT_MEASURED)
