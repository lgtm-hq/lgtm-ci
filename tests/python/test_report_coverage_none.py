# SPDX-License-Identifier: MIT
"""Code without any branch or function meets a threshold on them (#2123).

A run that is red because there is no branch to cover is a false alarm. But a file
that never looked for branches is no proof that there are none, and some tools write
0 of 0 for that too. So each format has its own cases.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
import report_build as build
import report_coverage as sample
from assertpy import assert_that
from report import declare, render, view

BRANCHES, FUNCTIONS = declare.MetricName.BRANCHES, declare.MetricName.FUNCTIONS
LINES = declare.MetricName.LINES
MET, NOT_MEASURED = declare.Verdict.MET, declare.Verdict.NOT_MEASURED


def summary(percent: Any, **more: Any) -> str:
    """Return Istanbul's summary of code without a branch and a function."""
    one = {"total": 4, "covered": 4, "skipped": 0, "pct": 100}
    none = {"total": 0, "covered": 0, "skipped": 0, "pct": percent}
    metrics = {"lines": one, "statements": one, "functions": none, "branches": none}
    kept = {name: value for name, value in {**metrics, **more}.items() if value}
    return json.dumps({"total": kept})


def file_map(branches: int) -> str:
    """Return Istanbul's full report of one file with branches of two arms."""
    place = {"start": {"line": 1, "column": 0}, "end": {"line": 1, "column": 9}}
    arms = {str(number): [1, 0] for number in range(branches)}
    entry = {
        "path": "/work/a.js",
        **{"statementMap": {"0": place}, "s": {"0": 1}, "fnMap": {}, "f": {}},
        "branchMap": {name: {"locations": [place, place]} for name in arms},
        "b": arms,
    }
    return json.dumps({"/work/a.js": entry})


def python(covered: int, total: int, *, branches: bool = True, name: str = "a") -> str:
    """Return a report of coverage.py with one line and so many branches."""
    arcs = [[1, number] for number in range(2, 2 + total)]
    file: dict[str, Any] = {"executed_lines": [1], "missing_lines": []}
    file["excluded_lines"] = []
    numbers: dict[str, Any] = {"covered_lines": 1, "num_statements": 1}
    numbers |= {"missing_lines": 0, "excluded_lines": 0}
    if branches:
        file |= {
            "executed_branches": arcs[:covered],
            "missing_branches": arcs[covered:],
        }
        numbers |= {"num_branches": total, "covered_branches": covered}
        numbers |= {"missing_branches": total - covered, "num_partial_branches": 0}
    numbers["percent_covered"] = (1 + covered) / (1 + total) * 100
    meta = {"format": 3, "version": "7.18.1", "branch_coverage": branches}
    files = {f"{name}.py": {**file, "summary": numbers}}
    return json.dumps({"meta": meta, "files": files, "totals": numbers})


def cobertura(
    rate: str,
    counts: str = 'branches-covered="0" branches-valid="0"',
    line: str = 'branch="false"',
) -> str:
    """Return a Cobertura report of one line, with this branch rate.

    A tool that looks for branches says of each line whether it is one.
    """
    return (
        f'<coverage line-rate="1" lines-covered="1" lines-valid="1" {counts} '
        f'branch-rate="{rate}"><packages><package><classes><class filename="a.py">'
        f'<lines><line number="1" hits="1" {line}/></lines></class></classes>'
        "</package></packages></coverage>"
    )


LCOV = "SF:a.rs\nDA:1,1\nLF:1\nLH:1\nBRF:0\nBRH:0\nFNF:0\nFNH:0\nend_of_record\n"
BOTH, NEITHER = {"branches", "functions"}, set[str]()
#: The file, and what it says that the code has none of.
FILES = {
    "Istanbul's summary": (summary(100), BOTH),
    "Istanbul's summary, unknown": (summary("Unknown"), NEITHER),
    "Istanbul's summary without them": (
        *(summary(100, branches=None, functions=None), NEITHER),
    ),
    "Istanbul's full report": (file_map(0), BOTH),
    "Istanbul's full report with a branch": (file_map(1), {"functions"}),
    "coverage.py": (python(0, 0), {"branches"}),
    "coverage.py with branches": (python(1, 2), NEITHER),
    "coverage.py that did not look": (python(0, 0, branches=False), NEITHER),
    "Cobertura": (cobertura("1"), {"branches"}),
    "Cobertura with a rate alone": (cobertura("1.0", counts=""), {"branches"}),
    # kcov always writes 0 of 0 with a rate of 1: it never looks for a branch.
    "Cobertura of a tool that never looks": (cobertura("1.0", line=""), NEITHER),
    # coverage.py writes this when branch coverage is off.
    "Cobertura that did not look": (cobertura("0"), NEITHER),
    # cargo-llvm-cov writes this when branches are not measured.
    "LCOV": (LCOV, NEITHER),
}


