# SPDX-License-Identifier: MIT
"""Parts of real reports that small samples did not have (#2123).

Each was refused before, although the tool wrote it as it always does. The figures are
those of the tool. A tool that writes two formats in one run has one figure, so both
files give the same one and the same verdict.
"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
import report_coverage as sample
import report_coverage_workers as workers
from assertpy import assert_that
from publisher_run import PROJECT_ROOT
from report import declare

read: Any = import_module("report.readers.coverage_read").read
REAL = PROJECT_ROOT / "tests/fixtures/coverage-real"
#: LCOV and Cobertura of one run: one source file in two assemblies, and branches of a
#: constructor that has no lines. ReportGenerator made the others: from the first one,
#: from two assemblies of which one ran, and from Vitest's LCOV, whose function has hits
#: and no line of its own.
PAIRS = {
    "coverlet-hidden": {"lines": (11, 11), "branches": (5, 8), "functions": (7, 7)},
    "coverlet-shared": {"lines": (6, 6), "branches": (4, 8), "functions": (6, 6)},
    "reportgenerator": {"lines": (11, 11), "branches": (4, 6), "functions": (7, 7)},
    "reportgenerator-half": {"lines": (3, 6), "functions": (3, 6)},
    "reportgenerator-istanbul": {
        **{"lines": (2, 2), "branches": (5, 7), "functions": (1, 1)},
    },
}
#: Covered and total by metric, and why the file is here.
TRUTH = {
    # Vitest 5 and Jest: a default value has branches on a line without a statement.
    "istanbul-cobertura.xml": {"lines": (2, 2), "branches": (5, 7)},
    # cargo-tarpaulin 0.39: FNF without FNH.
    "tarpaulin.info": {"lines": (38, 62), "functions": (8, 11)},
}
PAIRED = [f"{name}{end}" for name in PAIRS for end in (".info", ".xml")]
for _name, _figures in PAIRS.items():
    TRUTH[f"{_name}.info"] = _figures
    TRUTH[f"{_name}.xml"] = {
        metric: pair for metric, pair in _figures.items() if metric != "functions"
    }


def _text(name: str) -> str:
    """Return a sample."""
    return str((REAL / name).read_text("utf-8"))


@pytest.mark.parametrize("name", TRUTH)
def test_a_real_report_has_the_figures_of_its_tool(name: str) -> None:
    """The file is read, and nothing is added or left out."""
    figures = sample.figures(sample.read(_text(name)))
    assert_that({metric: found[:2] for metric, found in figures.items()}).is_equal_to(
        TRUTH[name]
    )


def test_every_sample_has_a_truth() -> None:
    """A sample that no test reads would prove nothing."""
    assert_that({path.name for path in REAL.iterdir()}).is_equal_to(set(TRUTH))


@pytest.mark.parametrize("end", [".info", ".xml"])
@pytest.mark.parametrize(
    "case",
    [
        # Joined by lines, 5 of 6 branches ran, 83.33 %. coverlet says 5 of 8, 62.5 %.
        ("coverlet-hidden", "BRANCHES", "80", "MISSED"),
        ("coverlet-hidden", "BRANCHES", "62.5", "MET"),
        # Joined by lines, both branches ran. coverlet says 4 of 8.
        ("coverlet-shared", "BRANCHES", "75", "MISSED"),
        ("coverlet-shared", "BRANCHES", "50", "MET"),
        # Joined by lines, all three ran. ReportGenerator says 3 of 6.
        ("reportgenerator-half", "LINES", "80", "MISSED"),
        ("reportgenerator-half", "LINES", "50", "MET"),
        ("reportgenerator", "BRANCHES", "70", "MISSED"),
        ("reportgenerator", "BRANCHES", "66", "MET"),
    ],
)
def test_both_formats_of_one_run_give_one_verdict(
    case: tuple[str, str, str, str], end: str, tmp_path: Path
) -> None:
    """A threshold that the tool's own figure misses is missed in each format."""
    name, metric, minimum, verdict = case
    file = workers.Shard(_text(f"{name}{end}").encode(), f"{name}{end}", "/work")
    given = {f"COVERAGE_THRESHOLD_{metric}": minimum}
    job = workers.one_job(tmp_path, [file], **given)
    assert_that([one.verdict for one in job.thresholds]).is_equal_to(
        [declare.Verdict[verdict]]
    )


