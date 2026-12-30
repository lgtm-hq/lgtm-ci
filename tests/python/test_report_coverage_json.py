# SPDX-License-Identifier: MIT
"""Rare and broken coverage files in JSON: coverage.py and Istanbul (#2123).

Made up and small, beside the real files of ``test_report_coverage_readers.py``:
what cannot be trusted, a total of 0, a percentage that is the only one, and
how the lines and branches of shards are merged.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
import report_coverage as sample
from assertpy import assert_that


def summary(total: Any, covered: int, pct: Any) -> str:
    """Return a made-up Istanbul summary of lines."""
    figure = {"total": total, "covered": covered, "pct": pct}
    return json.dumps({"total": {"lines": figure}})


def final(entry: dict[str, Any], path: str = "a.js") -> str:
    """Return a made-up full Istanbul report of one file."""
    return json.dumps({path: {"statementMap": {}, "f": {}, "b": {}, **entry}})


def coverage_py(branch: bool, files: Any = None, **totals: Any) -> str:
    """Return a made-up coverage.py report."""
    meta = {"version": "7.6.1", "branch_coverage": branch}
    report = {"meta": meta, "totals": totals}
    return json.dumps({**report, "files": files} if files else report)


SMALL = {"covered_lines": 1, "num_statements": 2}
EMPTY = {"covered_lines": 0, "num_statements": 0, "percent_covered": 100.0}
OLD = {"covered_lines": 9, "num_statements": 10, "percent_covered": 71.42857142857143}
STARTS = {str(index): {"start": {"line": line}} for index, line in enumerate((1, 1, 2))}
HITS = {"s": {"0": 0, "1": 4, "2": 0}, "f": {"0": 0}, "b": {"0": [1, 0, 0]}}
UNREADABLE = [
    ("{}", "JSON that is no coverage report"),
    ('{"type": "llvm.coverage.json.export"}', "llvm-cov's JSON is not read yet"),
    (summary(4, 5, 100), "lines: 5 covered of 4"),
    (summary(4, 1, 50), "lines: 50% does not fit 1 of 4"),
    (summary(4, 1, 250), "pct of lines is no percentage from 0 to 100"),
    (summary("4", 1, 25), "total is not a whole number"),
    (final({"s": {"0": -1}}), "a hit count is not a whole number"),
    (final({"s": {}, "b": None}), "b is missing"),
    (final({"s": {}, "b": {"0": 1}}), "branch 0 of a.js is no list"),
    (coverage_py(False), "covered_lines is missing"),
    (coverage_py(True, **SMALL), "covered_branches is missing"),
    (
        coverage_py(False, {"a.py": {"executed_lines": [1]}}, **SMALL),
        "totals say 1 of 2 lines and the files hold 1 of 1",
    ),
    (coverage_py(False, {"a.py": {"executed_lines": ["1"]}}, **SMALL), "a line number"),
    (coverage_py(False, **SMALL)[:-1], "not readable JSON"),
]
NOTHING = [
    (summary(0, 0, "Unknown"), "istanbul"),
    (coverage_py(True, covered_branches=0, num_branches=0, **EMPTY), "coverage.py"),
]
COUNTED: list[tuple[str, sample.Figures]] = [
    # Istanbul: a line is where a statement starts, covered when one of them ran.
    (
        final({"statementMap": STARTS, **HITS}),
        {
            "lines": (1, 2, None),
            "branches": (1, 3, None),
            "functions": (0, 1, None),
            "statements": (1, 3, None),
        },
    ),
    # coverage.py before 7.10: one percentage, which without branches is of lines.
    (
        coverage_py(False, covered_lines=1, num_statements=3, percent_covered=33.33),
        {"lines": (1, 3, "33.33")},
    ),
    # With branches that percentage is the combined figure, and lines have none.
    (
        coverage_py(True, covered_branches=1, num_branches=4, **OLD),
        {
            "lines": (9, 10, None),
            "branches": (1, 4, None),
            "lines_and_branches": (10, 14, "71.42857142857143"),
        },
    ),
]


@pytest.mark.parametrize(("text", "reason"), UNREADABLE)
def test_a_json_file_that_cannot_be_trusted_gives_a_reason_and_no_number(
    text: str, reason: str
) -> None:
    """Foreign, cut off and contradictory reports are unreadable, and say why."""
    sample.refused(text, reason)


@pytest.mark.parametrize(("text", "form"), NOTHING)
def test_a_json_report_of_no_code_is_nothing_to_measure(text: str, form: str) -> None:
    """Neither Istanbul's "Unknown" nor coverage.py's 100% of nothing is a figure."""
    sample.nothing(text, form)


@pytest.mark.parametrize(("text", "expected"), COUNTED)
def test_coverage_py_and_istanbul_are_counted_as_they_define_themselves(
    text: str, expected: sample.Figures
) -> None:
    """Every figure is read or counted from what the file says, and nothing else."""
    sample.counted(text, expected)


def test_istanbul_report_of_no_file_is_read_only_when_it_is_named() -> None:
    """``{}`` could be anything; named as Istanbul's it is a run without files."""
    named = sample.read("{}", sample.coverage_read.Format.ISTANBUL)
    assert_that(named.state).is_equal_to(sample.STATE.NOTHING_TO_MEASURE)


def test_shards_of_coverage_py_merge_lines_and_branches_one_by_one() -> None:
    """Each shard takes another way through the code; together they took both."""
    totals = {**SMALL, "percent_covered": 50.0}
    totals |= {"covered_branches": 1, "num_branches": 2}
    there: dict[str, Any] = {"executed_lines": [1], "missing_lines": [2]}
    there |= {"executed_branches": [[1, 2]], "missing_branches": [[1, -1]]}
    back: dict[str, Any] = {"executed_lines": [2], "missing_lines": [1]}
    back |= {"executed_branches": [[1, -1]], "missing_branches": [[1, 2]]}
    parts = [coverage_py(True, {"a.py": part}, **totals) for part in (there, back)]
    whole = dict.fromkeys(("lines", "branches"), (2, 2, None))
    assert_that(sample.figures(sample.shards(*parts))).is_equal_to(
        {**whole, "lines_and_branches": (4, 4, None)}
    )
    mixed = sample.shards(parts[0], "mode: set\n")
    assert_that(mixed.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(mixed.reason).is_equal_to(
        "shard-2: this is a go-cover file, not coverage.py"
    )


def test_shards_of_istanbul_are_merged_by_path_below_the_root() -> None:
    """Istanbul writes absolute paths: only the root makes two machines agree."""
    hits = [{"0": 1, "1": 0}, {"0": 0, "1": 1}]
    parts = [
        final({"s": ran}, f"/runner-{index}/src/a.js") for index, ran in enumerate(hits)
    ]
    apart = sample.shards(*parts)
    assert_that(apart.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(apart.reason).contains("2 absolute paths not named by every file")
    same = [part.replace("/runner-1/", "/runner-0/") for part in parts]
    merged = sample.shards(*same, root="/runner-0")
    assert_that(sample.figures(merged)).is_equal_to({"statements": (2, 2, None)})