@pytest.mark.parametrize("name", FILES)
@pytest.mark.parametrize("minimum", ["0", "80", "100"])
def test_a_threshold_on_what_is_not_there(name: str, minimum: str) -> None:
    """It is met when the tool counts nothing as complete, and otherwise not."""
    text, none = FILES[name]
    coverage = sample.read(text)
    assert_that(coverage.reason).is_none()
    assert_that(sample.none_of(coverage)).is_equal_to(none)
    judged = coverage.judged({BRANCHES: minimum, FUNCTIONS: minimum})
    for threshold in judged.thresholds:
        if judged.figure(threshold.metric) is None:
            assert_that(threshold.verdict).is_equal_to(NOT_MEASURED)
        if threshold.metric.value in none:
            assert_that(threshold.verdict).is_equal_to(MET)


def test_lines_are_never_none() -> None:
    """Without a line there is nothing to measure, and the caller chose for that."""
    empty = build.coverage(lines=build.measured.Metric(covered=0, total=0), **HALF)
    assert_that(empty.verdict(LINES, "0")).is_equal_to(NOT_MEASURED)
    nothing = sample.read("SF:a.c\nLF:0\nLH:0\nend_of_record\n")
    assert_that(nothing.state).is_equal_to(sample.STATE.NOTHING_TO_MEASURE)
    for metric in (LINES, BRANCHES):
        assert_that(nothing.verdict(metric, "0")).is_equal_to(NOT_MEASURED)


HALF: dict[str, Any] = {"branches": build.measured.Metric(covered=1, total=2)}
#: The files of two shards, and the branches of the whole.
SHARDS = {
    "none and some": ((python(0, 0), python(3, 4, name="b")), (3, 4), NEITHER),
    "some and none": ((python(3, 4, name="b"), python(0, 0)), (3, 4), NEITHER),
    "none and none": ((python(0, 0), python(0, 0, name="b")), None, {"branches"}),
    "maps": ((file_map(0), file_map(1).replace("a.js", "b.js")), (1, 2), {"functions"}),
}


@pytest.mark.parametrize("name", SHARDS)
def test_shards_have_none_only_when_no_shard_has_one(name: str) -> None:
    """0 of 0 in one shard and 3 of 4 in another is 3 of 4."""
    texts, branches, none = SHARDS[name]
    whole = sample.shards(*texts, root="/work")
    assert_that(whole.reason).is_none()
    assert_that(sample.none_of(whole)).is_equal_to(none)
    figure = sample.figures(whole).get("branches")
    assert_that(figure[:2] if figure else None).is_equal_to(branches)


def test_the_report_says_that_there_are_none() -> None:
    """In words, without a percentage, and only where a threshold asks."""
    coverage = sample.read(summary(100))
    asked = coverage.judged({BRANCHES: "80", FUNCTIONS: "90"})
    text = render.render(view.line_up([build.record(coverage=asked)]))
    assert_that(text).contains("no branches in this code", "✅ met (80%)")
    assert_that(text).contains("no functions in this code", "✅ met (90%)")
    assert_that(text).does_not_contain("0 / 0")
    assert_that(text).does_not_contain("not measured")
    silent = render.render(view.line_up([build.record(coverage=coverage)]))
    for words in ("in this code", "Branches", "0 / 0"):
        assert_that(silent).does_not_contain(words)


def test_a_matrix_names_the_job_even_when_there_is_no_coverage_bar() -> None:
    """A threshold on an absent branch has words instead of a bar."""
    asked = sample.read(summary(100)).judged({BRANCHES: "90"})
    jobs = ("one", "two")
    text = render.render(
        view.line_up([build.leg(job, jobs, coverage=asked) for job in jobs])
    )
    rows = [line for line in text.splitlines() if "no branches in this code" in line]
    assert_that(rows).is_length(2)
    for job, row in zip(jobs, rows, strict=True):
        assert_that(row).contains(job, "✅ met (90%)")