@pytest.mark.parametrize(
    ("name", "old", "new", "says"),
    [
        # The six sums in another order are not coverlet's.
        (
            "coverlet-hidden.info",
            "BRF:4\nBRH:3\nFNF:4\nFNH:4\n",
            "FNF:4\nFNH:4\nBRF:4\nBRH:3\n",
            "branches",
        ),
        # coverlet names every line and every function that it counts.
        ("coverlet-hidden.info", "LF:4\nLH:4", "LF:5\nLH:4", "of 5 lines"),
        ("coverlet-hidden.info", "FNF:1\nFNH:1", "FNF:2\nFNH:1", "of 2 functions"),
        # A record that names all its branches says how many of them ran.
        ("coverlet-hidden.info", "BRF:2\nBRH:1", "BRF:2\nBRH:2", "2 of 2 branches"),
        # ReportGenerator in LCOV: the hits of a function are those of its first line,
        # and no more ran than begin before the last line that ran. Its branches are
        # numbered through the file. What is not so is read as any other tool's file.
        ("reportgenerator-half.info", "FNDA:0,A", "FNDA:5,A", "Shared.cs"),
        ("reportgenerator-half.info", "FNH:0", "FNH:1", "Shared.cs"),
        ("reportgenerator-istanbul.info", "3,3,2,1", "3,3,9,1", "1 of 1 functions"),
        ("reportgenerator.info", "LH:3", "LH:2", "2 of 3 lines"),
        # ReportGenerator in Cobertura: a line with branches says how many, the rate of
        # a class is that of its lines, and a package with more has another rate.
        (
            "reportgenerator.xml",
            ' condition-coverage="100% (2/2)"',
            "",
            "branches: the lines of the classes says 1 of 2",
        ),
        (
            "reportgenerator-istanbul.xml",
            'line-rate="1" branch-rate="0.5"',
            'line-rate="1" branch-rate="1"',
            "branches: the lines of the classes says 1 of 2",
        ),
        (
            "reportgenerator-istanbul.xml",
            'name="Default" line-rate="1" branch-rate="0.7142857142857143"',
            'name="Default" line-rate="1" branch-rate="0.5"',
            "branches: the lines of the classes says 1 of 2",
        ),
        # tarpaulin names each function twice, by its line and by its hits.
        ("tarpaulin.info", "FN:", "XFN:", "half a count of functions"),
        ("tarpaulin.info", "FNDA:", "XFNDA:", "half a count of functions"),
    ],
)
def test_a_record_that_its_tool_does_not_write_is_refused(
    name: str, old: str, new: str, says: str
) -> None:
    """What a tool may leave out is no excuse for what it always writes."""
    text = _text(name)
    assert_that(text).contains(old)
    coverage = sample.read(text.replace(old, new))
    assert_that(coverage.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(coverage.reason).contains(says)


@pytest.mark.parametrize("name", PAIRS)
def test_what_says_nothing_changes_no_figure(name: str) -> None:
    """Blanks before a tag and a line of an unknown tag are passed over."""
    text = _text(f"{name}.info").replace("SF:", "  SF:").replace("LF:", "VER:1\nLF:")
    figures = sample.figures(sample.read(text))
    assert_that({metric: found[:2] for metric, found in figures.items()}).is_equal_to(
        PAIRS[name]
    )


@pytest.mark.parametrize(
    "name",
    # Each line of the other one stands once.
    sorted(name for name in PAIRED if "reportgenerator-istanbul" not in name),
)
def test_two_such_reports_are_not_joined(name: str) -> None:
    """Nobody can tell which line of a file in two assemblies is which."""
    raw = _text(name).encode()
    coverage = read([("one", raw), ("two", raw)])
    assert_that(coverage.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(coverage.reason).contains("2 ", "files cannot be merged", "and ")


@pytest.mark.parametrize("mark", ["", "\ufeff"])
def test_two_exports_of_a_shared_file_in_one_file_are_refused(mark: str) -> None:
    """Nobody can tell whether the second one is the same run, half of it covered.

    Versions before 5.4 begin each export with a byte order mark.
    """
    text = mark + _text("reportgenerator-half.info")
    coverage = sample.read(text + text)
    assert_that(coverage.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(coverage.reason).contains("Shared.cs is in two reports in one file")


def test_a_function_with_another_signature_in_each_assembly_counts_twice() -> None:
    """An alias for a type gives one place two names."""
    first, second = _text("reportgenerator-half.info").split("SF:")[1:]
    text = f"TN:\nSF:{first}SF:{second.replace('A()', 'A(Int64)')}"
    figures = sample.figures(sample.read(text))
    assert_that(figures["functions"][:2]).is_equal_to((3, 6))


def test_a_function_without_a_line_is_named() -> None:
    """The reason says which line of the file is wrong."""
    coverage = sample.read(
        _text("reportgenerator-half.info").replace("FN:8,", "FN:,", 1)
    )
    assert_that(coverage.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(coverage.reason).contains("line 3: ", "FN")


#: Two classes of one file, as ReportGenerator writes them.
CLASSES = "TN:\n" + "".join(
    f"SF:/work/Two.cs\nFN:{line},{name}()\nFNDA:1,{name}()\nFNF:1\nFNH:1\n"
    f"BRF:0\nBRH:0\nDA:{line},1\nLH:1\nLF:1\nend_of_record\n"
    for line, name in ((7, "X"), (9, "Y"))
)


def test_two_classes_of_one_file_are_joined_by_lines() -> None:
    """Each line stands once, so it has a place; also in two exports in one file."""
    shard = CLASSES.replace("DA:9,1\nLH:1", "DA:9,0\nLH:0").replace(
        "FNDA:1,Y()\nFNF:1\nFNH:1", "FNDA:0,Y()\nFNF:1\nFNH:0"
    )
    both = read([("one", CLASSES.encode()), ("two", shard.encode())])
    assert_that(sample.figures(both)).is_equal_to({"lines": (2, 2, None)})
    one = sample.figures(sample.read(shard + CLASSES))
    assert_that(one).is_equal_to({"lines": (2, 2, None), "functions": (2, 2, None)})
    alone = sample.figures(sample.read(shard))
    assert_that(alone).is_equal_to({"lines": (1, 2, None), "functions": (1, 2, None)})


def test_reports_of_coverlet_without_a_shared_file_are_joined_by_lines() -> None:
    """Their totals are those of their lists, so a line in both is one line."""
    record = _text("coverlet-hidden.info").partition("end_of_record\n")
    raw = "".join(record[:2])
    other = raw.replace("DA:4,2", "DA:4,0").replace("LH:4", "LH:3")
    coverage = read([("one", raw.encode()), ("two", other.encode())])
    assert_that(sample.figures(coverage)).is_equal_to({"lines": (4, 4, None)})
