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


def summary(total: Any, covered: int, pct: Any, **files: Any) -> str:
    """Return a made-up Istanbul summary of lines, and of files beside it."""
    figure = {"total": total, "covered": covered, "pct": pct}
    return json.dumps({"total": {"lines": figure}, **files})


def final(entry: dict[str, Any], path: str = "a.js") -> str:
    """Return a made-up full Istanbul report of one file, with maps that fit."""
    hits: dict[str, Any] = {"s": {}, "f": {}, "b": {}, **entry}
    names = {"statementMap": "s", "fnMap": "f", "branchMap": "b"}
    maps: dict[str, Any] = {
        name: dict.fromkeys(hits[hit] or {}, {}) for name, hit in names.items()
    }
    return json.dumps({path: {**maps, **hits}})


def coverage_py(branch: bool, files: Any = None, **totals: Any) -> str:
    """Return a made-up coverage.py report."""
    meta = {"version": "7.6.1", "branch_coverage": branch}
    return json.dumps({"meta": meta, "totals": totals, "files": files or {}})


def aged(report: str, version: str) -> str:
    """Return a made-up coverage.py report as another version wrote it."""
    data = json.loads(report)
    data["meta"]["version"] = version
    return json.dumps(data)


SMALL = {"covered_lines": 1, "num_statements": 2}
#: Line 1 ran and is no statement: the docstring of a module, up to 7.13.
DOCSTRING = {"a.py": {"executed_lines": [1, 4], "missing_lines": [5], "summary": SMALL}}
#: Before 6.5 a file counts its branches and lists none.
COUNTS = {**SMALL, "covered_branches": 1, "num_branches": 2}
UNLISTED = {"a.py": {"executed_lines": [4], "missing_lines": [5], "summary": COUNTS}}
#: "pragma: no branch": two branches counted as taken, and one of them listed.
BOTH_TAKEN = {"covered_lines": 2, "num_statements": 2, "num_branches": 2}
CREDITED = {
    "a.py": {
        **{"executed_lines": [1, 2], "missing_lines": []},
        **{"executed_branches": [[1, 2]], "missing_branches": []},
        "summary": {**BOTH_TAKEN, "covered_branches": 2},
    }
}
HALF = {"a.py": {"executed_lines": [1], "missing_lines": [2]}}
EMPTY = {"covered_lines": 0, "num_statements": 0, "percent_covered": 100.0}
OLD = {"covered_lines": 9, "num_statements": 10, "percent_covered": 71.42857142857143}
WAYS = {"executed_branches": [[1, 2]], "missing_branches": [[1, 3], [2, 4], [2, 5]]}
NINE = {"executed_lines": list(range(1, 10)), "missing_lines": [10], **WAYS}
STARTS = {str(index): {"start": {"line": line}} for index, line in enumerate((1, 1, 2))}
HITS = {"s": {"0": 0, "1": 4, "2": 0}, "f": {"0": 0}, "b": {"0": [1, 0, 0]}}
TWO_FILES = {
    "a.js": {"lines": {"total": 2, "covered": 1}},
    "b.js": {"lines": {"total": 1, "covered": 0}},
}
ONE_FILE = {"lines": {"total": 3, "covered": 1}, "branches": {"total": 2, "covered": 1}}
UNREADABLE = [
    ("{}", "JSON that is no coverage report"),
    ('{"type": "llvm.coverage.json.export"}', "llvm-cov's JSON is not read yet"),
    (summary(4, 5, 100), "lines: total says 5 covered of 4"),
    (summary(4, -1, 0), "covered of lines of total is -1, outside 0 to 999999999"),
    (summary(10**15, 1, 0), "total of lines of total is 1000000000000000, outside"),
    (summary(4, 1, 50), "lines: 50% does not fit 1 of 4"),
    (summary(4, 1, 250), "pct of lines of total is no percentage from 0 to 100"),
    (summary("4", 1, 25), "total of lines of total is not a whole number"),
    # The total is the sum of the files beside it.
    (
        summary(4, 1, 25, **{"a.js": {"lines": {"total": 3, "covered": 1}}}),
        "lines: the sum of the files says 1 of 3, and elsewhere the file says 1 of 4",
    ),
    (summary(3, 1, 33.33, **{"a.js": ONE_FILE}), "the files have branches, and the"),
    # Istanbul writes "Unknown" for 0 of 0, and nothing else as text.
    (summary(4, 1, "Unknown"), "pct"),
    (summary(0, 0, "x"), "pct"),
    (final({"s": {"0": -1}}), "a hit count is not a whole number"),
    (final({"s": {}, "b": None}), "b is missing"),
    (final({"b": {"0": 1}}), "branch 0 of a.js does not fit its map"),
    # Every statement, function and branch is named twice, and both must agree.
    (final({"s": {"0": 1}, "statementMap": {}}), "statementMap and s do not name"),
    (
        final({"b": {"0": [1, 0]}, "branchMap": {"0": {"locations": [{}, {}, {}]}}}),
        "branch 0 of a.js does not fit its map",
    ),
    (coverage_py(False), "covered_lines is missing in totals"),
    (coverage_py(True, HALF, **SMALL), "covered_branches is missing in totals"),
    (coverage_py(False, HALF, covered_lines=-1, num_statements=2), "outside 0 to"),
    (
        coverage_py(False, {"a.py": {"executed_lines": [1]}}, **SMALL),
        "lines: the file says 1 of 2 and names 1 of 1",
    ),
    # Totals are checked also when no file is listed.
    (
        coverage_py(False, covered_lines=5, num_statements=8),
        "lines: the file says 5 of 8 and names 0 of 0",
    ),
    (
        coverage_py(False, HALF, missing_lines=0, **SMALL),
        "totals: 0 lines are missing, and 1 of 2 are covered",
    ),
    (
        coverage_py(
            False,
            {"a.py": {**HALF["a.py"], "summary": {**SMALL, "covered_lines": 2}}},
            **SMALL,
        ),
        "a.py: its summary does not fit the 1 of 2 lines that it names",
    ),
    (
        coverage_py(
            False, {"a.py": {**HALF["a.py"], "executed_branches": [[1, 2]]}}, **SMALL
        ),
        "a.py holds executed_branches, and the report says that it measured no",
    ),
    (coverage_py(False, {"a.py": {"executed_lines": ["1"]}}, **SMALL), "a line number"),
    (
        coverage_py(
            False, {"a.py": {"executed_lines": [1, 2], "missing_lines": [2]}}, **SMALL
        ),
        "a.py: one of its lines is both executed and missing",
    ),
    # From 7.14 on the lines that ran are statements, and from 6.5 branches are listed.
    (
        aged(coverage_py(False, DOCSTRING, **SMALL), "7.14.0"),
        "a.py: its summary does not fit the 2 of 3 lines that it names",
    ),
    (
        aged(coverage_py(True, UNLISTED, percent_covered=50.0, **COUNTS), "6.5"),
        "a.py: its summary does not fit the 0 of 0 branches that it names",
    ),
    # A branch that no list holds is credited as taken, never as missing.
    (
        coverage_py(
            True,
            {
                "a.py": {
                    **CREDITED["a.py"],
                    "summary": {**BOTH_TAKEN, "covered_branches": 1},
                }
            },
            covered_branches=1,
            percent_covered=75.0,
            **BOTH_TAKEN,
        ),
        "a.py: its summary does not fit the 1 of 1 branches that it names",
    ),
    # Lines that are no statements can only be more, never fewer.
    (
        coverage_py(
            False,
            {"a.py": {"executed_lines": [], "missing_lines": [], "summary": SMALL}},
            **SMALL,
        ),
        "a.py: its summary does not fit the 0 of 0 lines that it names",
    ),
    (coverage_py(False, HALF, **SMALL)[:-1], "not readable JSON"),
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
    # The total of a summary is the sum of its files.
    (summary(3, 1, 33.33, **TWO_FILES), {"lines": (1, 3, "33.33")}),
    # coverage.py before 7.10: one percentage, which without branches is of lines.
    (
        coverage_py(
            False,
            {"a.py": {"executed_lines": [1], "missing_lines": [2, 3]}},
            covered_lines=1,
            num_statements=3,
            percent_covered=33.33,
        ),
        {"lines": (1, 3, "33.33")},
    ),
    # Up to 7.13 the docstring of a module ran and is no statement.
    (
        coverage_py(False, DOCSTRING, percent_covered=50.0, **SMALL),
        {"lines": (1, 2, "50.0")},
    ),
    # Before 6.5 a file counts its branches and lists none.
    (
        aged(coverage_py(True, UNLISTED, percent_covered=50.0, **COUNTS), "6.2"),
        {
            "lines": (1, 2, None),
            "branches": (1, 2, None),
            "lines_and_branches": (2, 4, "50.0"),
        },
    ),
    # A branch that cannot be taken counts as taken and is in no list.
    (
        coverage_py(
            True, CREDITED, covered_branches=2, percent_covered=100.0, **BOTH_TAKEN
        ),
        {
            "lines": (2, 2, None),
            "branches": (2, 2, None),
            "lines_and_branches": (4, 4, "100.0"),
        },
    ),
    # With branches that percentage is the combined figure, and lines have none.
    (
        coverage_py(True, {"a.py": NINE}, covered_branches=1, num_branches=4, **OLD),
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


def test_shards_of_an_older_coverage_py_join_lines_and_say_the_way_out() -> None:
    """What a file only counts is a total: not joined, not judged, and said so."""
    old = aged(coverage_py(True, UNLISTED, percent_covered=50.0, **COUNTS), "6.2")
    twice = sample.shards(old, old)
    assert_that(sample.figures(twice)).is_equal_to({"lines": (1, 2, None)})
    assert_that(twice.reason).is_equal_to(
        sample.left_out("Branches and the combined figure", "coverage.py")
    )


def test_shards_that_do_not_measure_the_same_join_what_all_measure() -> None:
    """Lines with branches and lines without them: the lines of both, and no more."""
    with_branches = coverage_py(
        True, {"a.py": NINE}, covered_branches=1, num_branches=4, **OLD
    )
    without = coverage_py(False, HALF, **SMALL)
    mixed = sample.shards(with_branches, without)
    assert_that(set(sample.figures(mixed))).is_equal_to({"lines"})
    assert_that(mixed.reason).is_equal_to(
        sample.left_out("Branches and the combined figure", "coverage.py")
    )


def test_shards_whose_maps_of_istanbul_differ_do_not_join_that_metric() -> None:
    """Branch 0 has its second arm on another line: it is not the same branch."""
    arms = [[{"start": {"line": 1}}, {"start": {"line": line}}] for line in (2, 3)]
    parts = [
        final({"b": {"0": [1, 0]}, "branchMap": {"0": {"locations": places}}})
        for places in arms
    ]
    assert_that(sample.figures(sample.shards(parts[0], parts[0]))).is_equal_to(
        {"branches": (1, 2, None)}
    )
    apart = sample.shards(*parts)
    assert_that(apart.metrics).is_none()
    assert_that(apart.reason).is_equal_to(sample.nothing_joins("branches", "istanbul"))
    line = {"s": {"0": 1}, "statementMap": {"0": {"start": {"line": 1}}}}
    stated = [
        final({**line, "b": {"0": [1, 0]}, "branchMap": {"0": {"locations": places}}})
        for places in arms
    ]
    kept = sample.shards(*stated)
    assert_that(sample.figures(kept)).is_equal_to(
        {"lines": (1, 1, None), "statements": (1, 1, None)}
    )
    assert_that(kept.reason).is_equal_to(sample.left_out("Branches", "istanbul"))


def test_shards_of_istanbul_are_merged_by_path_below_the_root() -> None:
    """Istanbul writes absolute paths: only the root makes two machines agree."""
    hits = [{"0": 1, "1": 0}, {"0": 0, "1": 1}]
    parts = [
        final({"s": ran}, f"/runner-{index}/src/a.js") for index, ran in enumerate(hits)
    ]
    apart = sample.shards(*parts)
    assert_that(apart.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(apart.reason).contains("2 source files outside the workspace")
    assert_that(apart.reason).does_not_contain("runner-")
    same = [part.replace("/runner-1/", "/runner-0/") for part in parts]
    merged = sample.shards(*same, root="/runner-0")
    assert_that(sample.figures(merged)).is_equal_to({"statements": (2, 2, None)})
